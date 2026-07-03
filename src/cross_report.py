"""横向对比报告生成器.

收集批量分析成功的多只标的 results, 生成一份 Markdown 对比报告:
- 方案 A (模板): 关键字段抽取 -> 对比表格 / 评级排序 / 财务对比表
- 方案 B (LLM):  对每家的核心 skill (decision / valuation / financial_health) 段落做智能对比

输出文件: {行业名或"多标的"}_横向对比_{YYYYMMDD_HHMMSS}.md
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from src.io.normalize import normalize_chinese_digits

RATING_ORDER = {
    "强推荐": 5, "强烈推荐": 5, "买入": 5,
    "推荐": 4, "增持": 4,
    "观察": 3, "中性": 3, "持有": 3,
    "回避": 2, "减持": 2,
    "卖出": 1,
}


def _cell(v: Any) -> str:
    s = "-" if v is None else str(v)
    s = s.replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    return s.strip() or "-"


def _get_meta(results: dict, skill_name: str, key: str, default=None):
    """从某 skill 的 results 里取 meta.<key>."""
    r = results.get(skill_name) or {}
    if not isinstance(r, dict):
        return default
    meta = r.get("meta") or {}
    if not isinstance(meta, dict):
        return default
    return meta.get(key, default)


def _extract_summary(item) -> dict:
    """从 BatchItemResult 提取汇总字段 (评级/信心/估值/风险数/ROE等)."""
    results = item.results or {}
    display = item.spec.display

    # 决策模块
    rating = _get_meta(results, "decision", "rating") or "-"
    dec_verdict = _get_meta(results, "decision", "verdict") or "-"
    dec_conf = _get_meta(results, "decision", "confidence") or "-"

    # 估值模块
    val_verdict = _get_meta(results, "valuation", "verdict") or "-"
    val_conf = _get_meta(results, "valuation", "confidence") or "-"
    val_kn = _get_meta(results, "valuation", "key_numbers") or {}
    fair_value = val_kn.get("合理价值(中)") or val_kn.get("合理价值") or val_kn.get("目标价") or "-"

    # 风险模块 - 数一下风险条数
    risk_kn = _get_meta(results, "risk", "key_numbers") or {}
    risk_count = risk_kn.get("风险数量") or risk_kn.get("风险条数") or "-"

    # 财务模块
    fin_verdict = _get_meta(results, "financial_health", "verdict") or "-"
    fin_kn = _get_meta(results, "financial_health", "key_numbers") or {}
    roe = fin_kn.get("ROE") or fin_kn.get("净资产收益率") or "-"
    cash_quality = fin_kn.get("现金流质量") or fin_kn.get("经营现金流/净利润") or "-"

    # 商业模式
    bm_verdict = _get_meta(results, "business_model", "verdict") or "-"

    # 元信息
    meta_all = results.get("_meta") or {}

    return {
        "display": display,
        "code": item.spec.code or "-",
        "name": item.spec.name or item.spec.code or "-",
        "rating": rating,
        "rating_score": RATING_ORDER.get(str(rating).strip(), 0),
        "dec_verdict": dec_verdict,
        "dec_conf": dec_conf,
        "val_verdict": val_verdict,
        "val_conf": val_conf,
        "fair_value": fair_value,
        "risk_count": risk_count,
        "fin_verdict": fin_verdict,
        "roe": roe,
        "cash_quality": cash_quality,
        "bm_verdict": bm_verdict,
        "elapsed": item.elapsed_sec,
        "md_path": item.md_path,
        "generated_at": meta_all.get("generated_at", ""),
    }


def _safe_filename(name: str) -> str:
    bad = set('<>:"/\\|?*\t\n\r')
    chars = [c for c in name if c not in bad and ord(c) >= 32]
    cleaned = "".join(chars).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned)
    cleaned = cleaned.strip("_").strip()
    return cleaned[:40] or "cross"


def _rank_summaries(summaries: list[dict]) -> list[dict]:
    """按评级分数降序. 相同分数按 ROE / display 排.

    返回带 rank 字段 (1-based) 的列表.
    """
    def _sort_key(s):
        return (-s["rating_score"], s["display"])
    ranked = sorted(summaries, key=_sort_key)
    for i, s in enumerate(ranked, 1):
        s["rank"] = i
    return ranked


_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def _build_summary_table(summaries: list[dict]) -> str:
    """总览排序表 (方案 A)."""
    lines = [
        "## 一、结论概览 (按投资评级排序)",
        "",
        "| 排名 | 代码 | 名称 | 投资评级 | 信心 | 估值结论 | 合理价值 | ROE | 风险数 | 商业模式 | 财务健康 | 报告 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in summaries:
        medal = _MEDALS.get(s["rank"], str(s["rank"]))
        md_link = "-"
        if s.get("md_path"):
            fname = Path(s["md_path"]).name
            md_link = f"[{fname}]({fname})"
        row = "| " + " | ".join([
            medal,
            _cell(s["code"]),
            _cell(s["name"]),
            _cell(s["rating"]),
            _cell(s["dec_conf"]),
            _cell(s["val_verdict"]),
            _cell(s["fair_value"]),
            _cell(s["roe"]),
            _cell(s["risk_count"]),
            _cell(s["bm_verdict"]),
            _cell(s["fin_verdict"]),
            md_link,
        ]) + " |"
        lines.append(row)
    lines.append("")
    return "\n".join(lines)


def _build_finance_table(summaries: list[dict]) -> str:
    """财务健康横向对比表."""
    if not summaries:
        return ""
    headers = ["指标"] + [s["display"] for s in summaries]
    lines = [
        "## 二、财务健康横向对比",
        "",
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(headers)) + "|",
    ]
    rows = [
        ("ROE", "roe"),
        ("现金流质量", "cash_quality"),
        ("财务结论", "fin_verdict"),
    ]
    for label, key in rows:
        cells = [label] + [_cell(s.get(key)) for s in summaries]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def _build_valuation_table(summaries: list[dict]) -> str:
    if not summaries:
        return ""
    headers = ["指标"] + [s["display"] for s in summaries]
    lines = [
        "## 三、估值横向对比",
        "",
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(headers)) + "|",
    ]
    rows = [
        ("估值结论", "val_verdict"),
        ("合理价值", "fair_value"),
        ("估值信心", "val_conf"),
    ]
    for label, key in rows:
        cells = [label] + [_cell(s.get(key)) for s in summaries]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def _extract_skill_markdown(item, skill_name: str, max_chars: int = 6000) -> str:
    """从 BatchItemResult 中取某 skill 的 markdown 段落, 截断防 token 爆炸."""
    r = (item.results or {}).get(skill_name) or {}
    if not isinstance(r, dict):
        return ""
    md = r.get("markdown") or ""
    if len(md) > max_chars:
        md = md[:max_chars] + "\n\n...(截断)..."
    return md.strip()


def _build_llm_comparison(successes: list, industry: str, provider=None, model=None) -> str:
    """方案 B: 把每家的核心 skill 段落喂给 LLM, 让它写智能对比分析."""
    try:
        from src.llm.client import LLMClient
        llm = LLMClient(model=model, provider=provider)
    except Exception as e:
        return f"> ⚠️ LLM 客户端初始化失败, 跳过智能对比: {e}\n"

    # 拼上下文: 每家 4 个核心 skill 的 markdown
    core_skills = [
        ("business_model", "商业模式"),
        ("financial_health", "财务健康"),
        ("valuation", "估值"),
        ("decision", "投资决策"),
    ]
    ctx_parts = []
    for item in successes:
        ctx_parts.append(f"\n### 【{item.spec.display}】\n")
        for sk_name, sk_label in core_skills:
            md = _extract_skill_markdown(item, sk_name, max_chars=3500)
            if md:
                ctx_parts.append(f"\n#### {sk_label}\n{md}\n")
    context = "".join(ctx_parts)

    industry_hint = f"行业: {industry}" if industry else "行业未指定, 请根据以下公司自行推断"
    company_names = "、".join(s.spec.display for s in successes)

    system = (
        "你是一名资深行业研究员, 擅长在同一行业内横向对比多家上市公司的基本面, "
        "得出投资优先级排序和差异化观点。你的输出必须是纯中文 Markdown, 不要用 JSON, 不要用代码块包裹整体, 阿拉伯数字。"
    )
    user = (
        f"以下是 {len(successes)} 家公司的单独基本面分析摘要 ({industry_hint}):\n"
        f"参与对比: {company_names}\n"
        f"{context}\n\n"
        "---\n请对这些公司做深度横向对比, 严格按以下小节输出 Markdown, 不要复述单家结论, 要突出差异:\n\n"
        "### 商业模式与护城河对比\n"
        "  - 用一段文字比较各家的价值主张、客户结构、护城河类型 (品牌/成本/规模/技术等) 的强弱, 明确点出谁强谁弱及原因。\n\n"
        "### 财务健康度对比\n"
        "  - 从盈利质量、现金流、杠杆、资产结构等维度做对比, 用一小段文字。可用 Markdown 表格, 但表格里的每格不要出现换行符和 <br>。\n\n"
        "### 估值合理性对比\n"
        "  - 比较估值水平 (估值高/合理/低估), 结合成长性和确定性, 判断性价比. 需要说明估值差异的合理性。\n\n"
        "### 综合排序与建议\n"
        "  - 给出投资优先级排序 (第 1/2/3... 名), 每家配 1-2 句话理由, 并总结适合什么类型的投资者。\n\n"
        "### 主要分歧与风险提示\n"
        "  - 列出各家最关键的 1-2 个共同风险 & 差异化风险。\n"
    )
    try:
        text = llm.complete_text(system, user, retries=1)
        return text.strip() + "\n"
    except Exception as e:
        return f"> ⚠️ LLM 智能对比生成失败: {type(e).__name__}: {e}\n"


def _cover(industry: str, summaries: list[dict], failures: list, provider=None, model=None) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"# 📊 {industry or '多标的'} · 横向对比报告",
        "",
        f"> 🕒 生成时间: {now}",
    ]
    lines.append(f"> 📌 参与对比: {len(summaries)} 家 (成功) · 跳过: {len(failures)} 家 (失败)")
    if provider or model:
        m = f"`{provider}` / `{model}`" if provider and model else f"`{model or provider}`"
        lines.append(f"> 🤖 模型: {m}")
    lines.append("> ⚠️ 免责声明: 本报告由 AI 工作流自动生成, 仅供研究参考, 不构成投资建议。")
    lines.append("")
    return "\n".join(lines)


def _build_toc() -> str:
    return (
        "## 📑 目录\n"
        "1. [结论概览](#一结论概览-按投资评级排序)\n"
        "2. [财务健康横向对比](#二财务健康横向对比)\n"
        "3. [估值横向对比](#三估值横向对比)\n"
        "4. [智能对比分析 (LLM)](#四智能对比分析)\n"
        "5. [失败清单](#五失败清单)\n"
        "6. [附录: 单公司报告链接](#附录-单公司报告链接)\n\n"
    )


def _build_failure_block(failures: list) -> str:
    if not failures:
        return "## 五、失败清单\n\n本次批量分析全部成功。\n"
    lines = [
        "## 五、失败清单",
        "",
        "| 代码 | 名称 | 错误信息 | 用时 |",
        "|---|---|---|---|",
    ]
    for f in failures:
        lines.append("| " + " | ".join([
            _cell(f.spec.code),
            _cell(f.spec.name),
            _cell(f.error),
            f"{f.elapsed_sec:.1f}s",
        ]) + " |")
    lines.append("")
    return "\n".join(lines)


def _build_report_links(successes: list) -> str:
    lines = ["## 附录: 单公司报告链接", ""]
    for item in successes:
        if item.md_path:
            fname = Path(item.md_path).name
            lines.append(f"- {item.spec.display}: [{fname}]({fname})")
        else:
            lines.append(f"- {item.spec.display}: (未落盘)")
    lines.append("")
    return "\n".join(lines)


def build_cross_report(*, successes: list, failures: list,
                       industry: str = "", outputs_dir: Path,
                       timestamp: Optional[str] = None,
                       provider=None, model=None) -> Path:
    """生成横向对比 Markdown 报告并落盘, 返回文件路径."""
    if len(successes) < 2:
        raise ValueError(f"横向对比至少需要 2 家成功, 当前 {len(successes)}")

    ts = timestamp or time.strftime("%Y%m%d_%H%M%S")

    # 抽取汇总 + 排序
    summaries = _rank_summaries([_extract_summary(item) for item in successes])

    # LLM 智能对比 (方案 B) - 用排序后的顺序传给 LLM
    successes_sorted = sorted(successes, key=lambda it: next(
        (s["rank"] for s in summaries if s["display"] == it.spec.display), 99))
    llm_md = _build_llm_comparison(successes_sorted, industry, provider=provider, model=model)

    parts = [
        _cover(industry, summaries, failures, provider=provider, model=model),
        _build_toc(),
        "---",
        "",
        _build_summary_table(summaries),
        _build_finance_table(summaries),
        _build_valuation_table(summaries),
        "## 四、智能对比分析",
        "",
        llm_md,
        _build_failure_block(failures),
        _build_report_links(successes_sorted),
    ]
    text = "\n".join(p for p in parts if p is not None)
    text = normalize_chinese_digits(text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # 文件名
    label = industry.strip() if industry else "多标的"
    safe_label = _safe_filename(label)
    file_name = f"{safe_label}_横向对比_{ts}.md"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    out_path = outputs_dir / file_name
    out_path.write_text(text, encoding="utf-8")

    # 同步到 Obsidian (与 save_markdown 一致的策略)
    obsidian_path = os.getenv("OBSIDIAN_REPORT_PATH", "").strip()
    if obsidian_path:
        try:
            obs_dir = Path(obsidian_path)
            if obs_dir.parent.exists():
                obs_dir.mkdir(parents=False, exist_ok=True)
                (obs_dir / file_name).write_text(text, encoding="utf-8")
        except Exception as _e:
            pass

    return out_path
