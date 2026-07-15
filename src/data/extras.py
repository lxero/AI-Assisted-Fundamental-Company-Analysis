"""估值历史分位 + 财务分析（杜邦/现金流质量/资产负债表排雷）。

零侵入，作为 akshare_tool 的扩展模块。

公共入口：
- fetch_valuation_percentile(code, market) -> dict
- format_valuation_block(d) -> str
- fetch_financial_health(code, market) -> dict
- format_financial_health_block(d) -> str
- enrich_market_context(code, market) -> str   # 一次拼好估值+财务两块 markdown
"""
from __future__ import annotations
from typing import Any

ak = None
pd = None

def _ensure_ak():
    """惰性导入 akshare。"""
    global ak
    if ak is not None:
        return ak
    try:
        import akshare as _ak
        ak = _ak
    except ImportError:
        ak = False
    return ak

def _ensure_pd():
    """惰性导入 pandas。"""
    global pd
    if pd is not None:
        return pd
    try:
        import pandas as _pd
        pd = _pd
    except ImportError:
        pd = False
    return pd

from src.data._util import _safe_call


def _parse_num(x):
    """把 '23.5%' / '0.85亿' / NaN 都转为浮点（百分号保留刻度，亿=*1e8）。"""
    if x is None:
        return None
    try:
        if pd is not None and pd.isna(x):
            return None
    except Exception:
        pass
    s = str(x).strip()
    if not s or s.lower() in ("nan", "false", "none", "--"):
        return None
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    mult = 1.0
    if s.endswith("亿"):
        mult, s = 1e8, s[:-1]
    elif s.endswith("万"):
        mult, s = 1e4, s[:-1]
    try:
        return float(s) * mult
    except Exception:
        return None


# ---------------- 估值历史分位（PE / PB / PS） ----------------

def _percentile_rank(series, current):
    if pd is None or series is None or series.empty:
        return None
    try:
        n = len(series)
        rank = (series <= current).sum()
        return float(rank) / n * 100.0
    except Exception:
        return None


def _stat_from_df(df, name):
    if pd is None or df is None or df.empty or "value" not in df.columns:
        return None
    s = pd.to_numeric(df["value"], errors="coerce").dropna()
    if s.empty:
        return None
    cur = float(s.iloc[-1])
    return {
        "name": name,
        "current": round(cur, 2),
        "median": round(float(s.median()), 2),
        "p25": round(float(s.quantile(0.25)), 2),
        "p75": round(float(s.quantile(0.75)), 2),
        "min": round(float(s.min()), 2),
        "max": round(float(s.max()), 2),
        "percentile": round(_percentile_rank(s, cur) or 0.0, 1),
        "n": int(len(s)),
        "as_of": str(df["date"].iloc[-1]) if "date" in df.columns else None,
    }


