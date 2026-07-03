"""Re-render markdown from an existing JSON results file (no LLM calls)."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from src.io.render import save_markdown


def main():
    ap = argparse.ArgumentParser(description="Re-render Markdown from existing JSON")
    ap.add_argument("--json", required=True, help="Path to results JSON")
    ap.add_argument("--target", required=True, help="Target name (for title/filename)")
    ap.add_argument("--outdir", default="outputs", help="Output directory")
    args = ap.parse_args()

    data = json.loads(Path(args.json).read_text(encoding="utf-8"))
    out = save_markdown(data, args.target, Path(args.outdir))
    print(f"Markdown re-rendered: {out}")


if __name__ == "__main__":
    main()