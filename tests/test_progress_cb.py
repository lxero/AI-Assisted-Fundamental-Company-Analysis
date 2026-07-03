"""progress_cb 事件序列测试 (mock 所有 LLM 调用)"""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class _MockLLM:
    provider = "mock"
    model = "mock-model"
    base_url = "mock://"
    def __init__(self, *a, **k):
        pass


class _MockSkill:
    name = "mock"
    def __init__(self, llm):
        pass
    def run(self, target, context, upstream):
        return {"target": target, "markdown": "## mock", "meta": {}, "_mock": True}


def test_progress_cb_full_event_sequence():
    from src.orchestrator import workflow

    # 替换 SKILL_GRAPH 中所有 skill 类为 mock
    orig = dict(workflow.SKILL_GRAPH)
    new = {}
    for name, (cls, deps) in orig.items():
        Mock = type(f"Mock_{name}", (_MockSkill,), {"name": name})
        new[name] = (Mock, deps)

    events = []
    def cb(ev):
        events.append(ev["event"])

    try:
        workflow.SKILL_GRAPH = new
        with patch.object(workflow, "LLMClient", _MockLLM):
            res = workflow.run_pipeline(
                "测试标的", context="ctx", model="x", max_workers=4, progress_cb=cb,
            )
    finally:
        workflow.SKILL_GRAPH = orig

    # 至少要有 plan / wave_start / skill_done / wave_done / done 事件
    assert "plan" in events
    assert "wave_start" in events
    assert "skill_done" in events
    assert "wave_done" in events
    assert "done" in events
    # 结果至少有 13 个 skill + _meta
    assert "_meta" in res
    skill_keys = [k for k in res.keys() if not k.startswith("_")]
    assert len(skill_keys) == 13
