
"""本地 SQLite 数据库模块 —— 存储 xtquant 拉取的财务/行情数据。

数据库文件: D:\Data_Report\financial_data.db

表结构:
    stocks          - 股票基本信息
    financial_data  - 三表+每股指标 (EAV 模型)
    daily_quotes    - 日线行情 OHLCV
    top10_holders   - 十大股东
    holder_count    - 股东户数

用法:
    from src.data.local_db import LocalDB
    db = LocalDB()
    db.import_from_xtquant("002294")       # 从 miniQMT 拉取并入库
    db.import_batch(["002294", "600519"])  # 批量入库
    db.query_financial("002294", "Income", "revenue")  # 查询
"""

import sqlite3, re, threading, time
from datetime import datetime
from pathlib import Path
from typing import Optional

# 惰性加载 xtquant (省 ~3.6s 启动时间)
xtdata = None

def _ensure_xtdata():
    global xtdata
    if xtdata is not None:
        return xtdata
    try:
        from xtquant import xtdata as _xt
        xtdata = _xt
    except ImportError:
        xtdata = False
    return xtdata

def _ensure_pd():
    try:
        import pandas as _pd
        return _pd
    except ImportError:
        return None

DEFAULT_DB_PATH = r"D:\Data_Report\financial_data.db"


