"""测试用户手动财务数据的互斥优先策略.

策略:
1. load_manual_context 输出有 '手动维护的财务数据' 标记, 命中 _filter_context_sections 短路,
   对任意 skill 都返回全量 (确保所有 skill 都能拿到用户数据).
2. AkShare 段仍按 h3 标题分桶过滤.
"""
from __future__ import annotations
from pathlib import Path

import pytest

from src.skills.base import _filter_context_sections


@pytest.fixture
def manual_ctx() -> str:
    return """## 手动维护的财务数据（1 个文件）

> 注：以上数据以用户手动维护为准，请优先信任此处数字，本次分析禁止使用 AkShare 或其他来源的旧数据。

### 关键财务指标

来源文件：603068 博通集成.txt

财务数据表: 2026-03-31 营收 3.1亿 净利 0.16亿

### 基础信息
（详见上文「### 关键财务指标」段，本段由用户手动数据承载。）

### 近期行情
（详见上文「### 关键财务指标」段，本段由用户手动数据承载。）
"""


@pytest.fixture
def akshare_ctx() -> str:
    return """### 基础信息
公司: 某公司

### 当前价格
当前价（估值用）: 12.34 元

### 关键财务指标
营收: 100亿

### 主要股东
张三 40%
"""


class TestManualShortcut:
    def test_manual_causal_gets_all(self, manual_ctx):
        # causal 关键词 = ["基础信息", "近期行情"], 手动数据应短路 -> 全量
        filt = _filter_context_sections(manual_ctx, ["基础信息", "近期行情"])
        assert "2026-03-31" in filt
        assert "关键财务指标" in filt

    def test_manual_financial_gets_all(self, manual_ctx):
        # financial_health 也应短路
        filt = _filter_context_sections(manual_ctx, ["基础信息", "关键财务指标", "财务体检"])
        assert "2026-03-31" in filt

    def test_manual_supply_demand_gets_all(self, manual_ctx):
        # supply_demand 关键词 = ["基础信息"], 手动数据必须短路防止只拿到空壳指针
        filt = _filter_context_sections(manual_ctx, ["基础信息"])
        assert "2026-03-31" in filt


class TestAkshareStillFilters:
    def test_akshare_filter_keeps_matching(self, akshare_ctx):
        # 没有 '手动维护' 标记 => 走正常过滤
        filt = _filter_context_sections(akshare_ctx, ["基础信息"])
        assert "某公司" in filt
        assert "张三" not in filt

    def test_akshare_filter_multi_keywords(self, akshare_ctx):
        filt = _filter_context_sections(akshare_ctx, ["基础信息", "主要股东"])
        assert "某公司" in filt
        assert "张三" in filt
        assert "营收" not in filt

    def test_akshare_filter_keeps_current_price_for_valuation(self, akshare_ctx):
        filt = _filter_context_sections(akshare_ctx, ["当前价格", "估值历史分位"])
        assert "当前价（估值用）: 12.34 元" in filt
        assert "营收" not in filt

    def test_non_financial_filter_keeps_current_price(self):
        from src.data.manual_loader import filter_akshare_non_financial

        akshare_text = """## 自动拉取数据

### 基础信息
公司: 某公司

### 当前价格
当前价（估值用）: 12.34 元

### 关键财务指标
营收: 100亿

### 近期行情
近 60 日涨幅: +12%
"""
        filt = filter_akshare_non_financial(akshare_text)
        assert "当前价（估值用）: 12.34 元" in filt
        assert "近 60 日涨幅" in filt
        assert "营收: 100亿" not in filt


class TestLoadManualContext:
    def test_load_returns_markdown_with_marker(self, tmp_path):
        d = tmp_path / "manual"
        d.mkdir()
        (d / "603068 博通集成.txt").write_text("2026-03-31 营收 3.1亿", encoding="utf-8")

        from src.data.manual_loader import load_manual_context
        ctx = load_manual_context("603068 博通集成", "603068", root=d)
        assert "手动维护的财务数据" in ctx
        assert "### 关键财务指标" in ctx
        assert "2026-03-31" in ctx

    def test_load_returns_empty_when_no_files(self, tmp_path):
        d = tmp_path / "empty"
        d.mkdir()
        from src.data.manual_loader import load_manual_context
        ctx = load_manual_context("不存在公司", "999999", root=d)
        assert ctx == ""
