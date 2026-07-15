from __future__ import annotations

from src.skills.all_skills import CausalSkill, ValuationSkill
from src.skills.base import Skill


def test_causal_uses_longer_upstream_summary():
    assert Skill.upstream_lead_chars == 280
    assert ValuationSkill.upstream_lead_chars == 280
    assert CausalSkill.upstream_lead_chars == 520


def test_skill_run_passes_custom_upstream_lead_chars(monkeypatch):
    class DummyLLM:
        def complete_text(self, system, user):
            return (
                "## 因果分析\n\n"
                "### 1. 核心结论\n"
                "正文足够长。" * 80
                + "\n\n### 2. 主要因果链\n正文\n"
                + "\n### 3. 上游一致性与冲突\n正文\n"
                + "\n### 4. 证据与置信度\n正文\n"
                + "\n<!-- meta\nconfidence: 0.8\nverdict: 正向驱动占优\n-->"
            )

    captured: dict[str, int] = {}

    def fake_format_upstream(upstream, lead_chars=280):
        captured["lead_chars"] = lead_chars
        return "upstream summary"

    monkeypatch.setattr("src.skills.base._format_upstream", fake_format_upstream)

    skill = CausalSkill(DummyLLM())
    skill.run("测试公司", context="", upstream={"business_model": {"markdown": "## 上游", "meta": {}}})

    assert captured["lead_chars"] == 520
