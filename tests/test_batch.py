"""batch + cross_report 组件单测. 不真调 LLM/AkShare, 只测数据流."""
from __future__ import annotations

from pathlib import Path

import pytest

from src.batch import (
    TargetSpec, BatchItemResult,
    parse_target_line, parse_targets_from_strings,
    run_batch,
)


def test_parse_target_line_variants():
    assert parse_target_line("002648 卫星化学") == TargetSpec(code="002648", name="卫星化学")
    assert parse_target_line("卫星化学(002648)") == TargetSpec(code="002648", name="卫星化学")
    assert parse_target_line("002648") == TargetSpec(code="002648", name="")
    assert parse_target_line("卫星化学") == TargetSpec(code="", name="卫星化学")
    assert parse_target_line("# 注释") is None
    assert parse_target_line("") is None
    assert parse_target_line("   ") is None
    assert parse_target_line("600519, 贵州茅台") == TargetSpec(code="600519", name="贵州茅台")


def test_target_spec_display():
    assert TargetSpec(code="002648", name="卫星化学").display == "002648 卫星化学"
    assert TargetSpec(code="600519", name="").display == "600519"
    assert TargetSpec(code="", name="贵州茅台").display == "贵州茅台"


def test_batch_accepts_more_than_ten_targets(tmp_path, monkeypatch):
    targets = [f"00000{i} 测试{i}" for i in range(11)]
    monkeypatch.setattr(
        "src.batch.run_single_target",
        lambda spec, **kwargs: BatchItemResult(spec=spec, ok=True),
    )

    result = run_batch(targets, outputs_dir=tmp_path, verbose=False)

    assert len(result["successes"]) == 11


def test_batch_empty(tmp_path):
    with pytest.raises(ValueError, match="为空"):
        run_batch([], outputs_dir=tmp_path, verbose=False)


def test_batch_all_failure(tmp_path, monkeypatch):
    """全失败: 即使勾选 cross_report=True, 也不生成对比."""
    def _fake_pipe(**kwargs):
        raise RuntimeError("fake pipeline failure")
    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))
    result = run_batch(
        ["002648 卫星化学", "300558 贝达药业"],
        outputs_dir=tmp_path, verbose=False,
        cross_report=True,
    )
    assert len(result["successes"]) == 0
    assert len(result["failures"]) == 2
    assert result["cross_md_path"] is None


def test_batch_partial_failure_no_cross(tmp_path, monkeypatch):
    """勾选对比但只 1 家成功: 仍不生成对比报告."""
    counter = {"n": 0}
    def _fake_pipe(**kwargs):
        counter["n"] += 1
        if counter["n"] == 1:
            return {
                "_meta": {"generated_at": "2026-07-01 15:00:00"},
                "decision": {"markdown": "## 决策", "meta": {"rating": "推荐", "verdict": "看好", "confidence": "4/5"}},
                "valuation": {"markdown": "## 估值", "meta": {"verdict": "合理"}},
                "financial_health": {"markdown": "## 财务", "meta": {"verdict": "健康"}},
                "business_model": {"markdown": "## BM", "meta": {"verdict": "强"}},
                "risk": {"meta": {"key_numbers": {"风险数量": 3}}},
            }
        raise RuntimeError("second fails")
    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))
    result = run_batch(
        ["002648 卫星化学", "300558 贝达药业"],
        outputs_dir=tmp_path, verbose=False,
        cross_report=True,
    )
    assert len(result["successes"]) == 1
    assert len(result["failures"]) == 1
    assert result["cross_md_path"] is None
    md_files = list(tmp_path.glob("*.md"))
    assert len(md_files) == 1


