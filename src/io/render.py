from __future__ import annotations
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
import os
from dotenv import load_dotenv
# 加载环境配置
load_dotenv()

from typing import Any

from src.io.normalize import normalize_chinese_digits
from src.io.meta import parse_meta

SECTIONS = [
    ("causal", "🔗 因果分析"),
    ("cycle", "🔄 周期分析"),
    ("management", "🏛️ 管理层与治理"),
    ("supply_demand", "📊 供需分析"),
    ("competitive", "🥊 竞争分析"),
    ("customer", "👥 客户分析"),
    ("business_model", "🏗️ 商业模式分析"),
    ("growth_quality", "📈 成长性分析"),
    ("financial_health", "💹 财务分析"),
    ("valuation", "💰 估值分析"),
    ("risk", "⚠️ 风险分析"),
    ("decision", "🎯 投资决策"),
]


def _normalize_headings(md: str) -> str:
    """清理 LLM 偶发的重复标题前缀: "### ### 1." -> "### 1." (也处理 ## / #### 同样情况)。"""
    if not md:
        return md
    out = []
    for line in md.splitlines():
        s = line.lstrip()
        m = re.match(r"^((?:#{1,6}\s+){2,})(.*)$", s)
        if m:
            runs = re.findall(r"#{1,6}", m.group(1))
            level = min(max(len(x) for x in runs), 6)
            tail = m.group(2).rstrip()
            tail = re.sub(r"\s+#+\s*$", "", tail)
            indent = line[:len(line) - len(s)]
            out.append((indent + "#" * level + " " + tail).rstrip())
        else:
            out.append(line)
    return "\n".join(out)


def _cell(v: Any) -> str:
    """Markdown 表格单元格转义: 去换行、转义 |"""
    s = "-" if v is None else str(v)
    s = s.replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    return s.strip() or "-"


def _meta_summary_block(results: dict[str, Any]) -> str:
    """附录：把各模块的 meta 汇总成一张小表。"""
    rows = ["## 📋 附录 A: 模块结论摘要 (meta 汇总)\n",
            "| 模块 | 置信度 | 结论 (verdict) | 关键数字 |",
            "|---|---|---|---|"]
    name_to_title = dict(SECTIONS)
    for name, _ in SECTIONS:
        r = results.get(name) or {}
        if not isinstance(r, dict):
            continue
        meta = r.get("meta", {}) or {}
        title = name_to_title.get(name, name)
        conf = meta.get("confidence", "-")
        verdict = meta.get("verdict", "-")
        # 决策模块优先显示 rating
        if name == "decision" and meta.get("rating"):
            verdict = f"{meta.get('rating')}: {verdict}"
        kn = meta.get("key_numbers", {}) or {}
        if isinstance(kn, dict) and kn:
            kn_str = " · ".join(f"**{k}**: {v}" for k, v in kn.items()) or "-"
        elif kn:
            kn_str = str(kn)
        else:
            kn_str = "-"
        rows.append(f"| {_cell(title)} | {_cell(conf)} | {_cell(verdict)} | {_cell(kn_str)} |")
    return "\n".join(rows) + "\n"


def _warnings_block(results: dict[str, Any]) -> str:
    """附录：列出结构告警（缺标题、过短等）。无则不输出。"""
    items = []
    name_to_title = dict(SECTIONS)
    for name, _ in SECTIONS:
        r = results.get(name) or {}
        if not isinstance(r, dict):
            continue
        warns = r.get("_warnings") or []
        if warns:
            for w in warns:
                items.append(f"- **{name_to_title.get(name, name)}**: {w}")
    if not items:
        return ""
    return "## ⚠️ 附录 B: 结构告警\n\n" + "\n".join(items) + "\n"


