"""一次性批量重渲染脚本: 把 outputs/ 下所有真实分析 JSON 重新渲染为 Markdown.

使用场景: 修复 render.py 后, 不重新跑 LLM, 用旧 JSON 重生成报告.

行为:
- 扫描 outputs/*.json
- 跳过 mock 测试残留 (文件名包含 '测试标的', '_validation_test', 体积 < 5000 字节)
- 解析文件名 '<target>_YYYYMMDD_HHMMSS.json' 提取 target
- 临时清空 OBSIDIAN_REPORT_PATH 环境变量, 避免把旧报告复制到 Obsidian
- 调用 save_markdown 重新渲染到 outputs/<safe_target>_report.md

注意: 同一 target 多份历史 JSON 会被同一个 Markdown 文件覆盖, 默认保留最新一份的渲染结果.
若想保留所有版本, 用 --keep-all 让文件名加上时间戳后缀.
"""
from __future__ import annotations
import argparse, json, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.io.render import to_markdown  # 直接用底层 to_markdown, 不走 save_markdown 的 Obsidian 同步


# 文件名形如 '<target>_YYYYMMDD_HHMMSS.json'
_TS_PAT = re.compile(r"^(.+?)_(\d{8})_(\d{6})$")


def parse_target_from_stem(stem: str) -> tuple[str, str] | None:
    """从 '<target>_20260629_154903' 反推 (target, timestamp). 失败返回 None."""
    m = _TS_PAT.match(stem)
    if not m:
        return None
    return m.group(1), f"{m.group(2)}_{m.group(3)}"


from src.io.render import _safe_filename as _safe_name


_CODE_HEAD = re.compile(r"^(\d{4,6})(?=[^\d\s])(.+)$")


def _normalize_target(t: str) -> str:
    """旧 JSON stem 里 target 可能没有空格 (如 '002386天原股份'); 自动在代码后插空格."""
    m = _CODE_HEAD.match(t)
    return f"{m.group(1)} {m.group(2)}" if m else t


def main():
    ap = argparse.ArgumentParser(description="批量重渲染 outputs/*.json 为 Markdown")
    ap.add_argument("--outputs", default=str(ROOT / "outputs"), help="包含 JSON 的目录")
    ap.add_argument("--min-bytes", type=int, default=5000,
                    help="忽略小于该体积的 JSON (mock 测试残留通常 1-2k)")
    ap.add_argument("--keep-all", action="store_true",
                    help="文件名加时间戳, 保留所有历史版本")
    ap.add_argument("--dry-run", action="store_true", help="仅列出待处理文件, 不写入")
    args = ap.parse_args()

    outputs = Path(args.outputs)
    if not outputs.exists():
        print(f"目录不存在: {outputs}")
        return 1

    # 临时屏蔽 Obsidian 同步 (即使脚本里没调 save_markdown, 也防御一下)
    os.environ.pop("OBSIDIAN_REPORT_PATH", None)

    candidates = []
    skipped = []
    for p in sorted(outputs.glob("*.json")):
        if "测试标的" in p.name or "_validation_test" in p.name:
            skipped.append((p.name, "mock/测试残留"))
            continue
        if p.stat().st_size < args.min_bytes:
            skipped.append((p.name, f"体积过小 {p.stat().st_size}b"))
            continue
        parsed = parse_target_from_stem(p.stem)
        if not parsed:
            # 兼容老命名: 没有时间戳后缀, target 就是 stem
            target = p.stem
            ts = ""
        else:
            target, ts = parsed
        candidates.append((p, target, ts))

    print(f"待重渲染: {len(candidates)} 个; 跳过: {len(skipped)} 个")
    if skipped:
        for name, reason in skipped[:10]:
            print(f"  跳过: {name}  ({reason})")
        if len(skipped) > 10:
            print(f"  ... 另有 {len(skipped)-10} 个跳过")

    if args.dry_run:
        print("\n--dry-run, 不执行实际写入. 待处理列表:")
        for p, target, ts in candidates:
            print(f"  {p.name}  ->  target='{target}'  ts='{ts}'")
        return 0

    # 同一 target 多 JSON 时, 只渲染时间戳最新的一份, 其他略过
    by_target: dict[str, tuple[Path, str]] = {}
    for p, target, ts in candidates:
        prev = by_target.get(target)
        if prev is None or ts > prev[1]:
            by_target[target] = (p, ts)

    print(f"去重后实际渲染: {len(by_target)} 个")
    print()

    ok, fail = 0, 0
    for target, (json_path, ts) in sorted(by_target.items()):
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            display_target = _normalize_target(target)
            md_text = to_markdown(data, display_target)
            safe = _safe_name(display_target)
            # 文件名末尾加日期: 优先从 data._meta.generated_at 取, 否则用 ts 的前 8 位 (YYYYMMDD)
            date_str = ""
            _m = data.get("_meta") if isinstance(data, dict) else None
            if isinstance(_m, dict):
                _ga = (_m.get("generated_at") or "").strip()
                if _ga and len(_ga) >= 10:
                    _d = _ga[:10].replace("-", "")
                    if _d.isdigit() and len(_d) == 8:
                        date_str = _d
            if not date_str and ts and len(ts) >= 8 and ts[:8].isdigit():
                date_str = ts[:8]
            date_suffix = f"_{date_str}" if date_str else ""
            if args.keep_all and ts:
                out_path = outputs / f"{safe}{date_suffix}_{ts}.md"
            else:
                out_path = outputs / f"{safe}{date_suffix}.md"
            out_path.write_text(md_text, encoding="utf-8")
            print(f"  OK   {json_path.name}  ->  {out_path.name}  ({len(md_text)} 字符)")
            ok += 1
        except Exception as e:
            print(f"  FAIL {json_path.name}  ->  {type(e).__name__}: {e}")
            fail += 1

    print()
    print(f"完成: 成功 {ok} 个, 失败 {fail} 个")
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