def test_batch_success_generates_cross_report(tmp_path, monkeypatch):
    def _fake_pipe(**kwargs):
        return {
            "_meta": {"provider": "xfyun", "model": "xopglm51", "generated_at": "2026-07-01 15:00:00"},
            "decision": {"markdown": "## 决策", "meta": {"rating": "推荐", "verdict": "看好", "confidence": "4/5"}},
            "valuation": {"markdown": "## 估值", "meta": {"verdict": "合理", "key_numbers": {"合理价值(中)": "50 元"}}},
            "financial_health": {"markdown": "## 财务", "meta": {"verdict": "健康", "key_numbers": {"ROE": "18%"}}},
            "business_model": {"markdown": "## BM", "meta": {"verdict": "强"}},
            "risk": {"meta": {"key_numbers": {"风险数量": 3}}},
        }
    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))
    monkeypatch.setattr(
        "src.cross_report._build_llm_comparison",
        lambda successes, industry, provider=None, model=None: "### 商业模式对比\n(mock 输出)\n",
    )
    result = run_batch(
        ["002648 卫星化学", "300558 贝达药业"],
        industry="新能源材料",
        outputs_dir=tmp_path, verbose=False,
        cross_report=True,
    )
    assert len(result["successes"]) == 2
    assert result["cross_md_path"] is not None
    text = result["cross_md_path"].read_text(encoding="utf-8")
    assert "新能源材料" in text
    assert "002648" in text
    assert "300558" in text
    assert "横向对比" in result["cross_md_path"].name


def test_batch_industry_optional(tmp_path, monkeypatch):
    def _fake_pipe(**kwargs):
        return {"decision": {"meta": {"rating": "观察", "verdict": "中性"}}}
    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))
    monkeypatch.setattr(
        "src.cross_report._build_llm_comparison",
        lambda *a, **kw: "### 对比\n",
    )
    result = run_batch(
        ["002648 卫星化学", "300558 贝达药业"],
        outputs_dir=tmp_path, verbose=False,
        cross_report=True,
    )
    assert result["cross_md_path"] is not None
    assert "多标的" in result["cross_md_path"].name


def test_batch_default_no_cross_report(tmp_path, monkeypatch):
    """默认 (未指定 cross_report), 即使全部成功也不生成对比报告."""
    def _fake_pipe(**kwargs):
        return {"decision": {"meta": {"rating": "推荐"}}}
    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))
    result = run_batch(
        ["002648 卫星化学", "300558 贝达药业"],
        outputs_dir=tmp_path, verbose=False,
    )
    assert len(result["successes"]) == 2
    assert result["cross_md_path"] is None


def test_batch_skill_progress_cb_forwarded(tmp_path, monkeypatch):
    """batch 应该把 skill 级事件 (plan/skill_done/...) 转发给 progress_cb, 并带 _target_display 标签."""
    # 捕获 run_pipeline 收到的 progress_cb, 手动调用它模拟 skill 事件
    captured_cbs = []
    def _fake_pipe(**kwargs):
        cb = kwargs.get("progress_cb")
        if cb is not None:
            captured_cbs.append(cb)
            cb({"event": "plan", "waves": [["causal"]], "total_waves": 1})
            cb({"event": "skill_done", "name": "causal", "elapsed": 1.0})
            cb({"event": "done", "total_elapsed": 1.0})
        return {"decision": {"meta": {"rating": "推荐"}}}
    monkeypatch.setattr("src.batch.run_pipeline", _fake_pipe)
    monkeypatch.setattr("src.batch.load_target_context", lambda **kw: ("", False))

    received = []
    def _my_cb(ev):
        received.append(ev)

    from src.batch import run_batch
    result = run_batch(
        ["002648 卫星化学", "300558 贝达药业"],
        outputs_dir=tmp_path, verbose=False, progress_cb=_my_cb,
    )
    assert len(result["successes"]) == 2
    # run_pipeline 被调用 2 次, 每次都传了 cb
    assert len(captured_cbs) == 2
    # progress_cb 收到的事件里应该有 skill_done, 而且带 _target_display
    skill_events = [e for e in received if e.get("event") == "skill_done"]
    assert len(skill_events) >= 2  # 两只标的各一次 skill_done
    assert all("_target_display" in e for e in skill_events)
    displays = {e["_target_display"] for e in skill_events}
    assert "002648 卫星化学" in displays
    assert "300558 贝达药业" in displays