def _cover(target: str, meta: dict | None = None) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta = meta or {}
    provider = meta.get("provider")
    model = meta.get("model")
    elapsed = meta.get("elapsed_sec")
    # 优先用 meta 里的 generated_at，便于「加载已有报告」时显示真实生成时间
    gen_time = meta.get("generated_at") or now

    lines = [
        f"# 📘 {target} 基本面分析报告\n",
        f"> 🕒 生成时间: {gen_time}",
    ]
    if provider or model:
        model_str = f"`{provider}` / `{model}`" if provider and model else f"`{model or provider}`"
        if elapsed:
            mins = elapsed / 60
            elapsed_str = f"{mins:.1f} min" if mins >= 1 else f"{elapsed:.0f} s"
            lines.append(f"> 🤖 模型: {model_str}  · ⏱️  总耗时 {elapsed_str}")
        else:
            lines.append(f"> 🤖 模型: {model_str}")
    lines.append("> 🧰 工作流: 13 Skills Agent (因果分析 · 供需分析 · 竞争分析 · 商业模式 · 客户分析 · 周期分析 · 估值分析 · 风险分析 · 投资决策)")
    lines.append("> ⚠️  免责声明: 本报告由 AI 工作流自动生成，仅供研究参考，不构成任何投资建议。")
    return "\n".join(lines) + "\n"


def _build_toc(skill_blocks: list[tuple[str, str]]) -> str:
    """生成目录"""
    lines = ["## 📑 目录\n"]
    for i, (name, md) in enumerate(skill_blocks, 1):
        title = next((l.lstrip()[3:].strip() for l in md.splitlines() if l.lstrip().startswith("## ")), dict(SECTIONS).get(name, name))
        anchor = title.replace(" ", "-")
        lines.append(f"{i}. [{title}](#{anchor})")
    return "\n".join(lines) + "\n"


import re as _re_render


def _is_redundant_subtitle(subtitle: str, target: str) -> bool:
    """判断章节副标题是否只是重复目标名/股票代码, 这种情况视为冗余 (来自 LLM 偶尔啰嗦).

    判定条件 (任一命中即视为冗余):
    1) 副标题完全由 ASCII 数字 + 字母 + 中文公司名 + 空格组成, 且其中含 4-6 位数字 (股票代码特征)
    2) 副标题与 target 极度相似 (差异仅在空格/标点)
    3) 副标题包含完整 target 字符串 (且去掉 target 后剩余很少或全是数字/标点)
    """
    if not subtitle or not target:
        return False
    s = subtitle.strip()
    t = target.strip()
    # 去掉 emoji 等非文字符号，避免干扰冗余判定
    s = _re_render.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE00-\uFE0F\u200D\u2300-\u23FF]+", "", s).strip()

    # 规则 2: 直接相等或归一化后相等
    norm = lambda x: _re_render.sub(r"[\s\.\-\(\)（）]+", "", x)
    if norm(s) == norm(t):
        return True

    # 规则 3: 副标题里包含 target 主体
    if t and t in s:
        residue = _re_render.sub(_re_render.escape(t), "", s).strip()
        # target 去掉后只剩 6 位以内数字 / 空格 / 标点 => 视为冗余 (如 "002386 天原股份" 包含 "天原股份")
        if _re_render.fullmatch(r"[\d\s\.\-\(\)（）]{0,8}", residue):
            return True

    # 规则 1: 形如 "002386 天原股份" / "天原股份(002386)" -- 含 4-6 位数字股票代码 + 中文名
    has_code = bool(_re_render.search(r"\b\d{4,6}\b", s))
    if has_code:
        # 去掉数字/标点后剩余如果是 1-10 字符的中文 (公司简称), 则视为冗余
        rest = _re_render.sub(r"[\d\s\.\-\(\)（）]+", "", s)
        if 1 <= len(rest) <= 10 and _re_render.fullmatch(r"[\u4e00-\u9fa5A-Za-z]+", rest):
            return True

    return False


