"""手動執行（Windows）：影片從出聲到中文上字幕要幾秒，卡在哪"""
import os, sys, tempfile, threading, time, urllib.request, wave
from pathlib import Path
import numpy as np, psutil
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from app import main as m, models
P = lambda *a: print("LW", *a, flush=True)


def load(n):
    f = Path(os.environ["LOCALAPPDATA"], n + ".wav")
    urllib.request.urlretrieve(f"https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/test_wavs/{n}.wav", f)
    with wave.open(str(f)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


A = {n: load(n) for n in ("ja", "en", "ko")}
cur = "ja"; loops = []; feedlag = []


class Cap:
    def __init__(self, feed, *_): self.feed, self.on = feed, True

    def start(self):
        def go():
            while self.on:
                x = np.concatenate([A[cur], np.zeros(16000, np.float32)]); b = time.time(); loops.append(b)
                for i in range(0, len(x), 1600):
                    self.feed(x[i:i + 1600]); d = b + (i + 1600) / 16000 - time.time()
                    feedlag.append(-d)
                    if d > 0: time.sleep(d)
        threading.Thread(target=go, daemon=True).start()

    def stop(self): self.on = False


m.LoopbackCapture = Cap
app = QApplication([]); c = m.Controller(app)
FAKE = lambda: None


def wait(ms, real=True):
    if not real: return QTest.qWait(ms)
    e = QEventLoop(); QTimer.singleShot(ms, e.quit); e.exec()


def get():
    c.downloader.start()
    while True:
        wait(500)
        if not c.downloader.running: break
    P("下載", c.downloader.error)


ev = []
ol, of, os_ = c._on_live, c._on_final, c.sub._set
P("核心", psutil.cpu_count(), "優先", psutil.Process().nice())
c.cfg["lang"] = "ja"; get()
HY = "hy" in sys.argv
for real in (False, True):
    for cur, lg in (("ja", "ja"), ("en", "auto"), ("ko", "ko")):
        for video in (False, True):
            for hy in ((False, True) if real else (False,)):
                if not real and (cur != "ja" or video): continue
                c.cfg.update(lang=lg, hymt=hy, video=video, eco=True, live_mode="smooth", gemini_tr=False)
                if hy and not models.ready("hymt"): get()
                c.trans = None; c.start(); t0 = time.time()
                while time.time() - t0 < 150 and not (c.trans and c.asr and (c.llm.ok or not hy)): wait(200)
                wait(12000, real); ev.clear(); loops.clear(); feedlag.clear()
                r = c.asr
                fl, ff = r.on_live, r.on_final
                r.on_live = lambda *a: (ev.append((time.time(), "聽到一半", a[0])), fl(*a))
                r.on_final = lambda *a: (ev.append((time.time(), "聽完", a[0])), ff(*a))
                c.sub._set = lambda z, o, who=None: (ev.append((time.time(), "上字幕", z)), os_(z, o, who))
                cp = psutil.Process().cpu_times(); lc = psutil.Process(c.llm.proc.pid).cpu_times() if hy and c.llm.ok else None
                wait(26000, real)
                cq = psutil.Process().cpu_times(); u = (cq.user + cq.system - cp.user - cp.system) / 26
                if lc: q = psutil.Process(c.llm.proc.pid).cpu_times(); u += (q.user + q.system - lc.user - lc.system) / 26
                c.sub._set = os_
                P("====", "正常事件迴圈" if real else "qWait", cur, "低延遲" if video else "一般", "Hy" if hy else "原本", f"用 {u:.2f} 核 餵音延遲最大 {max(feedlag):.2f}s", "Hy秒", round(c.llm.speed, 2))
                for b, e in list(zip(loops, loops[1:]))[1:2]:
                    for t, k, z in ev:
                        if b <= t < e: P("   ", f"{t - b:.2f}", k, z[:60])
                c.stop(); wait(500)
os._exit(0)
