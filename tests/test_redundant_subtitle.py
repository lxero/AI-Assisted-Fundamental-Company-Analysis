"""_is_redundant_subtitle 单元测试: 章节副标题冗余识别"""
from src.io.render import _is_redundant_subtitle


# ---- 应该被判定为"冗余" (返回 True) ----

def test_code_plus_name():
    """形如 '002386 天原股份' -- 股票代码 + 简称, 完全是目标重复"""
    assert _is_redundant_subtitle("002386 天原股份", "002386 天原股份")
    assert _is_redundant_subtitle("002386 天原股份", "天原股份")
    assert _is_redundant_subtitle("天原股份(002386)", "天原股份")
    assert _is_redundant_subtitle("天原股份（002386）", "天原股份")


def test_only_target_name():
    assert _is_redundant_subtitle("贵州茅台", "贵州茅台")
    assert _is_redundant_subtitle(" 贵州茅台 ", "贵州茅台")


def test_only_stock_code():
    """单纯股票代码 + 公司简称的形式"""
    assert _is_redundant_subtitle("600519 贵州茅台", "贵州茅台")
    assert _is_redundant_subtitle("AAPL 苹果", "AAPL 苹果")


def test_target_contained():
    """副标题完整包含 target, 且去掉 target 后只剩股票代码"""
    assert _is_redundant_subtitle("迈瑞医疗 300760", "迈瑞医疗")
    assert _is_redundant_subtitle("300760 迈瑞医疗", "迈瑞医疗")


# ---- 应该被判定为"有效副标题" (返回 False) ----

def test_meaningful_subtitle_kept():
    """LLM 写的有意义副标题应该保留"""
    assert not _is_redundant_subtitle("核心驱动是政策与价格", "天原股份")
    assert not _is_redundant_subtitle("现金流偏弱, 商誉占比高", "贵州茅台")
    assert not _is_redundant_subtitle("处于景气上行阶段", "迈瑞医疗")


def test_empty_returns_false():
    assert not _is_redundant_subtitle("", "天原股份")
    assert not _is_redundant_subtitle("天原股份", "")


def test_partial_overlap_kept():
    """虽然含目标名但还有显著额外信息, 应当保留"""
    assert not _is_redundant_subtitle("天原股份近5年ROE分位", "天原股份")
