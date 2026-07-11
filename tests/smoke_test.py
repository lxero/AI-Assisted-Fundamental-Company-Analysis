"""Manual smoke script for loading current Markdown skill prompts.

This file is not collected by pytest by default (pytest.ini only collects test_*.py).
Run manually with:
    python tests/smoke_test.py
"""
import sys

sys.path.insert(0, ".")

from src.skills.all_skills import (  # noqa: E402
    BusinessModelSkill,
    CausalSkill,
    CompetitiveSkill,
    CustomerSkill,
    CycleSkill,
    DecisionSkill,
    FinancialHealthSkill,
    GrowthQualitySkill,
    ManagementSkill,
    PeerComparisonSkill,
    RiskSkill,
    SupplyDemandSkill,
    ValuationSkill,
)


class DummyLLM:
    pass


CLASSES = [
    CausalSkill,
    CycleSkill,
    ManagementSkill,
    GrowthQualitySkill,
    FinancialHealthSkill,
    SupplyDemandSkill,
    CompetitiveSkill,
    CustomerSkill,
    BusinessModelSkill,
    PeerComparisonSkill,
    ValuationSkill,
    RiskSkill,
    DecisionSkill,
]


for cls in CLASSES:
    skill = cls(DummyLLM())
    assert skill.prompt_tpl, cls.__name__
    rendered = skill.prompt_tpl.format(target="测试", context="ctx", upstream="上游摘要")
    assert "测试" in rendered, "target placeholder failed: " + cls.__name__
    assert "ctx" in rendered, "context placeholder failed: " + cls.__name__
    assert "上游摘要" in rendered, "upstream placeholder failed: " + cls.__name__
    assert "Markdown" in rendered or "meta" in rendered, "current prompt contract missing: " + cls.__name__
    print(f"  {skill.name:18s} prompt_chars={len(skill.prompt_tpl)}")

print("ALL CURRENT MARKDOWN SKILL PROMPTS LOAD OK")
