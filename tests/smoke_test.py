import sys, json
sys.path.insert(0, ".")
from src.skills.all_skills import (
    CausalSkill, SupplyDemandSkill, CompetitiveSkill, BusinessModelSkill,
    CustomerSkill, CycleSkill, ValuationSkill, RiskSkill, DecisionSkill,
)
from src.llm.client import LLMClient

llm = LLMClient()
print("LLMClient OK, model =", llm.model)

classes = [CausalSkill, SupplyDemandSkill, CompetitiveSkill, BusinessModelSkill,
           CustomerSkill, CycleSkill, ValuationSkill, RiskSkill, DecisionSkill]
for c in classes:
    s = c(llm)
    assert s.schema and s.prompt_tpl, c.__name__
    rendered = s.prompt_tpl.format(target="测试", context="ctx", upstream="{}", schema=json.dumps(s.schema, ensure_ascii=False))
    assert "JSON Schema" in rendered, "placeholder failed: " + c.__name__
    keys = list(s.schema.get("properties", {}).keys())[:5]
    print(f"  {s.name:16s} schema_keys={keys}")
print("ALL SKILLS LOAD OK")
