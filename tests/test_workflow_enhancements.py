from __future__ import annotations


def test_dependency_graph_and_wave_structure():
    from src.orchestrator import workflow

    waves = workflow.build_waves(workflow.SKILL_GRAPH)

    # causal 后移为综合因果图谱, Wave 1 保留无需叙事上游的模块；总波次仍为 7。
    assert len(waves) == 7
    assert "causal" not in waves[0]
    assert "financial_health" in waves[0]
    assert "growth_quality" in waves[0]
    assert workflow.SKILL_GRAPH["financial_health"][1] == []
    assert workflow.SKILL_GRAPH["growth_quality"][1] == []
    assert {"business_model", "growth_quality", "financial_health", "management"}.issubset(
        set(workflow.SKILL_GRAPH["causal"][1])
    )
    # business_model 仍依赖三性, valuation/risk/decision 复用综合因果图谱和成长质量
    assert "supply_demand" in workflow.SKILL_GRAPH["business_model"][1]
    assert "growth_quality" in workflow.SKILL_GRAPH["valuation"][1]
    assert "growth_quality" in workflow.SKILL_GRAPH["risk"][1]
    assert {"causal", "supply_demand", "competitive", "customer", "cycle"}.issubset(
        set(workflow.SKILL_GRAPH["decision"][1])
    )


def test_critical_dependency_failure_skips_downstream(tmp_path, monkeypatch):
    from src.orchestrator import workflow

    monkeypatch.setattr(workflow, "OUTPUTS", tmp_path)

    class FakeLLM:
        provider = "test"
        model = "x"
        base_url = "http://mock"

    monkeypatch.setattr("src.orchestrator.workflow.LLMClient", lambda **kw: FakeLLM())

    ran_skills: list[str] = []

    def fake_run(self, target, context, upstream=None):
        ran_skills.append(self.name)
        if self.name == "financial_health":
            raise RuntimeError("financial data unavailable")
        return {
            "skill": self.name,
            "markdown": f"## {self.name}\n\nok",
            "meta": {"verdict": "ok", "confidence": "medium"},
            "_warnings": [],
        }

    monkeypatch.setattr("src.skills.base.Skill.run", fake_run, raising=False)

    events: list[dict] = []
    results = workflow.run_pipeline(
        target="测试",
        context="ctx",
        max_workers=4,
        progress_cb=events.append,
    )

    assert results["financial_health"]["error"] == "financial data unavailable"
    assert results["valuation"]["_skipped"] is True
    assert results["risk"]["_skipped"] is True
    assert results["decision"]["_skipped"] is True
    assert "valuation" not in ran_skills
    assert "risk" not in ran_skills
    assert "decision" not in ran_skills
    assert {e["name"] for e in events if e.get("event") == "skill_skipped"} >= {
        "valuation",
        "risk",
        "decision",
    }


def test_run_meta_contains_traceability(tmp_path, monkeypatch):
    from src.orchestrator import workflow

    monkeypatch.setattr(workflow, "OUTPUTS", tmp_path)

    class FakeLLM:
        provider = "test"
        model = "x"
        base_url = "http://mock"

    monkeypatch.setattr("src.orchestrator.workflow.LLMClient", lambda **kw: FakeLLM())
    monkeypatch.setattr(
        "src.skills.base.Skill.run",
        lambda self, target, context, upstream=None: {
            "skill": self.name,
            "markdown": f"## {self.name}\n\nok",
            "meta": {"verdict": "ok", "confidence": "medium"},
            "_warnings": [],
        },
        raising=False,
    )

    results = workflow.run_pipeline(
        target="测试",
        context="trace context",
        max_workers=4,
        run_metadata={"manual": {"used": False}},
    )

    meta = results["_meta"]
    assert meta["input"]["context_chars"] == len("trace context")
    assert len(meta["input"]["context_sha256"]) == 64
    assert "prompts" in meta
    assert meta["data_sources"]["manual"]["used"] is False
