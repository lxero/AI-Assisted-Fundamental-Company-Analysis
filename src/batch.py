"""批量分析调度器.

一次输入 N 只标的 (推荐同一行业), 串行调用单公司流水线, 失败自动跳过,
每家跑完立即落盘单独 Markdown 报告, 全部跑完后生成横向对比报告.

CLI 用法:
    python -m src.batch --file targets.txt --industry "新能源材料"
    python -m src.batch --targets "002648 卫星化学" "300558 贝达药业" --industry "医药"
"""
from __future__ import annotations

import argparse
import re
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from src.io.render import save_markdown
from src.main import load_target_context, compose_target_full
from src.orchestrator.workflow import run_pipeline, OUTPUTS

@dataclass
class TargetSpec:
    """单个批量目标的规格."""
    code: str = ""
    name: str = ""
    context: str = ""

    @property
    def display(self) -> str:
        return compose_target_full(self.name, self.code)


@dataclass
class BatchItemResult:
    """批量中单个标的的执行结果."""
    spec: TargetSpec
    ok: bool
    md_path: Optional[Path] = None
    results: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    elapsed_sec: float = 0.0


_CODE_RE = re.compile(r"(?<!\d)(\d{5,6})(?!\d)")


def parse_target_line(line: str) -> Optional[TargetSpec]:
    """解析一行输入. 支持 '002648 卫星化学' / '卫星化学(002648)' / 纯代码 / 纯名字."""
    s = (line or "").strip()
    if not s or s.startswith("#"):
        return None
    cleaned = re.sub(r"[（），、,()]+", " ", s)
    m = _CODE_RE.search(cleaned)
    code = m.group(1) if m else ""
    name_part = _CODE_RE.sub(" ", cleaned).strip()
    name_part = re.sub(r"\s+", " ", name_part).strip()
    return TargetSpec(code=code, name=name_part, context="")


def parse_targets_from_file(path) -> list[TargetSpec]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"targets 文件不存在: {p}")
    specs: list[TargetSpec] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        spec = parse_target_line(line)
        if spec:
            specs.append(spec)
    return specs


def parse_targets_from_strings(items) -> list[TargetSpec]:
    out: list[TargetSpec] = []
    for it in items:
        s = parse_target_line(it)
        if s:
            out.append(s)
    return out


def run_single_target(spec: TargetSpec, *, provider=None, model=None,
                      max_workers: int = 4, outputs_dir: Path = OUTPUTS,
                      verbose: bool = True,
                      skill_progress_cb: Optional[Callable[[dict], None]] = None,
                      pause_flag=None,
                      initial_results: Optional[dict] = None) -> BatchItemResult:
    """跑一只标的完整分析流水线. 内部捕获所有异常, 返回 BatchItemResult."""
    t0 = time.time()
    if verbose:
        print("\n" + "=" * 60)
        print(f"[批量] 开始分析: {spec.display}")
        print(f"{'=' * 60}")
    try:
        loaded_context = load_target_context(
            target=spec.name, code=spec.code, extra_context=spec.context, verbose=verbose,
            return_metadata=True,
        )
        if len(loaded_context) == 3:
            context_text, _, run_metadata = loaded_context
        else:
            context_text, _ = loaded_context
            run_metadata = None
        target_full = spec.display
        results = run_pipeline(
            target=target_full, context=context_text,
            model=model, provider=provider, max_workers=max_workers,
            progress_cb=skill_progress_cb,
            pause_flag=pause_flag,
            initial_results=initial_results,
            run_metadata=run_metadata,
        )
        # 若被暂停, 不落盘 md, 返回 ok=False 但保留 partial results
        if isinstance(results, dict) and results.get("_paused"):
            dt = time.time() - t0
            if verbose:
                print(f"[批量] {spec.display} 暂停 (已完成 {len(results.get('_completed_skills', []))} skill, 用时 {dt:.1f}s)")
            return BatchItemResult(
                spec=spec, ok=False, md_path=None, results=results,
                error="paused", elapsed_sec=dt,
            )
        md_path = save_markdown(results, target_full, outputs_dir)
        dt = time.time() - t0
        if verbose:
            print(f"[批量] {spec.display} 完成: {md_path} (用时 {dt/60:.1f} min)")
        return BatchItemResult(spec=spec, ok=True, md_path=md_path,
                               results=results, elapsed_sec=dt)
    except KeyboardInterrupt:
        raise
    except Exception as e:
        dt = time.time() - t0
        err_msg = f"{type(e).__name__}: {e}"
        if verbose:
            print(f"[批量] {spec.display} 失败 (用时 {dt:.1f}s): {err_msg}")
            traceback.print_exc()
        return BatchItemResult(spec=spec, ok=False, error=err_msg, elapsed_sec=dt)


