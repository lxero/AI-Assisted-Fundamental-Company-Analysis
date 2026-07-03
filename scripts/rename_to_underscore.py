"""把 outputs/ 和 Obsidian 库现有报告改名: 把分隔符空格统一为下划线.

  '002386 天原股份 20260629.md'   -> '002386_天原股份_20260629.md'
  '002386天原股份 20260629.md'    -> '002386_天原股份_20260629.md'  (头部代码也补)
  '贵州茅台 20260629.md'          -> '贵州茅台_20260629.md'
  '002386_天原股份_20260629.md'   -> 跳过 (已是目标)

兼容老命名 (无日期):
  'TCL中环.md'   -> 'TCL中环.md'  (没日期, 不改)
  '002386 天原股份.md' -> '002386_天原股份.md'

默认 --dry-run, --apply 真正改名.
"""
from __future__ import annotations
import argparse, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OBSIDIAN = Path(os.getenv("OBSIDIAN_REPORT_PATH", "")).expanduser()

# 已是目标格式: 不含空格 (除文件后缀前那种情况) 的 .md
TARGET_OK = re.compile(r"^[^\s]+\.md$")
# 头部代码 4-6 位数字 + 紧跟非数字非空格
CODE_HEAD = re.compile(r"^(\d{4,6})(?=[^\d\s])(.+)$")


def _to_underscore(stem: str) -> str:
    """'002386 天原股份 20260629' -> '002386_天原股份_20260629';
       '002386天原股份 20260629' -> '002386_天原股份_20260629'.
    """
    # 1) 头部代码无空格紧贴中文 -> 拆开
    m = CODE_HEAD.match(stem)
    if m:
        stem = f"{m.group(1)} {m.group(2)}"
    # 2) 所有空白 -> 下划线
    stem = re.sub(r"\s+", "_", stem)
    # 3) 连续下划线压一个, 去掉头尾下划线
    stem = re.sub(r"_+", "_", stem).strip("_")
    return stem


def _rename_in(d: Path, apply: bool) -> tuple[int, int, int]:
    if not d.exists():
        print(f"目录不存在, 跳过: {d}")
        return 0, 0, 0
    files = sorted(d.glob("*.md"))
    ok = skip = 0
    for p in files:
        if TARGET_OK.match(p.name):
            # 已无空格, 但还要检查头部代码黏连 (如 '002386天原股份_20260629.md')
            stem = p.stem
            m = CODE_HEAD.match(stem)
            if not m:
                print(f"  跳过 (已是目标): {p.name}")
                skip += 1
                continue
        new_stem = _to_underscore(p.stem)
        new_name = f"{new_stem}.md"
        if new_name == p.name:
            print(f"  跳过 (已是目标): {p.name}")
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
    return len(files), ok, skip


def main():
    ap = argparse.ArgumentParser(description="把现存报告改名: 分隔符空格 -> 下划线")
    ap.add_argument("--apply", action="store_true", help="真正改名 (默认 dry-run)")
    args = ap.parse_args()

    if not os.getenv("OBSIDIAN_REPORT_PATH", "").strip():
        print("请先设置 OBSIDIAN_REPORT_PATH 后再运行此脚本")
        return 1
    print(f"=== 模式: {'APPLY' if args.apply else 'DRY-RUN'} ===\n")

    print(f"[1] outputs/  ({OUTPUTS})")
    n1, ok1, s1 = _rename_in(OUTPUTS, args.apply)
    print(f"  扫到 {n1}, 计划/已改名 {ok1}, 跳过 {s1}\n")

    print(f"[2] Obsidian 库  ({OBSIDIAN})")
    n2, ok2, s2 = _rename_in(OBSIDIAN, args.apply)
    print(f"  扫到 {n2}, 计划/已改名 {ok2}, 跳过 {s2}\n")

    print(f"=== 合计: 扫到 {n1+n2}, 计划/已改名 {ok1+ok2}, 跳过 {s1+s2} ===")
    if not args.apply:
        print("加 --apply 真正改名.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
