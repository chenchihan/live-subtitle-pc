"""電腦上辨識＋ Silero VAD 切句：
中英日韓粵用 SenseVoice（快、邊講邊出字）；其他語言用 Whisper small 多語言模型（約 99 種語言，講完一句才出字）；
台語用 Breeze-ASR-26（直接寫成中文字，講完一句才出字，需要較快的電腦）。
選「韓文」時：邊講邊出的字用 SenseVoice，整句講完改用較準的 Qwen3-ASR 0.6B 再辨識一次。

收音（切句）和整句辨識分成兩個執行緒：辨識再慢，也不會耽誤收音。"""
import queue
import re
import threading
import time
from collections import deque
from difflib import SequenceMatcher

import numpy as np

from .config import saving, threads as _thr
from . import glossary, models
from .config import need_whisper
from .paths import asset

# 日文辨識常在字中間夾空格（「場 合は」），詞庫和翻譯都會對不上
JA_GAP = re.compile(r"(?<=[ぁ-ゖァ-ヺー一-龥々])\s+(?=[ぁ-ゖァ-ヺー一-龥々0-9])|(?<=[0-9])\s+(?=[ぁ-ゖァ-ヺ一-龥])")
HANGUL = re.compile(r"[\uac00-\ud7a3]")
_HAN = re.compile("[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3041-\u30ff]")
TAG = re.compile(r"<\|[^|]*\|>")
# Whisper 在音樂、安靜片段常見的幻覺句
HALLU = ("thank you for watching", "thanks for watching", "please subscribe", "ご視聴ありがとうございました",
         "字幕由", "请不吝点赞", "amara.org")


def punct(fine: str, rough: str) -> str:
    """fine 較準但沒有標點；把 rough 的標點放到對應的位置"""
    marks = "，。！？,.!?、"
    a, spots = "", []
    for c in rough:
        if c in marks:
            spots.append((len(a), c))
        elif not c.isspace():
            a += c.lower()
    pos = [i for i, c in enumerate(fine) if not c.isspace()]
    b = "".join(fine[i] for i in pos).lower()
    at = {}
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        for k in range(i1, i2 + 1):  # 每個位置對到較準文字的哪裡
            at[k] = j1 + (k - i1 if tag == "equal" else min(k - i1, j2 - j1) if k < i2 else j2 - j1)
    out, last = "", 0
    for k, c in spots:
        j = at.get(k, len(b))
        if j <= last or (0 < j < len(b) and b[j - 1].isascii() and b[j].isascii() and pos[j] == pos[j - 1] + 1):
            continue  # 不要切在英文單字中間
        out += fine[pos[last]:pos[j - 1] + 1].strip() + c
        last = j
    return out + (fine[pos[last]:].strip() if last < len(b) else "")


class Leveler:
    """自動音量：講話太小聲時放大（最多 10 倍），讓切句和辨識都聽得到；正常音量不動"""

    def __init__(self):
        self.lv = 0.1
        self.g = 1.0
        self.floor = 0.0  # 剛剛講話的人的音量 × 0.2：比這個還小聲的碎語不跟著放大

    def __call__(self, x):
        rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
        # 變大聲馬上降；變小聲約半秒升上來，大聲的人講完換小聲的人才不會漏
        if rms > self.lv:
            self.lv += (rms - self.lv) * 0.8
        else:
            self.lv += (max(rms, 0.004, self.floor) - self.lv) * 0.2
        g = min(10.0, max(1.0, 0.06 / max(self.lv, 1e-4)))
        g0, self.g = self.g, g
        if g0 < 1.01 and g < 1.01:
            return x
        return np.clip(x * np.linspace(g0, g, len(x)), -1.0, 1.0).astype(np.float32)  # 平滑過渡，不產生雜音


