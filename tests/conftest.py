"""pytest 配置: 把项目根加入 sys.path, 让 tests/ 可以 import src.*"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _disable_obsidian_sync(monkeypatch):
    """全局禁用 Obsidian 自动同步, 防止测试污染真 Obsidian 库.

    save_markdown 会读 OBSIDIAN_REPORT_PATH 环境变量, 配置时把报告同步过去.
    单测如需测试同步行为, 自己 monkeypatch.setenv 显式启用.
    """
    monkeypatch.delenv("OBSIDIAN_REPORT_PATH", raising=False)
