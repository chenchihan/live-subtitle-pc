"""電腦上的高品質翻譯：騰訊 Hy-MT2 1.8B（Apache 2.0），用附的 llama.cpp 伺服器在本機執行。

只開在 127.0.0.1、每次換新的連接埠與金鑰。沒下載模型、載入失敗或逾時就回 None，由呼叫端改用 NLLB。"""
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import glossary, models, s2t
from .paths import asset

MODEL = "Hy-MT2-1.8B-Q4_K_M.gguf"
_FOREIGN = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3\u3041-\u30fa\u30fc-\u30ff]+")


def clean(zh: str, keep=()):
    """中文字幕裡不該有的東西：未知字符號、沒翻到的韓文、日文。大半沒翻到就回 None。
    keep：要照原文顯示的名字，不清掉"""
    held = [k for k in keep if k in zh]
    for i, k in enumerate(held):
        zh = zh.replace(k, chr(0xE100 + i))
    zh = zh.replace("⁇", "").replace("\ufffd", "")
    left = sum(len(x) for x in _FOREIGN.findall(zh))
    if left * 3 > len(zh):
        return None
    zh = re.sub(r"\s{2,}", " ", _FOREIGN.sub("", zh)).strip()
    for i, k in enumerate(held):
        zh = zh.replace(chr(0xE100 + i), k)
    return zh if any(c.isalnum() for c in zh) else None


def prompt(text: str, lang: str, terms, topic: str = "") -> str:
    """固定不變的說明放最前面：伺服器會記住算過的開頭，每句只需要算後面不同的部分"""
    src = topic or ("韩国网络游戏玩家的语音聊天" if lang == "ko" else "")
    head = (f"将以下{src or '文本'}翻译为中文，" + ("说话口语化，" if src else "") +
            "注意只需要输出翻译后的结果，不要额外解释。\n\n")
    found = glossary.hits(terms, text)
    ref = "参考下面的翻译：\n" + "\n".join(f"{a} 翻译成 {b}" for a, b in found) + "\n\n" if found else ""
    return head + ref + text


def _die_with_us(proc):
    """Windows：主程式不管怎麼結束，翻譯伺服器都跟著結束，不會留在背景"""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", w.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Ext(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("p", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = Ext()
    info.Basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    k.AssignProcessToJobObject(job, int(proc._handle))
    return job


