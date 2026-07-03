"""把旧命名 '<目标>_report.md' 批量改为新命名 '<目标>.md'.

  outputs/:
    '002386天原股份_report.md'   -> '002386 天原股份.md'
    '贵州茅台_report.md'         -> '贵州茅台.md'   (旧目标没代码, 保留原样)
  Obsidian 库:
    '20260628_143529_TCL中环_report.md'      -> '20260628_143529_TCL中环.md'
    '20260629_154903_300760迈瑞医疗_report.md' -> '20260629_154903_300760 迈瑞医疗.md'

策略:
  - 提取目标主体, 若头部是 4-6 位数字 + 其它字符, 在中间插一个空格
  - 加 .md, 拼回原前缀
  - 默认 --dry-run, 加 --apply 才真正改名

用法:
  python scripts/rename_old_to_new.py --dry-run
  python scripts/rename_old_to_new.py --apply
"""
from __future__ import annotations
import argparse, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OBSIDIAN = Path(os.getenv("OBSIDIAN_REPORT_PATH", "")).expanduser()

# 文件名匹配: 可选前缀 (8 位日期_6 位时间_), 目标, _report.md
PAT = re.compile(r"^(?P<prefix>(?:\d{8}_\d{6}_)?)(?P<target>.+?)_report\.md$")
# 目标主体首部如果是 4-6 位数字, 后跟非数字字符, 中间补空格 (若尚未有空格)
TARGET_FIX = re.compile(r"^(\d{4,6})(?=[^\d\s])(.+)$")


def normalize_target(t: str) -> str:
    """'002386天原股份' -> '002386 天原股份'; '贵州茅台' -> '贵州茅台'"""
    m = TARGET_FIX.match(t)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return t


def rename_in_dir(d: Path, apply: bool) -> tuple[int, int, int]:
    """返回 (扫到, 计划改名, 跳过)."""
    if not d.exists():
        print(f"目录不存在, 跳过: {d}")
        return 0, 0, 0
    md_files = sorted(d.glob("*_report.md"))
    ok = skip = 0
    for p in md_files:
        m = PAT.match(p.name)
        if not m:
            print(f"  跳过 (不匹配 _report.md): {p.name}")
            skip += 1
            continue
        prefix = m.group("prefix")
        target = m.group("target")
        new_target = normalize_target(target)
        new_name = f"{prefix}{new_target}.md"
        if new_name == p.name:
            print(f"  跳过 (无需改名): {p.name}")
            skip += 1
            continue
        dst = p.parent / new_name
        if dst.exists():
            print(f"  跳过 (目标已存在): {p.name} -> {new_name}")
            skip += 1
            continue
        if apply:
            try:
                p.rename(dst)
                print(f"  改名  {p.name}  ->  {new_name}")
                ok += 1
            except Exception as e:
                print(f"  失败  {p.name}: {type(e).__name__}: {e}")
                skip += 1
        else:
            print(f"  [dry] {p.name}  ->  {new_name}")
            ok += 1
    return len(md_files), ok, skip


def main():
    ap = argparse.ArgumentParser(description="批量把 '<目标>_report.md' 改名为 '<目标>.md'")
    ap.add_argument("--apply", action="store_true", help="真正改名 (默认只 dry-run)")
    args = ap.parse_args()

    if not os.getenv("OBSIDIAN_REPORT_PATH", "").strip():
        print("请先设置 OBSIDIAN_REPORT_PATH 后再运行此脚本")
        return 1
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"=== 模式: {mode} ===\n")

    print(f"[1] outputs/  ({OUTPUTS})")
    n1, ok1, s1 = rename_in_dir(OUTPUTS, args.apply)
    print(f"  扫到 {n1}, 计划/已改名 {ok1}, 跳过 {s1}\n")

    print(f"[2] Obsidian 库  ({OBSIDIAN})")
    n2, ok2, s2 = rename_in_dir(OBSIDIAN, args.apply)
    print(f"  扫到 {n2}, 计划/已改名 {ok2}, 跳过 {s2}\n")

    print(f"=== 合计: 扫到 {n1+n2}, 计划/已改名 {ok1+ok2}, 跳过 {s1+s2} ===")
    if not args.apply:
        print("加 --apply 真正改名.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
