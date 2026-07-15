from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from src.io.render import save_markdown
from src.main import compose_target_full, load_target_context
from src.orchestrator.workflow import OUTPUTS, run_pipeline


ProgressCallback = Callable[[dict[str, Any]], None]


@dataclass(slots=True)
class AnalysisRequest:
    target: str
    code: str = ""
    extra_context: str = ""
    provider: str | None = None
    model: str | None = None
    workers: int = 4
    output_dir: Path = OUTPUTS


@dataclass(slots=True)
class AnalysisResult:
    request: AnalysisRequest
    target_full: str
    used_manual: bool
    results: dict[str, Any]
    markdown_path: Path | None


def execute_single_analysis(
    request: AnalysisRequest,
    *,
    progress_cb: ProgressCallback | None = None,
    pause_flag=None,
    initial_results: dict[str, Any] | None = None,
) -> AnalysisResult:
    context_text, used_manual = load_target_context(
        target=request.target,
        code=request.code,
        extra_context=request.extra_context,
        verbose=True,
    )
    target_full = compose_target_full(request.target, request.code)
    results = run_pipeline(
        target=target_full,
        context=context_text,
        model=request.model,
        provider=request.provider,
        max_workers=request.workers,
        progress_cb=progress_cb,
        pause_flag=pause_flag,
        initial_results=initial_results,
    )

    markdown_path: Path | None = None
    if not results.get("_paused"):
        markdown_path = save_markdown(results, target_full, request.output_dir)

    return AnalysisResult(
        request=request,
        target_full=target_full,
        used_manual=used_manual,
        results=results,
        markdown_path=markdown_path,
    )

