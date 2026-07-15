"""统一的多市场数据工具。

支持市场:
- A 股: 6 位数字 (600519)
- 港股: 4-5 位数字 (00700, 0700)
- 美股: 字母代码 (AAPL, NVDA)

主入口:
    fetch_market_context(code)  -> 返回中文文本, 可直接拼到 LLM context
"""
from __future__ import annotations
import re, time
from typing import Optional

ak = None

def _ensure_ak():
    """惰性导入 akshare, 首次调用约 1.7s, 后续无开销。"""
    global ak
    if ak is not None:
        return ak
    try:
        import akshare as _ak
        ak = _ak
    except ImportError:
        ak = False
    return ak


from src.data._util import _safe_call

from src.data.extras import enrich_market_context as _enrich_market_context


def detect_market(code: str) -> str:
    """识别市场: 返回 'A' / 'HK' / 'US' / 'UNKNOWN'."""
    if not code:
        return "UNKNOWN"
    c = code.strip().upper()
    # 显式后缀
    if c.endswith(".HK"):
        return "HK"
    if c.endswith(".US"):
        return "US"
    # 纯字母 -> 美股
    if re.fullmatch(r"[A-Z][A-Z0-9.\-]*", c):
        return "US"
    # 纯数字
    if re.fullmatch(r"\d+", c):
        if len(c) == 6:
            return "A"
        if 4 <= len(c) <= 5:
            return "HK"
    return "UNKNOWN"


def normalize_code(code: str, market: str) -> str:
    """归一化代码格式给 akshare 用。"""
    c = code.strip().upper()
    if market == "HK":
        # akshare 港股要 5 位补零
        c = c.replace(".HK", "")
        return c.zfill(5)
    if market == "US":
        return c.replace(".US", "")
    if market == "A":
        return c
    return c


# ============ A 股 ============

_EM_FIN_FIELD_MAP = {
    "净利润":         ["归母净利润", "净利润"],
    "营业总收入":     ["营业总收入"],
    "扣非净利润":     ["扣非净利润"],
    "基本每股收益":   ["基本每股收益"],
    "每股净资产":     ["每股净资产"],
    "每股经营现金流": ["每股经营现金流", "每股现金流"],
    "销售毛利率":     ["毛利率"],
    "净资产收益率":   ["净资产收益率(ROE)", "净资产收益率"],
    "资产负债率":     ["资产负债率"],
}

_PRINT_ORDER = [
    "报告期", "净利润", "净利润同比增长率", "营业总收入", "营业总收入同比增长率",
    "扣非净利润", "扣非净利润同比增长率", "基本每股收益", "每股净资产",
    "每股经营现金流", "销售毛利率", "净资产收益率", "资产负债率",
]

def _fmt_money_yuan(x):
    try: v = float(x)
    except Exception: return str(x)
    if v == 0: return "0"
    a = abs(v)
    if a >= 1e8: return f"{v/1e8:.2f}亿"
    if a >= 1e4: return f"{v/1e4:.2f}万"
    return f"{v:.2f}"

def _fmt_ratio(x):
    try: v = float(x)
    except Exception: return str(x)
    return f"{v:.2f}%"

def _yoy_pct(curr, prev):
    try:
        c, p = float(curr), float(prev)
        if p == 0: return None
        return (c - p) / abs(p) * 100
    except Exception: return None

