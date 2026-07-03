"""data 模块共享的小工具。

抽出来避免 akshare_tool <-> extras 循环 import 的同时, 让 _safe_call 只有一份实现。
"""
from __future__ import annotations
import time


def _safe_call(fn, *args, default=None, retries=1, **kwargs):
    """调用 fn 并吞掉异常; retries>0 时按 0.5s 间隔重试。"""
    for i in range(retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception:
            if i == retries:
                return default
            time.sleep(0.5)
    return default
