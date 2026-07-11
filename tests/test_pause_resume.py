"""暂停 + 恢复的单元测试. 不真调 LLM/AkShare."""
from __future__ import annotations

import threading
from pathlib import Path

import pytest


def test_workflow_pause_at_wave_boundary(tmp_path, monkeypatch):
    """pause_flag 在第 1 个 wave 完成后被 set, 应该只跑完第 1 个 wave."""
    from src.orchestrator import workflow as wf

    class _FakeLLM:
        provider = "test"; model = "x"; base_url = "http://mock"
    monkeypatch.setattr("src.orchestrator.workflow.LLMClient", lambda **kw: _FakeLLM())

    _flag = threading.Event()

    def _fake_run(self, target, context, upstream=None):
        return {"markdown": f"## {self.name}", "meta": {"verdict": "ok"}}
    monkeypatch.setattr("src.skills.base.Skill.run", _fake_run, raising=False)

    events = []
    def _cb(ev):
        events.append(ev)
        if ev.get("event") == "wave_done" and ev.get("wave_index") == 1:
            _flag.set()

    results = wf.run_pipeline(
        target="测试", context="", model=None, provider=None,
        max_workers=2, progress_cb=_cb, pause_flag=_flag,
    )

    assert results.get("_paused") is True
    completed = set(results.get("_completed_skills", []))
    assert "cycle" in completed
    assert "management" in completed
    assert "growth_quality" in completed
    assert "financial_health" in completed
    assert "causal" not in completed
    assert "supply_demand" not in completed
    assert "decision" not in completed
    assert any(e.get("event") == "paused" for e in events)


def test_workflow_resume_skips_completed_skills(tmp_path, monkeypatch):
    """initial_results 传入 3 个 skill 已完成, 这 3 个不重跑."""
    from src.orchestrator import workflow as wf

    class _FakeLLM:
        provider = "test"; model = "x"; base_url = "http://mock"
    monkeypatch.setattr("src.orchestrator.workflow.LLMClient", lambda **kw: _FakeLLM())

    ran_skills = []
    def _fake_run(self, target, context, upstream=None):
        ran_skills.append(self.name)
        return {"markdown": f"## {self.name}", "meta": {"verdict": "ok"}}
    monkeypatch.setattr("src.skills.base.Skill.run", _fake_run, raising=False)

    initial = {
        "cycle": {"markdown": "## cycle (from resume)", "meta": {}},
        "management": {"markdown": "## management (from resume)", "meta": {}},
        "growth_quality": {"markdown": "## growth_quality (from resume)", "meta": {}},
        "financial_health": {"markdown": "## financial_health (from resume)", "meta": {}},
    }

    results = wf.run_pipeline(
        target="测试", context="", model=None, provider=None,
        max_workers=2, initial_results=initial,
    )

    assert "cycle" not in ran_skills
    assert "management" not in ran_skills
    assert "growth_quality" not in ran_skills
    assert "financial_health" not in ran_skills
    assert "causal" in ran_skills
    assert "supply_demand" in ran_skills
    assert "decision" in ran_skills
    assert results["cycle"]["markdown"] == "## cycle (from resume)"
    assert results.get("_paused") is not True
    assert "_meta" in results


def test_batch_pause_at_second_target(tmp_path, monkeypatch):
    """跑 3 家, pause_flag 在第 2 家进入时已 set: 第 1 家成功, 第 2 家 partial paused, 第 3 家不启动."""
    _flag = threading.Event()

    def _fake_pipe(**kwargs):
        target = kwargs.get("target", "")
        pflag = kwargs.get("pause_flag")
        if "第二家" in target and pflag is not None and pflag.is_set():
            return {
                "_paused": True,
                "_completed_skills": ["causal", "cycle"],
                "causal": {"markdown": "## causal", "meta": {}},
                "cycle": {"markdown": "## cycle", "meta": {}},
                "_meta": {"paused": True},
            }
        # 正常完成
        return {
            "decision": {"markdown": "## decision", "meta": {"rating": "推荐"}},
            "_meta": {"generated_at": "2026-07-01 12:00:00"},
        }

    def _fake_load_ctx(**kw):
        # 每次调用后, 若还没 set flag 且目前 target 是第 1 家结束时, set flag
        return ("", False)

    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", _fake_load_ctx)

    from src.batch import run_batch

    # 从一开始就 set flag: 第 1 家会正常完成 (pause 检查在 run_pipeline wave 之间;
    # fake_pipe 直接返回, 除非 target 是 "第二家" 才检查 flag)
    _flag.set()
    r1 = run_batch(
        ["600001 第一家", "600002 第二家", "600003 第三家"],
        outputs_dir=tmp_path, verbose=False, pause_flag=_flag,
    )

    assert r1["paused"] is True
    # 第 2 家在 run_pipeline 前 pause_flag 已 set, 未启动, partial 为 None
    assert r1["paused_at_index"] == 2
    assert r1["partial_results"] is None
    assert len(r1["successes"]) == 1
    assert r1["successes"][0].spec.code == "600001"


def test_batch_resume_from_paused_state(tmp_path, monkeypatch):
    """Resume: 从中断点继续, prior_successes 沿用, 中断的公司用 initial_results 恢复."""

    def _fake_pipe(**kwargs):
        target = kwargs.get("target", "")
        initial = kwargs.get("initial_results")
        # 第 2 家 resume: initial 里有 causal/cycle, 跑剩下的
        if "第二家" in target and initial:
            assert "causal" in initial
            return {
                "decision": {"markdown": "## decision", "meta": {"rating": "推荐"}},
                "causal": initial["causal"],
                "cycle": initial["cycle"],
                "_meta": {"generated_at": "2026-07-01 12:00:00"},
            }
        return {
            "decision": {"markdown": "## decision", "meta": {"rating": "观察"}},
            "_meta": {"generated_at": "2026-07-01 12:00:00"},
        }

    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))

    from src.batch import run_batch

    resume_state = {
        "start_index": 2,
        "current_partial_results": {
            "causal": {"markdown": "## causal (resumed)", "meta": {}},
            "cycle": {"markdown": "## cycle (resumed)", "meta": {}},
        },
        "prior_successes": [
            {"code": "600001", "name": "第一家", "ok": True,
             "md_path": None, "elapsed_sec": 100.0, "results": {}},
        ],
        "prior_failures": [],
    }

    r = run_batch(
        ["600001 第一家", "600002 第二家", "600003 第三家"],
        outputs_dir=tmp_path, verbose=False, resume_state=resume_state,
    )

    # 3 家都要在最终结果里 (1 家来自 prior, 2 家从中断点跑完)
    assert r["paused"] is False
    assert len(r["successes"]) == 3
    codes = [s.spec.code for s in r["successes"]]
    assert codes == ["600001", "600002", "600003"]