def _fetch_a_share_financial_block(code):
    """优先东财宽表 (含最新一季报); 失败时降级同花顺."""
    out = []
    try:
        em_df = _safe_call(ak.stock_financial_abstract, symbol=code)
        if em_df is not None and not em_df.empty and "指标" in em_df.columns:
            date_cols = [c for c in em_df.columns if isinstance(c, str) and len(c) == 8 and c.isdigit()]
            date_cols.sort(reverse=True)
            if date_cols:
                idx_map = {}
                ind_col = em_df["指标"].astype(str)
                for canon, candidates in _EM_FIN_FIELD_MAP.items():
                    for kw in candidates:
                        hits = em_df.index[ind_col.str.contains(kw, regex=False, na=False)].tolist()
                        if hits:
                            idx_map[canon] = hits[0]
                            break
                periods = date_cols[:5]
                def _yoy_p(p):
                    t = f"{int(p[:4])-1}{p[4:]}"
                    return t if t in date_cols else None
                cols = _PRINT_ORDER
                out.append("### 关键财务指标（近 5 期, 来源东财）")
                out.append("| " + " | ".join(cols) + " |")
                out.append("|" + "---|" * len(cols))
                for p in periods:
                    row_vals = []
                    yoy_p = _yoy_p(p)
                    for c in cols:
                        if c == "报告期":
                            row_vals.append(f"{p[:4]}-{p[4:6]}-{p[6:]}")
                            continue
                        if c.endswith("同比增长率"):
                            base = c.replace("同比增长率", "")
                            idx = idx_map.get(base)
                            if idx is None or yoy_p is None:
                                row_vals.append("-")
                                continue
                            r = _yoy_pct(em_df.at[idx, p], em_df.at[idx, yoy_p])
                            row_vals.append(f"{r:.2f}%" if r is not None else "-")
                            continue
                        idx = idx_map.get(c)
                        if idx is None:
                            row_vals.append("-")
                            continue
                        raw = em_df.at[idx, p]
                        if c in ("净利润", "扣非净利润", "营业总收入"):
                            row_vals.append(_fmt_money_yuan(raw))
                        elif c in ("销售毛利率", "净资产收益率", "资产负债率"):
                            row_vals.append(_fmt_ratio(raw))
                        else:
                            try:
                                v = float(raw)
                                row_vals.append(f"{v:.4f}".rstrip("0").rstrip("."))
                            except Exception:
                                row_vals.append(str(raw))
                    out.append("| " + " | ".join(row_vals) + " |")
                out.append("")
                return out
    except Exception:
        pass
    # 兜底: 同花顺
    fin_df = _safe_call(ak.stock_financial_abstract_ths, symbol=code, indicator="按报告期")
    if fin_df is None or fin_df.empty:
        return out
    try:
        fin_df = fin_df.sort_values("报告期", ascending=False)
    except Exception:
        pass
    keep_cols = [c for c in fin_df.columns if c in (
        "报告期", "净利润", "净利润同比增长率", "营业总收入",
        "营业总收入同比增长率", "扣非净利润", "扣非净利润同比增长率",
        "基本每股收益", "每股净资产", "每股经营现金流",
        "销售毛利率", "净资产收益率", "净资产收益率-摊薄", "资产负债率"
    )]
    if not keep_cols:
        keep_cols = list(fin_df.columns)[:8]
    head = fin_df[keep_cols].head(5)
    out.append("### 关键财务指标（近 5 期, 来源同花顺）")
    out.append("| " + " | ".join(keep_cols) + " |")
    out.append("|" + "---|" * len(keep_cols))
    for _, row in head.iterrows():
        out.append("| " + " | ".join(str(row[c]) for c in keep_cols) + " |")
    out.append("")
    return out


