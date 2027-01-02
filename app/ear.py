"""聽第二次：先用 SenseVoice 聽（快、會分語言），再用較準的模型重聽一次。有任何問題就用原本的結果。
ear：韓文、日文，Cohere Transcribe 2.0 nano（錯字率 韓 11.7%→7.2%、日 7.2%→3.9%；中文反而差），只在顯示卡上跑。
eartw：中文，Qwen3-ASR 0.6B 台灣華語版（台灣口語 7.0%→3.3%、加底噪和加快 12.6%→5.0%），顯示記憶體不夠就用 CPU。"""
import unicodedata
from difflib import SequenceMatcher
import io
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.request
import uuid
import wave

import numpy as np

from . import gpu, models
from .config import saving

_HG, _KN, _HAN = re.compile("[\uac00-\ud7a3]"), re.compile("[\u3041-\u30fa]"), re.compile("[\u4e00-\u9fff]")
LANGS = {"ear": ("ko", "ja"), "eartw": ("zh",)}


def lang_of(t: str):
    return "ko" if _HG.search(t) else "ja" if _KN.search(t) else "zh" if _HAN.search(t) else None


def agree(a: str, b: str) -> bool:
    """重聽的結果要和第一次差不多長、同一種語言；差太多多半是把雜音編成話"""
    n, k = (sum(c.isalnum() for c in x) for x in (a, b))
    return bool(n) and lang_of(a) == lang_of(b) and n <= 2 * k + 3 and k <= 2 * n + 3


# 聽不清楚時這個模型愛編的句子：第一次聽到的不像，就不採用
STOCK = re.compile(r"안녕하세요|아멘|감사합니다|시청해|구독|[《》]")


def alike(a: str, b: str) -> float:
    """兩段韓文的發音有多像（拆成子音母音比）：a 有多少比例出現在 b 裡"""
    x, y = (unicodedata.normalize("NFD", "".join(c for c in t if c.isalnum())) for t in (a, b))
    return sum(m.size for m in SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks()) / max(1, len(x))


def judge(first: str, auto: str, nano, sec: float) -> str:
    """選韓文時的短句，到底是韓文（ko）、中文（zh）還是聽不清楚（""，不顯示）。
    first：固定當韓文聽到的；auto：自動偵測聽到的；nano：重聽的結果，沒有重聽是 None。
    實測：中文短句被寫成假韓文時，自動偵測九成聽得出是中文；但吵的時候真的韓文短句也有兩到五成會被它當成中文，
    所以要看重聽的結果：真的韓文兩次發音會很像，假韓文每次都不一樣"""
    if _HG.search(auto) or len(_HAN.findall(auto)) < 2 or _KN.search(auto):
        return "ko" if not nano or _HG.search(nano) or not _HAN.search(nano) else ""
    if nano:
        if len(_HAN.findall(nano)) > len(_HG.findall(nano)):
            return "zh"
        same = alike(first, nano)
        if len(_HG.findall(first)) <= 2:  # 只有一兩個字：很容易剛好出現在別的句子裡，反過來也要像
            same = min(same, alike(nano, first) * 1.5)
        return "ko" if same >= 0.6 and not _HAN.search(first) else ""
    if _HAN.search(first) or sec >= 2:
        return "zh"
    return "" if sec >= 1.4 else "ko"