class Near:
    """分辨「正在講話的人」和旁邊小聲的碎語：和最近講話的人比音量，小很多（約 1/5 以下，實測小 24 分貝全擋、小 18 分貝擋掉一半以上、小 11 分貝以內的人照收）的就不要。
    整場都很小聲時沒有比較對象，照樣收"""
    FAR = 0.22
    IN, W = 0.2, 11  # 同一段裡面的門檻、抹平的長度（×30 毫秒）

    def __init__(self):
        self.past = deque(maxlen=40)  # [(結束時間, 音量)] 最近確定是講話的幾段

    def frames(self, x):
        """每 30 毫秒的音量，前後抹平約 0.3 秒，音節之間的空隙才不會算成小聲"""
        n = len(x) // 480
        if n < 1:
            return np.zeros(0)
        e = (x[:n * 480].reshape(n, 480) ** 2).mean(1)
        return np.sqrt(np.convolve(e, np.ones(self.W) / self.W, "same")) if n >= self.W else np.sqrt(np.full(n, e.mean()))

    def ref(self, now) -> float:
        """now：這段話開始的時間。大聲的人已經停了 5 秒以上，就沒有比較對象（換小聲的人講了）"""
        past = [(t, v) for t, v in list(self.past) if now - t < 15]
        if not past:
            return 0.0
        top = float(np.percentile([v for _, v in past], 80))  # 用偏大聲的那邊：漏掉的碎語混進來也不會把標準拉低
        return top if now - max(t for t, v in past if v >= top * 0.5) < 5 else 0.0

    def loud(self, raw) -> float:
        f = self.frames(raw)
        return float(np.percentile(f, 75)) if len(f) else 0.0  # 用 75%：前一個人的尾音沾到一點也不會被當成大聲

    def __call__(self, raw, x, now, core=None):
        """raw：原本的聲音；x：放大過、要拿去辨識的（同樣長）。core：不含前後多留的部分。回傳（處理好的 x, 音量）"""
        f = self.frames(raw)
        if not len(f):
            return x, 0.0
        top, ref = self.loud(raw if core is None or len(core) < 480 else core), self.ref(now)
        # 同一段裡面：連續 0.45 秒以上都遠比主要的聲音小，是話和話中間夾到的碎語，消掉
        low = f < max(top, min(ref, top * 2)) * self.IN
        y, i = None, 0
        while i < len(low):
            j = i
            while j < len(low) and low[j]:
                j += 1
            if j - i >= 15:
                y = x.copy() if y is None else y
                a, b = (i + 3) * 480 if i else 0, (j - 3) * 480 if j < len(low) else len(x)  # 前後留一點，不切到尾音
                y[a:b] = 0
            i = j + 1
        return (x if y is None else y), top

    def far(self, start, loud) -> bool:
        """整段都是旁邊的碎語"""
        return loud < self.ref(start) * self.FAR

    def add(self, at, loud):
        """真的聽到話才拿來當比較對象（爆炸聲、音效不算）"""
        if loud:
            self.past.append((at, loud))


class Seg(np.ndarray):
    """切好的一段聲音；at＝在整段錄音裡的（開始, 結束）秒數，用來判斷和上一段隔多久"""
    at = None
    loud = None   # （開始, 結束, 音量）：確定是講話後給 Near 當比較對象

    def __new__(cls, x, at=None):
        o = np.asarray(x).view(cls)
        o.at = at
        return o


class Part(np.ndarray):
    """已經依說話者拆過的句子，不用再拆（換人講了，所以沒有 at：不會和上一段接成一句）"""

    def __new__(cls, x):
        return np.asarray(x, dtype=np.float32).view(cls)