class LocalDB:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._migrate_to_append_only()
        self._create_views()

    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self):
        conn = self._connect()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS stocks (
                code TEXT PRIMARY KEY,
                name TEXT,
                market TEXT DEFAULT 'A',
                industry TEXT,
                created_at TEXT DEFAULT (datetime('now','localtime')),
                updated_at TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS financial_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stock_code TEXT NOT NULL,
                table_name TEXT NOT NULL,
                period INTEGER NOT NULL,
                field_name TEXT NOT NULL,
                value REAL,
                unit TEXT DEFAULT 'yuan',
                is_current INTEGER DEFAULT 1,
                ingested_at TEXT DEFAULT (datetime('now','localtime')),
                created_at TEXT DEFAULT (datetime('now','localtime')),
                FOREIGN KEY(stock_code) REFERENCES stocks(code)
            );

            CREATE INDEX IF NOT EXISTS idx_fd_stock_period
                ON financial_data(stock_code, period);
            CREATE INDEX IF NOT EXISTS idx_fd_table_field
                ON financial_data(table_name, field_name);

            CREATE TABLE IF NOT EXISTS daily_quotes (
                stock_code TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL,
                amount REAL,
                created_at TEXT DEFAULT (datetime('now','localtime')),
                UNIQUE(stock_code, trade_date),
                FOREIGN KEY(stock_code) REFERENCES stocks(code)
            );

            CREATE INDEX IF NOT EXISTS idx_dq_stock_date
                ON daily_quotes(stock_code, trade_date);

            CREATE TABLE IF NOT EXISTS top10_holders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stock_code TEXT NOT NULL,
                end_date TEXT NOT NULL,
                rank INTEGER,
                holder_name TEXT,
                quantity REAL,
                ratio REAL,
                holder_type TEXT,
                created_at TEXT DEFAULT (datetime('now','localtime')),
                UNIQUE(stock_code, end_date, rank),
                FOREIGN KEY(stock_code) REFERENCES stocks(code)
            );

            CREATE TABLE IF NOT EXISTS holder_count (
                stock_code TEXT NOT NULL,
                end_date TEXT NOT NULL,
                shareholder_count INTEGER,
                created_at TEXT DEFAULT (datetime('now','localtime')),
                UNIQUE(stock_code, end_date),
                FOREIGN KEY(stock_code) REFERENCES stocks(code)
            );

            CREATE TABLE IF NOT EXISTS import_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stock_code TEXT NOT NULL,
                data_type TEXT NOT NULL,
                records_count INTEGER,
                status TEXT,
                message TEXT,
                created_at TEXT DEFAULT (datetime('now','localtime'))
            );

        """)
        conn.commit()
        conn.close()

    def _migrate_to_append_only(self):
        """旧库迁移：给 financial_data 加 is_current/ingested_at 列并去掉 UNIQUE 约束。"""
        conn = self._connect()
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(financial_data)").fetchall()]
            if "is_current" in cols:
                return  # 已迁移
            conn.executescript("""
                CREATE TABLE financial_data_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stock_code TEXT NOT NULL,
                    table_name TEXT NOT NULL,
                    period INTEGER NOT NULL,
                    field_name TEXT NOT NULL,
                    value REAL,
                    unit TEXT DEFAULT 'yuan',
                    is_current INTEGER DEFAULT 1,
                    ingested_at TEXT DEFAULT (datetime('now','localtime')),
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                INSERT INTO financial_data_new (id, stock_code, table_name, period, field_name, value, unit, is_current, ingested_at, created_at)
                SELECT id, stock_code, table_name, period, field_name, value, unit, 1, created_at, created_at FROM financial_data;
                DROP TABLE financial_data;
                ALTER TABLE financial_data_new RENAME TO financial_data;
                CREATE INDEX IF NOT EXISTS idx_fd_stock_period ON financial_data(stock_code, period);
                CREATE INDEX IF NOT EXISTS idx_fd_table_field ON financial_data(table_name, field_name);
                CREATE INDEX IF NOT EXISTS idx_fd_current ON financial_data(stock_code, table_name, is_current);
            """)
            conn.commit()
        finally:
            conn.close()

    def _create_views(self):
        """创建 latest 视图与 data_freshness 视图（迁移完成后调用）。"""
        conn = self._connect()
        try:
            conn.executescript("""
                CREATE INDEX IF NOT EXISTS idx_fd_current
                    ON financial_data(stock_code, table_name, is_current);
                CREATE VIEW IF NOT EXISTS financial_data_latest AS
                    SELECT * FROM financial_data WHERE is_current = 1;
                CREATE VIEW IF NOT EXISTS data_freshness AS
                    SELECT stock_code,
                           MAX(period) AS latest_period,
                           MAX(ingested_at) AS latest_ingest,
                           COUNT(*) AS current_field_count
                    FROM financial_data WHERE is_current = 1
                    GROUP BY stock_code;
            """)
            conn.commit()
        finally:
            conn.close()

    def _upsert_financial_append(self, conn, code: str, tname: str, df, meta_cols: set, now_ts: str) -> int:
        """追加式写入财务数据：值不变跳过，值变化置旧 is_current=0 再插入新行。

        返回实际新增行数。
        """
        if df is None or len(df) == 0:
            return 0
        pd = _ensure_pd()
        # 批量预取该公司该表的当前值
        existing = {}
        for period, field_name, value in conn.execute(
            "SELECT period, field_name, value FROM financial_data WHERE stock_code=? AND table_name=? AND is_current=1",
            (code, tname)
        ):
            existing[(int(period), field_name)] = value

        to_retire = []
        to_insert = []
        for _, row in df.iterrows():
            period = int(row.m_timetag)
            for col in df.columns:
                if col in meta_cols:
                    continue
                v = row[col]
                if v is None or (isinstance(v, float) and pd.isna(v)):
                    continue
                v = float(v)
                key = (period, col)
                old = existing.get(key)
                if old is not None and abs(old - v) < 1e-6:
                    continue  # 值不变，跳过
                if old is not None:
                    to_retire.append(key)
                to_insert.append((period, col, v))
                existing[key] = v  # 防止同次拉取内重复

        for period, field_name in to_retire:
            conn.execute(
                "UPDATE financial_data SET is_current=0 WHERE stock_code=? AND table_name=? AND period=? AND field_name=? AND is_current=1",
                (code, tname, period, field_name)
            )
        for period, field_name, v in to_insert:
            conn.execute(
                "INSERT INTO financial_data(stock_code, table_name, period, field_name, value, is_current, ingested_at) VALUES(?,?,?,?,?,1,?)",
                (code, tname, period, field_name, v, now_ts)
            )
        return len(to_insert)

    # ========== 数据导入 ==========

    def import_from_xtquant(self, code: str) -> dict:
        """从 miniQMT 拉取全量数据并入库。返回各表导入行数。"""
        xt = _ensure_xtdata()
        if not xt:
            raise RuntimeError("xtquant 未安装")
        xt.connect()

        code_suffix = self._xt_suffix(code)
        tables = ["Income", "Balance", "CashFlow", "PershareIndex", "Top10Holder", "HolderNum"]
        self._download_financial(code_suffix, tables)
        xt.download_history_data(code_suffix, "1d", "20230101", datetime.now().strftime("%Y%m%d"))
        time.sleep(1)

        conn = self._connect()
        stats = {}

        meta_cols = {"m_timetag","endDate","annDate","tableName","freeze","pass_time",
                     "passtime","m_anntime","m_stateTypeCode","m_source","m_coverPeriod",
                     "m_industryCode","m_currency","m_quarter","m_balanceCurrency","actual_ann_dt"}

        try:
            # 1. 股票基本信息
            conn.execute(
                "INSERT OR REPLACE INTO stocks(code, name, market, updated_at) VALUES(?,?,?,datetime('now','localtime'))",
                (code, "", "A")
            )

            # 2. 财务数据 (三表 + 每股指标) -- 每张表若为空则重新下载并重试，最多 3 次
            #    追加式写入：值不变跳过，值变化置旧 is_current=0 再插入新行
            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fin_count = 0
            per_table_rows = {}
            for t in ["Income", "Balance", "CashFlow", "PershareIndex"]:
                rows_written = 0
                for attempt in range(3):
                    try:
                        df = xt.get_financial_data([code_suffix], table_list=[t], start_time="20100101")[code_suffix][t]
                        if df is None or len(df) == 0:
                            try:
                                xt.download_financial_data([code_suffix], [t])
                            except Exception:
                                pass
                            time.sleep(0.8 * (attempt + 1))
                            continue
                        rows_written = self._upsert_financial_append(conn, code, t, df, meta_cols, now_ts)
                        break  # success
                    except Exception:
                        try:
                            xt.download_financial_data([code_suffix], [t])
                        except Exception:
                            pass
                        time.sleep(0.8 * (attempt + 1))
                per_table_rows[t] = rows_written
                fin_count += rows_written
            stats["financial_data"] = fin_count
            stats["financial_data_by_table"] = per_table_rows

            # 3. 日线行情
            quote_count = 0
            try:
                bars = xt.get_market_data_ex([], [code_suffix], period="1d", start_time="20230101",
                                                 end_time=datetime.now().strftime("%Y%m%d"))[code_suffix]
                if bars is not None and len(bars) > 0:
                    for idx, row in bars.iterrows():
                        trade_date = str(idx)[:10] if hasattr(idx, "__str__") else str(row.name)[:10]
                        conn.execute(
                            "INSERT OR REPLACE INTO daily_quotes(stock_code, trade_date, open, high, low, close, volume, amount) VALUES(?,?,?,?,?,?,?,?)",
                            (code, trade_date, float(row.open), float(row.high), float(row.low),
                             float(row.close), float(row.volume), float(row.amount))
                        )
                        quote_count += 1
            except Exception:
                pass
            stats["daily_quotes"] = quote_count

            # 4. 十大股东
            holder_count = 0
            try:
                t10 = xt.get_financial_data([code_suffix], table_list=["Top10Holder"], start_time="20100101")[code_suffix]["Top10Holder"]
                for _, r in t10.iterrows():
                    conn.execute(
                        "INSERT OR REPLACE INTO top10_holders(stock_code, end_date, rank, holder_name, quantity, ratio, holder_type) VALUES(?,?,?,?,?,?,?)",
                        (code, str(r.endDate)[:10], int(r.get("rank", 0)),
                         str(r.get("name", "")), float(r.get("quantity", 0)),
                         float(r.get("ratio", 0)), str(r.get("type", "")))
                    )
                    holder_count += 1
            except Exception:
                pass
            stats["top10_holders"] = holder_count

            # 5. 股东户数
            hn_count = 0
            try:
                hn = xt.get_financial_data([code_suffix], table_list=["HolderNum"], start_time="20100101")[code_suffix]["HolderNum"]
                for _, r in hn.iterrows():
                    conn.execute(
                        "INSERT OR REPLACE INTO holder_count(stock_code, end_date, shareholder_count) VALUES(?,?,?)",
                        (code, str(r.endDate)[:10], int(r.shareholder))
                    )
                    hn_count += 1
            except Exception:
                pass
            stats["holder_count"] = hn_count

            # 记录导入日志（跳过非数值型明细字段）
            for dtype, cnt in stats.items():
                if not isinstance(cnt, int):
                    continue
                conn.execute(
                    "INSERT INTO import_log(stock_code, data_type, records_count, status) VALUES(?,?,?,'OK')",
                    (code, dtype, cnt)
                )

            conn.commit()
        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()

        return stats


    def fast_import(self, code: str) -> dict:
        """快速导入（不下载，直接从 miniQMT 缓存读取）。"""
        xt = _ensure_xtdata()
        if not xt:
            raise RuntimeError("xtquant 未安装")
        xt.connect()

        code_suffix = self._xt_suffix(code)
        meta_cols = {"m_timetag","endDate","annDate","tableName","freeze","pass_time",
                     "passtime","m_anntime","m_stateTypeCode","m_source","m_coverPeriod",
                     "m_industryCode","m_currency","m_quarter","m_balanceCurrency","actual_ann_dt"}

        conn = self._connect()
        stats = {}

        try:
            conn.execute(
                "INSERT OR REPLACE INTO stocks(code, name, market, updated_at) VALUES(?,?,?,datetime('now','localtime'))",
                (code, "", "A")
            )

            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fin_count = 0
            for t in ["Income", "Balance", "CashFlow", "PershareIndex"]:
                try:
                    df = xt.get_financial_data([code_suffix], table_list=[t], start_time="20100101")[code_suffix][t]
                    fin_count += self._upsert_financial_append(conn, code, t, df, meta_cols, now_ts)
                except Exception:
                    pass
            stats["financial_data"] = fin_count

            quote_count = 0
            try:
                bars = xt.get_market_data_ex([], [code_suffix], period="1d", start_time="20230101",
                                                 end_time=datetime.now().strftime("%Y%m%d"))[code_suffix]
                if bars is not None and len(bars) > 0:
                    for idx, row in bars.iterrows():
                        td = str(idx)[:10].replace(" 00:00:00", "")
                        conn.execute(
                            "INSERT OR REPLACE INTO daily_quotes(stock_code, trade_date, open, high, low, close, volume, amount) VALUES(?,?,?,?,?,?,?,?)",
                            (code, td, float(row.open), float(row.high), float(row.low),
                             float(row.close), float(row.volume), float(row.amount))
                        )
                        quote_count += 1
            except Exception:
                pass
            stats["daily_quotes"] = quote_count

            hc = 0
            try:
                t10 = xt.get_financial_data([code_suffix], table_list=["Top10Holder"], start_time="20100101")[code_suffix]["Top10Holder"]
                for _, r in t10.iterrows():
                    conn.execute(
                        "INSERT OR REPLACE INTO top10_holders(stock_code, end_date, rank, holder_name, quantity, ratio, holder_type) VALUES(?,?,?,?,?,?,?)",
                        (code, str(r.endDate)[:10], int(r.get("rank", 0)),
                         str(r.get("name", "")), float(r.get("quantity", 0)),
                         float(r.get("ratio", 0)), str(r.get("type", "")))
                    )
                    hc += 1
            except Exception:
                pass
            stats["top10_holders"] = hc

            hn_c = 0
            try:
                hn = xt.get_financial_data([code_suffix], table_list=["HolderNum"], start_time="20100101")[code_suffix]["HolderNum"]
                for _, r in hn.iterrows():
                    conn.execute(
                        "INSERT OR REPLACE INTO holder_count(stock_code, end_date, shareholder_count) VALUES(?,?,?)",
                        (code, str(r.endDate)[:10], int(r.shareholder))
                    )
                    hn_c += 1
            except Exception:
                pass
            stats["holder_count"] = hn_c

            conn.commit()
        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()

        return stats

    def fast_import_batch(self, codes: list[str]) -> dict:
        """批量快速导入（需先下载过数据）。"""
        total = {}
        for i, code in enumerate(codes):
            try:
                stats = self.fast_import(code)
                total[code] = {"status": "OK", "stats": stats}
            except Exception as e:
                total[code] = {"status": "FAIL", "error": str(e)[:100]}
        return total

    def import_batch(self, codes: list[str]) -> dict:
        """批量导入多只股票。"""
        total = {}
        for i, code in enumerate(codes):
            try:
                stats = self.import_from_xtquant(code)
                total[code] = {"status": "OK", "stats": stats}
                print(f"  [{i+1}/{len(codes)}] {code} OK  {stats}")
            except Exception as e:
                total[code] = {"status": "FAIL", "error": str(e)[:100]}
                print(f"  [{i+1}/{len(codes)}] {code} FAIL: {str(e)[:80]}")
        return total

    # ========== 数据查询 ==========

    def query_financial(self, code: str, table_name: str, fields: list[str] = None,
                        periods: list[int] = None) -> list[dict]:
        """查询财务数据。"""
        conn = self._connect()
        sql = "SELECT period, field_name, value FROM financial_data WHERE stock_code=? AND table_name=? AND is_current=1"
        params = [code, table_name]
        if fields:
            placeholders = ",".join("?" * len(fields))
            sql += f" AND field_name IN ({placeholders})"
            params.extend(fields)
        if periods:
            placeholders = ",".join("?" * len(periods))
            sql += f" AND period IN ({placeholders})"
            params.extend(periods)
        sql += " ORDER BY period DESC, field_name"
        rows = conn.execute(sql, params).fetchall()
        conn.close()
        return [{"period": r[0], "field_name": r[1], "value": r[2]} for r in rows]

    def query_quotes(self, code: str, start_date: str = None, end_date: str = None) -> list[dict]:
        """查询日线行情。"""
        conn = self._connect()
        sql = "SELECT trade_date, open, high, low, close, volume, amount FROM daily_quotes WHERE stock_code=?"
        params = [code]
        if start_date:
            sql += " AND trade_date >= ?"
            params.append(start_date)
        if end_date:
            sql += " AND trade_date <= ?"
            params.append(end_date)
        sql += " ORDER BY trade_date"
        rows = conn.execute(sql, params).fetchall()
        conn.close()
        return [{"trade_date": r[0], "open": r[1], "high": r[2], "low": r[3],
                 "close": r[4], "volume": r[5], "amount": r[6]} for r in rows]

    def query_holders(self, code: str) -> dict:
        """查询最新十大股东 + 股东户数。"""
        conn = self._connect()
        t10 = conn.execute(
            "SELECT end_date, rank, holder_name, quantity, ratio, holder_type FROM top10_holders WHERE stock_code=? ORDER BY end_date DESC, rank LIMIT 10",
            (code,)
        ).fetchall()
        hn = conn.execute(
            "SELECT end_date, shareholder_count FROM holder_count WHERE stock_code=? ORDER BY end_date DESC LIMIT 6",
            (code,)
        ).fetchall()
        conn.close()
        return {
            "top10": [{"end_date": r[0], "rank": r[1], "name": r[2], "quantity": r[3], "ratio": r[4], "type": r[5]} for r in t10],
            "holder_count": [{"end_date": r[0], "count": r[1]} for r in hn],
        }

    def upsert_quotes(self, code: str, bars) -> int:
        """将日线行情数据 upsert 到 daily_quotes 表。

        Args:
            code: 股票代码
            bars: xtdata.get_market_data_ex 返回的 DataFrame

        Returns:
            写入行数
        """
        if bars is None or len(bars) == 0:
            return 0
        conn = self._connect()
        count = 0
        try:
            for idx, row in bars.iterrows():
                td = str(idx)[:10].replace(" 00:00:00", "")
                conn.execute(
                    "INSERT OR REPLACE INTO daily_quotes(stock_code, trade_date, open, high, low, close, volume, amount) VALUES(?,?,?,?,?,?,?,?)",
                    (code, td, float(row.open), float(row.high), float(row.low),
                     float(row.close), float(row.volume), float(row.amount))
                )
                count += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return count

    def get_stats(self) -> dict:
        """数据库统计信息。"""
        conn = self._connect()
        stats = {}
        for table in ["stocks", "financial_data", "daily_quotes", "top10_holders", "holder_count"]:
            stats[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        stats["db_size_mb"] = round(Path(self.db_path).stat().st_size / 1024 / 1024, 2)
        conn.close()
        return stats

    # ========== 工具方法 ==========

    @staticmethod
    def _xt_suffix(code: str) -> str:
        c = (code or "").strip().upper()
        if c.endswith(".SH") or c.endswith(".SZ"):
            return c
        if re.fullmatch(r"\d{6}", c):
            if c.startswith(("60", "68", "90")):
                return f"{c}.SH"
            return f"{c}.SZ"
        return c

    @staticmethod
    def _download_financial(code_suffix: str, tables: list[str]):
        xt = _ensure_xtdata()
        if not xt:
            return
        for t in tables:
            result = {}
            def _dl(tt=t):
                try:
                    result["r"] = xt.download_financial_data(
                        [code_suffix], table_list=[tt], start_time="20100101"
                    )
                except Exception as e:
                    result["e"] = repr(e)
            th = threading.Thread(target=_dl, daemon=True)
            th.start()
            th.join(timeout=15)
