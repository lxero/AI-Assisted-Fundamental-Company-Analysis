from __future__ import annotations

import threading
import traceback
from typing import Any

from PySide6.QtCore import QThread, Signal

from .backend import AnalysisRequest, AnalysisResult, execute_single_analysis


class AnalysisThread(QThread):
    log = Signal(str)
    status = Signal(str)
    progress = Signal(int, int)
    wave = Signal(str)
    skill = Signal(str)
    plan_ready = Signal(object)
    wave_state = Signal(int, str)
    skill_state = Signal(str, str, object)
    finished_ok = Signal(object)
    finished_paused = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        request: AnalysisRequest,
        *,
        initial_results: dict[str, Any] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.request = request
        self._initial_results = initial_results
        self._pause_flag = threading.Event()
        self._wave_total = 0
        self._wave_done = 0

    @property
    def pause_flag(self) -> threading.Event:
        return self._pause_flag

    def request_pause(self) -> None:
        self._pause_flag.set()
        self.status.emit("已发送暂停信号，等待当前 wave 完成...")

    def run(self) -> None:  # noqa: D401
        def progress_cb(event: dict[str, Any]) -> None:
            kind = event.get("event", "")
            if kind == "plan":
                self._wave_total = int(event.get("total_waves") or 0)
                self._wave_done = 0
                self.progress.emit(0, max(self._wave_total, 1))
                self.log.emit(f"已生成执行计划，共 {self._wave_total} 个 wave")
                self.plan_ready.emit(
                    {
                        "waves": event.get("waves") or [],
                        "total_waves": self._wave_total,
                        "completed_skills": sorted(
                            k for k in (self._initial_results or {}).keys()
                            if not str(k).startswith("_")
                        ),
                    }
                )
            elif kind == "wave_start":
                idx = int(event.get("wave_index") or 0)
                wave = event.get("wave") or []
                self.wave.emit(f"Wave {idx}/{self._wave_total}")
                self.status.emit(f"正在运行 Wave {idx}/{self._wave_total}")
                self.log.emit(f"开始 Wave {idx}/{self._wave_total}: {', '.join(wave)}")
                self.wave_state.emit(idx, "running")
            elif kind == "skill_start":
                name = event.get("name", "")
                self.skill.emit(name)
                self.skill_state.emit(name, "running", None)
                self.log.emit(f"开始 {name}")
            elif kind == "skill_done":
                name = event.get("name", "")
                elapsed = float(event.get("elapsed") or 0.0)
                self.skill.emit(name)
                self.skill_state.emit(name, "done", elapsed)
                self.log.emit(f"完成 {name}，耗时 {elapsed:.1f}s")
            elif kind == "skill_failed":
                name = event.get("name", "")
                error = event.get("error", "")
                self.skill.emit(name)
                self.skill_state.emit(name, "failed", None)
                self.log.emit(f"失败 {name}: {error}")
            elif kind == "wave_done":
                self._wave_done += 1
                self.progress.emit(self._wave_done, max(self._wave_total, 1))
                self.wave_state.emit(int(event.get("wave_index") or 0), "done")
                self.log.emit(f"Wave {event.get('wave_index')} 完成，耗时 {float(event.get('elapsed') or 0.0):.1f}s")
            elif kind == "paused":
                self.log.emit("收到暂停信号，等待当前 wave 结束后暂停。")
            elif kind == "paused_done":
                completed = len(event.get("completed_skills") or [])
                self.status.emit(f"已暂停，完成 {completed} 个 skill")
                self.log.emit(f"分析已暂停，已完成 {completed} 个 skill")
            elif kind == "done":
                total = float(event.get("total_elapsed") or 0.0)
                self.status.emit(f"分析完成，总耗时 {total:.1f}s")
                self.progress.emit(self._wave_total or 1, self._wave_total or 1)
                self.log.emit(f"分析完成，总耗时 {total:.1f}s")

        try:
            result: AnalysisResult = execute_single_analysis(
                self.request,
                progress_cb=progress_cb,
                pause_flag=self._pause_flag,
                initial_results=self._initial_results,
            )
        except Exception:
            self.failed.emit(traceback.format_exc())
            return

        if result.results.get("_paused"):
            self.finished_paused.emit(result)
        else:
            self.finished_ok.emit(result)
