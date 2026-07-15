"""手动财务数据兜底加载器。

约定：
- 用户在仓库根目录下放一个 data/manual/ 文件夹（也可改为绝对路径，见 MANUAL_DATA_DIR 环境变量）
- 文件名以股票代码或公司名开头，扩展名为 .md / .txt / .csv / .xlsx
- 当 AkShare 拉不到核心财务指标时，自动扫描该目录匹配文件并拼到 LLM context 中

两类文件来源：
1. 人工维护：600519_贵州茅台.md  (优先)
2. AkShare 自动快照：600519_贵州茅台.akshare.md  (次选；每次跑成功后覆盖)

公共入口：
- is_market_data_sufficient(text) -> bool
- find_manual_files(target, code, root=None) -> list[Path]
- load_manual_context(target, code, root=None) -> str
- save_akshare_snapshot(akshare_text, code, name=None, root=None) -> Path | None
"""
from __future__ import annotations
import os
import re
from pathlib import Path
from typing import List, Optional


SUPPORTED_EXTS = {".md", ".txt", ".csv", ".tsv", ".xlsx", ".xls"}


def _default_root() -> Path:
    env = os.getenv("MANUAL_DATA_DIR", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "data" / "manual"


def _detect_market_from_text(text: str) -> str:
    """从 AkShare context 文本中粗略识别市场。"""
    if not text:
        return "UNKNOWN"
    if "港股" in text or ".HK" in text:
        return "HK"
    if "美股" in text or "美元" in text:
        return "US"
    if "A 股" in text or "A股" in text:
        return "A"
    return "UNKNOWN"


def assess_market_data_quality(text: str) -> dict:
    """评估 AkShare/手动拼接文本是否足以支持财务分析。"""
    market = _detect_market_from_text(text or "")
    quality = {
        "context_chars": len(text or ""),
        "market": market,
        "has_key_financials": False,
        "financial_table_rows": 0,
        "latest_period": "",
        "has_cash_flow": False,
        "has_roe": False,
        "has_debt_ratio": False,
        "missing_core_fields": [],
        "sufficient": False,
    }
    if not text:
        quality["missing_core_fields"] = ["关键财务指标", "现金流", "ROE", "资产负债率"]
        return quality

    quality["has_key_financials"] = "关键财务指标" in text or all(kw in text for kw in ("利润表", "资产负债表"))
    quality["has_cash_flow"] = any(kw in text for kw in ("经营现金流", "每股经营现金流", "现金流", "现金流量表"))
    quality["has_roe"] = any(kw in text for kw in ("ROE", "净资产收益率", "归属母公司权益"))
    quality["has_debt_ratio"] = "资产负债率" in text or ("负债合计" in text and "资产总计" in text)

    periods = re.findall(r"(?:20\d{2})[-/]?(?:0[1-9]|1[0-2])[-/]?(?:0[1-9]|[12]\d|3[01])", text)
    if periods:
        normalized = sorted({p.replace("/", "-") for p in periods}, reverse=True)
        quality["latest_period"] = normalized[0]

    if not quality["has_key_financials"]:
        missing = ["关键财务指标"]
        if len(text) < 200:
            missing.append("有效文本长度")
        quality["missing_core_fields"] = missing
        return quality
    # 计算财务表格行数: AkShare 格式用"关键财务指标"锚点, DB 格式用表格行密度
    if "关键财务指标" in text:
        lines = text.splitlines()
        try:
            idx = next(i for i, l in enumerate(lines) if "关键财务指标" in l)
        except StopIteration:
            quality["missing_core_fields"] = ["关键财务指标"]
            return quality
        data_rows = 0
        for l in lines[idx:idx + 30]:
            if l.startswith("|") and l.count("|") >= 4 and "---" not in l and "报告期" not in l:
                data_rows += 1
    else:
        # DB 渲染格式: 统计所有表格数据行
        data_rows = sum(1 for l in text.splitlines()
                        if l.startswith("|") and l.count("|") >= 4 and "---" not in l and "科目" not in l)
    quality["financial_table_rows"] = data_rows

    missing = []
    if len(text) < 200:
        missing.append("有效文本长度")
    if data_rows < 2:
        missing.append("至少 2 行财务表格")
    if not quality["has_cash_flow"]:
        missing.append("现金流")
    if not quality["has_roe"]:
        missing.append("ROE/净资产收益率")
    if not quality["has_debt_ratio"]:
        missing.append("资产负债率")
    quality["missing_core_fields"] = missing

    blocking_fields = {"至少 2 行财务表格", "ROE/净资产收益率", "资产负债率"}
    # A 股数据源现金流覆盖较完整，仍作为核心门槛；HK/US AkShare 常缺现金流列，
    # 仅记录缺失但不因此阻断快照保存，避免有效港/美股财务表被误判为不可用。
    if market not in {"HK", "US"}:
        blocking_fields.add("现金流")
    quality["sufficient"] = data_rows >= 2 and not any(field in missing for field in blocking_fields)
    return quality


def is_market_data_sufficient(text: str) -> bool:
    """判定 AkShare 拉回的数据是否足以支持后续分析。"""
    return bool(assess_market_data_quality(text).get("sufficient"))


def _norm(s: str) -> str:
    return re.sub(r"[\s\-_·.]+", "", str(s or "")).lower()


def _is_akshare_snapshot(p: Path) -> bool:
    """识别 AkShare 自动快照：文件名含 .akshare. 中缀。"""
    return ".akshare." in p.name.lower()


def find_manual_files(target: str, code: str = "", root: Optional[Path] = None) -> List[Path]:
    """扫描手动财务目录，找匹配 target/code 的文件。

    优先级：人工维护文件 > AkShare 自动快照。
    若同代码同时存在人工与快照，则丢弃该代码的快照。
    """
    root = root or _default_root()
    if not root.exists() or not root.is_dir():
        return []
    target_key = _norm(target)
    code_key = _norm(code)

    human_matches: List[Path] = []
    snapshot_matches: List[Path] = []
    for f in sorted(root.iterdir()):
        if not f.is_file() or f.suffix.lower() not in SUPPORTED_EXTS:
            continue
        if ".example." in f.name.lower() or f.stem.lower().endswith(".example"):
            continue
        stem_key = _norm(f.stem.replace(".akshare", ""))
        hit = False
        if code_key and code_key in stem_key:
            hit = True
        elif target_key and (target_key in stem_key or stem_key in target_key):
            hit = True
        if not hit:
            continue
        if _is_akshare_snapshot(f):
            snapshot_matches.append(f)
        else:
            human_matches.append(f)

    if human_matches and code_key:
        snapshot_matches = [snap for snap in snapshot_matches
                            if code_key not in _norm(snap.stem.replace(".akshare", ""))]
    return human_matches + snapshot_matches


def has_human_manual_files(target: str, code: str = "", root=None) -> bool:
    """是否存在用户人工维护的本地财务文件 (不算 AkShare 自动快照)。"""
    files = find_manual_files(target, code, root)
    return any(not _is_akshare_snapshot(f) for f in files)


def _read_text(path: Path) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix in (".md", ".txt", ".csv", ".tsv"):
            return path.read_text(encoding="utf-8", errors="ignore")
        if suffix in (".xlsx", ".xls"):
            try:
                import pandas as pd  # type: ignore
                sheets = pd.read_excel(path, sheet_name=None)
                buf = []
                for sheet_name, df in sheets.items():
                    buf.append(f"### 工作表：{sheet_name}")
                    buf.append(df.to_markdown(index=False))
                    buf.append("")
                return "\n".join(buf)
            except Exception as e:
                return f"[读取 Excel 失败：{e}]"
    except Exception as e:
        return f"[读取文件失败：{e}]"
    return ""


def _split_shareholder_section(raw_text: str) -> tuple[str, str]:
    """从港澳资讯导出的文件原文中拆分出「股东研究」段落。

    港澳资讯文件结构:
      ☆财务分析☆ ...（财务主体）
      ☆股东研究☆ ...（控股股东/实际控制人/十大股东/股东增减持）

    返回 (financial_text, shareholder_text)。
    若文件不含 ☆股东研究☆ 标记，shareholder_text 为空串。
    """
    if not raw_text:
        return raw_text or "", ""
    marker = "☆股东研究☆"
    idx = raw_text.find(marker)
    if idx < 0:
        return raw_text, ""
    financial = raw_text[:idx].rstrip()
    shareholder = raw_text[idx:].strip()
    return financial, shareholder

# 各 skill 声明的 context h3 关键词汇总; 手动数据要能命中全部 skill, 所以每个关键词
# 都放一个空壳 h3, 让 _filter_context_sections 至少匹配到一个, 从而整段保留.
# 真正的数据统一放在 '### 关键财务指标' 段(因为财务/估值/成长/同行 skill 都需要).
_MANUAL_SKILL_HEADERS = [
    "基础信息", "近期行情", "主要股东", "管理层",
    "成长性", "财务体检", "估值历史分位",
]


def load_manual_context(target: str, code: str = "", root: Optional[Path] = None) -> str:
    """返回拼好的 Markdown 段；若没找到文件返回空串。

    输出结构 (关键点):
      ## 手动维护的财务数据 (N 个文件)
      > 注: 以上数据以用户手动维护为准, 请优先信任此处数字.
      ### 关键财务指标   <-- 主体, 承载全部原始文本
        <文件 1 原文>
        <文件 2 原文>
        ...
      ### 基础信息        <-- 空壳指针, 让 causal/cycle/... 等 skill 也能命中标题
        (见 ### 关键财务指标)
      ### 近期行情
      ### 主要股东
      ### 管理层
      ### 成长性
      ### 财务体检
      ### 估值历史分位

    这样 _filter_context_sections 对任何 skill 的 context_sections 关键词都能命中至少一个章节.
    """
    files = find_manual_files(target, code, root)
    if not files:
        return ""

    parts = [f"## 手动维护的财务数据（{len(files)} 个文件）", ""]
    parts.append("> 注：**财务数据以本段用户手动维护的数字为准**（营收/利润/现金流/资产负债/成长性/估值等，禁止使用其他来源的过时财务数字）。")
    parts.append("> 非财务信息（如主要股东、管理层、近期行情、基础信息）如另有 AkShare 段则按 AkShare 段为准。")
    parts.append("")

    # 主体: 用 '### 关键财务指标' 承载财务原文, '### 主要股东' 承载股东研究原文
    parts.append("### 关键财务指标")
    parts.append("")
    shareholder_blocks: list[str] = []
    for f in files:
        raw = _read_text(f).strip()
        financial, shareholder = _split_shareholder_section(raw)
        parts.append(f"来源文件：{f.name}")
        parts.append("")
        parts.append(financial)
        parts.append("")
        if shareholder:
            shareholder_blocks.append(f"来源文件：{f.name}\n\n{shareholder}")

    # 股东研究: 若文件含 ☆股东研究☆ 段, 单独成章; 否则仍走空壳指针
    if shareholder_blocks:
        parts.append("### 主要股东")
        parts.append("")
        parts.append("> 以下股东信息以用户手动维护数据为准（控股股东/实际控制人/十大股东/增减持）。")
        parts.append("")
        for blk in shareholder_blocks:
            parts.append(blk)
            parts.append("")
        parts.append("### 管理层")
        parts.append("（股东治理结构详见上文「### 主要股东」段。）")
        parts.append("")
        # 剩余空壳指针 (不含主要股东/管理层, 已单独成章)
        for hdr in _MANUAL_SKILL_HEADERS:
            if hdr in ("主要股东", "管理层"):
                continue
            parts.append(f"### {hdr}")
            parts.append("（详见上文「### 关键财务指标」段，本段由用户手动数据承载。）")
            parts.append("")
    else:
        # 无股东段: 保持原行为, 全部空壳指针
        for hdr in _MANUAL_SKILL_HEADERS:
            parts.append(f"### {hdr}")
            parts.append("（详见上文「### 关键财务指标」段，本段由用户手动数据承载。）")
            parts.append("")

    return "\n".join(parts)




# ---------------- 手动数据混合策略: AkShare 财务段过滤 ----------------

# 手动数据存在时, AkShare 段里以下 h3 标题会被过滤掉 (财务/成长/估值/体检 已经在手动数据里)
_AKSHARE_FINANCIAL_HEADER_KEYWORDS = [
    "关键财务指标",
    "估值历史分位",
    "财务体检",
    "成长性分析",
]


def filter_akshare_non_financial(akshare_text: str) -> str:
    """从 AkShare 全量文本里剔除财务组段落, 只保留非财务组 (基础信息/近期行情/主要股东/管理层).

    切分规则: 按行首 '### ' 划分章节; 每段的标题只要包含 _AKSHARE_FINANCIAL_HEADER_KEYWORDS
    中任一关键词, 整段丢弃.

    第一个 '### ' 之前的前导段 (如 '## 自动拉取的...' 说明行) 始终保留.
    没有任何 '### ' 时全量返回.
    """
    if not akshare_text or not akshare_text.strip():
        return ""
    lines = akshare_text.splitlines()
    section_starts = [i for i, l in enumerate(lines) if l.lstrip().startswith("### ")]
    if not section_starts:
        return akshare_text

    out: list[str] = list(lines[: section_starts[0]])
    starts = section_starts + [len(lines)]
    for i in range(len(starts) - 1):
        start, end = starts[i], starts[i + 1]
        title = lines[start].lstrip()
        if any(kw in title for kw in _AKSHARE_FINANCIAL_HEADER_KEYWORDS):
            continue  # 财务段整段丢弃
        out.extend(lines[start:end])
    # 去尾空行
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


# ---------------- AkShare 自动快照 ----------------

def _safe_filename(name: str) -> str:
    """去掉 Windows 文件名非法字符。"""
    bad = set('<>:"/\\|?*\t\n\r')
    return "".join("_" if c in bad else c for c in str(name or "")).strip() or "未知"


def save_akshare_snapshot(
    akshare_text: str,
    code: str,
    name: str = "",
    root: Optional[Path] = None,
) -> Optional[Path]:
    """把 AkShare 拉到的完整数据写入快照文件。

    文件名：<code> <name>.md（name 为空则只用代码；自动去除 name 中重复的 code 前缀）
    仅当 is_market_data_sufficient(akshare_text) == True 时才写入。
    返回写入后的 Path；失败/不满足条件返回 None。
    """
    if not akshare_text or not is_market_data_sufficient(akshare_text):
        return None
    root = root or _default_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except Exception:
        return None

    safe_code = _safe_filename(code or "")
    safe_name = _safe_filename(name or "")
    # 去掉 name 中可能重复的 code 前缀（侧边栏会把 code 合并进 target）
    if safe_code and safe_name and safe_name.startswith(safe_code):
        safe_name = safe_name[len(safe_code):].strip()
    if safe_code and safe_name:
        fname = f"{safe_code} {safe_name}.md"
    elif safe_code:
        fname = f"{safe_code}.md"
    else:
        return None

    import datetime as _dt
    header = (
        f"<!-- AkShare 自动快照 | 代码={code} | 名称={name or '-'} | "
        f"抓取时间={_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} -->\n\n"
    )
    target_path = root / fname
    try:
        target_path.write_text(header + akshare_text, encoding="utf-8")
        return target_path
    except Exception:
        return None


# ---------------- 行业分析报告自动参考 ----------------

_INDUSTRY_KEYWORDS = ("行业", "产业链", "industry", "INDUSTRY")


def find_industry_reference_files(root: Optional[Path] = None) -> List[Path]:
    """扫描手动数据目录，找行业/产业链级别的参考报告。

    匹配规则：文件名（stem）包含「行业」「产业链」「industry」关键词，
    扩展名为 .md 或 .txt，且不是 AkShare 自动快照。
    """
    root = root or _default_root()
    if not root.exists() or not root.is_dir():
        return []
    matches: List[Path] = []
    for f in sorted(root.iterdir()):
        if not f.is_file():
            continue
        if f.suffix.lower() not in (".md", ".txt"):
            continue
        if _is_akshare_snapshot(f):
            continue
        if ".example." in f.name.lower():
            continue
        if any(kw in f.stem for kw in _INDUSTRY_KEYWORDS):
            matches.append(f)
    return matches


def load_industry_reference(root: Optional[Path] = None) -> str:
    """加载行业分析报告，拼成 Markdown 段落供各 skill 参考。

    返回结构：
      ### 行业分析参考
      > 以下内容来自外部行业分析报告，供各分析模块参考。
      > 来源文件：xxx.md

      [报告原文]

    若没有匹配文件，返回空串。
    """
    files = find_industry_reference_files(root)
    if not files:
        return ""

    parts = ["### 行业分析参考", ""]
    parts.append("> 以下内容来自外部行业分析报告，供各分析模块参考。")
    parts.append("> **若该报告的行业与分析对象所属行业不匹配，请忽略此段内容，不要强行关联。**")
    names = "、".join(f"`{f.name}`" for f in files)
    parts.append(f"> 来源文件：{names}")
    parts.append("")

    for f in files:
        raw = _read_text(f).strip()
        if not raw:
            continue
        if len(files) > 1:
            parts.append(f"#### {f.stem}")
            parts.append("")
        parts.append(raw)
        parts.append("")

    return "\n".join(parts) + "\n"



if __name__ == "__main__":
    import sys
    tgt = sys.argv[1] if len(sys.argv) > 1 else ""
    code = sys.argv[2] if len(sys.argv) > 2 else ""
    print("默认目录：", _default_root())
    fs_list = find_manual_files(tgt, code)
    print("匹配文件：", [str(f) for f in fs_list])
    print("--- context ---")
    print(load_manual_context(tgt, code))
