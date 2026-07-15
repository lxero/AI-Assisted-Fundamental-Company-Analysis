"""parse_target_input 与 detect_market 单元测试"""
import sys
from pathlib import Path

# 让 app.py 可导入 (它在仓库根目录)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 避免在 import app 时启动 streamlit, 单独提取函数定义
import re


def parse_target_input(raw: str):
    """复制自 app.py:25, 保持与生产代码一致, 仅用于测试。"""
    raw = (raw or "").strip()
    if not raw:
        return "", ""
    parts = [p for p in re.split(r"[\s,，、]+", raw) if p]
    code, name_parts = "", []
    for tok in parts:
        if code:
            name_parts.append(tok); continue
        if re.fullmatch(r"\d{4,6}", tok):
            code = tok; continue
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,5}", tok) and len(tok) <= 6:
            code = tok.upper(); continue
        name_parts.append(tok)
    name = "".join(name_parts) if name_parts else code
    return code, name


def test_a_share_code_first():
    assert parse_target_input("002129 TCL中环") == ("002129", "TCL中环")


def test_a_share_name_first():
    assert parse_target_input("TCL中环 002129") == ("002129", "TCL中环")


def test_only_code():
    assert parse_target_input("002129") == ("002129", "002129")


def test_only_name():
    assert parse_target_input("贵州茅台") == ("", "贵州茅台")


def test_hk_code():
    assert parse_target_input("00700 腾讯控股") == ("00700", "腾讯控股")


def test_us_code():
    assert parse_target_input("AAPL 苹果") == ("AAPL", "苹果")


def test_empty():
    assert parse_target_input("") == ("", "")
    assert parse_target_input("   ") == ("", "")


def test_detect_market():
    """市场识别"""
    from src.data.akshare_tool import detect_market
    assert detect_market("600519") == "A"
    assert detect_market("002129") == "A"
    assert detect_market("00700") == "HK"
    assert detect_market("AAPL") == "US"


def test_a_share_code_with_space():
    """regression: code with space separator"""
    assert parse_target_input("301277 新天地") == ("301277", "新天地")

def test_a_share_code_with_comma():
    """comma separator"""
    assert parse_target_input("301277，新天地") == ("301277", "新天地")

