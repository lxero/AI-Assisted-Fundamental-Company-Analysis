"""Parallel orchestrator: DAG with topological waves, threads per wave."""
from __future__ import annotations
import hashlib
import json, time
import subprocess
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from rich.console import Console
from rich.panel import Panel

from src.llm.client import LLMClient
from src.skills.all_skills import (
    CausalSkill, SupplyDemandSkill, CompetitiveSkill, BusinessModelSkill,
    CustomerSkill, CycleSkill, ValuationSkill, RiskSkill, DecisionSkill,
    FinancialHealthSkill, ManagementSkill, GrowthQualitySkill,
)

ROOT = Path(__file__).resolve().parents[2]
_report_dir = os.getenv("REPORT_OUTPUT_DIR", "").strip()
OUTPUTS = Path(_report_dir) if _report_dir else ROOT / "outputs"
OUTPUTS.mkdir(parents=True, exist_ok=True)

console = Console()

# (skill_class, deps). Re-organized to maximize parallelism.
# causal 采用“方案 B”: 不再作为前置初始假设, 而是在商业模式/供需/竞争/客户/财务
# 等模块完成后合成关键因果图谱, 再供 valuation/risk/decision 使用。
SKILL_GRAPH: dict[str, tuple[type, list[str]]] = {
    "cycle":            (CycleSkill,            []),
    "management":       (ManagementSkill,       []),
    # growth_quality / financial_health 只读 context 里的财务数据表
    # (关键财务指标 / 财务体检 / 成长性), 不依赖 business_model 的叙事结论,
    # 因此解耦后提前到 Wave 1 并行。
    "growth_quality":   (GrowthQualitySkill,    []),
    "financial_health": (FinancialHealthSkill,  []),
    "supply_demand":    (SupplyDemandSkill,     ["cycle"]),
    "competitive":      (CompetitiveSkill,      ["cycle"]),
    "customer":         (CustomerSkill,         ["cycle"]),
    "business_model":   (BusinessModelSkill,    ["supply_demand", "competitive", "customer"]),
    "causal":           (CausalSkill,           ["cycle", "supply_demand", "competitive", "customer", "business_model", "growth_quality", "financial_health", "management"]),
    "valuation":        (ValuationSkill,        ["causal", "supply_demand", "cycle", "growth_quality", "financial_health"]),
    "risk":             (RiskSkill,             ["causal", "business_model","growth_quality","financial_health","competitive","valuation","management"]),
    "decision":         (DecisionSkill,         ["causal","cycle","supply_demand","competitive","customer","business_model","financial_health","growth_quality","valuation","risk","management"]),
}

