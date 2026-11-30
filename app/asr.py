"""SenseVoice 手機／電腦上辨識（中英日韓粵，自動判斷語言）＋ Silero VAD 切句、邊講邊出字。"""
import queue
import re
import threading
import time

import numpy as np

from . import models
from .paths import asset

TAG = re.compile(r"<\|[^|]*\|>")


class Recognizer:
    def __init__(self, cfg, on_live, on_final, on_notice):
        self.cfg = cfg
        self.on_live = on_live          # (text, lang)
        self.on_final = on_final        # (text, lang, dur_sec)
        self.on_notice = on_notice
        self.q = queue.Queue(maxsize=400)
        self.running = False
        self.paused = False

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="asr").start()

    def stop(self):
        self.running = False

    def feed(self, samples: np.ndarray):
        if not self.running or self.paused:
            return
        try:
            self.q.put_nowait(samples)
        except queue.Full:
            with self.q.mutex:
                self.q.queue.clear()

    def _run(self):
        import sherpa_onnx
        self.on_notice("載入辨識模型中…")
        d = models.group_dir("asr")
        lang = self.cfg["lang"]
        rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"),
            num_threads=4, use_itn=True, language="" if lang == "auto" else lang,
        )
        vc = sherpa_onnx.VadModelConfig()
        vc.silero_vad.model = asset("silero_vad.onnx")
        vc.silero_vad.threshold = 0.45
        vc.silero_vad.min_silence_duration = 0.25
        vc.silero_vad.min_speech_duration = 0.25
        vc.silero_vad.max_speech_duration = 6.0
        vc.silero_vad.window_size = 512
        vc.sample_rate = 16000
        vad = sherpa_onnx.VoiceActivityDetector(vc, buffer_size_in_seconds=30)
        self.on_notice("辨識引擎就緒，等待聲音…")

        def decode(x):
            s = rec.create_stream()
            s.accept_waveform(16000, x)
            rec.decode_stream(s)
            r = s.result
            return TAG.sub("", r.text).strip(), getattr(r, "lang", "")

        def useful(t):
            return t and any(c.isalnum() for c in t)

        buf = np.zeros(0, dtype=np.float32)
        live = np.zeros(0, dtype=np.float32)
        pre = np.zeros(0, dtype=np.float32)
        last_partial = 0.0
        while self.running:
            try:
                chunk = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            buf = np.concatenate([buf, chunk])
            n = len(buf) // 512 * 512
            for i in range(0, n, 512):
                vad.accept_waveform(buf[i:i + 512])
            buf = buf[n:]

            finished = False
            while not vad.empty():
                seg = np.array(vad.front.samples, dtype=np.float32)
                vad.pop()
                finished = True
                if self.q.qsize() > 40:   # 落後太多：跳過舊句子
                    continue
                t, l = decode(seg)
                if useful(t):
                    self.on_final(t, l, len(seg) / 16000)
            if finished:
                live = np.zeros(0, dtype=np.float32)
                continue

            iv = {"fast": 0.6, "stable": 0.0}.get(self.cfg["live_mode"], 1.5)
            if vad.is_speech_detected():
                if len(live) == 0:
                    live = pre
                live = np.concatenate([live, chunk])[-16000 * 8:]
                now = time.time()
                if iv > 0 and len(live) >= 8000 and now - last_partial >= iv and self.q.qsize() < 5:
                    last_partial = now
                    t, l = decode(live)
                    if useful(t):
                        self.on_live(t, l)
            else:
                live = np.zeros(0, dtype=np.float32)
                pre = np.concatenate([pre, chunk])[-4800:]
