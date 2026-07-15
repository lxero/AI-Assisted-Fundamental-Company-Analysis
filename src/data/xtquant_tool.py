
"""统一的多市场数据工具 (QMT xtquant 版) —— 完整三表版。

与 akshare_tool.py 接口一致，可无缝替换。

支持市场:
- A 股: 6 位数字 (600519, 002294)
- 港股/美股: 暂不支持（xtquant 主要服务 A 股）

输出完整三大报表 + 每股指标 + 十大股东 + 股东户数 + 行情:
- 利润表 (Income)       — 27 行关键科目
- 资产负债表 (Balance)   — 42 行关键科目
- 现金流量表 (CashFlow) — 34 行关键科目

主入口:
    fetch_market_context(code)  -> 返回中文文本, 可直接拼到 LLM context

依赖:
    xtquant (miniQMT 需运行中)
"""
from __future__ import annotations
import re, time, threading
from datetime import datetime
from pathlib import Path
from typing import Optional

# xtquant 惰性加载: 只在需要实时行情/拉取数据时才 import (省 ~3.6s 启动时间)
xtdata = None
_pd = None

def _ensure_xtdata():
    """惰性导入 xtquant, 首次调用时耗时约 3.6s, 后续无开销。"""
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
    global _pd
    if _pd is not None:
        return _pd
    try:
        import pandas as _p
        _pd = _p
    except ImportError:
        _pd = False
    return _pd


def _xt_available() -> bool:
    xt = _ensure_xtdata()
    if not xt:
        return False
    try:
        xt.connect()
        return True
    except Exception:
        return False


def _xt_suffix(code: str) -> str:
    c = (code or "").strip().upper()
    if c.endswith(".SH") or c.endswith(".SZ"):
        return c
    if re.fullmatch(r"\d{6}", c):
        if c.startswith(("60", "68", "90")):
            return f"{c}.SH"
        return f"{c}.SZ"
    return c


def detect_market(code: str) -> str:
    c = (code or "").strip().upper()
    if c.endswith(".HK"):
        return "HK"
    if c.endswith(".US"):
        return "US"
    if re.fullmatch(r"\d{6}", c):
        return "A"
    if re.fullmatch(r"\d{4,5}", c):
        return "HK"
    if re.fullmatch(r"[A-Z][A-Z0-9.\-]*", c):
        return "US"
    return "UNKNOWN"


def normalize_code(code: str, market: str) -> str:
    c = (code or "").strip().upper()
    if market == "A" and re.fullmatch(r"\d{6}", c):
        return c
    return c.replace(".HK", "").replace(".US", "")


# ==================== 格式化辅助 ====================

def _fmt_yuan(v) -> str:
    try:
        v = float(v)
        a = abs(v)
    except Exception:
        return str(v)
    if v == 0:
        return "0"
    if a >= 1e8:
        return f"{v/1e8:.2f}亿"
    if a >= 1e4:
        return f"{v/1e4:.2f}万"
    return f"{v:.2f}"


def _get_val(df, tag, col):
    if df is None or df.empty or col is None:
        return None
    rows = df[df.m_timetag == tag]
    if rows.empty:
        return None
    v = rows.iloc[0][col]
    if v is None:
        return None
    if isinstance(v, float) and _ensure_pd() and _ensure_pd().isna(v):
        return None
    return v


# ==================== 三大报表字段定义 ====================

# (中文标签, xtquant字段名)  ——  col=None 表示分隔标题

_INCOME_FIELDS = [
    ("一、营业总收入",                           "revenue"),
    ("  其中:营业收入",                          "operating_revenue"),
    ("二、营业总成本",                           "total_operating_cost"),
    ("  其中:营业成本",                          "cost_of_goods_sold"),
    ("  税金及附加",                             "less_taxes_surcharges_ops"),
    ("  销售费用",                              "sale_expense"),
    ("  管理费用",                              "less_gerl_admin_exp"),
    ("  研发费用",                              "research_expenses"),
    ("  财务费用",                              "financial_expense"),
    ("  加:投资收益",                            "plus_net_invest_inc"),
    ("    对联营/合营企业投资收益",                "incl_inc_invest_assoc_jv_entp"),
    ("  公允价值变动收益",                        "change_income_fair_value"),
    ("  资产处置收益",                           "il_net_loss_disp_noncur_asset"),
    ("三、营业利润",                             "oper_profit"),
    ("  加:营业外收入",                          "plus_non_oper_rev"),
    ("  减:营业外支出",                          "less_non_oper_exp"),
    ("四、利润总额",                             "tot_profit"),
    ("  减:所得税费用",                          "inc_tax"),
    ("五、净利润(含少数股东)",                     "net_profit_incl_min_int_inc"),
    ("  少数股东损益",                           "minority_int_inc"),
    ("  归母净利润",                             "net_profit_excl_min_int_inc"),
    ("六、其他综合收益",                          "other_compreh_inc"),
    ("七、综合收益总额",                          "tot_compreh_inc"),
    ("  归母综合收益",                           "tot_compreh_inc_parent_comp"),
    ("八、每股收益",                             None),
    ("  基本每股收益(元)",                        "s_fa_eps_basic"),
    ("  稀释每股收益(元)",                        "s_fa_eps_diluted"),
]

_BALANCE_FIELDS = [
    ("【资产】",                                 None),
    ("  货币资金",                              "cash_equivalents"),
    ("  交易性金融资产",                          "tradable_fin_assets"),
    ("  应收票据",                              "bill_receivable"),
    ("  应收账款",                              "account_receivable"),
    ("  预付款项",                              "advance_payment"),
    ("  存货",                                 "inventories"),
    ("  其他流动资产",                           "other_current_assets"),
    ("  流动资产合计",                           "total_current_assets"),
    ("  长期股权投资",                           "long_term_eqy_invest"),
    ("  投资性房地产",                           "invest_real_estate"),
    ("  固定资产",                              "fix_assets"),
    ("  在建工程",                              "constru_in_process"),
    ("  无形资产",                              "intang_assets"),
    ("  商誉",                                 "goodwill"),
    ("  长期待摊费用",                           "long_deferred_expense"),
    ("  递延所得税资产",                          "deferred_tax_assets"),
    ("  其他非流动资产",                          "other_non_mobile_assets"),
    ("  非流动资产合计",                          "total_non_current_assets"),
    ("  资产总计",                              "tot_assets"),
    ("【负债】",                                 None),
    ("  短期借款",                              "shortterm_loan"),
    ("  应付账款",                              "accounts_payable"),
    ("  预收款项",                              "advance_peceipts"),
    ("  应付职工薪酬",                           "empl_ben_payable"),
    ("  应交税费",                              "taxes_surcharges_payable"),
    ("  一年内到期非流动负债",                      "non_current_liability_in_one_year"),
    ("  其他流动负债",                           "other_current_liability"),
    ("  流动负债合计",                           "total_current_liability"),
    ("  长期借款",                              "long_term_loans"),
    ("  递延所得税负债",                          "deferred_tax_liab"),
    ("  其他非流动负债",                          "other_non_current_liabilities"),
    ("  非流动负债合计",                          "non_current_liabilities"),
    ("  负债合计",                              "tot_liab"),
    ("【股东权益】",                              None),
    ("  股本",                                 "cap_stk"),
    ("  资本公积",                              "cap_rsrv"),
    ("  盈余公积",                              "surplus_rsrv"),
    ("  未分配利润",                             "undistributed_profit"),
    ("  归属母公司权益合计",                       "tot_shrhldr_eqy_excl_min_int"),
    ("  少数股东权益",                           "minority_int"),
    ("  股东权益合计",                           "total_equity"),
    ("  负债与股东权益总计",                       "tot_liab_shrhldr_eqy"),
]

