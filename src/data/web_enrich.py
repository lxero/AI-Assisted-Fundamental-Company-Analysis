"""网络搜索增强: 在 context 构建后补充主营业务/产品信息。

数据来源:
1. akshare F10 (stock_zygc_em) - 东财主营业务构成 (按产品/行业/地区拆分)
2. Bing Search API v7 - 网络搜索补充产品/业务描述

主入口:
    enrich_with_web_search(target, context) -> str
    返回 "### 网络搜索补充信息" 章节, 可直接追加到 context

环境变量:
    BING_SEARCH_API_KEY - Bing Search API 订阅密钥 (可选; 未设置则跳过 Bing 搜索)
"""
from __future__ import annotations
import os
import re
import threading
from typing import Optional

import requests

# akshare 惰性加载
_ak = None


def _ensure_ak():
    global _ak
    if _ak is not None:
        return _ak
    try:
        import akshare as _mod
        _ak = _mod
    except ImportError:
        _ak = False
    return _ak


def _extract_code(target: str, context: str) -> str:
    """从 target 或 context 中提取 6 位 A 股代码。"""
    # 先从 target 中匹配 (如 "600519 贵州茅台")
    m = re.search(r"\b(\d{6})\b", target or "")
    if m:
        return m.group(1)
    # 再从 context 前 800 字符中匹配 (通常标题行含代码)
    head = (context or "")[:800]
    m = re.search(r"(\d{6})", head)
    if m:
        return m.group(1)
    return ""


def _ak_symbol(code: str) -> str:
    """6 位代码 -> akshare 需要的 SH/SZ 前缀格式。"""
    if code.startswith(("60", "68", "90")):
        return f"SH{code}"
    return f"SZ{code}"


def _fmt_yi(v) -> str:
    """元 -> 亿元, 保留 2 位小数。"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    if abs(v) >= 1e8:
        return f"{v / 1e8:.2f}"
    if abs(v) >= 1e4:
        return f"{v / 1e4:.2f}万"
    return f"{v:.0f}"


def _fmt_pct(v) -> str:
    """0-1 小数 -> 百分比字符串。"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    return f"{v * 100:.1f}%"


def _fetch_main_business_akshare(code: str) -> str:
    """调用 akshare stock_zygc_em 获取主营业务构成, 返回 Markdown 表格。

    失败时返回空字符串。
    """
    ak = _ensure_ak()
    if not ak:
        return ""

    symbol = _ak_symbol(code)

    # 用线程包裹, 防止 akshare HTTP 请求无超时卡死 (最多等 15s)
    result: dict = {}
    def _fetch():
        try:
            result["df"] = ak.stock_zygc_em(symbol=symbol)
        except Exception as e:
            result["err"] = e

    th = threading.Thread(target=_fetch, daemon=True)
    th.start()
    th.join(timeout=15)

    if th.is_alive():
        return ""
    if "err" in result:
        return ""
    df = result.get("df")
    if df is None or df.empty:
        return ""

    # 取最新报告期
    df = df.copy()
    df["报告日期"] = df["报告日期"].astype(str)
    latest_date = sorted(df["报告日期"].unique(), reverse=True)[0]
    latest = df[df["报告日期"] == latest_date]

    lines: list[str] = []
    lines.append(f"#### 主营业务构成（来源: 东方财富 F10, 报告期: {latest_date[:10]}）")
    lines.append("")

    type_labels = {
        "按产品分类": "按产品分类",
        "按行业分类": "按行业分类",
        "按地区分类": "按地区分类",
    }

    for cat, label in type_labels.items():
        sub = latest[latest["分类类型"] == cat]
        if sub.empty:
            continue
        # 过滤掉 "其他(补充)" 行, 避免噪音
        sub = sub[sub["主营构成"].str.contains("补充") == False]
        if sub.empty:
            continue

        lines.append(f"**{label}**")
        lines.append("")
        lines.append("| 主营构成 | 主营收入(亿元) | 收入占比 | 毛利率 |")
        lines.append("|---|---:|---:|---:|")
        for _, row in sub.iterrows():
            name = str(row.get("主营构成", ""))
            income = _fmt_yi(row.get("主营收入"))
            ratio = _fmt_pct(row.get("收入比例"))
            margin = _fmt_pct(row.get("毛利率"))
            lines.append(f"| {name} | {income} | {ratio} | {margin} |")
        lines.append("")

    if len(lines) <= 2:
        return ""
    return "\n".join(lines)


def _fetch_bing_search(target: str, code: str) -> str:
    """调用 Bing Search API 搜索公司主营业务和产品信息。

    未配置 API key 或调用失败时返回空字符串。
    """
    api_key = os.getenv("BING_SEARCH_API_KEY", "").strip()
    if not api_key:
        return ""

    # 去除 target 中的股票代码, 只用公司名搜索
    company = re.sub(r"\b\d{6}\b", "", target).strip()
    if not company:
        company = target

    queries = [
        f"{company} 主营业务 主要产品",
        f"{company} 收入构成 产品占比",
    ]

    endpoint = "https://api.bing.microsoft.com/v7.0/search"
    headers = {"Ocp-Apim-Subscription-Key": api_key}

    all_snippets: list[str] = []
    seen_urls: set[str] = set()

    for q in queries:
        try:
            resp = requests.get(
                endpoint,
                headers=headers,
                params={"q": q, "count": 5, "mkt": "zh-CN", "responseFilter": "Webpages"},
                timeout=10,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            pages = data.get("webPages", {}).get("value", [])
            for p in pages:
                url = p.get("url", "")
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                title = p.get("name", "")
                snippet = p.get("snippet", "")
                if not snippet:
                    continue
                # 截断过长的 snippet
                if len(snippet) > 300:
                    snippet = snippet[:300] + "..."
                all_snippets.append(f"- **{title}**: {snippet}")
                if len(all_snippets) >= 6:
                    break
            if len(all_snippets) >= 6:
                break
        except Exception:
            continue

    if not all_snippets:
        return ""

    lines = ["#### 网络搜索摘要（来源: Bing Search）", ""]
    lines.extend(all_snippets)
    lines.append("")
    return "\n".join(lines)


def enrich_with_web_search(target: str, context: str = "") -> str:
    """主入口: 组合 akshare F10 + Bing 搜索, 返回补充信息章节。

    Args:
        target: 分析对象 (如 "600519 贵州茅台")
        context: 已有的 context 文本 (用于提取股票代码)

    Returns:
        "### 网络搜索补充信息" 章节文本; 两个数据源都无数据时返回空字符串。
    """
    code = _extract_code(target, context)
    if not code:
        return ""

    parts: list[str] = []

    # 1. akshare F10 主营业务构成
    akshare_text = _fetch_main_business_akshare(code)
    if akshare_text:
        parts.append(akshare_text)

    # 2. Bing 搜索补充
    bing_text = _fetch_bing_search(target, code)
    if bing_text:
        parts.append(bing_text)

    if not parts:
        return ""

    lines = ["### 网络搜索补充信息", ""]
    lines.extend(parts)
    lines.append("> 以上信息来自东方财富 F10 接口和 Bing 网络搜索, 仅供 LLM 推理参考; 请以公司年报为最终依据。")
    return "\n".join(lines)
