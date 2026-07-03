#!/usr/bin/env python
"""提交前编码体检。

检测:
- UTF-8 BOM (U+FEFF) 开头
- 不应出现在简体中文项目中的字符:
    * PUA  U+E000-U+F8FF
    * 平假名 U+3041-U+309F
    * 片假名 U+30A0-U+30FF
    * 注音符号 U+3100-U+312F
    * € U+20AC (火星文的典型标志)
- 文件本身非合法 UTF-8

退出码:
- 0 = 全部通过
- 1 = 发现问题, 详细列出
"""
from __future__ import annotations
import os, sys, pathlib

# 让 emoji 输出能在 Windows GBK 终端下正常显示
if hasattr(sys.stdout, 'reconfigure'):
    try: sys.stdout.reconfigure(encoding='utf-8')
    except Exception: pass
    try: sys.stderr.reconfigure(encoding='utf-8')
    except Exception: pass


ROOT = pathlib.Path(__file__).resolve().parents[1]

# 需要检查的扩展名
EXTENSIONS = {".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg"}

# 跳过的目录
SKIP_DIRS = {"__pycache__", ".git", "outputs", "node_modules", ".venv", "venv", "env",
             ".vscode", "dist", "build", ".mypy_cache", ".pytest_cache", ".ruff_cache"}

# 跳过具体文件 (可选用 glob)
SKIP_NAMES = {".editorconfig", "check_encoding.py"}  # 脚本自身含检测目标字符

# 可疑字符
SUSPICIOUS_RANGES = [
    (0xE000, 0xF8FF),    # PUA
    (0x3041, 0x309F),    # 平假名
    (0x30A0, 0x30FF),    # 片假名
    (0x3100, 0x312F),    # 注音
]
SUSPICIOUS_SINGLES = {0x20AC}  # €


def collect_files():
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in fns:
            if fn in SKIP_NAMES:
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in EXTENSIONS:
                continue
            yield pathlib.Path(dp) / fn


def check_file(p: pathlib.Path) -> list[str]:
    problems: list[str] = []
    try:
        raw = p.read_bytes()
    except Exception as e:
        return [f"READ_ERROR: {e}"]

    # BOM
    if raw.startswith(b"\xef\xbb\xbf"):
        problems.append("含 UTF-8 BOM")

    # 合法 UTF-8?
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        problems.append(f"非 UTF-8: {e}")
        return problems

    # 可疑字符
    for i, c in enumerate(text):
        o = ord(c)
        hit = o in SUSPICIOUS_SINGLES or any(lo <= o <= hi for lo, hi in SUSPICIOUS_RANGES)
        if hit:
            # 找到行号
            line = text.count("\n", 0, i) + 1
            problems.append(f"L{line}: 可疑字符 U+{o:04X} ({c!r})")
            break  # 每个文件只报第一个, 避免刷屏

    return problems


def main() -> int:
    files = list(collect_files())
    fails = []
    for p in files:
        probs = check_file(p)
        if probs:
            fails.append((p, probs))

    rel = lambda p: p.relative_to(ROOT)
    if fails:
        print(f"❌ 编码检查失败: {len(fails)} 个文件有问题 (共扫描 {len(files)} 个)")
        for p, probs in fails:
            print(f"\n  {rel(p)}")
            for msg in probs:
                print(f"    - {msg}")
        print("\n💡 修复建议:")
        print("  - BOM:   用 Python 重写 open(p,'w',encoding='utf-8').write(open(p,encoding='utf-8-sig').read())")
        print("  - 火星文: 检查写入工具, 切勿用 PowerShell Set-Content -Encoding UTF8")
        print("  - 假名/€: 通常是 GBK → UTF-8 错码痕迹, 需要从 .pyc 或备份恢复")
        return 1
    print(f"✅ 编码检查通过: {len(files)} 个文件全部合法")
    return 0


if __name__ == "__main__":
    sys.exit(main())