def to_markdown(results: dict[str, Any], target: str) -> str:
    """把流水线结果（每个 skill 包含 markdown/meta）拼接为整体 Markdown。"""
    # 收集各 skill 的 Markdown 块，按 SECTIONS 顺序，并保证 ## 主标题
    skill_blocks: list[tuple[str, str]] = []
    name_to_title = dict(SECTIONS)
    for name, fallback_title in SECTIONS:
        r = results.get(name) or {}
        # 兼容两种结果形式
        if isinstance(r, dict) and "markdown" in r:
            md = _normalize_headings(r.get("markdown", ""))
        elif isinstance(r, dict) and r.get("error"):
            md = f"## {fallback_title}\n\n> ❌ 该模块执行失败: {r.get('error')}\n"
        else:
            md = ""
        # 保证主标题统一
        lines = md.splitlines()
        first_idx = next((i for i, l in enumerate(lines) if l.lstrip().startswith("## ")), None)
        if first_idx is not None:
            # 提取 LLM 写的原标题里的"副标题"部分(冒号/破折号后)
            orig = lines[first_idx].lstrip()[3:].strip()
            subtitle = ""
            for sep in ("：", ":", "——", "—", " - ", "- "):
                if sep in orig:
                    parts_s = orig.split(sep, 1)
                    if len(parts_s) == 2 and parts_s[1].strip():
                        subtitle = parts_s[1].strip()
                        break
            # 若副标题只是目标公司名/股票代码, 则视为冗余, 丢弃
            if subtitle and _is_redundant_subtitle(subtitle, target):
                subtitle = ""
            if subtitle:
                lines[first_idx] = f"## {fallback_title}：{subtitle}"
            else:
                lines[first_idx] = f"## {fallback_title}"
            md = "\n".join(lines)
        else:
            md = f"## {fallback_title}\n\n{md.lstrip()}"
        skill_blocks.append((name, md))

    parts = [
        _cover(target, results.get("_meta")),
        "",
        _build_toc(skill_blocks),
        "",
        "---",
        "",
    ]
    for _, md in skill_blocks:
        parts.append(md.strip())
        parts.append("\n---\n")

    parts.append(_meta_summary_block(results))
    wb = _warnings_block(results)
    if wb:
        parts.append("")
        parts.append(wb)

    text = "\n".join(parts)
    text = normalize_chinese_digits(text)
    # 多余空行压缩
    import re
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _safe_filename(target: str) -> str:
    """把 target 转成可用作文件名的安全形式.

    - 保留: 中文、字母、数字、连字符、下划线
    - 去除: Windows 文件名禁用字符 <>:"/\\|?* + 控制字符
    - 把所有空白 (空格/制表/换行) 统一替换为下划线, 连续多个压成一个
    - 头尾的下划线/空白会被去掉
    - 截断到 40 字符
    - 全空时回退为 'target'
    例:
      '002386 天原股份'   -> '002386_天原股份'
      '002386天原股份'    -> '002386天原股份'
      '600519 贵州茅台'   -> '600519_贵州茅台'
    """
    import re as _re_f
    bad = set('<>:"/\\|?*\t\n\r')
    chars = [c for c in target if c not in bad and ord(c) >= 32]
    cleaned = "".join(chars).strip()
    # 空白 -> 下划线; 连续下划线压一个
    cleaned = _re_f.sub(r"\s+", "_", cleaned)
    cleaned = _re_f.sub(r"_+", "_", cleaned)
    cleaned = cleaned.strip("_").strip()
    cleaned = cleaned[:40].strip("_").strip()
    return cleaned or "target"


def save_markdown(results: dict[str, Any], target: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = _safe_filename(target)
    # 文件名末尾加日期 (YYYYMMDD), 例如 '002294_信立泰_20260629.md'
    # 优先使用 meta.generated_at 的日期, 缺失则用当前日期
    date_str = datetime.now().strftime("%Y%m%d")
    meta = results.get("_meta") if isinstance(results, dict) else None
    if isinstance(meta, dict):
        ga = (meta.get("generated_at") or "").strip()
        if ga and len(ga) >= 10:
            d = ga[:10].replace("-", "")
            if d.isdigit() and len(d) == 8:
                date_str = d
    path = out_dir / f"{safe}_{date_str}.md"
    path.write_text(to_markdown(results, target), encoding="utf-8")

    # 自动同步到 Obsidian Vault (如果配置了路径)
    # 安全策略: 仅当父目录已存在时同步, 避免因路径配错误创建无关目录
    obsidian_path = os.getenv("OBSIDIAN_REPORT_PATH", "").strip()
    if obsidian_path:
        obsidian_dir = Path(obsidian_path)
        if not obsidian_dir.parent.exists():
            print(f"[obsidian] 父目录不存在, 跳过同步: {obsidian_dir.parent}")
        else:
            try:
                obsidian_dir.mkdir(parents=False, exist_ok=True)
                # 命名与 outputs 主报告一致: '<安全名>_<YYYYMMDD>.md'
                # 同日重跑会覆盖同名 (符合 Obsidian 库每日一份的常规期望)
                obsidian_file = obsidian_dir / f"{safe}_{date_str}.md"
                shutil.copy2(path, obsidian_file)
            except Exception as e:
                # 同步失败不影响主流程, 仅打印一条
                print(f"[obsidian] 同步失败: {type(e).__name__}: {e}")

    return path
