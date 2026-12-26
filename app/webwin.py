"""專用瀏覽器視窗：不用裝擴充功能，也能只翻一個網頁。

用獨立的使用者資料夾開 Chrome（沒有就用 Edge），它會是另一個獨立程式，
Windows 就能只錄它的聲音，不會混到平常那個瀏覽器的其他分頁。"""
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from .paths import DATA_DIR

HOME = "https://www.youtube.com/"


def find_browser():
    if sys.platform != "win32":
        return None
    import winreg
    for exe in ("chrome.exe", "msedge.exe"):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                p = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}").strip('"')
                if p and Path(p).exists():
                    return p
            except OSError:
                pass
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for sub in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
            p = Path(os.environ.get(base, "")) / sub
            if p.exists():
                return str(p)
    return None


def to_url(text: str) -> str:
    """網址就直接開；不是網址就當成 YouTube 搜尋"""
    t = text.strip()
    if not t:
        return HOME
    if t.lower().startswith(("http://", "https://")):
        return t
    if " " not in t and "." in t and "/" != t[0] and ":" not in t:
        return "https://" + t
    return "https://www.youtube.com/results?search_query=" + quote(t)


def launch(text: str) -> subprocess.Popen:
    exe = find_browser()
    if not exe:
        raise RuntimeError("找不到 Chrome 或 Edge")
    kind = "edge" if "msedge" in exe.lower() else "chrome"
    return subprocess.Popen(
        [exe, f"--user-data-dir={DATA_DIR / ('window-' + kind)}", "--no-first-run", "--no-default-browser-check",
         "--disable-background-mode", "--new-window", to_url(text)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0))  # 不要繼承遊戲模式的低優先順序，影片才不會卡
