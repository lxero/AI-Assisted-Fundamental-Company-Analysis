"""中文数字归一化工具（normalize_chinese_digits / _walk_normalize）。

从旧 render.py 抽取的工具区，独立成模块以便复用。
"""
from __future__ import annotations
import re as _re

_CN_DIGIT = {
    "零": "0", "〇": "0", "一": "1", "二": "2", "三": "3", "四": "4",
    "五": "5", "六": "6", "七": "7", "八": "8", "九": "9",
}


def _cn_seq_to_int(cn: str) -> str:
    """连续中文数字串 -> 阿拉伯, 仅处理 0-9 简单连读 (如「二零二六」、「一九九八」)。
    遇「十/百/千/万」等位值字时, 整段保留不转换 (避免「三十」误转「3»0」)。"""
    if all(ch in _CN_DIGIT for ch in cn):
        return "".join(_CN_DIGIT[ch] for ch in cn)
    return cn


# 「百分之X十[Y]」、「百分之十[X]」, 含小数「点 Z」可选
_CN_TENS_RE = _re.compile(
    r"百分之(?:([一二三四五六七八九])十([一二三四五六七八九])?|十([一二三四五六七八九])?)"
    r"(?:点([零〇一二三四五六七八九]+))?"
)


def _percent_tens_repl(text: str) -> str:
    """「百分之三十」-> 30%; 「百分之二十五」-> 25%; 「百分之十五」-> 15%;
    「百分之十五点二」-> 15.2%。"""
    def _r(m):
        x, y, z, dec = m.group(1), m.group(2), m.group(3), m.group(4)
        if x:  # X 十 [Y]
            tens = _CN_DIGIT.get(x, "")
            ones = _CN_DIGIT.get(y or "零", "0")
            whole = f"{tens}{ones}"
        else:  # 十 [Z]
            ones = _CN_DIGIT.get(z or "零", "0")
            whole = f"1{ones}"
        if not whole:
            return m.group(0)
        if dec:
            d = "".join(_CN_DIGIT.get(ch, ch) for ch in dec)
            return f"{whole}.{d}%"
        return f"{whole}%"
    return _CN_TENS_RE.sub(_r, text)


def normalize_chinese_digits(text: str) -> str:
    """常见模式替换:
    - 「二零二六年」-> 「2026年」
    - 「二零二六年一季度」中的数字也替换
    - 「百分之三十」-> 「30%」 (仅简单连读情况)
    - 「百分之十五点二」-> 「15.2%」
    """
    if not text or not isinstance(text, str):
        return text

    # 1) 年份: 4 个连续中文数字 + 年
    def _year_repl(m):
        seq = m.group(1)
        arab = _cn_seq_to_int(seq)
        return arab + "年" if arab != seq else m.group(0)
    text = _re.sub(r"([零〇一二三四五六七八九]{4})年", _year_repl, text)

    # 1.5) 百分之 + 「X十[Y]」 形式 (如「百分之三十」「百分之二十五」)
    text = _percent_tens_repl(text)

    # 2) 百分之 + 简单中文数字 (可带「点 X」小数)
    def _pct_repl(m):
        whole, dec = m.group(1), m.group(2)
        w = _cn_seq_to_int(whole)
        if w == whole:
            return m.group(0)
        if dec:
            d = _cn_seq_to_int(dec)
            if d == dec:
                return m.group(0)
            return f"{w}.{d}%"
        return f"{w}%"
    text = _re.sub(r"百分之([零〇一二三四五六七八九]+)(?:点([零〇一二三四五六七八九]+))?", _pct_repl, text)

    # 2.7) 「十X[点Y]」 (开头独立「十」=10) -> 「1X.Y」
    text = _re.sub(
        r"(?<![一二三四五六七八九零〇])十([一二三四五六七八九])"
        r"(?:点([零〇一二三四五六七八九]+))?",
        lambda m: (
            f"1{_CN_DIGIT[m.group(1)]}"
            + (f".{''.join(_CN_DIGIT[c] for c in m.group(2))}" if m.group(2) else "")
        ),
        text,
    )

    # 3) 通用数值: 「X十[Y]点Z[亿/万/元/...]」 -> 「XY.Z单位」
    #    例: 「六十五点四九亿元」 -> 「65.49亿元」, 「六十八点一九」 -> 「68.19」
    text = _general_number_repl(text)

    # 4) 纯小数 (无整数十位): 「八点六四」 -> 「8.64」, 「七点三四」 -> 「7.34」
    text = _re.sub(
        r"([零〇一二三四五六七八九])点([零〇一二三四五六七八九]+)",
        lambda m: f"{_CN_DIGIT[m.group(1)]}.{''.join(_CN_DIGIT[c] for c in m.group(2))}",
        text,
    )

    # 5) 季度: 「一/二/三/四季度」 -> 「Q1/Q2/Q3/Q4」, 但前面紧跟年份数字时只换数字
    _Q_MAP = {"一": "1", "二": "2", "三": "3", "四": "4"}
    text = _re.sub(
        r"([一二三四])季度",
        lambda m: f"{_Q_MAP[m.group(1)]}季度",
        text,
    )

    return text


# 通用「X十[Y]点Z+单位」处理
_GENERAL_NUM_RE = _re.compile(
    r"([一二三四五六七八九])十([一二三四五六七八九])?"
    r"(?:点([零〇一二三四五六七八九]+))?"
)


def _general_number_repl(text: str) -> str:
    def _r(m):
        x, y, dec = m.group(1), m.group(2), m.group(3)
        tens = _CN_DIGIT.get(x, "")
        ones = _CN_DIGIT.get(y, "") if y else ""
        whole = f"{tens}{ones}" if ones else tens + ("" if not y else "0")
        if not y:
            whole = tens + "0"
        if dec:
            d = "".join(_CN_DIGIT.get(ch, ch) for ch in dec)
            return f"{whole}.{d}"
        return whole
    return _GENERAL_NUM_RE.sub(_r, text)


def _walk_normalize(obj):
    """递归遍历 dict/list, 对所有字符串叶子做中文数字归一化。"""
    if isinstance(obj, dict):
        return {k: _walk_normalize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk_normalize(x) for x in obj]
    if isinstance(obj, str):
        return normalize_chinese_digits(obj)
    return obj