def _batchitem_from_dict(d: dict) -> BatchItemResult:
    """Resume 时从 session dict 反序列化 BatchItemResult (最小字段)."""
    spec = TargetSpec(
        code=d.get("code", ""), name=d.get("name", ""), context=d.get("context", ""),
    )
    md_val = d.get("md_path")
    md_path = Path(md_val) if md_val else None
    return BatchItemResult(
        spec=spec, ok=bool(d.get("ok", True)),
        md_path=md_path, results=d.get("results") or {},
        error=d.get("error", ""), elapsed_sec=d.get("elapsed_sec", 0.0),
    )


def run_batch(targets, *, industry: str = "", provider=None, model=None,
              max_workers: int = 4, outputs_dir: Path = OUTPUTS,
              progress_cb: Optional[Callable[[dict], None]] = None,
              verbose: bool = True, cross_report: bool = False,
              pause_flag=None,
              resume_state: Optional[dict] = None) -> dict:
    """批量分析入口.

    targets 可以是 list[TargetSpec] / list[dict{code,name,context}] / list[str].
    返回: {successes, failures, cross_md_path, run_dir, elapsed_sec, industry, timestamp}.
    """
    normalized: list[TargetSpec] = []
    for t in targets:
        if isinstance(t, TargetSpec):
            normalized.append(t)
        elif isinstance(t, dict):
            normalized.append(TargetSpec(
                code=t.get("code", ""), name=t.get("name", ""),
                context=t.get("context", ""),
            ))
        elif isinstance(t, str):
            s = parse_target_line(t)
            if s:
                normalized.append(s)
        else:
            raise TypeError(f"targets 元素类型不支持: {type(t)}")

    if not normalized:
        raise ValueError("targets 为空")
    ts = time.strftime("%Y%m%d_%H%M%S")
    total = len(normalized)
    batch_start = time.time()

    if verbose:
        print("\n" + "#" * 60)
        header = f"# 批量分析开始: {total} 只标的"
        if industry:
            header += f" | 行业: {industry}"
        print(header)
        print(f"# 时间戳: {ts}")
        print("#" * 60)
        for i, s in enumerate(normalized, 1):
            print(f"  {i}. {s.display}")

    successes: list[BatchItemResult] = []
    failures: list[BatchItemResult] = []

    # Resume 支持: 若传入 resume_state, 沿用之前的 successes/failures 和上次中断的公司 partial
    _start_idx = 1  # 1-based
    _resume_initial_for_first: Optional[dict] = None
    if resume_state:
        for s_dict in resume_state.get("prior_successes") or []:
            successes.append(_batchitem_from_dict(s_dict))
        for f_dict in resume_state.get("prior_failures") or []:
            failures.append(_batchitem_from_dict(f_dict))
        _start_idx = resume_state.get("start_index", 1)
        _resume_initial_for_first = resume_state.get("current_partial_results")
        if verbose:
            print(f"[批量] Resume 模式: 从第 {_start_idx} 家开始, 已加载 {len(successes)} 家成功 / {len(failures)} 家失败")

    _paused_flag = False
    _partial_of_current: Optional[dict] = None

    for idx, spec in enumerate(normalized, 1):
        if idx < _start_idx:
            continue  # 已完成的公司, 跳过
        # 每家开始前, 检查暂停 (公司粒度; wave 粒度的检查在 run_pipeline 内)
        if pause_flag is not None and pause_flag.is_set() and idx > _start_idx:
            # idx > _start_idx: 当前 target 之外的其他公司才在开头 pause;
            # 当前 target 已由 run_pipeline 完成或暂停,
            # 这里是判断 "下一家还没启动就已收到暂停信号" 的情况
            if verbose:
                print(f"[批量] 收到暂停信号, 第 {idx} 家 ({spec.display}) 尚未启动, 停止.")
            _paused_flag = True
            if progress_cb:
                try:
                    progress_cb({"event": "batch_paused_between", "next_index": idx, "spec": spec})
                except Exception:
                    pass
            break
        if progress_cb:
            try:
                progress_cb({"event": "target_start", "index": idx, "total": total, "spec": spec})
            except Exception:
                pass
        # 为当前 target 构造一个包含 target 信息的 skill_cb, 让 UI 能区分不同公司的 skill 事件
        def _wrap_skill_cb(_spec=spec, _idx=idx, _total=total):
            def _cb(ev):
                if progress_cb:
                    ev2 = dict(ev)
                    ev2["_target_display"] = _spec.display
                    ev2["_target_index"] = _idx
                    ev2["_target_total"] = _total
                    try:
                        progress_cb(ev2)
                    except Exception:
                        pass
            return _cb
        # 当前公司: 若是 resume 场景, initial_results 用 _resume_initial_for_first (只用一次)
        _init_for_this = _resume_initial_for_first
        _resume_initial_for_first = None
        item = run_single_target(
            spec, provider=provider, model=model, max_workers=max_workers,
            outputs_dir=outputs_dir, verbose=verbose,
            skill_progress_cb=_wrap_skill_cb(),
            pause_flag=pause_flag,
            initial_results=_init_for_this,
        )
        # 若该公司被暂停 (item.ok=False, error="paused"), 保存 partial 并终止批量
        if (not item.ok) and item.error == "paused":
            _paused_flag = True
            _partial_of_current = item.results
            if progress_cb:
                try:
                    progress_cb({"event": "batch_paused_mid",
                                 "index": idx, "total": total,
                                 "spec": spec, "partial_skills": item.results.get("_completed_skills", []) if isinstance(item.results, dict) else []})
                except Exception:
                    pass
            # 不把它放进 failures 或 successes; partial 存到返回值供 resume
            break
        (successes if item.ok else failures).append(item)
        if progress_cb:
            try:
                progress_cb({"event": "target_done", "index": idx, "total": total,
                             "spec": spec, "item_result": item})
            except Exception:
                pass

    cross_md_path: Optional[Path] = None
    if cross_report and len(successes) >= 2:
        try:
            from src.cross_report import build_cross_report
            cross_md_path = build_cross_report(
                successes=successes, failures=failures, industry=industry,
                outputs_dir=outputs_dir, timestamp=ts,
                provider=provider, model=model,
            )
            if verbose:
                print(f"\n[批量] 横向对比报告: {cross_md_path}")
        except Exception as e:
            if verbose:
                print(f"[批量] 横向对比报告生成失败: {type(e).__name__}: {e}")
                traceback.print_exc()
    elif cross_report and len(successes) < 2 and verbose:
        print(f"\n[批量] 成功数 {len(successes)} 不足 2 只, 跳过横向对比报告")
    elif not cross_report and verbose:
        print("\n[批量] 未勾选横向对比, 已跳过对比报告 (仅生成单公司报告)")

    elapsed = time.time() - batch_start
    if verbose:
        print("\n" + "#" * 60)
        print(f"# 批量完成: 成功 {len(successes)} / 失败 {len(failures)} / 共 {total}")
        print(f"# 总用时: {elapsed/60:.1f} min")
        print(f"{'#' * 60}")

    return {
        "successes": successes,
        "failures": failures,
        "cross_md_path": cross_md_path,
        "run_dir": outputs_dir,
        "elapsed_sec": elapsed,
        "industry": industry,
        "timestamp": ts,
        "paused": _paused_flag,
        "paused_at_index": (idx if _paused_flag else None),
        "partial_results": _partial_of_current,
        "normalized_specs": normalized,
    }


def _cli():
    ap = argparse.ArgumentParser(description="批量基本面分析: 一次多只标的, 串行执行, 失败跳过, 自动生成横向对比报告")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="targets 文件 (每行一个 '代码 名称', # 开头为注释)")
    group.add_argument("--targets", nargs="+", help="直接传入若干目标, 如 '002648 卫星化学' '300558 贝达药业'")
    ap.add_argument("--industry", default="", help="行业名称 (可空, 空则由 LLM 推断; 用于对比报告文件名)")
    ap.add_argument("--model", default=None, help="覆盖默认模型")
    ap.add_argument("--provider", default=None, help="覆盖默认模型供应商")
    ap.add_argument("--workers", type=int, default=4, help="单公司内 skill 并发数")
    ap.add_argument("--cross", action="store_true", help="额外生成横向对比报告 (默认不生成)")
    args = ap.parse_args()

    if args.file:
        specs = parse_targets_from_file(args.file)
    else:
        specs = parse_targets_from_strings(args.targets)

    if not specs:
        print("未解析到任何有效标的")
        return

    run_batch(
        specs, industry=args.industry, provider=args.provider, model=args.model,
        max_workers=args.workers, cross_report=args.cross,
    )


if __name__ == "__main__":
    _cli()
