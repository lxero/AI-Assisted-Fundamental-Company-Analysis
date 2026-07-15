"""Base Skill: 渲染 prompt -> 调用 LLM 输出 Markdown -> 解析 meta -> 形态校验/重试。

兼容旧调用: `skill.run(target, context, upstream)` 仍可调用，
但返回结构改为:
    {
      "skill": <name>,
      "markdown": "...",        # 已剥离 meta 注释、用于报告拼接
      "meta": {...},            # 从 <!-- meta ... --> 解析出的小 JSON
      "raw": "...",             # 原始 LLM 文本（含 meta 注释）
      "_warnings": [...],       # 形态校验告警（如缺主标题、长度过短）
    }
"""
from __future__ import annotations
from pathlib import Path
from typing import Any
from src.llm.client import LLMClient
from src.io.meta import parse_meta

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"


# 各 skill 需要出现在 Markdown 里的必备小节标题（## 级别）
# 用于形态校验；只需包含子串即可
REQUIRED_SUBSECTIONS: dict[str, list[str]] = {
    "causal":         ["核心结论", "因果链", "证据"],
    "supply_demand":  ["供给", "需求", "结论"],
    "competitive":    ["格局", "护城河", "结论"],
    "business_model": ["主营业务", "价值创造", "盈利模式", "结论"],
    "customer":       ["需求", "决策", "结论"],
    "cycle":          ["生命周期", "景气", "结论"],
    "growth_quality": ["历史成长", "成长质量", "未来"],
    "financial_health": ["杜邦", "现金流", "资产负债"],
    "management":     ["股东结构", "内部人", "股东回报"],
    "peer_comparison": ["同行", "横向", "投资"],
    "valuation":      ["估值方法", "合理价值区间", "安全边际", "隐含增长率"],
    "risk":           ["主要风险", "证伪", "情景"],
    "decision":       ["综合结论", "建议", "触发条件"],
}


REQUIRED_META_FIELDS: dict[str, list[str]] = {
    "decision": ["confidence", "verdict", "rating", "conviction", "position_suggestion"],
}