def fetch_valuation_percentile(code, market):
    _ensure_ak()
    _ensure_pd()
    if not ak:
        return {"ok": False, "error": "akshare 未安装"}
    if market not in ("A", "HK"):
        return {"ok": False, "error": "market=%s 不支持估值历史分位" % market}

    fn = ak.stock_zh_valuation_baidu if market == "A" else ak.stock_hk_valuation_baidu
    out = {"ok": False, "source": "百度财经 via akshare"}

    pe_df = _safe_call(fn, symbol=code, indicator="市盈率(TTM)", period="近10年")
    pb_df = _safe_call(fn, symbol=code, indicator="市净率",       period="近10年")
    mc_df = _safe_call(fn, symbol=code, indicator="总市值",       period="近一年")

    pe_stat = _stat_from_df(pe_df, "PE(TTM)")
    pb_stat = _stat_from_df(pb_df, "PB")
    if pe_stat:
        out["pe"] = pe_stat
    if pb_stat:
        out["pb"] = pb_stat

    if market == "A" and mc_df is not None and not mc_df.empty:
        try:
            mc_latest_yi = float(pd.to_numeric(mc_df["value"], errors="coerce").dropna().iloc[-1])
            fa = _safe_call(ak.stock_financial_abstract, symbol=code)
            if fa is not None and not fa.empty:
                row = fa[(fa["选项"] == "常用指标") & (fa["指标"] == "营业总收入")]
                if not row.empty:
                    period_cols = [c for c in fa.columns if c not in ("选项", "指标")]
                    period_cols.sort(reverse=True)
                    rev_yuan = None
                    for c in period_cols:
                        v = row.iloc[0][c]
                        if pd.notna(v):
                            try:
                                rev_yuan = float(v)
                                if not c.endswith("1231"):
                                    month = int(c[-4:-2])
                                    if month > 0:
                                        rev_yuan = rev_yuan * 12.0 / month
                                break
                            except Exception:
                                continue
                    if rev_yuan and rev_yuan > 0:
                        rev_yi = rev_yuan / 1e8
                        ps = mc_latest_yi / rev_yi
                        out["ps"] = {
                            "name": "PS(估)",
                            "current": round(ps, 2),
                            "method": "总市值 ÷ 最近报告期年化营收（粗估，无历史分位）",
                            "as_of": str(mc_df["date"].iloc[-1]),
                        }
        except Exception as e:
            out["ps_error"] = str(e)

    if "pe" in out or "pb" in out or "ps" in out:
        out["ok"] = True
        out["as_of"] = (out.get("pe") or out.get("pb") or {}).get("as_of")
    return out


def format_valuation_block(v):
    if not v or not v.get("ok"):
        err = (v or {}).get("error") or "数据获取失败"
        return "### 估值历史分位\n\n> " + str(err) + "\n"

    def _tag(p):
        if p is None: return "-"
        if p < 20:  return "%.1f%% (低估区)" % p
        if p < 40:  return "%.1f%% (偏低)" % p
        if p < 60:  return "%.1f%% (中位)" % p
        if p < 80:  return "%.1f%% (偏高)" % p
        return "%.1f%% (高估区)" % p

    lines = ["### 估值历史分位（近 10 年）", ""]
    lines.append("| 指标 | 当前 | 当前分位 | 中位数 | P25 | P75 | 最小 | 最大 | 样本 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for key in ("pe", "pb"):
        s = v.get(key)
        if not s:
            continue
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            s["name"], s["current"], _tag(s.get("percentile")),
            s["median"], s["p25"], s["p75"], s["min"], s["max"], s["n"]))
    ps = v.get("ps")
    if ps:
        lines.append("| %s | %s | - (无历史分位) | - | - | - | - | - | - |" % (ps["name"], ps["current"]))
        lines.append("")
        lines.append("> PS 估算方法：" + ps["method"])
    lines.append("")
    if v.get("as_of"):
        lines.append("> 数据日期：" + str(v["as_of"]) + "  ·  来源：" + str(v.get("source", "")))
    return "\n".join(lines) + "\n"
# ---------------- 财务分析（杜邦 / 现金流质量 / 资产负债表排雷） ----------------

def _extract_fa_series(fa, sec, ind, period_cols):
    sub = fa[(fa["选项"] == sec) & (fa["指标"] == ind)]
    if sub.empty:
        return []
    row = sub.iloc[0].to_dict()
    out = []
    for c in period_cols:
        v = _parse_num(row.get(c))
        if v is not None:
            out.append((c, v))
    return out