class Ear:
    def __init__(self, cfg, after=None, group="ear", llm_gpu=None):
        """after：等這個函式回 True 才啟動（先讓翻譯模型佔好顯示記憶體）。
        llm_gpu：翻譯模型有沒有在顯示卡上。沒有就代表顯示記憶體很緊，重聽全部不開，不要再搶"""
        self.cfg, self.after, self.group, self.llm_gpu = cfg, after, group, llm_gpu
        self.gpu = False
        self.proc = self.job = None
        self.ok = False
        self.stopped = False
        self._bad = 0
        self._late = False

    @staticmethod
    def wanted(cfg, group="ear") -> bool:
        return (models.use_ear if group == "ear" else models.use_ear_tw)(cfg) and models.ready(group) and not saving(cfg)

    def start(self):
        threading.Thread(target=self._boot, daemon=True, name="ear").start()

    def stop(self):
        self.stopped, self.ok = True, False
        if self.proc:
            try:
                self.proc.kill()
                self.proc.wait(3)  # 等它真的結束，顯示記憶體才會還給翻譯模型
            except Exception:
                pass

    def _boot(self):
        from .llm import _die_with_us
        t0 = time.time()
        while self.after and not self.after() and time.time() - t0 < 90 and not self.stopped:
            time.sleep(.5)
        if self.llm_gpu and not self.llm_gpu():
            self.stop()
            return
        g = gpu.probe() if self.cfg["use_gpu"] else None
        if not gpu.fits(self.group, g):
            g = None
        if self.stopped or (g is None and self.group == "ear"):
            self.stop()
            return
        self.gpu = bool(g)
        dev = ["--device", g["dev"], "-ngl", "all", "-t", "2"] if g else ["--device", "none", "--no-mmproj-offload", "-t", str(max(2, min(4, (os.cpu_count() or 4) // 3)))]
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
            self.key = secrets.token_hex(16)
            d, (m, mm) = models.group_dir(self.group), models.GROUPS[self.group][1]
            self.proc = subprocess.Popen(
                [str(gpu.exe()), "-m", str(d / m), "--mmproj", str(d / mm), *dev, "-c", "2048" if self.group == "ear" else "1024", "-np", "1", "--jinja", "-cram", "0", "-lm", "none",
                 "-fit", "off", "--host", "127.0.0.1", "--port", str(self.port)],
                env={**os.environ, "LLAMA_API_KEY": self.key, **({"MTMD_BACKEND_DEVICE": g["dev"]} if g else {})}, cwd=str(gpu.exe().parent),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            try:
                self.job = _die_with_us(self.proc)
            except Exception:
                pass
            t0 = time.time()
            while time.time() - t0 < 60 and self.proc.poll() is None and not self.stopped:
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2).close()
                    self._ask(np.zeros(16000, dtype=np.float32), LANGS[self.group][0], 30)  # 暖機
                    self.ok = not self.stopped
                    break
                except OSError:
                    time.sleep(.3)
        except Exception:
            pass
        if not self.ok:
            self.stop()

    def _ask(self, x, lang: str, timeout: float) -> str:
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        u = uuid.uuid4().hex
        part = lambda k, v: f'--{u}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        body = (part("language", lang) + part("temperature", "0") + part("response_format", "json") +
                f'--{u}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() +
                b.getvalue() + f"\r\n--{u}--\r\n".encode())
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/audio/transcriptions", body,
                                     {"Content-Type": f"multipart/form-data; boundary={u}", "Authorization": f"Bearer {self.key}"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            return json.load(r)["text"].strip()

    def hear(self, x, lang):
        """重聽一次的原始結果；不能用、失敗回 None"""
        if not self.ok or lang not in LANGS[self.group]:
            return None
        t0 = time.time()
        try:
            t = self._ask(x, lang, 2.5 if self.gpu else 4)
            self._late = time.time() - t0 >= (1.5 if self.gpu else 2.5)
            return t
        except Exception:
            self._note(False)
            return None

    def _note(self, good):
        # 太慢或一直對不上（顯示卡被佔住、驅動有問題）：這次開程式就不再用
        self._bad = 0 if good and not self._late else self._bad + 1
        if self._bad >= 6:
            self.stop()

    def again(self, x, first: str, heard=None) -> str:
        """重聽一次；不確定、太慢就回原本的 first。heard：已經聽過就直接給"""
        lang = lang_of(first)
        if len(x) < 16000:  # 不到一秒的應聲：聽兩次也沒有比較準
            return first
        t = self.hear(x, lang) if heard is None else heard
        if t is None:
            return first
        if not t and sum(c.isalnum() for c in first) <= 2:
            self._bad = 0
            return ""  # 靜音、雜音會被 SenseVoice 聽成「그.」：這個模型說沒有人講話就不顯示
        good = agree(t, first) and not (STOCK.search(t) and not STOCK.search(first) and alike(first, t) < 0.5)
        self._note(good)
        return t if good else first
