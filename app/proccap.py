"""只聽指定程式的聲音（Windows 10 build 20348 以上／Windows 11）。

用內附的 proccap.exe 呼叫 Windows「單一程式聲音擷取」，只錄那個程式（含子程式，例如瀏覽器的分頁）。
系統不支援或找不到程式時，自動改回錄整台電腦的聲音。"""
import subprocess
import threading
import time

import numpy as np

from .audio import LoopbackCapture, boost_thread
from .paths import asset


def audio_apps():
    """目前有開著音訊的程式名稱清單（由 proccap.exe list 列出，不用額外的 COM 套件）"""
    names = []
    try:
        out = subprocess.run([asset("proccap.exe"), "list"], capture_output=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "ignore")
        for line in out.splitlines():
            if "\t" in line:
                n = line.split("\t", 1)[1].strip()
                if n and n.lower() not in ("audiodg.exe",) and n not in names:
                    names.append(n)
    except Exception:
        pass
    return sorted(names, key=str.lower)


BROWSERS = ("chrome.exe", "msedge.exe", "brave.exe", "whale.exe", "opera.exe", "vivaldi.exe", "firefox.exe")


def _ours(p) -> bool:
    """是不是本程式開的專用視窗（和平常的瀏覽器同名，要分開）"""
    from .paths import DATA_DIR
    try:
        return any(str(DATA_DIR).lower() in a.lower() for a in p.cmdline())
    except Exception:
        return False


def my_browser():
    """使用者平常的瀏覽器：優先選正在出聲的，沒有就選開著的"""
    import psutil
    sounding = [n.lower() for n in audio_apps()]
    running = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])
               if (p.info["name"] or "").lower() in BROWSERS and not _ours(p)}
    both = [b for b in BROWSERS if b in running and b in sounding]
    return (both or [b for b in BROWSERS if b in running] or [None])[0]


def root_pid(name):
    """找這個程式「最上層」的那個（瀏覽器會開很多同名子程式，選最上層才能錄到全部分頁）"""
    import psutil
    procs = [p for p in psutil.process_iter(["name", "ppid"]) if (p.info["name"] or "").lower() == name.lower()]
    procs = [p for p in procs if not _ours(p)] or procs
    for p in procs:
        try:
            parent = psutil.Process(p.info["ppid"])
            if parent.name().lower() != name.lower():
                return p.pid
        except Exception:
            return p.pid
    return procs[0].pid if procs else None


class ProcessCapture:
    def __init__(self, name, on_chunk, on_error=None, pid=None):
        self.name = name
        self.pid = pid  # 指定某一個程序（專用視窗）；沒有就用名稱找
        self.on_chunk = on_chunk
        self.on_error = on_error or (lambda m: None)
        self.running = False
        self.proc = None
        self.fallback = None

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="proccap").start()

    def stop(self):
        self.running = False
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass
        if self.fallback:
            self.fallback.stop()

    def _use_all(self, why):
        self.on_error(f"{why}，改成聽整台電腦的聲音")
        self.fallback = LoopbackCapture(self.on_chunk, self.on_error)
        if self.running:
            self.fallback.start()

    def _run(self):
        boost_thread()
        warned_missing = False
        while self.running:
            pid = self.pid or root_pid(self.name)
            if pid is None:
                if not warned_missing:
                    warned_missing = True
                    self.on_error(f"還沒看到「{self.name}」，打開它播放後就會開始翻譯")
                time.sleep(2)
                continue
            warned_missing = False
            t0 = time.time()
            try:
                self.proc = subprocess.Popen([asset("proccap.exe"), str(pid), "include"],
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception as e:
                return self._use_all(f"無法啟動單一程式錄音（{e}）")
            if not self.running:  # 剛啟動就被要求停止：別留下背景錄音程式
                try:
                    self.proc.kill()
                except Exception:
                    pass
                return
            while self.running:
                data = self.proc.stdout.read(3200)  # 0.1 秒
                if not data:
                    break
                x = np.frombuffer(data[: len(data) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
                self.on_chunk(x)
            if not self.running:
                return
            err = (self.proc.stderr.read() or b"").decode(errors="ignore").strip()
            if time.time() - t0 < 3 and "ok" not in err.split("\n")[0:1]:
                # 一開始就失敗：多半是 Windows 版本太舊（要 Win11 或 Win10 build 20348 以上）
                return self._use_all(f"這台電腦不支援只聽單一程式（{err.splitlines()[-1] if err else '未知錯誤'}）")
            time.sleep(1)  # 程式關掉或重開：重新找