def fetch_financial_health(code, market, years=5):
    """A 股财务体检：杜邦 + 现金流质量 + 资产负债表排雷。"""
    _ensure_ak()
    if not ak:
        return {"ok": False, "error": "akshare 未安装"}
    if market != "A":
        return {"ok": False, "error": "market=%s 财务体检暂仅支持 A 股" % market}

    fa = _safe_call(ak.stock_financial_abstract, symbol=code)
    if fa is None or fa.empty:
        return {"ok": False, "error": "无法获取财务摘要"}

    period_cols = [c for c in fa.columns
                   if c not in ("选项", "指标") and isinstance(c, str) and c.endswith("1231")]
    period_cols.sort(reverse=True)
    period_cols = period_cols[:years]
    if not period_cols:
        return {"ok": False, "error": "无年报数据"}

    def _row_dict(items):
        return dict(items)

    roe_map = _row_dict(_extract_fa_series(fa, "常用指标", "净资产收益率(ROE)", period_cols))
    nm_map  = _row_dict(_extract_fa_series(fa, "盈利能力", "销售净利率",        period_cols))
    at_map  = _row_dict(_extract_fa_series(fa, "营运能力", "总资产周转率",       period_cols))
    em_map  = _row_dict(_extract_fa_series(fa, "财务风险", "权益乘数",           period_cols))

    np_map   = _row_dict(_extract_fa_series(fa, "常用指标", "归母净利润",           period_cols))
    oper_map = _row_dict(_extract_fa_series(fa, "常用指标", "经营现金流量净额",     period_cols))
    fcf_eps  = _row_dict(_extract_fa_series(fa, "每股指标", "每股企业自由现金流量", period_cols))

    debt_map = _row_dict(_extract_fa_series(fa, "财务风险", "资产负债率",     period_cols))
    gw_map   = _row_dict(_extract_fa_series(fa, "常用指标", "商誉",           period_cols))
    eq_map   = _row_dict(_extract_fa_series(fa, "常用指标", "股东权益合计(净资产)", period_cols))
    ar_map   = _row_dict(_extract_fa_series(fa, "营运能力", "应收账款周转天数", period_cols))
    inv_map  = _row_dict(_extract_fa_series(fa, "营运能力", "存货周转天数",    period_cols))

    out = {"ok": False, "source": "东财财务摘要 via akshare"}

    # ---- 杜邦 ----
    dupont = []
    for c in period_cols:
        roe = roe_map.get(c); nm = nm_map.get(c); at = at_map.get(c); em = em_map.get(c)
        if roe is None:
            continue
        row = {"period": "%s-12-31" % c[:4],
               "roe": roe, "net_margin": nm, "asset_turnover": at, "equity_multiplier": em}
        if nm is not None and at is not None and em is not None:
            row["roe_check"] = round(nm * at * em, 2)
        dupont.append(row)
    if dupont:
        out["dupont"] = dupont
        if len(dupont) >= 2:
            latest, prev = dupont[0], dupont[1]
            deltas = {}
            for k in ("net_margin", "asset_turnover", "equity_multiplier"):
                if latest.get(k) is not None and prev.get(k) not in (None, 0):
                    deltas[k] = (latest[k] - prev[k]) / abs(prev[k]) * 100
            if deltas:
                main = max(deltas, key=lambda k: abs(deltas[k]))
                names = {"net_margin": "净利率", "asset_turnover": "总资产周转率", "equity_multiplier": "权益乘数"}
                direction = "上升" if deltas[main] >= 0 else "下降"
                out["dupont_insight"] = ("近一年 ROE 变化主要由 **%s** 驱动（%s %.1f%%）"
                                          % (names[main], direction, abs(deltas[main])))

    # ---- 现金流质量 ----
    cashflow = []
    for c in period_cols:
        np_ = np_map.get(c); oper = oper_map.get(c); fcf = fcf_eps.get(c)
        if np_ is None and oper is None:
            continue
        ratio = None
        if np_ and oper is not None:
            ratio = round(oper / np_, 2)
        cashflow.append({
            "period": "%s-12-31" % c[:4],
            "net_profit_yi": round(np_ / 1e8, 2) if np_ is not None else None,
            "oper_cash_yi":  round(oper / 1e8, 2) if oper is not None else None,
            "oper_to_profit": ratio,
            "fcf_per_share": round(fcf, 2) if fcf is not None else None,
        })
    if cashflow:
        out["cashflow"] = cashflow
        latest_ratio = cashflow[0].get("oper_to_profit")
        if latest_ratio is not None:
            if latest_ratio >= 1.0:
                judge = "净利润现金含量充足（≥ 100%），盈利真实性高"
            elif latest_ratio >= 0.7:
                judge = "现金含量尚可（70%~100%）"
            elif latest_ratio >= 0.3:
                judge = "现金含量偏低（30%~70%），需关注利润质量"
            else:
                judge = "现金含量很低（< 30%），警惕利润质量问题"
            out["cashflow_insight"] = ("最新年度 经营现金/归母净利 = **%.2f**：%s" % (latest_ratio, judge))

    # ---- 资产负债表排雷 ----
    balance = []
    for c in period_cols:
        debt = debt_map.get(c); gw = gw_map.get(c); eq = eq_map.get(c)
        ar = ar_map.get(c); inv = inv_map.get(c)
        if all(v is None for v in (debt, gw, eq, ar, inv)):
            continue
        gw_pct = None
        if gw is not None and eq not in (None, 0):
            gw_pct = round(gw / eq * 100, 1)
        balance.append({
            "period": "%s-12-31" % c[:4],
            "debt_ratio": debt,
            "goodwill_yi": round(gw / 1e8, 2) if gw is not None else None,
            "equity_yi":   round(eq / 1e8, 2) if eq is not None else None,
            "goodwill_pct_of_equity": gw_pct,
            "ar_days": ar,
            "inv_days": inv,
        })
    if balance:
        out["balance_sheet"] = balance
        alerts = []
        b = balance[0]
        if b.get("debt_ratio") and b["debt_ratio"] >= 70:
            alerts.append("资产负债率 %.1f%% 偏高（≥ 70%%）" % b["debt_ratio"])
        if b.get("goodwill_pct_of_equity") and b["goodwill_pct_of_equity"] >= 30:
            alerts.append("商誉占净资产 %.1f%% 偏高（≥ 30%%）" % b["goodwill_pct_of_equity"])
        if len(balance) >= 2:
            prev = balance[1]
            if b.get("ar_days") and prev.get("ar_days") and prev["ar_days"] > 0:
                chg = (b["ar_days"] - prev["ar_days"]) / prev["ar_days"] * 100
                if chg >= 30:
                    alerts.append("应收账款周转天数同比 +%.1f%%（恶化）" % chg)
            if b.get("inv_days") and prev.get("inv_days") and prev["inv_days"] > 0:
                chg = (b["inv_days"] - prev["inv_days"]) / prev["inv_days"] * 100
                if chg >= 30:
                    alerts.append("存货周转天数同比 +%.1f%%（恶化）" % chg)
        out["balance_insight"] = "；".join(alerts) if alerts else "未发现重大资产负债表雷点"

    if any(k in out for k in ("dupont", "cashflow", "balance_sheet")):
        out["ok"] = True
    return out


