"""扫描 outputs/ 与 Obsidian 库, 报告将要同步的清单 (干跑, 不动文件)."""
from __future__ import annotations
import os
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OBSIDIAN = Path(os.getenv("OBSIDIAN_REPORT_PATH", "")).expanduser()

TS = re.compile(r"^(.+?)_(\d{8})_(\d{6})$")


def main():
    if not os.getenv("OBSIDIAN_REPORT_PATH", "").strip():
        print("请先设置 OBSIDIAN_REPORT_PATH 后再运行此脚本")
        return 1
    if not OBSIDIAN.exists():
        print(f"Obsidian 目录不存在: {OBSIDIAN}")
        return 1

    by_target: dict[str, tuple[str, Path]] = {}
    for jp in sorted(OUTPUTS.glob("*.json")):
        if "测试标的" in jp.name or "_validation_test" in jp.name or jp.stat().st_size < 5000:
            continue
        m = TS.match(jp.stem)
        if not m:
            continue
        target, ts = m.group(1), f"{m.group(2)}_{m.group(3)}"
        prev = by_target.get(target)
        if prev is None or ts > prev[0]:
            by_target[target] = (ts, jp)

    from src.io.render import _safe_filename as safe
    _CODE_HEAD = re.compile(r"^(\d{4,6})(?=[^\d\s])(.+)$")
    def _norm(t: str) -> str:
        m = _CODE_HEAD.match(t)
        return f"{m.group(1)} {m.group(2)}" if m else t

    print(f"== outputs/ 下要同步的报告 {len(by_target)} 份 ==")
    plan = []
    for target, (ts, jp) in sorted(by_target.items()):
        target_disp = _norm(target)
        _date = ts[:8] if ts and len(ts) >= 8 and ts[:8].isdigit() else ""
        new_name = f"{safe(target_disp)}_{_date}.md" if _date else f"{safe(target_disp)}.md"
        cand = []
        if _date:
            cand.append(OUTPUTS / f"{safe(target_disp)}_{_date}.md")
            cand.append(OUTPUTS / f"{safe(target)}_{_date}.md")
            cand.append(OUTPUTS / f"{safe(target_disp)} {_date}.md")
            cand.append(OUTPUTS / f"{safe(target)} {_date}.md")
        cand.append(OUTPUTS / f"{safe(target_disp)}.md")
        cand.append(OUTPUTS / f"{safe(target)}.md")
        md_path = next((c for c in cand if c.exists()), cand[0])
        plan.append((target, ts, md_path, OBSIDIAN / new_name))
        print(f"  {target:25} ts={ts}  md存在={md_path.exists()}  ->  {new_name}")

    obs_md = sorted(OBSIDIAN.glob("*.md"))
    print()
    print(f"== Obsidian 库里现有 .md ({len(obs_md)} 份, 全部将被删除) ==")
    for p in obs_md:
        print(f"  {p.name}  ({p.stat().st_size} bytes)")

    print()
    print("== 执行计划 (尚未执行) ==")
    print(f"  1) 删除 Obsidian 库里现有 {len(obs_md)} 份 .md")
    print(f"  2) 从 outputs/ 复制 {len(plan)} 份新报告到 Obsidian, 命名为 <目标>_<YYYYMMDD>.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