# 若这些关键上游失败, 下游继续生成结论容易造成误导, 因此跳过并标记低置信度。
CRITICAL_DEPENDENCIES: dict[str, list[str]] = {
    "valuation": ["financial_health"],
    "risk": ["valuation"],
    "decision": ["valuation", "risk"],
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


def _is_failed_result(result: Any) -> bool:
    return isinstance(result, dict) and bool(result.get("error") or result.get("_skipped"))


def _dependency_issues(results: dict[str, Any], deps: list[str]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for dep in deps:
        value = results.get(dep)
        if not _is_failed_result(value):
            continue
        reason = ""
        if isinstance(value, dict):
            reason = str(value.get("error") or value.get("reason") or value.get("verdict") or "上游未成功")
        issues.append({"skill": dep, "reason": reason})
    return issues


def _skipped_result(name: str, blocked_by: list[dict[str, str]]) -> dict[str, Any]:
    reasons = "、".join(f"{item['skill']}({item['reason']})" for item in blocked_by)
    return {
        "skill": name,
        "markdown": (
            f"## {name}\n\n"
            f"> 该模块已跳过: 关键上游模块未成功完成, 暂不生成高风险结论。\n\n"
            f"- 阻塞上游: {reasons or '未知'}\n"
            f"- 建议: 修复上游失败后重新运行, 或补充人工数据后再分析。\n"
        ),
        "meta": {
            "confidence": "low",
            "verdict": "关键上游失败, 本模块跳过",
            "dependency_status": "blocked",
            "blocked_by": [item["skill"] for item in blocked_by],
        },
        "raw": "",
        "_warnings": ["关键上游失败, 已跳过本模块"],
        "_skipped": True,
        "blocked_by": blocked_by,
    }


def _git_commit() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception:
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _prompt_versions() -> dict[str, dict[str, Any]]:
    versions: dict[str, dict[str, Any]] = {}
    prompts_dir = ROOT / "prompts"
    for name, (cls, _) in SKILL_GRAPH.items():
        prompt_file = getattr(cls, "prompt_file", "")
        prompt_path = prompts_dir / prompt_file if prompt_file else None
        if not prompt_path or not prompt_path.exists():
            versions[name] = {"file": prompt_file, "sha256": "", "chars": 0}
            continue
        text = prompt_path.read_text(encoding="utf-8")
        versions[name] = {
            "file": prompt_file,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
            "chars": len(text),
        }
    return versions


def _build_run_meta(llm: LLMClient, target: str, context: str, total: float, *, paused: bool, run_metadata: dict[str, Any] | None) -> dict[str, Any]:
    meta = {
        "provider": llm.provider,
        "model": llm.model,
        "base_url": llm.base_url,
        "elapsed_sec": round(total, 1),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target": target,
        "input": {
            "context_chars": len(context or ""),
            "context_sha256": hashlib.sha256((context or "").encode("utf-8")).hexdigest(),
        },
        "prompts": _prompt_versions(),
        "workflow": {
            "git_commit": _git_commit(),
            "waves": build_waves(SKILL_GRAPH),
            "critical_dependencies": CRITICAL_DEPENDENCIES,
        },
    }
    if paused:
        meta["paused"] = True
    if run_metadata:
        meta["data_sources"] = run_metadata
    return meta


def run_pipeline(target: str, context: str = "", model: str | None = None, max_workers: int = 4, progress_cb=None, provider: str | None = None, pause_flag=None, initial_results: dict | None = None, run_metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    llm = LLMClient(model=model, provider=provider)

    # 网络搜索增强: 补充主营业务/产品信息 (仅首次运行, resume 时跳过)
    if not initial_results:
        try:
            from src.data.web_enrich import enrich_with_web_search
            search_text = enrich_with_web_search(target, context)
            if search_text:
                context = (context + "\n\n" + search_text) if context else search_text
                console.print(f"[dim][数据] 网络搜索增强已附加 ({len(search_text)} 字符)[/]")
        except Exception as e:
            console.print(f"[dim][数据] 网络搜索增强失败 (已跳过): {e}[/]")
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
                if progress_cb:
                    progress_cb({"event": "skill_start", "name": name, "wave_index": wi})
                issues = _dependency_issues(results, deps)
                critical = [item for item in issues if item["skill"] in CRITICAL_DEPENDENCIES.get(name, [])]
                if critical:
                    return name, _skipped_result(name, critical), time.time() - t0, None
                out = skill.run(target=target, context=context, upstream=upstream)
                if issues and isinstance(out, dict):
                    out["_upstream_issues"] = issues
                    warns = list(out.get("_warnings") or [])
                    warns.append("部分上游模块未成功, 本模块结论需降级参考")
                    out["_warnings"] = warns
                    meta = out.get("meta")
                    if isinstance(meta, dict):
                        meta["dependency_status"] = "degraded"
                        meta["upstream_issues"] = issues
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
                elif isinstance(out, dict) and out.get("_skipped"):
                    console.print(f"  [yellow]-[/] {name} skipped in {dt:.1f}s: critical upstream failed")
                    if progress_cb:
                        progress_cb({"event": "skill_skipped", "name": name, "elapsed": dt, "blocked_by": out.get("blocked_by", [])})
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
        results["_meta"] = _build_run_meta(llm, target, context, total, paused=True, run_metadata=run_metadata)
        return results
    console.print(f"\n[bold]总耗时: {total:.1f}s ({total/60:.1f} min)[/]")
    if progress_cb:
        progress_cb({"event": "done", "total_elapsed": total})

    # 记录本次运行的元信息（provider / model / 耗时 / 时间戳），写入 results
    results["_meta"] = _build_run_meta(llm, target, context, total, paused=False, run_metadata=run_metadata)

    ts = time.strftime("%Y%m%d_%H%M%S")
    safe = "".join(c for c in target if c.isalnum() or c in "-_")[:40] or "target"
    out_path = OUTPUTS / f"{safe}_{ts}.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold]已保存完整结果[/]: {out_path}")
    return results
