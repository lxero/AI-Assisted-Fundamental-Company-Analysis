"""测试 save_markdown 输出文件名含日期后缀 (YYYYMMDD)."""
from __future__ import annotations
import re
from pathlib import Path
from datetime import datetime

from src.io.render import save_markdown


_MIN_RESULTS = {
    "_meta": {
        "generated_at": "2026-06-29 21:35:00",
        "provider": "codex",
        "model": "gpt-5.5",
        "elapsed_sec": 60,
    },
    "decision": {
        "markdown": "## 投资决策\n推荐",
        "meta": {"decision_label": "推荐", "conviction": 4, "fair_value_central": 100},
    },
}


def test_uses_meta_date(tmp_path: Path):
    out = save_markdown(_MIN_RESULTS, "002294 信立泰", tmp_path)
    assert out.name == "002294_信立泰_20260629.md"
    assert out.exists()


def test_falls_back_to_today_when_meta_missing(tmp_path: Path):
    results_no_meta = {"decision": _MIN_RESULTS["decision"]}
    out = save_markdown(results_no_meta, "贵州茅台", tmp_path)
    today = datetime.now().strftime("%Y%m%d")
    assert out.name == f"贵州茅台_{today}.md"
    assert out.exists()


def test_falls_back_to_today_when_generated_at_bad(tmp_path: Path):
    results_bad = {"_meta": {"generated_at": "garbage"}, "decision": _MIN_RESULTS["decision"]}
    out = save_markdown(results_bad, "300558 贝达药业", tmp_path)
    today = datetime.now().strftime("%Y%m%d")
    assert out.name == f"300558_贝达药业_{today}.md"


def test_dated_filename_pattern(tmp_path: Path):
    out = save_markdown(_MIN_RESULTS, "002386 天原股份", tmp_path)
    assert re.fullmatch(r".+_\d{8}\.md", out.name)



def test_obsidian_sync_same_naming(tmp_path: Path, monkeypatch):
    """Obsidian 同步文件名应与 outputs 主报告完全一致 (无时间戳前缀)."""
    obs_dir = tmp_path / "obsidian"
    obs_dir.mkdir()
    monkeypatch.setenv("OBSIDIAN_REPORT_PATH", str(obs_dir))
    out_dir = tmp_path / "outputs"

    save_markdown(_MIN_RESULTS, "002294 信立泰", out_dir)

    expected = "002294_信立泰_20260629.md"
    assert (out_dir / expected).exists()
    assert (obs_dir / expected).exists()
    # 不应有 '<时间戳>_<safe>.md' 旧格式
    assert not list(obs_dir.glob("2026*_*.md"))
