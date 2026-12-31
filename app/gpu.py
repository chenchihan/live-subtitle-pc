"""找得到獨立顯示卡就拿來跑翻譯（Vulkan：NVIDIA、AMD、Intel 都可以，不用裝 CUDA）。
內建顯示不用：和 CPU 共用記憶體，不會比較快，反而拖慢畫面。"""
import os
import re
import subprocess
from pathlib import Path

from .paths import asset

_LINE = re.compile(r"^\s*(\S+): (.+) \((\d+) MiB, (\d+) MiB free\)\s*$", re.M)
# 內建顯示、軟體模擬的名稱
_NOT = re.compile(r"llvmpipe|swiftshader|basic render|virtual|adreno|intel(?!.*\b[ab]\d{3})|"
                  r"radeon(?:\(tm\))? graphics|radeon(?:\(tm\))? \d{3}m\b|vega (?:3|[6-9]|1[01])\b", re.I)
NEED = {"gemma": 3300, "gemma2": 1900, "hymt": 1900, "hymt3": 2100, "gemmax": 8100, "ear": 1100, "eartw": 1800}  # 需要的可用顯示記憶體（MB）：實測 2500／1200／1200／1400／7300，留空間給畫面和遊戲
_seen = [None]


def exe() -> Path:
    return Path(os.environ.get("LLAMA_SERVER") or asset("llama/llama-server.exe"))


def parse(text: str):
    """--list-devices 的輸出 → 可用空間最大的獨立顯示卡 {dev, name, total, free}；沒有就 None"""
    found = [dict(dev=d, name=n.strip(), total=int(t), free=int(f)) for d, n, t, f in _LINE.findall(text)]
    if not os.environ.get("LS_ANY_GPU"):  # 測試用：把模擬的顯示卡也當真
        found = [g for g in found if not _NOT.search(g["name"])]
    return max(found, key=lambda g: g["free"], default=None)


def probe():
    """現在的顯示卡狀態（約 0.3 秒，請在背景執行）"""
    try:
        r = subprocess.run([str(exe()), "--list-devices"], capture_output=True, timeout=20, stdin=subprocess.DEVNULL,
                           cwd=str(exe().parent), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _seen[0] = parse((r.stdout + r.stderr).decode("utf-8", "replace"))
    except Exception:
        _seen[0] = None
    return _seen[0]


def seen():
    """上次看到的（給介面用，不會卡）"""
    return _seen[0]


def fits(kind: str, g, total=False) -> bool:
    """放不放得下。total：決定要下載哪個模型時看總容量，不管現在是不是正在玩遊戲"""
    return bool(g) and (g["total"] - 700 if total else g["free"]) >= NEED[kind]
