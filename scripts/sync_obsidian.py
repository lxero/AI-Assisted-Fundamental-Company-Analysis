"""执行 outputs/ -> Obsidian 库同步: 先删 Obsidian 库现有 .md, 再复制新报告."""
from __future__ import annotations
import re, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OBSIDIAN = Path(r"C:\Users\lxerocc\Documents\Obsidian Vault\公司研究报告")

TS = re.compile(r"^(.+?)_(\d{8})_(\d{6})$")


def main():
    if not OBSIDIAN.exists():
        print(f"Obsidian 目录不存在: {OBSIDIAN}")
        return 1

    # 安全检查: 只允许在预期路径下操作
    expected = Path(r"C:\Users\lxerocc\Documents\Obsidian Vault\公司研究报告")
    if OBSIDIAN.resolve() != expected.resolve():
        print(f"[安全] 拒绝在非预期路径下操作: {OBSIDIAN}")
        return 2

    # 1) 删除现有 .md
    old_files = sorted(OBSIDIAN.glob("*.md"))
    print(f"步骤 1: 删除 Obsidian 库现有 {len(old_files)} 份 .md")
    for p in old_files:
        try:
            p.unlink()
            print(f"  删除  {p.name}")
        except Exception as e:
            print(f"  失败  {p.name}: {e}")

    # 2) 扫 outputs/ 并复制 (按 target 去重, 取最新 ts)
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

    print()
    print(f"步骤 2: 从 outputs/ 复制 {len(by_target)} 份新报告到 Obsidian")
    ok, fail = 0, 0
    for target, (ts, _jp) in sorted(by_target.items()):
        target_disp = _norm(target)
        # outputs 主报告命名为 '<safe> <YYYYMMDD>.md' (ts 前 8 位即日期); 找不到时回退老命名 '<safe>.md'
        _date = ts[:8] if ts and len(ts) >= 8 and ts[:8].isdigit() else ""
        cand = []
        if _date:
            # 新命名 (下划线分隔, 优先) + 老命名 (空格, 兼容回退)
            cand.append(OUTPUTS / f"{safe(target_disp)}_{_date}.md")
            cand.append(OUTPUTS / f"{safe(target)}_{_date}.md")
            cand.append(OUTPUTS / f"{safe(target_disp)} {_date}.md")
            cand.append(OUTPUTS / f"{safe(target)} {_date}.md")
        cand.append(OUTPUTS / f"{safe(target_disp)}.md")
        cand.append(OUTPUTS / f"{safe(target)}.md")
        md_path = next((c for c in cand if c.exists()), cand[0])
        if not md_path.exists():
            print(f"  跳过  {target}: {[c.name for c in cand]} 都不存在")
            fail += 1
            continue
        # 与 outputs 命名对齐: '<safe>_<YYYYMMDD>.md'; 无日期则回退到无日期版本
        new_name = f"{safe(target_disp)}_{_date}.md" if _date else f"{safe(target_disp)}.md"
        dst = OBSIDIAN / new_name
        try:
            shutil.copy2(md_path, dst)
            print(f"  复制  {md_path.name}  ->  {new_name}")
            ok += 1
        except Exception as e:
            print(f"  失败  {md_path.name}: {e}")
            fail += 1

    print()
    print(f"完成: 成功 {ok} 份, 失败 {fail} 份")
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
