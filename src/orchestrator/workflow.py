"""Parallel orchestrator: DAG with topological waves, threads per wave."""
from __future__ import annotations
import json, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from rich.console import Console
from rich.panel import Panel

from src.llm.client import LLMClient
from src.skills.all_skills import (
    CausalSkill, SupplyDemandSkill, CompetitiveSkill, BusinessModelSkill,
    CustomerSkill, CycleSkill, ValuationSkill, RiskSkill, DecisionSkill,
    FinancialHealthSkill, ManagementSkill, GrowthQualitySkill, PeerComparisonSkill,
)

ROOT = Path(__file__).resolve().parents[2]
OUTPUTS = ROOT / "outputs"
OUTPUTS.mkdir(exist_ok=True)

console = Console()

# (skill_class, deps). Re-organized to maximize parallelism.
# Independent skills are placed in the same wave.
SKILL_GRAPH: dict[str, tuple[type, list[str]]] = {
    "causal":           (CausalSkill,           []),
    "cycle":            (CycleSkill,            []),
    "management":       (ManagementSkill,       []),
    "supply_demand":    (SupplyDemandSkill,     ["causal", "cycle"]),
    "competitive":      (CompetitiveSkill,      ["causal", "cycle"]),
    "customer":         (CustomerSkill,         ["causal", "cycle"]),
    "business_model":   (BusinessModelSkill,    ["competitive", "customer"]),
    "growth_quality":   (GrowthQualitySkill,    ["business_model"]),
    "financial_health": (FinancialHealthSkill,  ["business_model"]),
    "peer_comparison":  (PeerComparisonSkill,   ["business_model", "financial_health"]),
    "valuation":        (ValuationSkill,        ["supply_demand", "cycle", "financial_health", "peer_comparison"]),
    "risk":             (RiskSkill,             ["business_model","financial_health","competitive","valuation","management"]),
    "decision":         (DecisionSkill,         ["causal","business_model","financial_health","growth_quality","valuation","peer_comparison","risk","management"]),
}


def build_waves(graph: dict) -> list[list[str]]:
    """Topological sort -> waves of names that can run in parallel."""
    waves: list[list[str]] = []
    remaining = dict(graph)
    done: set[str] = set()
    while remaining:
        ready = [name for name, (_, deps) in remaining.items() if all(d in done for d in deps)]
        if not ready:
            raise RuntimeError(f"Cycle in graph; remaining: {list(remaining)}")
        waves.append(ready)
        for name in ready:
            done.add(name)
            del remaining[name]
    return waves


def run_pipeline(target: str, context: str = "", model: str | None = None, max_workers: int = 4, progress_cb=None, provider: str | None = None, pause_flag=None, initial_results: dict | None = None) -> dict[str, Any]:
    llm = LLMClient(model=model, provider=provider)
    # 支持从已完成的 skill 结果恢复 (resume): initial_results 里的 skill 会被跳过
    results: dict[str, Any] = dict(initial_results) if initial_results else {}
    _done_names = {k for k in results.keys() if not k.startswith("_")}
    waves = build_waves(SKILL_GRAPH)

    console.print(Panel.fit(f"[bold]执行计划[/]: 共 {len(waves)} 个 wave\n" +
                            "\n".join(f"  Wave {i+1}: {w}" for i, w in enumerate(waves))))
    if progress_cb:
        progress_cb({"event": "plan", "waves": waves, "total_waves": len(waves)})

    overall_start = time.time()
    _paused = False
    for wi, wave in enumerate(waves, 1):
        remaining_wave = [n for n in wave if n not in _done_names]
        if not remaining_wave:
            if progress_cb:
                progress_cb({"event": "wave_resumed", "wave_index": wi, "wave": wave})
            continue
        if pause_flag is not None and pause_flag.is_set():
            console.print(f"[yellow]>>> 收到暂停信号, 在 wave {wi} 前停止[/]")
            _paused = True
            if progress_cb:
                progress_cb({"event": "paused", "next_wave_index": wi, "completed_skills": sorted(_done_names)})
            break
        console.print(f"\n[bold cyan]>>> Wave {wi}/{len(waves)}[/] 并行运行: {remaining_wave}")
        wave_start = time.time()
        if progress_cb:
            progress_cb({"event": "wave_start", "wave_index": wi, "wave": remaining_wave})

        def _run_one(name: str):
            cls, deps = SKILL_GRAPH[name]
            skill = cls(llm)
            upstream = {d: results[d] for d in deps if d in results}
            t0 = time.time()
            try:
                out = skill.run(target=target, context=context, upstream=upstream)
                dt = time.time() - t0
                return name, out, dt, None
            except Exception as e:
                return name, {"error": str(e)}, time.time() - t0, e

        with ThreadPoolExecutor(max_workers=min(max_workers, len(remaining_wave))) as pool:
            futures = {pool.submit(_run_one, name): name for name in remaining_wave}
            for fut in as_completed(futures):
                name, out, dt, err = fut.result()
                results[name] = out
                verr = out.get("_warnings") if isinstance(out, dict) else None
                if err:
                    console.print(f"  [red]X[/] {name} failed in {dt:.1f}s: {err}")
                    if progress_cb:
                        progress_cb({"event": "skill_failed", "name": name, "elapsed": dt, "error": str(err)})
                else:
                    tag = f"[yellow](结构告警 {len(verr)})[/]" if verr else "[green]ok[/]"
                    console.print(f"  [green]√[/] {name} done in {dt:.1f}s {tag}")
                    if progress_cb:
                        progress_cb({"event": "skill_done", "name": name, "elapsed": dt, "warnings": verr})

        _done_names |= set(remaining_wave)
        wave_dt = time.time() - wave_start
        console.print(f"  Wave {wi} 用时 {wave_dt:.1f}s")
        if progress_cb:
            progress_cb({"event": "wave_done", "wave_index": wi, "elapsed": wave_dt})

    total = time.time() - overall_start
    if _paused:
        console.print(f"\n[bold yellow]被暂停, 已完成 {len(_done_names)} skill, 耗时 {total:.1f}s[/]")
        results["_paused"] = True
        results["_completed_skills"] = sorted(_done_names)
        if progress_cb:
            progress_cb({"event": "paused_done", "total_elapsed": total, "completed_skills": sorted(_done_names)})
        results["_meta"] = {
            "provider": llm.provider,
            "model": llm.model,
            "base_url": llm.base_url,
            "elapsed_sec": round(total, 1),
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "target": target,
            "paused": True,
        }
        return results
    console.print(f"\n[bold]总耗时: {total:.1f}s ({total/60:.1f} min)[/]")
    if progress_cb:
        progress_cb({"event": "done", "total_elapsed": total})

    # 记录本次运行的元信息（provider / model / 耗时 / 时间戳），写入 results
    results["_meta"] = {
        "provider": llm.provider,
        "model": llm.model,
        "base_url": llm.base_url,
        "elapsed_sec": round(total, 1),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target": target,
    }

    ts = time.strftime("%Y%m%d_%H%M%S")
    safe = "".join(c for c in target if c.isalnum() or c in "-_")[:40] or "target"
    out_path = OUTPUTS / f"{safe}_{ts}.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold]已保存完整结果[/]: {out_path}")
    return results