def fetch_a_share_context(code: str) -> str:
    lines: list[str] = [f"## 自动拉取的财务/行情数据（A 股 {code}，来源 akshare）", ""]

    # 1) 基础信息
    info_df = _safe_call(ak.stock_individual_info_em, symbol=code)
    if info_df is not None and not info_df.empty:
        lines.append("### 基础信息")
        for _, row in info_df.iterrows():
            k, v = row.get("item"), row.get("value")
            if k and v is not None:
                lines.append(f"- {k}: {v}")
        lines.append("")

    # 2) 关键财务指标 (主源: 东财 stock_financial_abstract, 含最新一季报; 兜底: 同花顺)
    fin_lines = _fetch_a_share_financial_block(code)
    if fin_lines:
        lines.extend(fin_lines)

    # 3) 近 60 日行情
    hist_df = _safe_call(ak.stock_zh_a_hist, symbol=code, period="daily", adjust="qfq")
    if hist_df is not None and not hist_df.empty:
        last = hist_df.tail(60)
        latest, first = last.iloc[-1], last.iloc[0]
        try:
            chg = (latest["收盘"] - first["收盘"]) / first["收盘"] * 100
        except Exception:
            chg = float("nan")
        lines.append("### 近期行情")
        lines.append(f"- 最新收盘价（前复权）: {latest['收盘']} （{latest['日期']}）")
        lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
        lines.append(f"- 近 60 交易日区间: 最低 {last['最低'].min()}  /  最高 {last['最高'].max()}")
        lines.append(f"- 近 60 交易日成交额（亿元，均值）: {last['成交额'].mean()/1e8:.2f}")
        lines.append("")
        lines.append("### 当前价格")
        lines.append(f"- 当前价（估值用）: {latest['收盘']} 元")
        lines.append(f"- 价格日期: {latest['日期']}")
        lines.append("- 价格来源: AkShare 最新收盘价（前复权）")
        lines.append("")

    # 4) 主要股东
    holder_df = _safe_call(ak.stock_gdfx_top_10_em,
                           symbol=f"sh{code}" if code.startswith("6") else f"sz{code}")
    if holder_df is not None and not holder_df.empty:
        lines.append("### 主要股东（前 10）")
        for _, r in holder_df.head(10).iterrows():
            name = r.get("股东名称") or r.get("名次") or ""
            ratio = r.get("持股比例") or r.get("占总流通股本持股比例") or ""
            lines.append(f"- {name}: {ratio}")
        lines.append("")

    return "\n".join(lines)

# ============ 港股 ============

# 字段中文映射
_HK_FIN_LABEL = {
    "REPORT_DATE": "报告期", "DATE_TYPE_CODE": "期间类型",
    "OPERATE_INCOME": "营业收入", "OPERATE_INCOME_YOY": "营收同比增长率",
    "GROSS_PROFIT": "毛利", "GROSS_PROFIT_YOY": "毛利同比增长率",
    "GROSS_PROFIT_RATIO": "毛利率",
    "HOLDER_PROFIT": "归母净利润", "HOLDER_PROFIT_YOY": "归母净利润同比增长率",
    "NET_PROFIT_RATIO": "净利率",
    "BASIC_EPS": "基本每股收益", "DILUTED_EPS": "稀释每股收益",
    "BPS": "每股净资产", "PER_NETCASH_OPERATE": "每股经营现金流",
    "ROE_AVG": "平均净资产收益率", "ROA": "总资产收益率",
    "ROE_YEARLY": "年化净资产收益率",
    "DEBT_ASSET_RATIO": "资产负债率", "CURRENT_RATIO": "流动比率",
    "OCF_SALES": "经营现金流占营收比",
    "TAX_EBT": "实际税负", "CURRENCY": "币种",
}

_HK_KEEP = ["REPORT_DATE","OPERATE_INCOME","OPERATE_INCOME_YOY",
            "HOLDER_PROFIT","HOLDER_PROFIT_YOY",
            "GROSS_PROFIT_RATIO","NET_PROFIT_RATIO",
            "BASIC_EPS","BPS","PER_NETCASH_OPERATE","OCF_SALES",
            "ROE_AVG","DEBT_ASSET_RATIO","CURRENCY"]