def _fmt(v, suffix=""):
    if v is None:
        return "-"
    if isinstance(v, float):
        return "%.2f%s" % (v, suffix)
    return "%s%s" % (v, suffix)


def format_financial_health_block(d):
    if not d or not d.get("ok"):
        err = (d or {}).get("error") or "数据获取失败"
        return "### 财务体检\n\n> " + str(err) + "\n"

    lines = ["### 财务体检（近 5 年年报，数据来自东财财务摘要）", ""]

    dp = d.get("dupont") or []
    if dp:
        lines.append("#### 杜邦分析（ROE = 销售净利率 × 总资产周转率 × 权益乘数）")
        lines.append("")
        lines.append("| 报告期 | ROE (%) | 净利率 (%) | 总资产周转率 | 权益乘数 | 验算 ROE (%) |")
        # 验算与实际 ROE 可能有差异：东财 ROE 用加权平均净资产，三因子用期末值
        lines.append("|---|---|---|---|---|---|")
        for r in dp:
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                r["period"], _fmt(r.get("roe")), _fmt(r.get("net_margin")),
                _fmt(r.get("asset_turnover")), _fmt(r.get("equity_multiplier")),
                _fmt(r.get("roe_check"))))
        if d.get("dupont_insight"):
            lines.append("")
            lines.append("> " + d["dupont_insight"])
        lines.append("")
        lines.append("> 注：验算 ROE 与实际 ROE 可能有差异——东财 ROE 用加权平均净资产口径，三因子分解用期末值近似。")
        lines.append("")

    cf = d.get("cashflow") or []
    if cf:
        lines.append("#### 现金流质量")
        lines.append("")
        lines.append("| 报告期 | 归母净利润 (亿) | 经营现金流 (亿) | 经营现金/净利 | 每股 FCF (元) |")
        lines.append("|---|---|---|---|---|")
        for r in cf:
            lines.append("| %s | %s | %s | %s | %s |" % (
                r["period"], _fmt(r.get("net_profit_yi")), _fmt(r.get("oper_cash_yi")),
                _fmt(r.get("oper_to_profit")), _fmt(r.get("fcf_per_share"))))
        if d.get("cashflow_insight"):
            lines.append("")
            lines.append("> " + d["cashflow_insight"])
        lines.append("")

    bs = d.get("balance_sheet") or []
    if bs:
        lines.append("#### 资产负债表排雷")
        lines.append("")
        lines.append("| 报告期 | 资产负债率 (%) | 商誉 (亿) | 净资产 (亿) | 商誉/净资产 (%) | 应收账款周转天数 | 存货周转天数 |")
        lines.append("|---|---|---|---|---|---|---|")
        for r in bs:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                r["period"], _fmt(r.get("debt_ratio")), _fmt(r.get("goodwill_yi")),
                _fmt(r.get("equity_yi")), _fmt(r.get("goodwill_pct_of_equity")),
                _fmt(r.get("ar_days")), _fmt(r.get("inv_days"))))
        if d.get("balance_insight"):
            lines.append("")
            lines.append("> **雷点提示：** " + d["balance_insight"])
        lines.append("")

    lines.append("> 数据来源：%s" % d.get("source", "akshare"))
    return "\n".join(lines) + "\n"


