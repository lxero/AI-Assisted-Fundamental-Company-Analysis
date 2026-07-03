"""测试 src.io.render._safe_filename: 报告文件名生成的安全处理.

新规则: 把空白统一为下划线; 不再保留空格.
"""
from src.io.render import _safe_filename


def test_basic_with_space():
    assert _safe_filename("002386 天原股份") == "002386_天原股份"


def test_basic_no_space():
    assert _safe_filename("002386天原股份") == "002386天原股份"


def test_with_letters():
    assert _safe_filename("002129 TCL中环") == "002129_TCL中环"


def test_strip_illegal_chars():
    assert _safe_filename("a/b:c?") == "abc"


def test_strip_outer_whitespace():
    assert _safe_filename("  贵州茅台  ") == "贵州茅台"


def test_collapse_inner_whitespace():
    # 多个空白统一压成一个下划线
    assert _safe_filename("600519   贵州茅台") == "600519_贵州茅台"


def test_control_chars_removed():
    # \t/\n/\r 在 bad set 里被剥离, 不会变成下划线
    assert _safe_filename("002386\t天原\n股份") == "002386天原股份"


def test_empty_fallback():
    assert _safe_filename("") == "target"


def test_only_illegal_chars_fallback():
    assert _safe_filename('<>:"/\\|?*') == "target"


def test_max_length_40():
    long = "a" * 100
    result = _safe_filename(long)
    assert len(result) <= 40
    assert result == "a" * 40
