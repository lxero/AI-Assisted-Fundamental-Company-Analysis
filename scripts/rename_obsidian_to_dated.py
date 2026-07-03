"""把 Obsidian 库里旧命名 '<YYYYMMDD>_<HHMMSS>_<safe>.md' 改名为 '<safe> <YYYYMMDD>.md'.

  '20260628_143529_TCL中环.md'      -> 'TCL中环 20260628.md'
  '20260629_154903_300760迈瑞医疗.md' -> '300760 迈瑞医疗 20260629.md'  (代码后自动补空格)
  '002294 信立泰 20260629.md'        -> 跳过 (已经是目标格式)

默认 --dry-run, --apply 真正改名.
"""
from __future__ import annotations
import argparse, os, re, sys
from pathlib import Path

OBSIDIAN = Path(os.getenv("OBSIDIAN_REPORT_PATH", "")).expanduser()

# 旧命名: 8 位日期 _ 6 位时间 _ <剩余>.md
OLD = re.compile(r"^(?P<date>\d{8})_(?P<time>\d{6})_(?P<rest>.+)\.md$")
# 已是新命名: '<safe> <YYYYMMDD>.md'
NEW = re.compile(r"^.+ \d{8}\.md$")
# 头部代码: 4-6 位数字紧跟非数字非空格
CODE_HEAD = re.compile(r"^(\d{4,6})(?=[^\d\s])(.+)$")


def _norm_rest(t: str) -> str:
    m = CODE_HEAD.match(t)
    return f"{m.group(1)} {m.group(2)}" if m else t


def main():
    ap = argparse.ArgumentParser(description="Obsidian 库改名 -> '<safe> <YYYYMMDD>.md'")
    ap.add_argument("--apply", action="store_true", help="真正改名 (默认 dry-run)")
    args = ap.parse_args()

    if not os.getenv("OBSIDIAN_REPORT_PATH", "").strip():
        print("请先设置 OBSIDIAN_REPORT_PATH 后再运行此脚本")
        return 1
    if not OBSIDIAN.exists():
        print(f"目录不存在: {OBSIDIAN}")
        return 1

    files = sorted(OBSIDIAN.glob("*.md"))
    ok = skip = 0
    print(f"=== 模式: {'APPLY' if args.apply else 'DRY-RUN'} ===\n")
    for p in files:
        name = p.name
        if NEW.match(name):
            print(f"  跳过 (已是目标格式): {name}")
            skip += 1
            continue
        m = OLD.match(name)
        if not m:
            print(f"  跳过 (不匹配旧格式): {name}")
            skip += 1
            continue
        date = m.group("date")
        rest = _norm_rest(m.group("rest"))
        new_name = f"{rest} {date}.md"
        dst = p.parent / new_name
        if dst.exists():
            print(f"  跳过 (目标已存在): {name} -> {new_name}")
            skip += 1
            continue
        if args.apply:
            try:
                p.rename(dst)
                print(f"  改名  {name}  ->  {new_name}")
                ok += 1
            except Exception as e:
                print(f"  失败  {name}: {type(e).__name__}: {e}")
                skip += 1
        else:
            print(f"  [dry] {name}  ->  {new_name}")
            ok += 1

    print(f"\n=== 合计: 扫到 {len(files)}, 计划/已改名 {ok}, 跳过 {skip} ===")
    if not args.apply:
        print("加 --apply 真正改名.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