# ---------------- 一站式入口 ----------------

def enrich_market_context(code, market):
    """返回 估值分位 + 财务体检 四块拼好的 Markdown；任何一块失败都不影响另一块。"""
    parts = []
    try:
        v = fetch_valuation_percentile(code, market)
        parts.append(format_valuation_block(v))
    except Exception as e:
        parts.append("### 估值历史分位\n\n> 模块异常: %s\n" % e)

    try:
        f = fetch_financial_health(code, market)
        parts.append(format_financial_health_block(f))
    except Exception as e:
        parts.append("### 财务体检\n\n> 模块异常: %s\n" % e)


    try:
        g = fetch_growth_quality(code, market)
        parts.append(format_growth_block(g))
    except Exception as e:
        parts.append("### 成长性分析\n\n> 模块异常: %s\n" % e)

    try:
        m = fetch_management_governance(code, market)
        parts.append(format_management_block(m))
    except Exception as e:
        parts.append("### 管理层与治理\n\n> 模块异常: %s\n" % e)

    return "\n".join(parts)


# ---------------- 管理层与治理 ----------------

def fetch_management_governance(code, market):
    _ensure_ak()
    if not ak:
        return {"ok": False, "error": "akshare 未安装"}
    if market != "A":
        return {"ok": False, "error": "market=%s 暂仅支持 A 股治理分析" % market}

    out = {"ok": False, "source": "同花顺 / 东财 via akshare"}

    mgmt = _safe_call(ak.stock_management_change_ths, symbol=code)
    if mgmt is not None and not mgmt.empty:
        try:
            mgmt = mgmt.head(20)
            out["management_changes"] = mgmt.to_dict("records")
        except Exception:
            pass

    prefix = "sh" if code.startswith("6") else "sz"
    holders = _safe_call(ak.stock_gdfx_top_10_em, symbol=prefix + code)
    if holders is not None and not holders.empty:
        keep = [c for c in holders.columns if c in ("股东名称","名次","股本性质","持股数","占总股本持股比例","持股变化")]
        if keep:
            out["top_holders"] = holders[keep].head(10).to_dict("records")

    div = _safe_call(ak.stock_history_dividend_detail, symbol=code, indicator="分红")
    if div is not None and not div.empty:
        try:
            div = div.head(10)
            recs = []
            for _, r in div.iterrows():
                rec = {}
                for k in ("公告日期","派息","送股","转增","进度","除权除息日"):
                    if k in r.index:
                        rec[k] = str(r[k])
                recs.append(rec)
            out["dividend_history"] = recs
        except Exception:
            pass

    if any(k in out for k in ("management_changes", "top_holders", "dividend_history")):
        out["ok"] = True
    return out