_CASHFLOW_FIELDS = [
    ("【经营活动现金流】",                         None),
    ("  销售商品提供劳务收到的现金",                  "goods_sale_and_service_render_cash"),
    ("  收到的税费返还",                           "tax_levy_refund"),
    ("  其他经营活动现金流入",                      "other_cash_recp_ral_oper_act"),
    ("  经营活动现金流入小计",                      "stot_cash_inflows_oper_act"),
    ("  购买商品接受劳务支付的现金",                  "goods_and_services_cash_paid"),
    ("  支付给职工以及为职工支付的现金",               "cash_pay_beh_empl"),
    ("  支付的各项税费",                           "pay_all_typ_tax"),
    ("  其他经营活动现金流出",                      "other_cash_pay_ral_oper_act"),
    ("  经营活动现金流出小计",                      "stot_cash_outflows_oper_act"),
    ("  经营活动产生的现金流量净额",                  "net_cash_flows_oper_act"),
    ("【投资活动现金流】",                         None),
    ("  收回投资收到的现金",                        "cash_recp_disp_withdrwl_invest"),
    ("  取得投资收益收到的现金",                     "cash_recp_return_invest"),
    ("  处置固定资产等收回的现金净额",                 "net_cash_recp_disp_fiolta"),
    ("  投资活动现金流入小计",                      "stot_cash_inflows_inv_act"),
    ("  购建固定资产等支付的现金",                   "cash_pay_acq_const_fiolta"),
    ("  投资支付的现金",                           "cash_paid_for_investments"),
    ("  其他投资活动现金流出",                      "other_cash_pay_ral_inv_act"),
    ("  投资活动现金流出小计",                      "stot_cash_outflows_inv_act"),
    ("  投资活动产生的现金流量净额",                  "net_cash_flows_inv_act"),
    ("【筹资活动现金流】",                         None),
    ("  吸收投资收到的现金",                        "cash_recp_cap_contrib"),
    ("  取得借款收到的现金",                        "cash_recp_borrow"),
    ("  其他筹资活动现金流入",                      "other_cash_recp_ral_fnc_act"),
    ("  筹资活动现金流入小计",                      "stot_cash_inflows_fnc_act"),
    ("  偿还债务支付的现金",                        "cash_prepay_amt_borr"),
    ("  分配股利/利润或偿付利息支付的现金",            "cash_pay_dist_dpcp_int_exp"),
    ("  其他筹资活动现金流出",                      "other_cash_pay_ral_fnc_act"),
    ("  筹资活动现金流出小计",                      "stot_cash_outflows_fnc_act"),
    ("  筹资活动产生的现金流量净额",                  "net_cash_flows_fnc_act"),
    ("【汇总】",                                 None),
    ("  汇率变动对现金的影响",                      "eff_fx_flu_cash"),
    ("  现金及现金等价物净增加额",                   "net_incr_cash_cash_equ"),
    ("  期初现金及现金等价物余额",                   "cash_cash_equ_beg_period"),
    ("  期末现金及现金等价物余额",                   "cash_cash_equ_end_period"),
]


# ==================== 表格构建 ====================

def _build_statement_table(df, fields_def, year_tags, title: str) -> str:
    """根据字段定义 + 年份列表，构建一张 Markdown 报表表格。

    自动跳过所有年份均为空的字段行；
    col=None 的行作为分隔标题。
    """
    lines = [f"### {title}", ""]
    header = "| 项目 | " + " | ".join(str(t)[:10] for t in year_tags) + " |"
    sep = "|---|" + "|".join("---:" for _ in year_tags) + "|"
    lines.append(header)
    lines.append(sep)

    for label, col in fields_def:
        if col is None:
            lines.append(f"| **{label}** |" + "".join(" |" for _ in year_tags))
        else:
            vals = [_get_val(df, t, col) for t in year_tags]
            # skip if all None or all zero
            if all(v is None for v in vals):
                continue
            if all(v is None or float(v) == 0 for v in vals):
                continue
            formatted = []
            for v in vals:
                if v is not None:
                    s = _fmt_yuan(v)
                    formatted.append(f" {s:>10s} ")
                else:
                    formatted.append("     -     ")
            lines.append(f"| {label} |" + "|".join(formatted) + "|")

    lines.append("")
    return "\n".join(lines)


# ==================== A 股 ====================

def _download_a_share_financial(code_suffix: str, tables: list[str]):
    xt = _ensure_xtdata()
    if not xt:
        return
    for t in tables:
        result = {}

        def _dl(tt=t):
            try:
                result["r"] = xt.download_financial_data(
                    [code_suffix], table_list=[tt], start_time="20200101"
                )
            except Exception as e:
                result["e"] = repr(e)

        th = threading.Thread(target=_dl, daemon=True)
        th.start()
        th.join(timeout=15)


