"""HTML 注释中的 YAML/简单 KV meta 提取与剥离。

约定每个 skill Markdown 末尾(或任意位置)放：

<!-- meta
confidence: 0.55
verdict: 偏空
key_numbers:
  中枢价: 6.50
  当前价: 11.19
-->

`parse_meta(md)` 返回 (cleaned_md, meta_dict)。
- 解析失败时 meta_dict 为 {}, cleaned_md 仍剥离注释块。
- 优先用 PyYAML；若不可用，退化为简单缩进式 KV 解析（足够覆盖我们的约定）。
"""
from __future__ import annotations
import re
from typing import Any, Tuple

META_BLOCK_RE = re.compile(r"<!--\s*meta\b(.*?)-->", re.DOTALL | re.IGNORECASE)


def _parse_yaml_like(text: str) -> dict:
    """非常轻量的 YAML 子集解析：
    - 'key: value' 顶层
    - 'key:' 后跟两空格缩进的 'sub: val' 一层嵌套（用于 key_numbers）
    - 列表以 '- xxx' 形式（顶层 key 后）
    """
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    except Exception:
        pass

    out: dict[str, Any] = {}
    current_key: str | None = None
    current_kind: str | None = None  # 'dict' | 'list'
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        # 顶层 key
        if not line.startswith((" ", "\t")):
            m = re.match(r"^([\w\u4e00-\u9fff][^:]*):\s*(.*)$", line)
            if m:
                k, v = m.group(1).strip(), m.group(2).strip()
                if v == "":
                    out[k] = {}
                    current_key, current_kind = k, "dict"
                else:
                    out[k] = _coerce(v)
                    current_key, current_kind = None, None
            continue
        # 子层
        if current_key is None:
            continue
        sub = line.lstrip()
        if sub.startswith("- "):
            if not isinstance(out[current_key], list):
                out[current_key] = []
                current_kind = "list"
            out[current_key].append(_coerce(sub[2:].strip()))
        else:
            m = re.match(r"^([\w\u4e00-\u9fff][^:]*):\s*(.*)$", sub)
            if m:
                k, v = m.group(1).strip(), m.group(2).strip()
                if not isinstance(out[current_key], dict):
                    out[current_key] = {}
                    current_kind = "dict"
                out[current_key][k] = _coerce(v)
    return out


def _coerce(v: str) -> Any:
    v = v.strip().strip('"').strip("'")
    if v == "":
        return ""
    # bool
    low = v.lower()
    if low in ("true", "false"):
        return low == "true"
    # int / float
    try:
        if re.match(r"^-?\d+$", v):
            return int(v)
        if re.match(r"^-?\d+\.\d+$", v):
            return float(v)
    except Exception:
        pass
    return v


def parse_meta(md: str) -> Tuple[str, dict]:
    """从 Markdown 中提取并剥离 <!-- meta ... --> 块。

    支持多个 meta 块（合并），常规情况只有一个。
    """
    meta: dict[str, Any] = {}
    def _take(match: re.Match) -> str:
        body = match.group(1)
        try:
            parsed = _parse_yaml_like(body)
            if isinstance(parsed, dict):
                meta.update(parsed)
        except Exception:
            pass
        return ""

    cleaned = META_BLOCK_RE.sub(_take, md)
    # 去多余空行
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip() + "\n"
    return cleaned, meta


def strip_meta_only(md: str) -> str:
    return parse_meta(md)[0]