def format_management_block(d):
    if not d or not d.get("ok"):
        err = (d or {}).get("error") or "数据获取失败"
        return "### 管理层与治理\n\n> " + str(err) + "\n"

    lines = ["### 管理层与治理结构", ""]

    holders = d.get("top_holders") or []
    if holders:
        lines.append("#### 前十大股东")
        lines.append("")
        cols = list(holders[0].keys())
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("|" + "---|" * len(cols))
        for h in holders:
            lines.append("| " + " | ".join(str(h.get(c, "")) for c in cols) + " |")
        lines.append("")

    mgmt = d.get("management_changes") or []
    if mgmt:
        lines.append("#### 高管股份变动（近 20 条，关注内部人买卖信号）")
        lines.append("")
        cols = [c for c in ("变动日期","变动人","与公司高管关系","变动数量","交易均价","股份变动途径") if c in mgmt[0]]
        if cols:
            lines.append("| " + " | ".join(cols) + " |")
            lines.append("|" + "---|" * len(cols))
            for m in mgmt:
                lines.append("| " + " | ".join(str(m.get(c, "")) for c in cols) + " |")
            lines.append("")

    div = d.get("dividend_history") or []
    if div:
        lines.append("#### 历史分红（近 10 次，衡量股东回报）")
        lines.append("")
        cols = [c for c in ("公告日期","派息","送股","转增","进度","除权除息日") if c in div[0]]
        if cols:
            lines.append("| " + " | ".join(cols) + " |")
            lines.append("|" + "---|" * len(cols))
            for r in div:
                lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
            lines.append("")

    lines.append("> 数据来源：" + d.get("source", "akshare"))
    return "\n".join(lines) + "\n"


# ---------------- 成长性 ----------------

def fetch_growth_quality(code, market, years=5):
    _ensure_ak()
    if not ak:
        return {"ok": False, "error": "akshare 未安装"}
    if market != "A":
        return {"ok": False, "error": "market=%s 暂仅支持 A 股成长性" % market}

    fa = _safe_call(ak.stock_financial_abstract, symbol=code)
    if fa is None or fa.empty:
        return {"ok": False, "error": "无法获取财务摘要"}

    period_cols = [c for c in fa.columns
                   if c not in ("选项","指标") and isinstance(c, str) and c.endswith("1231")]
    period_cols.sort(reverse=True)
    period_cols = period_cols[:years]
    if not period_cols:
        return {"ok": False, "error": "无年报数据"}

    rev_map     = dict(_extract_fa_series(fa, "常用指标", "营业总收入",            period_cols))
    np_map      = dict(_extract_fa_series(fa, "常用指标", "归母净利润",            period_cols))
    rev_yoy_map = dict(_extract_fa_series(fa, "成长能力", "营业总收入增长率",      period_cols))
    np_yoy_map  = dict(_extract_fa_series(fa, "成长能力", "归属母公司净利润增长率", period_cols))
    gm_map      = dict(_extract_fa_series(fa, "盈利能力", "毛利率",                period_cols))
    if not gm_map:
        gm_map  = dict(_extract_fa_series(fa, "常用指标", "毛利率",                period_cols))
    nm_map      = dict(_extract_fa_series(fa, "盈利能力", "销售净利率",            period_cols))

    out = {"ok": False, "source": "东财财务摘要 via akshare"}

    rows = []
    for c in period_cols:
        rev = rev_map.get(c); np_ = np_map.get(c)
        if rev is None and np_ is None:
            continue
        rows.append({
            "period": "%s-12-31" % c[:4],
            "revenue_yi":   round(rev/1e8, 2) if rev is not None else None,
            "rev_yoy":      rev_yoy_map.get(c),
            "profit_yi":    round(np_/1e8, 2) if np_ is not None else None,
            "profit_yoy":   np_yoy_map.get(c),
            "gross_margin": gm_map.get(c),
            "net_margin":   nm_map.get(c),
        })

    if rows:
        out["history"] = rows
        if len(rows) >= 3:
            try:
                first_rev = rows[-1]["revenue_yi"]; last_rev = rows[0]["revenue_yi"]
                first_np  = rows[-1]["profit_yi"];  last_np  = rows[0]["profit_yi"]
                n = len(rows) - 1
                rev_cagr = None; np_cagr = None
                if first_rev and last_rev and first_rev > 0:
                    rev_cagr = ((last_rev / first_rev) ** (1.0/n) - 1) * 100
                if first_np and last_np and first_np > 0:
                    np_cagr = ((last_np / first_np) ** (1.0/n) - 1) * 100
                out["cagr"] = {
                    "revenue_cagr_pct": round(rev_cagr, 1) if rev_cagr is not None else None,
                    "profit_cagr_pct":  round(np_cagr, 1)  if np_cagr  is not None else None,
                    "years": n,
                }
            except Exception:
                pass

    try:
        forecast = _safe_call(ak.stock_profit_forecast_em)
        if forecast is not None and not forecast.empty:
            f = forecast[forecast["代码"] == code]
            if not f.empty:
                row = f.iloc[0].to_dict()
                eps_cols = [c for c in row if "预测每股收益" in str(c)]
                ratings_cols = ["机构投资评级(近六个月)-买入","机构投资评级(近六个月)-增持",
                                "机构投资评级(近六个月)-中性","机构投资评级(近六个月)-减持",
                                "机构投资评级(近六个月)-卖出"]
                out["forecast"] = {
                    "research_count": row.get("研报数"),
                    "eps_forecast": {c: row.get(c) for c in eps_cols if row.get(c) is not None},
                    "ratings": {c.split("-")[-1]: row.get(c) for c in ratings_cols if c in row},
                }
    except Exception:
        pass

    if "history" in out or "forecast" in out:
        out["ok"] = True
    return out


