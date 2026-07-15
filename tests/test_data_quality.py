from __future__ import annotations

from src.data.manual_loader import assess_market_data_quality, is_market_data_sufficient, save_akshare_snapshot


def test_assess_market_data_quality_reports_core_fields():
    text = """## 自动拉取的财务/行情数据（A 股 600000，来源 akshare）

### 关键财务指标
| 报告期 | 净利润 | 每股经营现金流 | 净资产收益率 | 资产负债率 |
|---|---|---|---|---|
| 2026-03-31 | 1.2亿 | 0.5 | 12.3% | 35.0% |
| 2025-12-31 | 4.8亿 | 1.7 | 14.1% | 33.0% |
"""

    quality = assess_market_data_quality(text)

    assert quality["market"] == "A"
    assert quality["sufficient"] is True
    assert quality["financial_table_rows"] == 2
    assert quality["has_cash_flow"] is True
    assert quality["has_roe"] is True
    assert quality["has_debt_ratio"] is True
    assert quality["latest_period"] == "2026-03-31"
    assert is_market_data_sufficient(text) is True


def test_assess_market_data_quality_flags_missing_financials():
    quality = assess_market_data_quality("### 基础信息\n公司: 测试")

    assert quality["sufficient"] is False
    assert "关键财务指标" in quality["missing_core_fields"]


def test_a_share_requires_cash_flow_for_sufficiency():
    text = """## 自动拉取的财务/行情数据（A 股 600000，来源 akshare）

### 关键财务指标
| 报告期 | 净利润 | 净资产收益率 | 资产负债率 |
|---|---|---|---|
| 2026-03-31 | 1.2亿 | 12.3% | 35.0% |
| 2025-12-31 | 4.8亿 | 14.1% | 33.0% |
"""

    quality = assess_market_data_quality(text)

    assert quality["market"] == "A"
    assert quality["has_cash_flow"] is False
    assert "现金流" in quality["missing_core_fields"]
    assert quality["sufficient"] is False


def test_hk_without_cash_flow_can_still_be_sufficient():
    text = """## 自动拉取的财务/行情数据（港股 00700.HK，来源 akshare）

### 关键财务指标（近 5 年报）
| 报告期 | 营业收入 | 归母净利润 | 平均净资产收益率 | 资产负债率 | 币种 |
|---|---|---|---|---|---|
| 2025-12-31 | 6000亿 | 1600亿 | 21.3% | 45.0% | HKD |
| 2024-12-31 | 5600亿 | 1500亿 | 20.1% | 43.0% | HKD |
"""

    quality = assess_market_data_quality(text)

    assert quality["market"] == "HK"
    assert quality["has_cash_flow"] is False
    assert "现金流" in quality["missing_core_fields"]
    assert quality["sufficient"] is True


def test_us_without_cash_flow_can_still_be_sufficient():
    text = """## 自动拉取的财务/行情数据（美股 AAPL，来源 akshare）

### 关键财务指标（近 5 年报）
| 报告期 | 营业收入 | 归母净利润 | 平均净资产收益率 | 资产负债率 | 币种 |
|---|---|---|---|---|---|
| 2025-09-30 | 4000亿 | 1000亿 | 150.3% | 80.0% | USD |
| 2024-09-30 | 3800亿 | 970亿 | 145.1% | 79.0% | USD |
"""

    quality = assess_market_data_quality(text)

    assert quality["market"] == "US"
    assert quality["has_cash_flow"] is False
    assert "现金流" in quality["missing_core_fields"]
    assert quality["sufficient"] is True


def test_hk_cash_flow_field_is_detected():
    text = """## 自动拉取的财务/行情数据（港股 00700.HK，来源 akshare）

### 关键财务指标（近 5 年报）
| 报告期 | 营业收入 | 每股经营现金流 | 平均净资产收益率 | 资产负债率 |
|---|---|---|---|---|
| 2025-12-31 | 6000亿 | 12.30 | 21.3% | 45.0% |
| 2024-12-31 | 5600亿 | 11.10 | 20.1% | 43.0% |
"""

    quality = assess_market_data_quality(text)

    assert quality["market"] == "HK"
    assert quality["has_cash_flow"] is True
    assert "现金流" not in quality["missing_core_fields"]
    assert quality["sufficient"] is True


def test_save_akshare_snapshot_allows_sufficient_hk_without_cash_flow(tmp_path):
    text = """## 自动拉取的财务/行情数据（港股 00700.HK，来源 akshare）

### 关键财务指标（近 5 年报）
| 报告期 | 营业收入 | 归母净利润 | 平均净资产收益率 | 资产负债率 | 币种 |
|---|---|---|---|---|---|
| 2025-12-31 | 6000亿 | 1600亿 | 21.3% | 45.0% | HKD |
| 2024-12-31 | 5600亿 | 1500亿 | 20.1% | 43.0% | HKD |
"""

    path = save_akshare_snapshot(text, "00700", "腾讯控股", root=tmp_path)

    assert path is not None
    assert path.exists()
