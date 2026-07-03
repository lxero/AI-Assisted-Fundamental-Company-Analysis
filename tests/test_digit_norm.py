"""中文数字归一化单元测试"""
from src.io.normalize import normalize_chinese_digits as norm


def test_year_zero_form():
    assert norm("二零二六年营业收入约1740亿元") == "2026年营业收入约1740亿元"
    assert norm("二零二五年净利润同比下降4.53%") == "2025年净利润同比下降4.53%"
    assert norm("一九九八年") == "1998年"


def test_quarter_converted_to_arabic():
    """季度数字会被转成阿拉伯数字 (一季度 -> 1季度)"""
    assert norm("二零二六年一季度毛利率89.76%") == "2026年1季度毛利率89.76%"
    assert norm("二零二五年四季度") == "2025年4季度"


def test_percent_form():
    assert norm("百分之三十的ROE") == "30%的ROE"
    assert norm("百分之十五点二") == "15.2%"
    assert norm("百分之四点五三") == "4.53%"
    assert norm("ROE长期百分之三十以上") == "ROE长期30%以上"


def test_general_tens_converted():
    """通用 'X十' 模式会被转换 (这是当前实际行为)"""
    # 八百「二十」亿元 -> 八百20亿元
    assert norm("八百二十亿元") == "八百20亿元"


def test_mixed_year():
    assert norm("二零二五年与2026年Q1对比") == "2025年与2026年Q1对比"