class Skill:
    name: str = "base"
    prompt_file: str = ""
    max_retry: int = 2

    # 形态校验阈值
    min_chars: int = 400

    # Token 优化: 声明本 skill 真正需要的 context 章节关键词 (按 h3 ### 标题模糊匹配)
    # None = 用全量 context (默认); [] = 不要任何 context; ["基础信息","行情"] = 只挑这两节
    context_sections: list[str] | None = None
    upstream_lead_chars: int = 280

    def __init__(self, llm: LLMClient):
        self.llm = llm
        self.prompt_tpl = (PROMPTS / self.prompt_file).read_text(encoding="utf-8")

    # ---------- 形态校验 ----------
    def _warnings(self, md: str) -> list[str]:
        warns: list[str] = []
        if len(md.strip()) < self.min_chars:
            warns.append(f"输出过短: {len(md.strip())} 字符 < {self.min_chars}")
        # 主标题: 必须以 "## " 开头（允许前面有 emoji/空白）
        first_h2 = next((l for l in md.splitlines() if l.lstrip().startswith("## ")), None)
        if not first_h2:
            warns.append("缺少 '## ' 主标题")
        # 子标题
        required = REQUIRED_SUBSECTIONS.get(self.name, [])
        for kw in required:
            # 在 ### 标题行内出现关键词
            hit = any(kw in l for l in md.splitlines() if l.lstrip().startswith("### "))
            if not hit:
                warns.append(f"缺少包含「{kw}」的 ### 子节标题")
        return warns

    def _meta_warnings(self, meta: dict[str, Any]) -> list[str]:
        warns: list[str] = []
        if not isinstance(meta, dict):
            return ["缺少可解析的 meta 块"]
        required = REQUIRED_META_FIELDS.get(self.name, ["confidence", "verdict"])
        for key in required:
            if key not in meta or meta.get(key) in (None, ""):
                warns.append(f"meta 缺少字段: {key}")
        return warns

    # ---------- 调用 ----------
    def _build_user_prompt(self, target: str, context: str, upstream_md: str) -> str:
        ctx = _filter_context_sections(context, self.context_sections) if context else ""
        return self.prompt_tpl.format(
            target=target,
            context=ctx or "(无)",
            upstream=upstream_md or "(无上游)",
        )

    def run(self, target: str, context: str = "", upstream: dict[str, Any] | None = None) -> dict[str, Any]:
        upstream = upstream or {}
        # 把上游各 skill 的 Markdown 拼成一个上下文段落，附加 meta 摘要
        upstream_md = _format_upstream(upstream, lead_chars=self.upstream_lead_chars)

        system = (
            "你是一位资深买方研究分析师。请严格遵守以下通用规则:\n"
            "1. 因果导向: 每个结论给出 驱动因素 -> 作用机制 -> 结果 的因果链。\n"
            "2. 证据驱动: 每个判断标注证据来源(财报/公告/行业数据/逻辑推断)。\n"
            "3. 反幻觉: 信息不足时明确写「信息不足」, 禁止编造数字。\n"
            "4. 全中文输出: 自由文本必须中文; 专有英文缩写(DCF/PE/ROE 等)和股票代码可保留。\n"
            "5. 数字格式: 一律阿拉伯数字(如 2026年、820亿元、30%), 禁止中文数字(「二零二六」「百分之三十」)。\n"
            "6. 输出形态: 直接输出中文 Markdown 段落作为报告章节; 必须以 '## ' 开头(可含 emoji); "
            "使用 '### ' 划分子节; 不要用三反引号代码块包裹整个回复; 不要输出 JSON 对象本体; "
            "表格用 Markdown 表格语法; 重要数字独占一行加粗。\n"
            "7. 末尾追加 meta 块: 用 HTML 注释 <!-- meta ... --> 包裹 YAML 风格机器可读摘要, 字段定义见用户提示。"
        )

        user = self._build_user_prompt(target, context, upstream_md)

        last_warns: list[str] = []
        for attempt in range(self.max_retry + 1):
            raw = self.llm.complete_text(system=system, user=user)
            cleaned, meta = parse_meta(raw)
            warns = self._warnings(cleaned) + self._meta_warnings(meta)
            if not warns or attempt == self.max_retry:
                return {
                    "skill": self.name,
                    "markdown": cleaned,
                    "meta": meta,
                    "raw": raw,
                    "_warnings": warns,
                }
            last_warns = warns
            # 重试时把告警附加到 user prompt 末尾
            user = self._build_user_prompt(target, context, upstream_md) + (
                "\n\n# 上次输出有以下结构问题，请严格修正后重新输出：\n"
                + "\n".join(f"- {w}" for w in warns)
                + "\n\n再次强调：必须以 '## ' 开头的章节主标题；包含上述要求的 ### 子节；末尾必须有 <!-- meta ... --> 注释。"
            )
        # unreachable
        return {"skill": self.name, "markdown": "", "meta": {}, "raw": "", "_warnings": last_warns}


