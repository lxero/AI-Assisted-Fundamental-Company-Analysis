import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.manual_loader import (
    load_industry_reference,
    find_industry_reference_files,
)


def test_no_files():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        assert find_industry_reference_files(Path(d)) == []
        assert load_industry_reference(Path(d)) == ''


def test_with_industry_report():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        fn = chr(21307)+chr(33647)+chr(34892)+chr(19994)+chr(46)+chr(109)+chr(100)
        (d / fn).write_text('test industry report', encoding='utf-8')
        (d / '600519_test.txt').write_text('company data', encoding='utf-8')
        files = find_industry_reference_files(d)
        assert len(files) == 1
        result = load_industry_reference(d)
        assert result != ''
        assert 'test industry report' in result


def test_multiple_reports():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        fn1 = chr(21307)+chr(33647)+chr(34892)+chr(19994)+chr(46)+chr(109)+chr(100)
        fn2 = "industry_report.txt"
        (d / fn1).write_text('report A', encoding='utf-8')
        (d / fn2).write_text('report B', encoding='utf-8')
        files = find_industry_reference_files(d)
        assert len(files) == 2
        result = load_industry_reference(d)
        assert 'report A' in result
        assert 'report B' in result


def test_akshare_snapshot_excluded():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        fn = chr(21307)+chr(33647)+chr(34892)+chr(19994)+chr(46)+chr(97)+chr(107)+chr(115)+chr(104)+chr(97)+chr(114)+chr(101)+chr(46)+chr(109)+chr(100)
        (d / fn).write_text('snapshot', encoding='utf-8')
        files = find_industry_reference_files(d)
        assert len(files) == 0
