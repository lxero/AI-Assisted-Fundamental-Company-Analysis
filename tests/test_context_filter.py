"""_filter_context_sections 单元测试 (Token 优化 3)"""
from pathlib import Path

from src.skills.all_skills import (
    BusinessModelSkill,
    CompetitiveSkill,
    CustomerSkill,
    SupplyDemandSkill,
    ValuationSkill,
)
from src.skills.base import _filter_context_sections


SAMPLE = """前导段(用户输入或快照说明)
任意自由文本。

### 基础信息
公司名: 测试公司
行业: 半导体

### 近期行情
近 60 日涨幅: +12%

### 当前价格
当前价（估值用）: 12.34 元
价格日期: 2026-07-07

### 关键财务指标（近 5 年报）
ROE: 22%

### 财务体检（近 5 年年报）
杜邦三因子表...

### 成长性分析
近5年营收CAGR: 18%

### 主要股东与治理结构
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




def test_early_qualitative_skills_receive_relevant_financial_context():
    skill_sections = {
        SupplyDemandSkill.name: SupplyDemandSkill.context_sections,
        CustomerSkill.name: CustomerSkill.context_sections,
        CompetitiveSkill.name: CompetitiveSkill.context_sections,
        BusinessModelSkill.name: BusinessModelSkill.context_sections,
    }

    for sections in skill_sections.values():
        out = _filter_context_sections(SAMPLE, sections)
        assert "公司名" in out
        assert "ROE: 22%" in out

    assert "近 60 日涨幅" in _filter_context_sections(SAMPLE, SupplyDemandSkill.context_sections)
    assert "近 60 日涨幅" in _filter_context_sections(SAMPLE, CustomerSkill.context_sections)
    assert "实控人" in _filter_context_sections(SAMPLE, CompetitiveSkill.context_sections)
    assert "杜邦三因子表" in _filter_context_sections(SAMPLE, BusinessModelSkill.context_sections)


def test_valuation_receives_growth_context():
    out = _filter_context_sections(SAMPLE, ValuationSkill.context_sections)
    assert "近5年营收CAGR: 18%" in out
    assert "当前价（估值用）: 12.34 元" in out


def test_prompt_guardrails_cover_hallucination_sensitive_modules():
    prompt_dir = Path(__file__).resolve().parents[1] / "prompts"
    for name in [
        "supply_demand",
        "customer",
        "competitive",
        "business_model",
        "peer_comparison",
        "valuation",
    ]:
        text = (prompt_dir / f"{name}.md").read_text(encoding="utf-8")
        assert "信息不足" in text
        assert "需核实" in text
        assert "禁止" in text
        assert "模型记忆" in text


def test_all_current_prompts_require_data_sufficiency_meta():
    prompt_dir = Path(__file__).resolve().parents[1] / "prompts"
    prompt_files = [p for p in prompt_dir.glob("*.md") if p.is_file()]
    assert prompt_files

    for prompt_file in prompt_files:
        text = prompt_file.read_text(encoding="utf-8")
        assert "data_sufficiency" in text, prompt_file.name
        assert "missing_data" in text, prompt_file.name
        assert "confidence" in text, prompt_file.name
        assert "信息不足" in text, prompt_file.name


def test_business_model_validation_requires_business_profile_section():
    from src.skills.base import REQUIRED_SUBSECTIONS

    assert "主营业务" in REQUIRED_SUBSECTIONS["business_model"]


def test_valuation_validation_requires_implied_growth_section():
    from src.skills.base import REQUIRED_SUBSECTIONS

    assert "隐含增长率" in REQUIRED_SUBSECTIONS["valuation"]


def test_key_prompts_have_specialized_decision_fields():
    prompt_dir = Path(__file__).resolve().parents[1] / "prompts"

    business_model = (prompt_dir / "business_model.md").read_text(encoding="utf-8")
    assert "主营业务与产品画像" in business_model
    assert "main_business" in business_model
    assert "main_products" in business_model
    assert "revenue_mix_available" in business_model
    assert "industry_chain_position" in business_model

    financial = (prompt_dir / "financial_health.md").read_text(encoding="utf-8")
    assert "roe_driver" in financial
    assert "cashflow_quality" in financial
    assert "balance_sheet_red_flag" in financial

    growth = (prompt_dir / "growth_quality.md").read_text(encoding="utf-8")
    assert "growth_quality_rating" in growth
    assert "forecast_status" in growth
    assert "不得把过去 CAGR 自动外推为未来增速" in growth

    valuation = (prompt_dir / "valuation.md").read_text(encoding="utf-8")
    assert "valuation_status" in valuation
    assert "fair_value_available" in valuation
    assert "margin_of_safety_available" in valuation
    assert "implied_growth_available" in valuation
    assert "implied_growth_verdict" in valuation
    assert "implied_growth_scenarios" in valuation
    assert "参考性 DCF" in valuation
    assert "DCF 法（参考性情景）" in valuation
    assert "折现率情景为 8%/10%/12%" in valuation
    assert "终值增长率情景为 1%/2%/3%" in valuation
    assert "终值 PE 情景为 10x/15x/20x" in valuation
    assert "反向 DCF / 隐含增长率" in valuation
    assert "三种价格分别隐含的未来 5 年 EPS/FCF CAGR" in valuation
    assert "当前价（估值用）" in valuation
    assert "没有当前价时" in valuation

    risk = (prompt_dir / "risk.md").read_text(encoding="utf-8")
    assert "kill_switches" in risk
    assert "一票否决条件" in risk

    decision = (prompt_dir / "decision.md").read_text(encoding="utf-8")
    assert "决策硬规则" in decision
    assert "不得给「强烈推荐」" in decision
    assert "建议仓位不得超过 2%" in decision
