"""_filter_context_sections 单元测试 (Token 优化 3)"""
from src.skills.base import _filter_context_sections


SAMPLE = """前导段(用户输入或快照说明)
任意自由文本。

### 基础信息
公司名: 测试公司
行业: 半导体

### 近期行情
近 60 日涨幅: +12%

### 关键财务指标（近 5 年报）
ROE: 22%

### 财务体检（近 5 年年报）
杜邦三因子表...

### 管理层与治理结构
实控人: 某某
"""


def test_keep_all_when_none():
    assert _filter_context_sections(SAMPLE, None) == SAMPLE


def test_drop_all_when_empty_list():
    assert _filter_context_sections(SAMPLE, []) == ""


def test_keep_only_matching_sections():
    out = _filter_context_sections(SAMPLE, ["基础信息"])
    assert "公司名: 测试公司" in out
    assert "近 60 日涨幅" not in out
    assert "ROE: 22%" not in out


def test_keep_multiple_keywords():
    out = _filter_context_sections(SAMPLE, ["基础信息", "近期行情"])
    assert "公司名" in out
    assert "近 60 日涨幅" in out
    assert "ROE" not in out


def test_preserve_head_block():
    """前导段(第一个 ### 之前的内容)应该始终保留"""
    out = _filter_context_sections(SAMPLE, ["近期行情"])
    assert "前导段" in out
    assert "近 60 日涨幅" in out


def test_no_headings_returns_full():
    """没有 ### 标题时返回原文"""
    raw = "纯自由文本, 没有任何小节标题。"
    assert _filter_context_sections(raw, ["基础信息"]) == raw


def test_keyword_substring_match():
    """关键词按子串匹配 (如 '关键财务指标' 匹配 '关键财务指标（近 5 年报）')"""
    out = _filter_context_sections(SAMPLE, ["关键财务指标"])
    assert "ROE: 22%" in out