class LlmTranslator:
    def __init__(self, cfg, on_notice):
        self.cfg = cfg
        self.on_notice = on_notice
        self.proc = None
        self.job = None
        self.ok = False
        self.failed = False
        self.gpu = False
        self.speed = 0.0
        self._gen = 0        # 每次停止 +1：舊的啟動流程看到不同就自行收掉
        self._booting = -1   # 正在啟動的是第幾次
        self._lock = threading.Lock()

    def wanted(self) -> bool:
        return bool(self.cfg.get("hymt", True)) and models.ready("hymt")

    def ensure(self):
        """需要時在背景啟動；載好之前先用 NLLB"""
        with self._lock:
            if self._booting == self._gen or self.failed or not self.wanted() or (self.proc and self.proc.poll() is None):
                return
            self._booting, self.ok = self._gen, False
        threading.Thread(target=self._boot, args=(self._gen,), daemon=True, name="llm").start()

    def _boot(self, gen):
        """先試顯示卡（Vulkan）；太慢、結果不對或開不起來就改用 CPU"""
        try:
            err = None
            for gpu in ([True, False] if self.cfg.get("hymt_gpu", False) else [False]):
                if gen != self._gen:
                    return
                try:
                    sec = self._serve(gen, gpu)
                except Exception as e:
                    err = e
                    sec = None
                if gen != self._gen:
                    return
                if sec is not None and (not gpu or sec < 0.8):
                    self.gpu, self.speed, self.ok = gpu, sec, True
                    return
                self._kill()
            self.failed = True
            self.on_notice(f"高品質翻譯無法啟動，改用一般翻譯：{err}")
        finally:
            if self._booting == gen:
                self._booting = -1

    def _serve(self, gen, gpu: bool) -> float:
        """啟動伺服器並試翻一句，回傳花的秒數"""
        exe = Path(os.environ.get("LLAMA_SERVER") or asset("llama/llama-server.exe"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        key = secrets.token_hex(16)
        cores = os.cpu_count() or 4
        threads = 2 if self.cfg.get("eco", True) else min(4, max(2, cores // 2))  # 實測 2 條和 4 條只差 0.03 秒
        proc = subprocess.Popen(
            [str(exe), "-m", str(models.group_dir("hymt") / MODEL), "-t", str(threads), "-c", "2048", "-np", "1",
             *(["-ngl", "99"] if gpu else ["-ngl", "0", "--device", "none"]),
             "--jinja", "--host", "127.0.0.1", "--port", str(port)],
            env={**os.environ, "LLAMA_API_KEY": key}, cwd=str(exe.parent), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            # 低於遊戲的優先順序：遊戲要用 CPU 時讓遊戲先
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        try:
            self.job = _die_with_us(proc)
        except Exception:
            pass
        with self._lock:
            if gen != self._gen:
                proc.kill()
                return 0.0
            self.proc, self.port, self.key = proc, port, key
        t0 = time.time()
        while time.time() - t0 < 120 and gen == self._gen:
            if proc.poll() is not None:
                raise RuntimeError(f"翻譯引擎結束（代碼 {proc.returncode}）")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2).close()
                break
            except OSError:
                time.sleep(0.3)
        else:
            raise RuntimeError("翻譯引擎載入逾時")
        test = "오늘 저녁 여덟 시에 다 같이 모여요."
        self._ask(prompt(test, "ko", ()), 90)  # 暖機（顯示卡第一次要編譯，比較久）
        t0 = time.time()
        out = self._ask(prompt("내일은 몇 시에 시작해요? 저는 조금 늦을 것 같아요.", "ko", ()), 30)
        if sum("\u4e00" <= c <= "\u9fff" for c in out) < 4:
            raise RuntimeError("試翻結果不正確")
        return time.time() - t0

    def _kill(self):
        with self._lock:
            p, self.proc = self.proc, None
        if p:
            try:
                p.kill()
                p.wait(5)
            except Exception:
                pass

    def stop(self):
        with self._lock:
            self._gen += 1
            self.ok, self.failed = False, False
            p, self.proc = self.proc, None
        if p:
            try:
                p.kill()
            except Exception:
                pass

    def _ask(self, content: str, timeout: float, on_text=None) -> str:
        """on_text：邊翻邊回報目前的文字"""
        body = json.dumps({"messages": [{"role": "user", "content": content}], "temperature": 0, "repeat_penalty": 1.05,
                           "max_tokens": 160, "stream": True, "cache_prompt": True}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", body,
                                     {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        out, t0 = "", time.time()
        with opener.open(req, timeout=timeout) as r:
            for ln in r:
                if time.time() - t0 > timeout:
                    raise TimeoutError
                if not ln.startswith(b"data: {"):
                    continue
                ch = json.loads(ln[6:]).get("choices")
                c = ch[0].get("delta", {}).get("content") if ch else None
                if c:
                    out += c
                    if on_text:
                        on_text(out)
        return out

    def translate(self, text: str, lang: str, terms=(), on_text=None):
        """on_text：翻到一半就先顯示（已轉成台灣繁中、清掉外文）"""
        if not self.ok or not text.strip():
            return None
        keep = [b for _, b in terms]
        fin = lambda t: clean(s2t.convert(" ".join(t.split())), keep)
        last = [0.0]

        def part(t):
            if time.time() - last[0] > 0.1:
                last[0] = time.time()
                zh = fin(t)
                if zh:
                    on_text(zh)
        try:
            return fin(self._ask(prompt(text, lang, terms, self.cfg.get("topic", "").strip()[:100]), 8, part if on_text else None))
        except Exception:
            return None