def _format_upstream(upstream: dict[str, Any], lead_chars: int = 280) -> str:
    """把上游结果格式化为下游 LLM 阅读的精简上下文 (Token 优化版)。

    每个上游只输出:
      - meta.verdict / meta.confidence (一行核心判断)
      - meta.key_numbers (扁平化为 'k: v' 列表)
      - 首段叙事 (## 主标题 + 紧接其下到首个空行, 最多 lead_chars 字符)

    实测相比旧版 (取 head 800 字 + 完整 meta), 每个上游节省 60-70% token。
    """
    if not upstream:
        return "(无上游)"
    parts: list[str] = []
    for name, val in upstream.items():
        if not (isinstance(val, dict) and "markdown" in val):
            # 旧版兼容: 直接 dump 极少量
            import json as _json
            parts.append(f"### 上游[{name}]\n```json\n{_json.dumps(val, ensure_ascii=False)[:600]}\n```")
            continue

        md = val.get("markdown", "") or ""
        meta = val.get("meta", {}) or {}

        # 1) 一句话核心判断
        verdict = meta.get("verdict") or ""
        conf = meta.get("confidence")
        head_line = ""
        if verdict:
            head_line = f"判断: {verdict}"
            if conf is not None:
                head_line += f" (信心 {conf})"

        # 2) key_numbers 压成单行 "k=v" 列表
        kn = meta.get("key_numbers") or {}
        kn_str = ""
        if isinstance(kn, dict) and kn:
            kn_str = "关键数据: " + ", ".join(f"{k}={v}" for k, v in kn.items() if not isinstance(v, (dict, list)))

        # 3) 首段叙事
        lead = _take_first_paragraph(md, lead_chars)

        block: list[str] = [f"### 上游[{name}]"]
        if head_line: block.append(head_line)
        if kn_str:    block.append(kn_str)
        if lead:      block.append(lead)
        parts.append("\n".join(block))
    return "\n\n".join(parts)


def _take_first_paragraph(md: str, max_chars: int) -> str:
    """提取 ## 主标题下首段叙事 (到首个空行或下一个 ## / ### 为止), 截断到 max_chars。"""
    lines = md.splitlines()
    out: list[str] = []
    started = False
    for l in lines:
        stripped = l.strip()
        if not started:
            if stripped.startswith("## "):
                started = True
                out.append(l)
            continue
        # 起始后: 空行或新章节即停
        if not stripped:
            if out and out[-1].strip() and not out[-1].strip().startswith("#"):
                break
            continue
        if stripped.startswith("## ") or stripped.startswith("### "):
            # 已经吃到第一段后, 遇 ### 子节就停
            if any(not o.strip().startswith("#") for o in out):
                break
            out.append(l)
            continue
        out.append(l)
        total = sum(len(o) + 1 for o in out)
        if total >= max_chars:
            break
    if not started:
        return md[:max_chars]
    text = "\n".join(out)
    return text[:max_chars]

def _filter_context_sections(context: str, keep_keywords: list[str] | None) -> str:
    """按 h3 (`### `) 标题切 context, 仅保留标题包含 keep_keywords 任一关键词的章节。

    - keep_keywords=None: 返回原文(全量)
    - keep_keywords=[]:   返回空串
    - 否则: 按章节切分, 标题匹配则整段保留, 不匹配则丢弃

    切分规则: 以行首 `### ` 作为章节起点; 章节内含 `#### ` 子小节均归属本章。
    没有任何 `### ` 时返回原文 (兼容自由文本 context, 比如用户手写的背景)。
    """
    if keep_keywords is None:
        return context
    if not keep_keywords:
        return ""
    # 用户手动维护财务数据 => 短路, 全量传给所有 skill (确保 causal/supply_demand 等
    # 也能看到用户提供的最新财务/主营/行情信息, 避免 LLM 用 AkShare 或自身知识里的过时数据).
    if context and ("手动维护的财务数据" in context[:400] or "本地数据库财务数据" in context[:400]):
        return context
    lines = context.splitlines()
    # 找到所有 ### 起点
    section_starts = [i for i, l in enumerate(lines) if l.lstrip().startswith("### ")]
    if not section_starts:
        # 整段都没有 ###, 视为单一自由文本, 全量返回
        return context

    # 前导段 (第一个 ### 之前的内容): 通常是用户手输或快照说明, 始终保留
    head_block: list[str] = lines[: section_starts[0]]
    out: list[str] = list(head_block)

    # 切章节
    starts = section_starts + [len(lines)]
    for i in range(len(starts) - 1):
        start = starts[i]
        end = starts[i + 1]
        title = lines[start].lstrip()
        if any(kw in title for kw in keep_keywords):
            out.extend(lines[start:end])
    # 去掉尾部空行堆积
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)