class Recognizer:
    def __init__(self, cfg, on_live, on_final, on_notice):
        self.cfg = cfg
        self.on_live = on_live          # (text, lang)
        self.on_final = on_final        # (text, lang, dur_sec)
        self.on_notice = on_notice
        self.q = queue.Queue(maxsize=600)
        self.running = False
        self.paused = False
        self._segs = deque()            # 切好、等著辨識的句子
        self._cv = threading.Condition()
        self.hq = None                  # 韓文高精準模型（載好才有）
        self.second = None              # 顯示卡上重聽一次的模型（ear.py）
        self.auto = self.ear = None
        self.third = None               # 中文重聽
        self.llm_gpu = None
        self.llm_ready = None           # 翻譯模型載好了沒：讓它先佔顯示記憶體
        self.level = 0.0                # 最近的音量、已辨識句數：給設定視窗顯示狀態
        self.count = 0
        self._busy = False
        self._near = None

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="asr").start()

    def stop(self):
        self.running = False
        for e in (self.second, self.third):
            if e:
                e.stop()
        with self._cv:
            self._cv.notify_all()

    def feed(self, samples: np.ndarray):
        if not self.running or self.paused:
            return
        while True:
            try:
                self.q.put_nowait(samples)
                return
            except queue.Full:  # 滿了只丟最舊的 0.1 秒，不要整批清掉
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass

    # ---------- 模型 ----------
    def _load(self):
        import sherpa_onnx
        lang = self.cfg["lang"]
        whisper = need_whisper(lang)
        rec = tg = slid = None
        if lang == "nan":
            self.on_notice("載入台語模型中（約 1.6GB，要等一下）…")
            from .taigi import Taigi
            tg = Taigi(str(models.group_dir("taigi")),
                       threads=4 if saving(self.cfg) else 0)  # 遊戲模式最多 4 條（原本幾乎吃滿整顆 CPU）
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
                    num_threads=1 if saving(self.cfg) else 2))
        else:
            self.on_notice("載入辨識模型中…")
            d = models.group_dir("asr")
            rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"),
                num_threads=2 if self.cfg.get("video") else _thr(self.cfg, 4), use_itn=True, language="" if lang == "auto" else lang,
            )
        return rec, tg, slid

    def _load_ear(self):
        """翻成韓文時固定用「中文」辨識，短句才不會聽成別的語言；但韓國人的短句也會被硬聽成中文，
        所以另外載一份自動偵測，只用來檢查短句是不是韓文"""
        self.ear = self.auto = None
        if self.cfg.get("target") != "ko" and self.cfg["lang"] != "ko":
            return
        import sherpa_onnx
        d = models.group_dir("asr")
        r = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"), num_threads=2, use_itn=True, language="")
        if self.cfg.get("target") == "ko":
            self.ear = r
        else:
            self.auto = r

    def _which(self, x, first: str):
        """選「韓文」時有人講中文：固定當韓文聽會變成假韓文或中韓混雜（「那应该 왕 络问题야」），用自動偵測和重聽確認。
        回傳（中文 或 None, 要不要顯示, 重聽的結果）"""
        from .ear import judge
        if self.auto is None or len(x) < 12800 and not _HAN.search(first):
            return None, True, None
        s = self.auto.create_stream()
        s.accept_waveform(16000, x)
        self.auto.decode_stream(s)
        t = TAG.sub("", s.result.text).strip()
        if not HANGUL.search(first):  # 第一次就整句是中文字
            return t if len(_HAN.findall(t)) >= 2 and not HANGUL.search(t) and not KANA.search(t) else None, True, None
        if len(x) >= 56000:  # 3.5 秒以上：自動偵測不會把韓文當成中文（實測 0/258）
            zh = len(_HAN.findall(t)) >= 4 and not HANGUL.search(t) and not KANA.search(t)
            return t if zh else None, True, None
        heard = self.second.hear(x, "ko") if self.second and self.second.ok and len(x) >= 16000 else None
        k = judge(first, t, heard, len(x) / 16000)
        return (t, True, None) if k == "zh" else (None, k == "ko", heard)

    def _korean(self, x) -> bool:
        if self.ear is None or len(x) > 16000 * 3:
            return False
        s = self.ear.create_stream()
        s.accept_waveform(16000, x)
        self.ear.decode_stream(s)
        t = TAG.sub("", s.result.text)
        return bool(re.search("[\uac00-\ud7a3]", t)) and not re.search("[\u4e00-\u9fff]", t)

    def _load_hq(self):
        """高精準模型：在背景載入，載好之前先用 SenseVoice 出字幕"""
        from .ear import Ear
        one = Ear.wanted(self.cfg)
        if one:
            self.second = Ear(self.cfg, self.llm_ready, llm_gpu=self.llm_gpu)
            self.second.start()
        if Ear.wanted(self.cfg, "eartw"):  # 一個一個載，才知道顯示記憶體還剩多少
            self.third = Ear(self.cfg, (lambda: self.second.ok or self.second.stopped) if one else self.llm_ready, "eartw", self.llm_gpu)
            self.third.start()
        if not self.running:
            self.stop()
        if one:
            return
        if models.use_accent(self.cfg) and models.ready("accent") and not saving(self.cfg):
            try:
                import sherpa_onnx
                d = models.group_dir("accent")
                hq = sherpa_onnx.OfflineRecognizer.from_fire_red_asr(
                    encoder=str(d / "encoder.int8.onnx"), decoder=str(d / "decoder.int8.onnx"), tokens=str(d / "tokens.txt"),
                    num_threads=_thr(self.cfg, 4))
                if self.running:
                    self.hq = hq
            except Exception as e:
                self.on_notice(f"中文口音模型無法載入，改用一般模型：{e}")
            return
        if not models.use_qwen(self.cfg["lang"], self.cfg.get("ko_hq", False)) or not models.ready("qwen"):
            return
        try:
            import sherpa_onnx
            q = models.group_dir("qwen")
            hq = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
                conv_frontend=str(q / "conv_frontend.onnx"), encoder=str(q / "encoder.int8.onnx"),
                decoder=str(q / "decoder.int8.onnx"), tokenizer=str(q / "tokenizer"),
                num_threads=_thr(self.cfg, 4), max_total_len=1024,
                hotwords=glossary.hotwords(self.cfg.get("glossary", "")))
            if self.running:
                self.hq = hq
        except Exception as e:
            self.on_notice(f"韓文高精準模型無法載入，改用一般模型：{e}")

    def _run(self):
        import sherpa_onnx
        lang = self.cfg["lang"]
        whisper = need_whisper(lang)
        taigi = lang == "nan"
        try:
            rec, tg, slid = self._load()
        except Exception as e:
            self.on_notice(f"辨識模型載入失敗：{e}")
            return
        self._load_ear()
        lock = threading.Lock()  # SenseVoice 兩個執行緒共用

        def decode(x, r=None):
            if tg is not None:
                return tg.transcribe(x), "zh"
            r = r or rec
            s = r.create_stream()
            s.accept_waveform(16000, x)
            if r is not rec:
                r.decode_stream(s)
                return s.result.text.strip(), ""  # 沒有語言標記，翻譯時看文字判斷
            with lock:
                r.decode_stream(s)
            tag = getattr(s.result, "lang", "")
            if whisper and not tag:
                tag = lang
                if slid is not None:
                    try:
                        ls = slid.create_stream()
                        ls.accept_waveform(16000, x)
                        tag = slid.compute(ls)
                    except Exception:
                        tag = ""
            return JA_GAP.sub("", TAG.sub("", s.result.text).strip()), tag

        def useful(t):
            if lang == "ko" and KANA.search(t):
                return False  # 選韓文卻出現日文假名：是雜音或聽錯，不要拿去翻
            if lang == "ja" and any("\uac00" <= c <= "\ud7a3" for c in t):
                return False  # 選日文卻出現韓文：同上
            if lang in ("ko", "ja") and t.strip(" .。").lower() == "the":
                return False  # 短雜訊最常被寫成「The.」
            if t.strip(" .。?？") == "그":
                return False  # 爆炸聲這類音效會被寫成單獨一個「그」
            return t and any(c.isalnum() for c in t) and not ((whisper or taigi) and any(h in t.lower() for h in HALLU))

        threading.Thread(target=self._finals, args=(decode, useful, taigi, whisper), daemon=True, name="asr-final").start()

        vc = sherpa_onnx.VadModelConfig()
        vc.silero_vad.model = asset("silero_vad.onnx")
        vc.silero_vad.threshold = 0.3
        vc.silero_vad.min_silence_duration = 0.25  # 等太久會把不同人的話黏成一句
        vc.silero_vad.min_speech_duration = 0.06  # 「네」「응」這種很短的回答也要收
        vc.silero_vad.max_speech_duration = 15.0 if taigi else 8.0 if whisper else 4.5 if self.cfg.get("video") else 6.0
        vc.silero_vad.window_size = 512
        vc.sample_rate = 16000
        vad = sherpa_onnx.VoiceActivityDetector(vc, buffer_size_in_seconds=30)
        self.on_notice("辨識引擎就緒，等待聲音…")
        threading.Thread(target=self._load_hq, daemon=True, name="asr-hq").start()

        level = Leveler()
        near = self._near = Near() if self.cfg.get("near", True) and not taigi else None
        idle = 0.0  # 完全沒有聲音資料的時間（只聽單一程式時，沒人講話就沒有資料）
        rawh = np.zeros(0, dtype=np.float32)  # 沒放大的聲音，和 hist 一一對應，用來比大小聲
        hist, base, last_end = np.zeros(0, dtype=np.float32), 0, 0  # 最近的聲音，切句時前後多留一點
        buf = np.zeros(0, dtype=np.float32)
        live = np.zeros(0, dtype=np.float32)
        pre = np.zeros(0, dtype=np.float32)
        last_partial = 0.0
        last_audio = time.time()
        while self.running:
            try:
                raw = self.q.get(timeout=0.2)
                self.level = max(float(np.abs(raw).max()) if len(raw) else 0.0, self.level * 0.8)
                if near:
                    level.floor = near.ref((base + len(hist)) / 16000 + idle) * near.FAR * 0.7
                chunk = level(raw)
                last_audio = time.time()
            except queue.Empty:
                # 對方講完就完全沒有聲音資料（只聽單一程式時常見）：補靜音，最後一句才會結束
                if self.paused or not 0.5 < time.time() - last_audio < 2.5:
                    idle += 0.2
                    continue
                raw = chunk = np.zeros(3200, dtype=np.float32)
                self.level = 0.0
            buf = np.concatenate([buf, chunk])
            hist = np.concatenate([hist, chunk])
            rawh = np.concatenate([rawh, raw])
            if len(hist) > 16000 * 40:
                base += len(hist) - 16000 * 30
                hist = hist[-16000 * 30:]
                rawh = rawh[-16000 * 30:]
            n = len(buf) // 512 * 512
            for i in range(0, n, 512):
                vad.accept_waveform(buf[i:i + 512])
            buf = buf[n:]

            finished = False
            while not vad.empty():
                seg = np.array(vad.front.samples, dtype=np.float32)
                a, n_seg = vad.front.start, len(seg)
                loud = None
                vad.pop()
                # 前 0.3 秒、後 0.2 秒的真實聲音一起給辨識：開頭的子音和很短的喊話才不會被切掉
                b, e = max(last_end, a - 4800, base), a + len(seg)
                last_end = e
                if not taigi and a >= base:
                    seg = hist[b - base:e - base + 3200].copy()
                    if near:
                        seg, lv = near(rawh[b - base:e - base + 3200], seg, a / 16000 + idle, rawh[a - base:a - base + n_seg])
                        loud = (a / 16000 + idle, (a + n_seg) / 16000 + idle, lv)
                seg = Seg(seg, (a / 16000, (a + n_seg) / 16000))
                seg.loud = loud
                with self._cv:
                    self._segs.append(seg)
                    self._cv.notify()
                finished = True
            if finished:
                live = np.zeros(0, dtype=np.float32)
                continue

            iv = 0.0 if (whisper or taigi) else {"fast": 0.6, "stable": 0.0}.get(self.cfg["live_mode"], 1.5)
            if iv > 0 and self.cfg.get("video"):
                iv = 0.8
            if vad.is_speech_detected():
                if len(live) == 0:
                    live = pre
                live = np.concatenate([live, chunk])[-16000 * 8:]
                now = time.time()
                if iv > 0 and len(live) >= 8000 and now - last_partial >= iv and self.q.qsize() < 5 \
                        and not self._segs and not self._busy:  # 整句優先，忙的時候先不做即時字幕
                    last_partial = now
                    t, l = decode(live)
                    if near and len(rawh) and near.loud(rawh[-len(live):]) < near.ref((base + len(hist) - len(live)) / 16000 + idle) * near.FAR:
                        continue
                    if useful(t) and sum(2 if ord(ch) > 0x2e80 else 1 for ch in t if ch.isalnum()) >= 8:  # 太短的半句（The.／うちの？）翻不出意思
                        self.on_live(t, l)
            else:
                live = np.zeros(0, dtype=np.float32)
                pre = np.concatenate([pre, chunk])[-4800:]

    def _finals(self, decode, useful, taigi, whisper):
        """整句辨識（獨立執行緒）"""
        slow = 0
        split = None
        if not taigi and self.cfg.get("split_spk", True):
            try:
                from .turns import TurnSplitter
                split = TurnSplitter()
            except Exception as e:
                self.on_notice(f"無法分辨說話者：{e}")
        gap = np.zeros(3200, dtype=np.float32)
        half = np.zeros(8000, dtype=np.float32)
        while self.running:
            with self._cv:
                while self.running and not self._segs:
                    self._cv.wait(1.0)
                if not self.running:
                    return
                seg = self._segs.popleft()
                if taigi:
                    # 台語模型每次都要算滿 30 秒，很吃電腦：把排隊中的幾句合成一次辨識（最多約 28 秒）
                    while self._segs and len(seg) + len(self._segs[0]) < 28 * 16000:
                        seg = np.concatenate([seg, gap, self._segs.popleft()])
                wait = sum(len(x) for x in self._segs) / 16000
                skipped = 0
                while wait > 45:  # 真的跟不上才放棄最舊的，而且要講出來
                    wait -= len(self._segs.popleft()) / 16000
                    skipped += 1
            if skipped:
                self.on_notice(f"電腦忙不過來，略過 {skipped} 句")
            self._busy = True
            at, loud = getattr(seg, "at", None), getattr(seg, "loud", None)
            if loud and self._near and self._near.far(loud[0], loud[2]):  # 旁邊小聲的碎語：不辨識、不翻譯。在這裡比，前一句一定已經確認過
                self._busy = False
                continue
            if split and wait < 6 and not isinstance(seg, Part):
                try:
                    parts = split(seg)
                    if len(parts) > 1:
                        at = at and (at[0], at[0])  # 後面換人講了：下一段不要接到這段
                        seg = parts[0]
                        with self._cv:
                            self._segs.extendleft(reversed([Part(p) for p in parts[1:]]))
                except Exception:
                    split = None
            try:
                # 排隊超過 6 秒：這句先用快的模型，不要越拖越慢
                t = ""
                hq = self.hq if wait < 6 else None
                if self.ear is not None and len(seg) < 20000:
                    hq = None  # 一秒左右的短句，口音模型沒有比較準（實測 13.5% 對 12.3%），用快的就好
                rough = ""
                if hq is not None and self.ear is not None:  # 翻成韓文：先用快的確認是中文，再用口音較準的重聽
                    rough, l = decode(seg)
                    if not useful(rough) or HANGUL.search(rough) or KANA.search(rough) or self._korean(seg):
                        hq = None
                        t = rough
                if hq is not None:
                    t0 = time.time()
                    t, l = decode(seg, hq)
                    if rough:
                        n, k = (sum(c.isalnum() for c in x) for x in (t, rough))
                        t = punct(t.lower(), rough) if k <= 2 * n and n <= 2 * k + 2 else rough
                    used = time.time() - t0
                    # 比講話還慢，字幕會越拖越後面：連續三句就改回快的模型
                    slow = slow + 1 if used > max(2.5, len(seg) / 16000) else 0
                    if slow >= 3:
                        self.hq = None
                        self.on_notice("這台電腦跑高精準模型太慢，已自動改用一般模型")
                if not useful(t):
                    # 日文前後補 0.5 秒靜音比較準（實測字錯誤率 9.8%→8.5%）；韓文補了反而變差，不補
                    t, l = decode(np.concatenate([half, seg, half]) if self.cfg["lang"] == "ja" else seg)
                if not useful(t) and len(seg) < 24000 and not taigi and not whisper:
                    t, l = decode(np.concatenate([half, seg, half]))  # 很短的喊話常被聽成日文或空白：補靜音再聽一次
                zh, show, heard = self._which(seg, t) if self.cfg["lang"] == "ko" and wait < 6 and hq is None and (HANGUL.search(t) or _HAN.search(t)) else (None, True, None)
                if not show:
                    continue  # 分不出是中文還是韓文：不顯示，不要亂翻
                if zh:
                    t, l = zh, "<|zh|>"
                elif self.second and self.second.ok and wait < 6 and hq is None and useful(t):
                    t = self.second.again(seg, t, heard)
                if self.third and self.third.ok and wait < 6 and hq is None and useful(t):
                    t = self.third.again(seg, t)
                if useful(t) and (rough or not self._korean(seg)):
                    self.count += 1
                    if loud and self._near:
                        self._near.add(*loud[1:])
                    self.on_final(t, l, len(seg) / 16000, at)
            except Exception as e:
                self.on_notice(f"辨識錯誤：{e}")
            finally:
                self._busy = False
