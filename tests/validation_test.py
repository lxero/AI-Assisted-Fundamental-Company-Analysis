"""Run just risk + valuation skills with validation, on cached upstream."""
import sys, json, time
sys.path.insert(0, ".")
from pathlib import Path
from src.llm.client import LLMClient
from src.skills.all_skills import ValuationSkill, RiskSkill

# Load previous full run to reuse upstream context, save time
prev = json.loads(Path("outputs/贵州茅台_20260628_134440.json").read_text(encoding="utf-8"))

llm = LLMClient()
print("Model:", llm.model)
print()

# Valuation
print(">>> Running ValuationSkill (with validation+retry)")
t0 = time.time()
v = ValuationSkill(llm)
val = v.run(
    target="贵州茅台",
    context=Path("examples/moutai.txt").read_text(encoding="utf-8"),
    upstream={k: prev[k] for k in ["business_model", "cycle"] if k in prev},
)
print(f"  done in {time.time()-t0:.1f}s, validation_errors={val.get('_validation_errors','none')}")

# Save snapshot
snap = {"valuation": val}
print()
print(">>> Running RiskSkill (with validation+retry)")
t0 = time.time()
r = RiskSkill(llm)
upstream_for_risk = {k: prev[k] for k in
                     ["causal","cycle","supply_demand","competitive","customer","business_model"]
                     if k in prev}
upstream_for_risk["valuation"] = val
risk = r.run(target="贵州茅台",
             context=Path("examples/moutai.txt").read_text(encoding="utf-8"),
             upstream=upstream_for_risk)
print(f"  done in {time.time()-t0:.1f}s, validation_errors={risk.get('_validation_errors','none')}")

snap["risk"] = risk
Path("outputs/_validation_test.json").write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")

# Quick inspection
print()
print("=== Risk[0] probability/impact types ===")
if risk.get("risks"):
    r0 = risk["risks"][0]
    print(f"  probability = {type(r0.get('probability')).__name__}: {r0.get('probability')}")
    print(f"  impact      = {type(r0.get('impact')).__name__}: {r0.get('impact')}")

print()
print("=== Valuation methods ===")
for m in val.get("methods", [])[:3]:
    res = m.get("result", "")
    print(f"  method={m.get('method')} weight={m.get('weight')} result_len={len(str(res))}")