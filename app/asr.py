"""電腦上辨識＋ Silero VAD 切句：
中英日韓粵用 SenseVoice（快、邊講邊出字）；其他語言用 Whisper small 多語言模型（約 99 種語言，講完一句才出字）；
台語用 Breeze-ASR-26（直接寫成中文字，講完一句才出字，需要較快的電腦）。"""
import queue
import re
import threading
import time

import numpy as np

from .config import threads as _thr
from . import models
from .config import need_whisper
from .paths import asset

TAG = re.compile(r"<\|[^|]*\|>")
# Whisper 在音樂、安靜片段常見的幻覺句
HALLU = ("thank you for watching", "thanks for watching", "please subscribe", "ご視聴ありがとうございました",
         "字幕由", "请不吝点赞", "amara.org")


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
        lang = self.cfg["lang"]
        whisper = need_whisper(lang)
        taigi = lang == "nan"
        slid = None
        tg = None
        if taigi:
            self.on_notice("載入台語模型中（約 1.6GB，要等一下）…")
            from .taigi import Taigi
            tg = Taigi(str(models.group_dir("taigi")),
                       threads=4 if self.cfg.get("eco", True) else 0)  # 遊戲模式最多 4 條（原本幾乎吃滿整顆 CPU）
            rec = None
        elif whisper:
            self.on_notice("載入多語言模型中…")
            w = models.group_dir("whisper")
            enc, dec = str(w / "small-encoder.int8.onnx"), str(w / "small-decoder.int8.onnx")
            rec = sherpa_onnx.OfflineRecognizer.from_whisper(
                encoder=enc, decoder=dec, tokens=str(w / "small-tokens.txt"),
                language="" if lang == "multi" else lang, task="transcribe", num_threads=_thr(self.cfg, 4),
            )
            if lang == "multi":  # 全語言自動偵測：每句先判斷語言，翻譯時才知道從哪種語言翻
                slid = sherpa_onnx.SpokenLanguageIdentification(sherpa_onnx.SpokenLanguageIdentificationConfig(
                    whisper=sherpa_onnx.SpokenLanguageIdentificationWhisperConfig(encoder=enc, decoder=dec),
                    num_threads=1 if self.cfg.get("eco", True) else 2))
        else:
            self.on_notice("載入辨識模型中…")
            d = models.group_dir("asr")
            rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"),
                num_threads=_thr(self.cfg, 4), use_itn=True, language="" if lang == "auto" else lang,
            )
        vc = sherpa_onnx.VadModelConfig()
        vc.silero_vad.model = asset("silero_vad.onnx")
        vc.silero_vad.threshold = 0.45
        # 韓文動詞在句尾，切太碎會翻錯：多等一下停頓、單句放長
        vc.silero_vad.min_silence_duration = 0.45 if lang == "ko" else 0.25
        vc.silero_vad.min_speech_duration = 0.25
        vc.silero_vad.max_speech_duration = 15.0 if taigi else 10.0 if lang == "ko" else 8.0 if whisper else 6.0
        vc.silero_vad.window_size = 512
        vc.sample_rate = 16000
        vad = sherpa_onnx.VoiceActivityDetector(vc, buffer_size_in_seconds=30)
        self.on_notice("辨識引擎就緒，等待聲音…")

        def decode(x):
            if tg is not None:
                return tg.transcribe(x), "zh"
            s = rec.create_stream()
            s.accept_waveform(16000, x)
            rec.decode_stream(s)
            r = s.result
            tag = getattr(r, "lang", "")
            if whisper and not tag:
                tag = lang
                if slid is not None:
                    try:
                        ls = slid.create_stream()
                        ls.accept_waveform(16000, x)
                        tag = slid.compute(ls)
                    except Exception:
                        tag = ""
            return TAG.sub("", r.text).strip(), tag

        def useful(t):
            return t and any(c.isalnum() for c in t) and not ((whisper or taigi) and any(h in t.lower() for h in HALLU))

        buf = np.zeros(0, dtype=np.float32)
        live = np.zeros(0, dtype=np.float32)
        pre = np.zeros(0, dtype=np.float32)
        last_partial = 0.0
        while self.running:
            try:
                chunk = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if taigi and not self.q.empty():  # 上一句辨識時累積的聲音一次收進來，才能合併成一次辨識
                more = [chunk]
                while not self.q.empty():
                    try:
                        more.append(self.q.get_nowait())
                    except queue.Empty:
                        break
                chunk = np.concatenate(more)
            buf = np.concatenate([buf, chunk])
            n = len(buf) // 512 * 512
            for i in range(0, n, 512):
                vad.accept_waveform(buf[i:i + 512])
            buf = buf[n:]

            finished = False
            segs = []
            while not vad.empty():
                segs.append(np.array(vad.front.samples, dtype=np.float32))
                vad.pop()
                finished = True
            if taigi:
                # 台語模型每次都要算滿 30 秒，很吃電腦：把排隊中的幾句合成一次辨識（最多約 28 秒）
                merged, cur = [], []
                gap = np.zeros(3200, dtype=np.float32)
                for sg in segs:
                    if cur and sum(len(c) for c in cur) + len(sg) > 28 * 16000:
                        merged.append(np.concatenate(cur))
                        cur = []
                    cur += ([gap] if cur else []) + [sg]
                if cur:
                    merged.append(np.concatenate(cur))
                segs = merged
            for seg in segs:
                if self.q.qsize() > (300 if taigi else 40):   # 落後太多：跳過舊句子
                    continue
                t, l = decode(seg)
                if useful(t):
                    self.on_final(t, l, len(seg) / 16000)
            if finished:
                live = np.zeros(0, dtype=np.float32)
                continue

            iv = 0.0 if (whisper or taigi) else {"fast": 0.6, "stable": 0.0}.get(self.cfg["live_mode"], 1.5)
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
