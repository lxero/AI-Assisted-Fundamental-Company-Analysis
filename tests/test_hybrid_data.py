"""测试方案 B: 手动财务数据 + AkShare 非财务段混合策略."""
from __future__ import annotations
import pytest

from src.data.manual_loader import filter_akshare_non_financial


_AKSHARE_SAMPLE = """## 自动拉取的财务/行情数据（A 股 002648，来源 akshare）

### 基础信息
- 股票代码: 002648
- 股票简称: 卫星化学

### 关键财务指标（近 5 期）
| 报告期 | 净利润 |
|---|---|
| 2026-03-31 | 21.17亿 |

### 近期行情
- 最新收盘价: 20.5

### 主要股东（前 10）
- 浙江卫星控股: 40%
- YANG YA ZHEN: 10%

### 估值历史分位（近 10 年）
| 指标 | 当前 |
|---|---|
| PE | 15 |

### 财务体检（近 5 年年报）
- ROE: 15%

### 成长性分析
- 3 年 CAGR: 20%

### 管理层与治理结构
- 董事长: XX
"""


class TestFilterAkshareNonFinancial:
    def test_财务组被剔除(self):
        result = filter_akshare_non_financial(_AKSHARE_SAMPLE)
        for kw in ["关键财务指标", "估值历史分位", "财务体检", "成长性分析"]:
            assert kw not in result, f"'{kw}' 应该被过滤但仍存在"

    def test_非财务组保留(self):
        result = filter_akshare_non_financial(_AKSHARE_SAMPLE)
        for kw in ["基础信息", "近期行情", "主要股东", "管理层与治理"]:
            assert kw in result, f"'{kw}' 应该保留但被过滤了"

    def test_前导段保留(self):
        result = filter_akshare_non_financial(_AKSHARE_SAMPLE)
        assert "自动拉取的财务/行情数据" in result

    def test_实际数据保留(self):
        result = filter_akshare_non_financial(_AKSHARE_SAMPLE)
        assert "浙江卫星控股" in result
        assert "20.5" in result
        assert "21.17亿" not in result
        assert "3 年 CAGR" not in result

    def test_空输入(self):
        assert filter_akshare_non_financial("") == ""
        assert filter_akshare_non_financial("   ") == ""

    def test_没有h3的情况(self):
        raw = "普通文本, 没有 h3 标题.\n就是这样."
        assert filter_akshare_non_financial(raw) == raw

    def test_只有财务段_返回接近空(self):
        raw = """### 关键财务指标
数字1
### 估值历史分位
数字2"""
        result = filter_akshare_non_financial(raw)
        assert "数字1" not in result
        assert "数字2" not in result

    def test_只有非财务段_返回原样(self):
        raw = """### 基础信息
公司: X

### 主要股东
张三"""
        result = filter_akshare_non_financial(raw)
        assert "公司: X" in result
        assert "张三" in result


class TestHybridMode:
    """模拟 app.py 混合模式: 手动数据 + AkShare 非财务段."""

    def test_组合结果里同时有手动财务和akshare股东(self, tmp_path):
        d = tmp_path / "manual"
        d.mkdir()
        (d / "603068 博通集成.txt").write_text(
            "2026-03-31 营业收入 3.1亿, 净利润 0.16亿", encoding="utf-8"
        )
        from src.data.manual_loader import load_manual_context
        manual = load_manual_context("603068 博通集成", "603068", root=d)

        akshare_non_fin = filter_akshare_non_financial(_AKSHARE_SAMPLE)
        combined = manual + "\n\n" + akshare_non_fin

        assert "2026-03-31 营业收入 3.1亿" in combined
        assert "浙江卫星控股" in combined
        assert "董事长: XX" in combined
        assert "21.17亿" not in combined