def format_growth_block(d):
    if not d or not d.get("ok"):
        err = (d or {}).get("error") or "数据获取失败"
        return "### 成长性分析\n\n> " + str(err) + "\n"

    lines = ["### 成长性分析", ""]

    rows = d.get("history") or []
    if rows:
        lines.append("#### 营收/利润历史（近 5 年年报）")
        lines.append("")
        lines.append("| 报告期 | 营业收入 (亿) | 营收同比 (%) | 归母净利 (亿) | 净利同比 (%) | 毛利率 (%) | 净利率 (%) |")
        lines.append("|---|---|---|---|---|---|---|")
        for r in rows:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                r["period"],
                _fmt(r.get("revenue_yi")), _fmt(r.get("rev_yoy")),
                _fmt(r.get("profit_yi")),  _fmt(r.get("profit_yoy")),
                _fmt(r.get("gross_margin")), _fmt(r.get("net_margin"))))
        lines.append("")

    cagr = d.get("cagr")
    if cagr:
        lines.append("#### 长期 CAGR")
        lines.append("")
        n = cagr.get("years", "-")
        lines.append("- 近 %s 年营收 CAGR: **%s%%**" % (n, _fmt(cagr.get("revenue_cagr_pct"))))
        lines.append("- 近 %s 年归母净利 CAGR: **%s%%**" % (n, _fmt(cagr.get("profit_cagr_pct"))))
        lines.append("")

    fc = d.get("forecast")
    if fc:
        lines.append("#### 机构一致预期（近 6 个月）")
        lines.append("")
        rc = fc.get("research_count")
        if rc:
            lines.append("- 覆盖研报数：**%s**" % rc)
        eps = fc.get("eps_forecast") or {}
        if eps:
            for k, v in eps.items():
                if v is not None:
                    lines.append("- %s: **%s**" % (k, v))
        ratings = fc.get("ratings") or {}
        if ratings:
            r_strs = ["%s %s 家" % (k, v) for k, v in ratings.items() if v]
            if r_strs:
                lines.append("- 评级分布: " + " / ".join(r_strs))
        lines.append("")

    lines.append("> 数据来源：" + d.get("source", "akshare"))
    return "\n".join(lines) + "\n"
