"""CLI entry.

Examples:
  python -m src.main --target "贵州茅台" --code 600519
  python -m src.main --target "贵州茅台" --context examples/moutai.txt
  python -m src.main --target "贵州茅台" --code 600519 --context examples/moutai.txt
"""
from __future__ import annotations
import argparse
from pathlib import Path
from typing import Any

from src.orchestrator.workflow import run_pipeline, OUTPUTS
from src.io.render import save_markdown


def load_target_context(target: str, code: str = "", extra_context: str = "", verbose: bool = True, return_metadata: bool = False):
    """加载单只标的的所有上下文数据 (手动数据 + AkShare + 用户提供的额外上下文).

    抽取自 main() 便于 batch.py / WebUI 复用.

    Args:
        target: 分析对象, 如 "贵州茅台"
        code:   A 股代码 (可空)
        extra_context: 额外的背景信息 (文件路径或直接文本, 可空)
        verbose: 是否打印数据加载日志

    Returns:
        (context_text, used_manual): 合成后的上下文文本; 是否使用了本地手动数据
    """
    def _log(msg: str):
        if verbose:
            print(msg)

    context_parts: list[str] = []
    used_manual = False
    metadata: dict[str, Any] = {
        "manual": {"used": False, "files": [], "root": ""},
        "akshare": {"used": False, "filtered_to_non_financial": False, "quality": {}, "snapshot": ""},
        "extra_context": {"used": False, "source": "", "chars": 0},
    }

    # 1. 本地财务数据优先 (data/manual/ 下用户人工维护的文件)
    # 策略: 手动数据存在 => 完全跳过 AkShare 的财务段
    try:
        from src.data.manual_loader import (
            load_manual_context, has_human_manual_files, _default_root, find_manual_files,
            load_industry_reference,
        )
        if has_human_manual_files(target, code or ""):
            manual_text = load_manual_context(target, code or "")
            if manual_text:
                context_parts.append(manual_text)
                used_manual = True
                manual_files = [f for f in find_manual_files(target, code or "") if ".akshare." not in f.name.lower()]
                metadata["manual"] = {
                    "used": True,
                    "root": str(_default_root()),
                    "files": [f.name for f in manual_files],
                    "chars": len(manual_text),
                }
                _log(f"[数据] 已加载本地人工财务数据（{_default_root()}），本次仅用手动数据，AkShare 已跳过")
    except Exception as e:
        _log(f"[数据] 本地数据扫描失败: {e}")

    # 2. AkShare 拉取
    if code:
        try:
            from src.data.xtquant_tool import fetch_context_with_db_cache as fetch_company_context
            from src.data.manual_loader import assess_market_data_quality, is_market_data_sufficient, filter_akshare_non_financial
            _label = "[数据] 正在从本地数据库加载..." if not used_manual else f"[数据] 正在从本地数据库加载 {code} 非财务段..."
            _log(_label)
            data_text = fetch_company_context(code)
            if data_text:
                akshare_quality = assess_market_data_quality(data_text)
                metadata["akshare"].update({
                    "used": True,
                    "raw_chars": len(data_text),
                    "quality": akshare_quality,
                })
                if used_manual:
                    non_fin = filter_akshare_non_financial(data_text)
                    if non_fin:
                        context_parts.append(non_fin)
                        metadata["akshare"].update({
                            "filtered_to_non_financial": True,
                            "used_chars": len(non_fin),
                        })
                        _log(f"[数据] 数据库非财务段已附加, {len(non_fin)} 字符 (财务以手动数据为准)")
                    else:
                        _log("[数据] 数据库非财务段为空, 仅用手动数据")
                else:
                    context_parts.append(data_text)
                    akshare_ok = is_market_data_sufficient(data_text)
                    _log(f"[数据] 数据库加载完成，{len(data_text)} 字符，核心指标完整={akshare_ok}")
                    if akshare_ok:
                        try:
                            from src.data.manual_loader import save_akshare_snapshot
                            snap = save_akshare_snapshot(data_text, code, target)
                            if snap:
                                metadata["akshare"]["snapshot"] = str(snap)
                                _log(f"[数据] 快照已保存: {snap}")
                        except Exception as _e:
                            _log(f"[数据] 快照保存失败: {_e}")
            else:
                _log(f"[数据] 数据库无此股票数据 (used_manual={used_manual})")
        except Exception as e:
            _log(f"[数据] 数据库加载失败: {e}")

    # 3. 行业分析参考报告: 自动扫描数据目录
    try:
        from src.data.manual_loader import load_industry_reference as _load_ind_ref
        _ind_ref = _load_ind_ref()
        if _ind_ref:
            context_parts.append(_ind_ref)
            _log(f"[数据] 已加载行业分析参考报告 ({len(_ind_ref)} 字符)")
            metadata["industry_reference"] = {"used": True, "chars": len(_ind_ref)}
    except Exception as e:
        _log(f"[数据] 行业分析参考报告加载失败: {e}")

    # 4. 用户提供的文件/文本
    if extra_context:
        p = Path(extra_context)
        if p.exists():
            text = p.read_text(encoding="utf-8")
            context_parts.append(text)
            metadata["extra_context"] = {"used": True, "source": str(p), "chars": len(text)}
        else:
            context_parts.append(extra_context)
            metadata["extra_context"] = {"used": True, "source": "inline_text", "chars": len(extra_context)}

    context_text = "\n\n".join(context_parts)
    if return_metadata:
        return context_text, used_manual, metadata
    return context_text, used_manual


def compose_target_full(target: str, code: str = "") -> str:
    """把代码和名称合并成 target_full, 与 WebUI 显示一致.

    - target="贵州茅台", code="600519" => "600519 贵州茅台"
    - target="600519 贵州茅台", code="600519" => "600519 贵州茅台" (不重复)
    - target="", code="600519" => "600519"
    """
    if code and target and code not in target:
        return f"{code} {target}"
    if code and not target:
        return code
    return target


def main():
    ap = argparse.ArgumentParser(description="AI 辅助基本面公司分析 P0 工作流")
    ap.add_argument("--target", required=True, help="分析对象，如「贵州茅台」")
    ap.add_argument("--code", default=None, help="A 股代码（如 600519），将自动拉取财务/行情数据")
    ap.add_argument("--context", default="", help="背景信息：文件路径或直接文本")
    ap.add_argument("--model", default=None, help="覆盖默认模型")
    ap.add_argument("--provider", default=None,
                    help="覆盖默认模型供应商 (codex/deepseek/ark/xfyun)，省略则用 .env 中的 LLM_PROVIDER")
    ap.add_argument("--workers", type=int, default=4, help="每个 wave 最大并发数")
    args = ap.parse_args()

    context_text, _used_manual, run_metadata = load_target_context(
        target=args.target, code=args.code or "", extra_context=args.context, verbose=True, return_metadata=True,
    )
    target_full = compose_target_full(args.target, args.code or "")

    results = run_pipeline(target=target_full, context=context_text,
                           model=args.model, provider=args.provider,
                           max_workers=args.workers,
                           run_metadata=run_metadata)
    md_path = save_markdown(results, target_full, OUTPUTS)
    print(f"\nMarkdown 报告: {md_path}")


if __name__ == "__main__":
    main()