def fetch_a_share_context(code: str) -> str:
    """获取 A 股完整三表 + 每股指标 + 股东 + 行情，返回 Markdown。"""
    xt = _ensure_xtdata()
    if not xt:
        return "[警告] xtquant 未安装，无法拉取数据。\n"
    code_suffix = _xt_suffix(code)
    tables = ["Income", "Balance", "CashFlow", "PershareIndex", "Top10Holder", "HolderNum"]

    _download_a_share_financial(code_suffix, tables)
    xt.download_history_data(code_suffix, "1d", "20240101", datetime.now().strftime("%Y%m%d"))
    time.sleep(1)

    lines: list[str] = []
    lines.append(f"## xtquant 自动拉取的财务数据（{code}，来源 QMT xtdata）")
    lines.append(f"> 抓取时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    # ---- 三表 ----
    try:
        inc = xt.get_financial_data([code_suffix], table_list=["Income"], start_time="20200101")[code_suffix]["Income"]
        bal = xt.get_financial_data([code_suffix], table_list=["Balance"], start_time="20200101")[code_suffix]["Balance"]
        cfl = xt.get_financial_data([code_suffix], table_list=["CashFlow"], start_time="20200101")[code_suffix]["CashFlow"]

        all_tags = sorted(set(inc.m_timetag.tolist()), reverse=True)
        year_tags = [t for t in all_tags if re.match(r"\d{4}1231$", str(t))][:5]

        if not year_tags:
            lines.append("> [警告] 未找到年报数据。")
            lines.append("")
        else:
            lines.append(_build_statement_table(inc, _INCOME_FIELDS, year_tags, "利润表（近 5 年报）"))
            lines.append(_build_statement_table(bal, _BALANCE_FIELDS, year_tags, "资产负债表（近 5 年报）"))
            lines.append(_build_statement_table(cfl, _CASHFLOW_FIELDS, year_tags, "现金流量表（近 5 年报）"))

        # ---- 每股指标 ----
        try:
            psi = xt.get_financial_data([code_suffix], table_list=["PershareIndex"], start_time="20200101")[code_suffix]["PershareIndex"]
            psi_all = sorted(set(psi.m_timetag.tolist()), reverse=True)
            psi_years = [t for t in psi_all if re.match(r"\d{4}1231$", str(t))][:5]
            if psi_years and not psi.empty:
                lines.append("### 每股指标（近 5 年报）")
                lines.append("")
                lines.append("| 报告期 | 基本EPS | 每股净资产 | 每股经营现金流 | 每股未分配利润 | 每股公积金 |")
                lines.append("|---|---|---|---|---|---|")
                for tag in psi_years:
                    eps = _get_val(psi, tag, "s_fa_eps_basic")
                    bps = _get_val(psi, tag, "s_fa_bps")
                    cfps = _get_val(psi, tag, "s_fa_ocfps")
                    udpps = _get_val(psi, tag, "s_fa_undistributedps")
                    caprsv = _get_val(psi, tag, "s_fa_surpluscapitalps")
                    lines.append(
                        f"| {str(tag)[:10]} | {eps if eps is not None else '-'} | "
                        f"{bps if bps is not None else '-'} | {cfps if cfps is not None else '-'} | "
                        f"{udpps if udpps is not None else '-'} | {caprsv if caprsv is not None else '-'} |"
                    )
                lines.append("")
        except Exception:
            pass

    except Exception as e:
        lines.append(f"> [警告] 财务数据拉取失败: {e}")
        lines.append("")

    # ---- 近期行情 ----
    try:
        bars = xt.get_market_data_ex([], [code_suffix], period="1d", start_time="20250101",
                                         end_time=datetime.now().strftime("%Y%m%d"))[code_suffix]
        if bars is not None and len(bars) >= 60:
            last_60 = bars.tail(60)
            lrow = last_60.iloc[-1]
            f60 = last_60.iloc[0]
            chg = (lrow.close - f60.close) / f60.close * 100
            lines.append("### 近期行情")
            lines.append("")
            lines.append(f"- 最新收盘价（前复权）: {lrow.close:.2f} 元 ({str(lrow.name)[:10]})")
            lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
            lines.append(f"- 近 60 交易日最低: {last_60.low.min():.2f} 元 / 最高: {last_60.high.max():.2f} 元")
            try:
                avg_amt = last_60.amount.mean() / 1e8
                lines.append(f"- 近 60 交易日成交额（亿元，均值）: {avg_amt:.2f}")
            except Exception:
                pass
            lines.append("")
            lines.append("### 当前价格")
            lines.append(f"- 当前价（估值用）: {lrow.close:.2f} 元")
            lines.append(f"- 价格日期: {str(lrow.name)[:10]}")
            lines.append("- 价格来源: QMT xtdata 最新收盘价（前复权）")
            lines.append("")
    except Exception as e:
        lines.append(f"> [警告] 行情拉取失败: {e}")
        lines.append("")

    # ---- 主要股东 ----
    try:
        t10 = xt.get_financial_data([code_suffix], table_list=["Top10Holder"], start_time="20250101")[code_suffix]["Top10Holder"]
        if not t10.empty:
            latest_end = t10.endDate.max()
            latest_t10 = t10[t10.endDate == latest_end].sort_values("rank")
            lines.append("### 主要股东（前 10）")
            lines.append("")
            lines.append(f"截至日期: {latest_end}")
            lines.append("")
            lines.append("| 排名 | 股东名称 | 持股数(万股) | 持股比例 | 性质 |")
            lines.append("|---|---|---|---|---|")
            for _, r in latest_t10.iterrows():
                name = str(r.get("name", ""))
                ratio = float(r.get("ratio", 0))
                qty = float(r.get("quantity", 0)) / 1e4
                tp = str(r.get("type", ""))
                rank = int(r.get("rank", 0))
                lines.append(f"| {rank} | {name} | {qty:,.0f} | {ratio:.2f}% | {tp} |")
            lines.append("")

            hn = xt.get_financial_data([code_suffix], table_list=["HolderNum"], start_time="20240101")[code_suffix]["HolderNum"]
            if not hn.empty:
                hn_latest = hn.sort_values("endDate", ascending=False).head(6)
                lines.append("### 股东户数")
                lines.append("")
                for _, r in hn_latest.iterrows():
                    lines.append(f"- {str(r.endDate)[:10]}: {int(r.shareholder):,}户")
                lines.append("")
    except Exception as e:
        lines.append(f"> [警告] 股东数据拉取失败: {e}")
        lines.append("")

    lines.append("> 数据由 QMT xtdata 自动获取，仅供 LLM 推理参考；请人工复核关键数字。")
    return "\n".join(lines)


# ==================== 港股 / 美股 (暂不支持) ====================

def fetch_hk_share_context(code: str) -> str:
    return f"[提示] xtquant 暂不支持港股数据（{code}），建议使用 AkShare 或手动数据。\n"


def fetch_us_share_context(symbol: str) -> str:
    return f"[提示] xtquant 暂不支持美股数据（{symbol}），建议使用 AkShare 或手动数据。\n"


# ==================== 统一入口 ====================

def fetch_market_context(code: str) -> str:
    """返回拼好的中文 Markdown 文本，可直接拼到 LLM context。"""
    if not _xt_available():
        return "[警告] xtquant 未安装或 miniQMT 未启动，跳过数据拉取。\n"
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

    return text



# ==================== 全量下载 ====================

# xtquant 字段名 → 中文标签 映射（覆盖常用字段）
_FIELD_LABELS = {
    # Income
    "revenue": "营业总收入", "operating_revenue": "营业收入",
    "revenue_inc": "营业总收入", "operating_revenue": "营业收入(含非主营)",
    "less_impair_loss_assets": "资产减值损失",
    "tradable_fin_liab": "交易性金融负债", "notes_payable": "应付票据",
    "provisions_not": "非经常性损益", "less_tsy_stk": "减:库存股",
    "cash_paid_by_subsidiaries": "子公司支付的现金",
    "cass_received_sub_abs": "吸收子公司收到的现金",
    "net_cash_deal_subcompany": "处置子公司现金净额",
    "cash_from_mino_s_invest_sub": "少数股东投入现金",
    "fix_intan_other_asset_dispo_cash_payment": "处置固定无形其他资产支付",
    "net_incr_int_handling_chrg": "手续费佣金净增加额",
    "stot_cash_outflows_oper_act": "经营活动现金流出小计(合计)",

    "total_operating_cost": "营业总成本", "cost_of_goods_sold": "营业成本",
    "less_taxes_surcharges_ops": "税金及附加", "total_expense": "营业总支出",
    "sale_expense": "销售费用", "less_gerl_admin_exp": "管理费用",
    "research_expenses": "研发费用", "financial_expense": "财务费用",
    "plus_net_invest_inc": "投资收益",
    "incl_inc_invest_assoc_jv_entp": "对联营合营企业投资收益",
    "change_income_fair_value": "公允价值变动收益",
    "il_net_loss_disp_noncur_asset": "资产处置收益",
    "oper_profit": "营业利润", "plus_non_oper_rev": "营业外收入",
    "less_non_oper_exp": "营业外支出", "tot_profit": "利润总额",
    "inc_tax": "所得税费用", "net_profit_incl_min_int_inc": "净利润(含少数股东)",
    "net_profit_incl_min_int_inc_after": "持续经营净利润",
    "minority_int_inc": "少数股东损益",
    "net_profit_excl_min_int_inc": "归母净利润",
    "other_compreh_inc": "其他综合收益", "tot_compreh_inc": "综合收益总额",
    "tot_compreh_inc_parent_comp": "归母综合收益",
    "tot_compreh_inc_min_shrhldr": "少数股东综合收益",
    "total_income": "总收入", "total_income_minority": "少数股东总收入",
    "s_fa_eps_basic": "基本每股收益", "s_fa_eps_diluted": "稀释每股收益",
    "net_int_inc": "利息净收入", "net_handling_chrg_comm_inc": "手续费佣金净收入",
    "net_inc_other_ops": "其他业务净收入",
    "plus_net_gain_chg_fv": "公允价值变动净收益",
    "plus_net_inc_other_bus": "其他业务净收益",
    "oper_exp": "营业支出",
    # Balance - assets
    "cash_equivalents": "货币资金", "tradable_fin_assets": "交易性金融资产",
    "bill_receivable": "应收票据", "account_receivable": "应收账款",
    "advance_payment": "预付款项", "int_rcv": "应收利息",
    "other_receivable": "其他应收款", "inventories": "存货",
    "other_current_assets": "其他流动资产",
    "total_current_assets": "流动资产合计",
    "long_term_eqy_invest": "长期股权投资",
    "invest_real_estate": "投资性房地产",
    "fix_assets": "固定资产(净额)", "constru_in_process": "在建工程",
    "intang_assets": "无形资产", "goodwill": "商誉",
    "long_deferred_expense": "长期待摊费用",
    "deferred_tax_assets": "递延所得税资产",
    "other_non_mobile_assets": "其他非流动资产",
    "total_non_current_assets": "非流动资产合计",
    "tot_assets": "资产总计",
    "current_assets_one_year": "一年内到期非流动资产",
    "development_expenditure": "开发支出",
    "cash_deposits_central_bank": "存放央行款项",
    "asset_dep_oth_banks_fin_inst": "存放同业款项",
    "precious_metals": "贵金属", "rcv_invest": "应收投资款",
    "oth_assets": "其他资产", "apportioned_cost": "待摊费用",
    # Balance - liabilities
    "shortterm_loan": "短期借款", "accounts_payable": "应付账款",
    "advance_peceipts": "预收款项", "empl_ben_payable": "应付职工薪酬",
    "taxes_surcharges_payable": "应交税费", "int_payable": "应付利息",
    "dividend_payable": "应付股利", "other_payable": "其他应付款",
    "non_current_liability_in_one_year": "一年内到期非流动负债",
    "other_current_liability": "其他流动负债",
    "total_current_liability": "流动负债合计",
    "long_term_loans": "长期借款", "bonds_payable": "应付债券",
    "longterm_account_payable": "长期应付款",
    "deferred_tax_liab": "递延所得税负债",
    "other_non_current_liabilities": "其他非流动负债",
    "non_current_liabilities": "非流动负债合计",
    "tot_liab": "负债合计",
    "deferred_income": "递延收益",
    "long_term_liabilities": "长期负债",
    "liab_dep_oth_banks_fin_inst": "同业存放款项",
    "agency_bus_liab": "代理业务负债", "oth_liab": "其他负债",
    # Balance - equity
    "cap_stk": "股本", "cap_rsrv": "资本公积",
    "surplus_rsrv": "盈余公积", "undistributed_profit": "未分配利润",
    "tot_shrhldr_eqy_excl_min_int": "归属母公司权益合计",
    "minority_int": "少数股东权益", "total_equity": "股东权益合计",
    "tot_liab_shrhldr_eqy": "负债与股东权益总计",
    "tot_shrhldr_eqy_incl_min_int": "股东权益(含少数股东)",
    "total_equity_and_liabilities": "负债及权益总计",
    "unconfirmed_invest_loss": "未确认投资损失",
    "inventory_depreciation_reserve": "存货跌价准备",
    "current_ratio": "流动比率",
    # CashFlow - operating
    "goods_sale_and_service_render_cash": "销售商品提供劳务收到的现金",
    "tax_levy_refund": "收到的税费返还",
    "other_cash_recp_ral_oper_act": "其他经营活动现金流入",
    "stot_cash_inflows_oper_act": "经营活动现金流入小计",
    "goods_and_services_cash_paid": "购买商品接受劳务支付的现金",
    "cash_pay_beh_empl": "支付给职工以及为职工支付的现金",
    "pay_all_typ_tax": "支付的各项税费",
    "other_cash_pay_ral_oper_act": "其他经营活动现金流出",
    "stot_cash_outflows_oper_act": "经营活动现金流出小计",
    "net_cash_flows_oper_act": "经营活动现金流量净额",
    "net_incr_int_handling_chrg": "手续费佣金净增加",
    # CashFlow - investing
    "cash_recp_disp_withdrwl_invest": "收回投资收到的现金",
    "cash_recp_return_invest": "取得投资收益收到的现金",
    "net_cash_recp_disp_fiolta": "处置固定资产等收回的现金净额",
    "stot_cash_inflows_inv_act": "投资活动现金流入小计",
    "cash_pay_acq_const_fiolta": "购建固定资产等支付的现金",
    "cash_paid_for_investments": "投资支付的现金",
    "other_cash_pay_ral_inv_act": "其他投资活动现金流出",
    "stot_cash_outflows_inv_act": "投资活动现金流出小计",
    "net_cash_flows_inv_act": "投资活动现金流量净额",
    "cass_received_sub_abs": "取得子公司现金净额",
    "net_cash_deal_subcompany": "处置子公司现金净额",
    "cash_from_mino_s_invest_sub": "少数股东投资收到的现金",
    "fix_intan_other_asset_dispo_cash_payment": "处置固定无形其他资产支付",
    # CashFlow - financing
    "cash_recp_cap_contrib": "吸收投资收到的现金",
    "cash_recp_borrow": "取得借款收到的现金",
    "other_cash_recp_ral_fnc_act": "其他筹资活动现金流入",
    "stot_cash_inflows_fnc_act": "筹资活动现金流入小计",
    "cash_prepay_amt_borr": "偿还债务支付的现金",
    "cash_pay_dist_dpcp_int_exp": "分配股利利润或偿付利息支付的现金",
    "other_cash_pay_ral_fnc_act": "其他筹资活动现金流出",
    "stot_cash_outflows_fnc_act": "筹资活动现金流出小计",
    "net_cash_flows_fnc_act": "筹资活动现金流量净额",
    # CashFlow - summary
    "eff_fx_flu_cash": "汇率变动对现金的影响",
    "net_incr_cash_cash_equ": "现金及现金等价物净增加额",
    "cash_cash_equ_beg_period": "期初现金及现金等价物余额",
    "cash_cash_equ_end_period": "期末现金及现金等价物余额",
    # PershareIndex
    "s_fa_bps": "每股净资产", "s_fa_ocfps": "每股经营现金流",
    "s_fa_undistributedps": "每股未分配利润",
    "s_fa_surpluscapitalps": "每股公积金",
    "du_return_on_equity": "ROE(摊薄)",
    "sales_gross_profit": "销售毛利率",
    "inc_revenue_rate": "营收同比", "du_profit_rate": "净利率",
    "inc_net_profit_rate": "净利同比",
    "adjusted_net_profit_rate": "扣非净利同比",
    "equity_roe": "ROE(加权)", "net_roe": "ROE(净额)",
    "gross_profit": "毛利", "net_profit": "净利润",
    "pre_pay_operate_income": "预收营收比",
    "sales_cash_flow": "销售现金比",
    "gear_ratio": "权益乘数", "inventory_turnover": "存货周转率",
    "du_profit": "杜邦净利润", "inc_net_profit": "净利润同比",
    "revenue_inc": "营业总收入",
    "less_impair_loss_assets": "资产减值损失",
    "tradable_fin_liab": "交易性金融负债",
    "notes_payable": "应付票据",
    "provisions_not": "预计负债",
    "less_tsy_stk": "减:库存股",
    "cash_paid_by_subsidiaries": "支付子公司现金",
    "cass_received_sub_abs": "吸收子公司收到现金",
    "cass_received_sub_investments": "子公司投入现金",
    "other_cash_recp_ral_inv_act": "其他与投资活动有关现金",
    "adjusted_earnings_per_share": "扣非每股收益",
    "net_cash_deal_subcompany": "处置子公司现金净额",
    "cash_from_mino_s_invest_sub": "少数股东投入现金",
    "fix_intan_other_asset_dispo_cash_payment": "处置固定无形其他资产支付",
    "net_incr_int_handling_chrg": "手续费佣金净增加额",
}


_TABLE_CN = {
    "Income": "利润表", "Balance": "资产负债表",
    "CashFlow": "现金流量表", "PershareIndex": "每股指标",
    "Top10Holder": "十大股东", "HolderNum": "股东户数",
}

def download_full_financial_data(code: str, output_path: str) -> str:
    """下载 ALL 财务表全部非空字段，保存为完整 Markdown 文件。

    Args:
        code: 6位股票代码
        output_path: 输出 .md 文件路径

    Returns:
        生成的 Markdown 文本
    """
    xt = _ensure_xtdata()
    if not xt:
        raise RuntimeError("xtquant 不可用，请先启动 miniQMT")

    code_suffix = _xt_suffix(code)
    tables = ["Income", "Balance", "CashFlow", "PershareIndex", "Top10Holder", "HolderNum"]
    _download_a_share_financial(code_suffix, tables)
    xt.download_history_data(code_suffix, "1d", "20240101", datetime.now().strftime("%Y%m%d"))
    time.sleep(1)

    meta_cols = {"m_timetag","endDate","annDate","tableName","freeze","pass_time",
                 "passtime","m_anntime","m_stateTypeCode","m_source","m_coverPeriod",
                 "m_industryCode","m_currency","m_quarter","m_balanceCurrency","actual_ann_dt"}

    lines = []
    lines.append(f"# {code} 完整财务数据")
    lines.append(f"> 数据来源: QMT xtdata (miniQMT)")
    lines.append(f"> 抓取时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    # 1. 三表 + 每股指标
    for t in ["Income", "Balance", "CashFlow", "PershareIndex"]:
        try:
            df = xt.get_financial_data([code_suffix], table_list=[t], start_time="20200101")[code_suffix][t]
            cn = _TABLE_CN.get(t, t)
            all_tags = sorted(set(df.m_timetag.tolist()), reverse=True)
            year_tags = [tg for tg in all_tags if re.match(r"\d{4}1231$", str(tg))][:5]

            if not year_tags:
                lines.append(f"## {cn}")
                lines.append("> 无年报数据")
                lines.append("")
                continue

            # 找所有在任一指定年份有非零数据的字段
            active_cols = []
            for c in df.columns:
                if c in meta_cols:
                    continue
                vals = [_get_val(df, tg, c) for tg in year_tags]
                if any(v is not None and float(v) != 0 for v in vals):
                    active_cols.append(c)

            lines.append(f"## {cn}（近 5 年报，{len(active_cols)} 个有效科目）")
            lines.append("")
            header = "| 科目 | " + " | ".join(str(tg)[:10] for tg in year_tags) + " |"
            sep = "|---|" + "|".join("---:" for _ in year_tags) + "|"
            lines.append(header)
            lines.append(sep)

            for c in active_cols:
                label = _FIELD_LABELS.get(c, c)
                vals = [_get_val(df, tg, c) for tg in year_tags]
                formatted = []
                for v in vals:
                    if v is not None:
                        s = _fmt_yuan(v)
                        formatted.append(f" {s:>10s} ")
                    else:
                        formatted.append("     -     ")
                lines.append(f"| {label} |" + "|".join(formatted) + "|")

            lines.append("")
        except Exception as e:
            lines.append(f"## {_TABLE_CN.get(t, t)}")
            lines.append(f"> 拉取失败: {e}")
            lines.append("")

    # 2. 十大股东（全部历史期）
    try:
        t10 = xt.get_financial_data([code_suffix], table_list=["Top10Holder"], start_time="20150101")[code_suffix]["Top10Holder"]
        if not t10.empty:
            periods = sorted(t10.endDate.unique(), reverse=True)[:6]
            lines.append("## 十大股东（近 6 期）")
            lines.append("")
            for period in periods:
                period_data = t10[t10.endDate == period].sort_values("rank")
                lines.append(f"### {str(period)[:10]}")
                lines.append("")
                lines.append("| 排名 | 股东名称 | 持股数(万股) | 持股比例 | 性质 |")
                lines.append("|---|---|---|---|---|")
                for _, r in period_data.iterrows():
                    name = str(r.get("name", ""))
                    ratio = float(r.get("ratio", 0))
                    qty = float(r.get("quantity", 0)) / 1e4
                    tp = str(r.get("type", ""))
                    rank = int(r.get("rank", 0))
                    lines.append(f"| {rank} | {name} | {qty:,.0f} | {ratio:.2f}% | {tp} |")
                lines.append("")
    except Exception as e:
        lines.append(f"## 十大股东")
        lines.append(f"> 拉取失败: {e}")
        lines.append("")

    # 3. 股东户数（全部历史）
    try:
        hn = xt.get_financial_data([code_suffix], table_list=["HolderNum"], start_time="20150101")[code_suffix]["HolderNum"]
        if not hn.empty:
            hn_sorted = hn.sort_values("endDate", ascending=False)
            lines.append("## 股东户数（全部历史）")
            lines.append("")
            lines.append("| 截止日期 | 股东户数 |")
            lines.append("|---|---|")
            for _, r in hn_sorted.iterrows():
                lines.append(f"| {str(r.endDate)[:10]} | {int(r.shareholder):,} |")
            lines.append("")
    except Exception as e:
        lines.append(f"## 股东户数")
        lines.append(f"> 拉取失败: {e}")
        lines.append("")

    # 4. 行情
    try:
        bars = xt.get_market_data_ex([], [code_suffix], period="1d", start_time="20240101",
                                         end_time=datetime.now().strftime("%Y%m%d"))[code_suffix]
        if bars is not None and len(bars) >= 60:
            last_60 = bars.tail(60)
            lrow = last_60.iloc[-1]
            f60 = last_60.iloc[0]
            chg = (lrow.close - f60.close) / f60.close * 100
            lines.append("## 近期行情")
            lines.append("")
            lines.append(f"- 最新收盘价（前复权）: {lrow.close:.2f} 元 ({str(lrow.name)[:10]})")
            lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
            lines.append(f"- 近 60 交易日最低: {last_60.low.min():.2f} 元")
            lines.append(f"- 近 60 交易日最高: {last_60.high.max():.2f} 元")
            try:
                avg_amt = last_60.amount.mean() / 1e8
                lines.append(f"- 近 60 交易日成交额均值: {avg_amt:.2f} 亿元")
            except Exception:
                pass
            lines.append("")
    except Exception as e:
        lines.append(f"> [警告] 行情拉取失败: {e}")
        lines.append("")

    lines.append("---")
    lines.append("> 以上数据由 QMT xtdata 全量拉取，仅供 LLM 推理参考；请以公司年报为最终依据。")

    text = "\n".join(lines)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text)
    return text

# ==================== DB 优先 + xtquant 兜底 ====================

import os as _os

_DB = None

def _get_db():
    """惰性初始化 LocalDB 单例。"""
    global _DB
    if _DB is None:
        try:
            from src.data.local_db import LocalDB
            _DB = LocalDB()
        except Exception:
            _DB = False
    return _DB


def _fmt_period(p) -> str:
    s = str(p)
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def _fetch_realtime_market(code: str) -> str:
    """从 xtquant 实时拉取最新行情（前复权日线）。

    返回 Markdown 文本; xtquant 不可用时返回空字符串。
    """
    xt = _ensure_xtdata()
    if not xt:
        return ""
    try:
        xt.connect()
    except Exception:
        return ""

    code_suffix = _xt_suffix(code)
    today = datetime.now().strftime("%Y%m%d")
    lines = []

    try:
        xt.download_history_data(code_suffix, "1d", "20250101", today)
        bars = xt.get_market_data_ex([], [code_suffix], period="1d", start_time="20250101",
                                     end_time=today)[code_suffix]
        if bars is None or len(bars) == 0:
            return ""

        # 每次拉取的行情同步入库 daily_quotes（INSERT OR REPLACE 幂等）
        try:
            _db = _get_db()
            if _db:
                _db.upsert_quotes(code, bars)
        except Exception:
            pass

        last_60 = bars.tail(60)
        lrow = last_60.iloc[-1]
        f60 = last_60.iloc[0]
        chg = (lrow.close - f60.close) / f60.close * 100

        lines.append("### 最新行情（xtquant 实时）")
        lines.append("")
        lines.append(f"- 最新收盘价（前复权）: {lrow.close:.2f} 元 ({str(lrow.name)[:10]})")
        lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
        lines.append(f"- 近 60 交易日最低: {last_60.low.min():.2f} 元 / 最高: {last_60.high.max():.2f} 元")
        try:
            avg_amt = last_60.amount.mean() / 1e8
            lines.append(f"- 近 60 交易日成交额（亿元，均值）: {avg_amt:.2f}")
        except Exception:
            pass
        lines.append("")
        lines.append("### 当前价格")
        lines.append(f"- 当前价（估值用）: {lrow.close:.2f} 元")
        lines.append(f"- 价格日期: {str(lrow.name)[:10]}")
        lines.append("- 价格来源: QMT xtdata 最新收盘价（前复权）")
        lines.append("")
    except Exception:
        return ""

    return "\n".join(lines)


def fetch_context_from_db(code: str) -> str:
    """从 LocalDB 查询数据并格式化为 Markdown（不依赖 xtquant 运行）。

    返回空字符串表示 DB 中无此股票数据。
    """
    db = _get_db()
    if not db:
        return ""

    market = detect_market(code)
    normalized = normalize_code(code, market)
    if market != "A":
        return ""

    # 检查股票是否在库
    import sqlite3
    conn = sqlite3.connect(db.db_path)
    row = conn.execute("SELECT code, name FROM stocks WHERE code=?", (normalized,)).fetchone()
    if not row:
        conn.close()
        return ""
    stock_name = row[1] or ""

    lines = []
    lines.append(f"## 本地数据库财务数据（{normalized} {stock_name}）")
    lines.append(f"> 数据来源: LocalDB (SQLite), 查询时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    meta_cols = {"m_timetag","endDate","annDate","tableName","freeze","pass_time",
                 "passtime","m_anntime","m_stateTypeCode","m_source","m_coverPeriod",
                 "m_industryCode","m_currency","m_quarter","m_balanceCurrency","actual_ann_dt"}

    # 三表 + 每股指标
    table_titles = {
        "Income": "利润表", "Balance": "资产负债表",
        "CashFlow": "现金流量表", "PershareIndex": "每股指标",
    }

    def _render_period_table(tname, ttitle, sub_title, tags):
        if not tags:
            return
        fields = conn.execute(
            "SELECT DISTINCT field_name FROM financial_data_latest WHERE stock_code=? AND table_name=? ORDER BY field_name",
            (normalized, tname)
        ).fetchall()
        field_names = [f[0] for f in fields]
        if not field_names:
            return
        lines.append(f"### {ttitle}（{sub_title}）")
        lines.append("")
        header = "| 科目 | " + " | ".join(_fmt_period(t) for t in tags) + " |"
        sep = "|---|" + "|".join("---:" for _ in tags) + "|"
        lines.append(header)
        lines.append(sep)
        placeholders = ",".join("?" * len(tags))
        all_rows = conn.execute(
            f"SELECT period, field_name, value FROM financial_data_latest WHERE stock_code=? AND table_name=? AND period IN ({placeholders})",
            [normalized, tname] + tags
        ).fetchall()
        data_map = {}
        for period, fn, val in all_rows:
            data_map.setdefault(fn, {})[period] = val
        for fn in field_names:
            if fn not in data_map:
                continue
            label = _FIELD_LABELS.get(fn, fn)
            vals = [data_map[fn].get(p) for p in tags]
            if all(v is None for v in vals):
                continue
            if all(v is None or float(v) == 0 for v in vals):
                continue
            formatted = []
            for v in vals:
                if v is not None:
                    s = _fmt_yuan(v)
                    formatted.append(f" {s:>10s} ")
                else:
                    formatted.append("     -     ")
            lines.append(f"| {label} |" + "|".join(formatted) + "|")
        lines.append("")

    for tname, ttitle in table_titles.items():
        # 最近 6 期季报（含年报 1231）
        q_rows = conn.execute(
            "SELECT DISTINCT period FROM financial_data_latest WHERE stock_code=? AND table_name=? ORDER BY period DESC LIMIT 6",
            (normalized, tname)
        ).fetchall()
        q_tags = [r[0] for r in q_rows]
        # 最近 5 年报
        y_rows = conn.execute(
            "SELECT DISTINCT period FROM financial_data_latest WHERE stock_code=? AND table_name=? AND period LIKE '%1231' ORDER BY period DESC LIMIT 5",
            (normalized, tname)
        ).fetchall()
        year_tags = [r[0] for r in y_rows]
        if not q_tags and not year_tags:
            continue
        # 季报表（含最新一期，最能反映当前进度）
        _render_period_table(tname, ttitle, f"近 {len(q_tags)} 期报告", q_tags)
        # 年报表
        _render_period_table(tname, ttitle, f"近 {len(year_tags)} 年报", year_tags)

    # 关键财务指标（衍生计算，供 growth_quality / financial_health / valuation 等 skill 直接使用）
    try:
        _kfi_periods = [r[0] for r in conn.execute(
            "SELECT DISTINCT period FROM financial_data_latest WHERE stock_code=? AND table_name='Income' AND period LIKE '%1231' ORDER BY period DESC LIMIT 5",
            (normalized,)
        ).fetchall()]
        if _kfi_periods:
            _ph = ",".join("?" * len(_kfi_periods))
            _field_map = {
                "revenue": ("Income", "revenue"),
                "net_profit": ("Income", "net_profit_excl_min_int_inc"),
                "cogs": ("Income", "cost_of_goods_sold"),
                "tot_assets": ("Balance", "tot_assets"),
                "tot_liab": ("Balance", "tot_liab"),
                "equity": ("Balance", "tot_shrhldr_eqy_excl_min_int"),
                "goodwill": ("Balance", "goodwill"),
                "ocf": ("CashFlow", "net_cash_flows_oper_act"),
            }
            _raw = {}
            for _alias, (_tbl, _col) in _field_map.items():
                for _period, _val in conn.execute(
                    f"SELECT period, value FROM financial_data_latest WHERE stock_code=? AND table_name=? AND field_name=? AND period IN ({_ph})",
                    [normalized, _tbl, _col] + _kfi_periods
                ).fetchall():
                    _raw.setdefault(_period, {})[_alias] = _val

            def _g(period, key):
                return _raw.get(period, {}).get(key)
            def _pct(a, b):
                if a is None or b is None or b == 0:
                    return None
                return a / b * 100

            lines.append("### 关键财务指标")
            lines.append("")
            _yrs = [str(p)[:4] for p in _kfi_periods]
            lines.append("| 指标 | " + " | ".join(_yrs) + " |")
            lines.append("|---|" + "|".join("---:" for _ in _yrs) + "|")

            def _row(label, vals, fmt=".1f"):
                cells = [f"{v:{fmt}}" if v is not None else "-" for v in vals]
                lines.append(f"| {label} | " + " | ".join(cells) + " |")

            _row("ROE(%)", [_pct(_g(p, "net_profit"), _g(p, "equity")) for p in _kfi_periods])
            _row("净利率(%)", [_pct(_g(p, "net_profit"), _g(p, "revenue")) for p in _kfi_periods])
            _gm = []
            for p in _kfi_periods:
                rev, cogs = _g(p, "revenue"), _g(p, "cogs")
                if rev and rev != 0:
                    _gm.append(100.0 if not cogs else (rev - cogs) / rev * 100)
                else:
                    _gm.append(None)
            _row("毛利率(%)", _gm)
            _row("资产周转率(次)", [(_g(p, "revenue") / _g(p, "tot_assets") if _g(p, "revenue") and _g(p, "tot_assets") else None) for p in _kfi_periods], ".2f")
            _row("权益乘数(倍)", [(_g(p, "tot_assets") / _g(p, "equity") if _g(p, "tot_assets") and _g(p, "equity") else None) for p in _kfi_periods], ".2f")
            _row("资产负债率(%)", [_pct(_g(p, "tot_liab"), _g(p, "tot_assets")) for p in _kfi_periods])
            _rev_yoy, _np_yoy = [], []
            for i, p in enumerate(_kfi_periods):
                if i + 1 < len(_kfi_periods):
                    pp = _kfi_periods[i + 1]
                    _rev_yoy.append(_pct(_g(p, "revenue") - _g(pp, "revenue"), _g(pp, "revenue")))
                    _np_yoy.append(_pct(_g(p, "net_profit") - _g(pp, "net_profit"), _g(pp, "net_profit")))
                else:
                    _rev_yoy.append(None)
                    _np_yoy.append(None)
            _row("营收同比增长率(%)", _rev_yoy)
            _row("净利同比增长率(%)", _np_yoy)
            _row("经营现金流/净利", [(_g(p, "ocf") / _g(p, "net_profit") if _g(p, "ocf") and _g(p, "net_profit") else None) for p in _kfi_periods], ".2f")
            _row("商誉/净资产(%)", [_pct(_g(p, "goodwill"), _g(p, "equity")) for p in _kfi_periods])
            lines.append("")
    except Exception:
        pass

    # 十大股东
    t10 = conn.execute(
        "SELECT end_date, rank, holder_name, quantity, ratio, holder_type FROM top10_holders WHERE stock_code=? ORDER BY end_date DESC, rank LIMIT 10",
        (normalized,)
    ).fetchall()
    if t10:
        latest_date = t10[0][0]
        lines.append("### 主要股东（前 10）")
        lines.append("")
        lines.append(f"截至日期: {latest_date}")
        lines.append("")
        lines.append("| 排名 | 股东名称 | 持股数(万股) | 持股比例 | 性质 |")
        lines.append("|---|---|---|---|---|")
        for r in t10:
            lines.append(f"| {r[1]} | {r[2]} | {r[3]/1e4:,.0f} | {r[4]:.2f}% | {r[5]} |")
        lines.append("")

    # 股东户数
    hn = conn.execute(
        "SELECT end_date, shareholder_count FROM holder_count WHERE stock_code=? ORDER BY end_date DESC LIMIT 6",
        (normalized,)
    ).fetchall()
    if hn:
        lines.append("### 股东户数")
        lines.append("")
        for r in hn:
            lines.append(f"- {r[0]}: {r[1]:,}户")
        lines.append("")

    conn.close()

    # 最新行情: 优先 xtquant 实时拉取, 失败则回退 DB
    market_text = _fetch_realtime_market(normalized)
    if market_text:
        lines.append(market_text)
    else:
        # 回退: 从 DB 读最新行情
        import sqlite3 as _sqlite3
        _conn2 = _sqlite3.connect(db.db_path)
        q = _conn2.execute(
            "SELECT trade_date, close, high, low, volume, amount FROM daily_quotes WHERE stock_code=? ORDER BY trade_date DESC LIMIT 1",
            (normalized,)
        ).fetchone()
        if q:
            lines.append("### 最新行情（数据库）")
            lines.append(f"- 日期: {q[0]}")
            lines.append(f"- 收盘价: {q[1]:.2f} 元")
            lines.append(f"- 最高/最低: {q[2]:.2f} / {q[3]:.2f} 元")
            if q[5]:
                lines.append(f"- 成交额: {q[5]/1e8:.2f} 亿元")
            lines.append("")
        q60 = _conn2.execute(
            "SELECT trade_date, close FROM daily_quotes WHERE stock_code=? ORDER BY trade_date DESC LIMIT 60",
            (normalized,)
        ).fetchall()
        if len(q60) >= 2:
            chg = (q60[0][1] - q60[-1][1]) / q60[-1][1] * 100
            lines.append(f"- 近 60 交易日涨跌幅: {chg:+.2f}%")
            lines.append("")
        _conn2.close()

    lines.append("> 数据来自本地 SQLite 数据库，仅供 LLM 推理参考；请人工复核关键数字。")
    return "\n".join(lines)


def fetch_context_with_db_cache(code: str, save_md: bool = True) -> str:
    """DB 优先 + xtquant 兜底的统一数据入口。

    流程:
      1. 先查 LocalDB -> 有数据则直接返回（毫秒级）
      2. DB 无数据 -> 调 xtquant 拉取 -> 存入 DB -> 生成 MD 文档 -> 返回

    Args:
        code: 股票代码
        save_md: 是否保存 Markdown 文件到数据目录（默认 True）

    Returns:
        Markdown 格式的财务/行情文本
    """
    # 1. 先查 DB
    db_text = fetch_context_from_db(code)
    if db_text:
        return db_text

    # 2. DB 没有 -> xtquant 拉取
    market = detect_market(code)
    normalized = normalize_code(code, market)

    if market != "A":
        # 非 A 股，走原来的 xtquant / akshare 逻辑
        return fetch_market_context(code)

    # 拉取并存入 DB
    db = _get_db()
    if db:
        try:
            db.import_from_xtquant(normalized)
            # 再从 DB 读回来（保证格式一致）
            db_text = fetch_context_from_db(code)
            if db_text:
                # 保存 MD 文档
                if save_md:
                    _save_md_file(normalized, db_text)
                return db_text
        except Exception as e:
            pass

    # 3. DB 也失败 -> 直接用 xtquant 生成文本（不入库）
    text = fetch_market_context(code)
    if save_md and text:
        _save_md_file(normalized, text)
    return text


def _save_md_file(code: str, text: str):
    """保存 Markdown 文件到数据目录。"""
    data_dir = _os.getenv("MANUAL_DATA_DIR", r"D:\Data_Report\corporate_financial_data")
    md_path = Path(data_dir) / f"{code}.md"
    md_path.parent.mkdir(parents=True, exist_ok=True)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(text)




# 向后兼容
fetch_company_context = fetch_market_context