def fetch_hk_share_context(code: str) -> str:
    code = normalize_code(code, "HK")
    lines: list[str] = [f"## 自动拉取的财务/行情数据（港股 {code}.HK，来源 akshare）", ""]

    # 财务 (按年度)
    fin_df = _safe_call(ak.stock_financial_hk_analysis_indicator_em,
                       symbol=code, indicator="年度")
    if fin_df is not None and not fin_df.empty:
        company = fin_df.iloc[0].get("SECURITY_NAME_ABBR", "")
        if company:
            lines.append(f"**公司**: {company}")
            lines.append("")
        keep = [c for c in _HK_KEEP if c in fin_df.columns]
        head = fin_df.head(5)
        lines.append("### 关键财务指标（近 5 年报）")
        label_row = [_HK_FIN_LABEL.get(c, c) for c in keep]
        lines.append("| " + " | ".join(label_row) + " |")
        lines.append("|" + "---|" * len(keep))
        for _, row in head.iterrows():
            vals = []
            for c in keep:
                v = row[c]
                if c == "REPORT_DATE":
                    v = str(v)[:10]
                elif isinstance(v, (int, float)) and c not in ("CURRENCY",):
                    try:
                        if "RATIO" in c or "YOY" in c:
                            v = f"{float(v):.2f}%"
                        elif c in ("OPERATE_INCOME","HOLDER_PROFIT","GROSS_PROFIT"):
                            v = f"{float(v)/1e8:.2f}亿"
                        else:
                            v = f"{float(v):.4g}"
                    except Exception:
                        v = str(v)
                vals.append(str(v))
            lines.append("| " + " | ".join(vals) + " |")
        lines.append("")

    # 行情 近 60 个交易日
    hist_df = _safe_call(ak.stock_hk_hist, symbol=code, period="daily", adjust="qfq")
    if hist_df is not None and not hist_df.empty:
        last = hist_df.tail(60)
        latest, first = last.iloc[-1], last.iloc[0]
        try:
            chg = (latest["收盘"] - first["收盘"]) / first["收盘"] * 100
        except Exception:
            chg = float("nan")
        lines.append("### 近期行情")
        lines.append(f"- 最新收盘价（前复权）: {latest['收盘']} （{latest['日期']}）")
        lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
        lines.append(f"- 近 60 交易日区间: 最低 {last['最低'].min()}  /  最高 {last['最高'].max()}")
        try:
            lines.append(f"- 近 60 交易日成交额（亿港元，均值）: {last['成交额'].mean()/1e8:.2f}")
        except Exception:
            pass
        lines.append("")
        lines.append("### 当前价格")
        lines.append(f"- 当前价（估值用）: {latest['收盘']} 港元")
        lines.append(f"- 价格日期: {latest['日期']}")
        lines.append("- 价格来源: AkShare 最新收盘价（前复权）")
        lines.append("")

    return "\n".join(lines)


# ============ 美股 ============

_US_FIN_LABEL = {
    "REPORT_DATE": "报告期", "DATE_TYPE_CODE": "期间类型",
    "OPERATE_INCOME": "营业收入", "OPERATE_INCOME_YOY": "营收同比增长率",
    "GROSS_PROFIT": "毛利", "GROSS_PROFIT_YOY": "毛利同比增长率",
    "GROSS_PROFIT_RATIO": "毛利率",
    "PARENT_HOLDER_NETPROFIT": "归母净利润",
    "PARENT_HOLDER_NETPROFIT_YOY": "归母净利润同比增长率",
    "NET_PROFIT_RATIO": "净利率",
    "BASIC_EPS": "基本每股收益", "DILUTED_EPS": "稀释每股收益",
    "ROE_AVG": "平均净资产收益率", "ROA": "总资产收益率",
    "DEBT_ASSET_RATIO": "资产负债率", "CURRENT_RATIO": "流动比率",
    "CURRENCY": "币种",
}

_US_KEEP = ["REPORT_DATE","OPERATE_INCOME","OPERATE_INCOME_YOY",
            "PARENT_HOLDER_NETPROFIT","PARENT_HOLDER_NETPROFIT_YOY",
            "GROSS_PROFIT_RATIO","NET_PROFIT_RATIO",
            "BASIC_EPS","ROE_AVG","DEBT_ASSET_RATIO","CURRENCY"]


