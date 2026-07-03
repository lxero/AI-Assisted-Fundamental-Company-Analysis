"""Connectivity test: call the Codex provider on a tiny prompt."""
import sys, os, json
sys.path.insert(0, ".")
from src.llm.client import LLMClient
from src.skills.all_skills import CausalSkill

llm = LLMClient()
print(f"Model     = {llm.model}")
print(f"Base URL  = {llm.base_url}")
print(f"API Key   = {llm.api_key[:8]}***{llm.api_key[-4:]}")
print(f"Effort    = {llm.reasoning_effort}")
print()

print(">>> Single round-trip ping (causal skill, minimal prompt)")
skill = CausalSkill(llm)
out = skill.run(
    target="贵州茅台",
    context="2024年营收约1740亿元;高端白酒龙头;一批价回落到2200-2400区间。",
    upstream={},
)
print(">>> Got JSON:")
print(json.dumps(out, ensure_ascii=False, indent=2)[:1500])
print("...")
print(f"\nKeys: {list(out.keys())}")
print(f"Drivers count: {len(out.get('drivers', []))}")
print(f"Confidence: {out.get('confidence')}")