def fetch_us_share_context(symbol: str) -> str:
    symbol = normalize_code(symbol, "US")
    lines: list[str] = [f"## 自动拉取的财务/行情数据（美股 {symbol}，来源 akshare）", ""]

    # 财务
    fin_df = _safe_call(ak.stock_financial_us_analysis_indicator_em,
                       symbol=symbol, indicator="年报")
    if fin_df is not None and not fin_df.empty:
        company = fin_df.iloc[0].get("SECURITY_NAME_ABBR", "")
        if company:
            lines.append(f"**公司**: {company}")
            lines.append("")
        keep = [c for c in _US_KEEP if c in fin_df.columns]
        head = fin_df.head(5)
        lines.append("### 关键财务指标（近 5 年报）")
        label_row = [_US_FIN_LABEL.get(c, c) for c in keep]
        lines.append("| " + " | ".join(label_row) + " |")
        lines.append("|" + "---|" * len(keep))
        for _, row in head.iterrows():
            vals = []
            for c in keep:
                v = row[c]
                if c == "REPORT_DATE":
                    v = str(v)[:10]
                elif isinstance(v, (int, float)) and c not in ("CURRENCY",):
                    try:
                        if "RATIO" in c or "YOY" in c:
                            v = f"{float(v):.2f}%"
                        elif c in ("OPERATE_INCOME","PARENT_HOLDER_NETPROFIT","GROSS_PROFIT"):
                            v = f"{float(v)/1e8:.2f}亿"
                        else:
                            v = f"{float(v):.4g}"
                    except Exception:
                        v = str(v)
                vals.append(str(v))
            lines.append("| " + " | ".join(vals) + " |")
        lines.append("")

    # 行情
    hist_df = _safe_call(ak.stock_us_daily, symbol=symbol, adjust="qfq")
    if hist_df is not None and not hist_df.empty:
        last = hist_df.tail(60)
        latest, first = last.iloc[-1], last.iloc[0]
        try:
            chg = (latest["close"] - first["close"]) / first["close"] * 100
        except Exception:
            chg = float("nan")
        lines.append("### 近期行情")
        lines.append(f"- 最新收盘价: {latest['close']:.2f} 美元 （{latest['date']}）")
        lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
        lines.append(f"- 近 60 交易日区间: 最低 {last['low'].min():.2f}  /  最高 {last['high'].max():.2f}")
        try:
            lines.append(f"- 近 60 交易日成交量（万股，均值）: {last['volume'].mean()/1e4:.2f}")
        except Exception:
            pass
        lines.append("")
        lines.append("### 当前价格")
        lines.append(f"- 当前价（估值用）: {latest['close']:.2f} 美元")
        lines.append(f"- 价格日期: {latest['date']}")
        lines.append("- 价格来源: AkShare 最新收盘价")
        lines.append("")

    return "\n".join(lines)


# ============ 统一入口 ============

def fetch_market_context(code: str) -> str:
    _ensure_ak()
    if not ak:
        return "[警告] akshare 未安装，跳过数据拉取。\n"
    if not code:
        return ""

    market = detect_market(code)
    code = normalize_code(code, market)

    if market == "A":
        text = fetch_a_share_context(code)
    elif market == "HK":
        text = fetch_hk_share_context(code)
    elif market == "US":
        text = fetch_us_share_context(code)
    else:
        return f"[警告] 无法识别代码 {code!r} 的市场，跳过数据拉取。\n"

    # 追加：估值历史分位 + 财务体检（A 股完整支持，HK 仅估值，US 暂未支持）
    try:
        text += "\n\n" + _enrich_market_context(code, market)
    except Exception as _e:
        text += f"\n\n> [警告] 估值/财务体检模块异常：{_e}"

    text += "\n> 数据由 akshare 自动获取，仅供 LLM 推理参考；请人工复核关键数字。"
    return text


# 向后兼容：保留旧名
fetch_company_context = fetch_market_context


if __name__ == "__main__":
    import sys
    arg = sys.argv[1] if len(sys.argv) > 1 else "600519"
    print(fetch_market_context(arg))
