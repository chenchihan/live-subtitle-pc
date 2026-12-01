"""台語辨識：聯發科創新基地 Breeze-ASR-26（Whisper large-v2 微調，聽台語直接寫成中文字，可夾雜華語）。
模型轉成 CTranslate2 int8（約 1.6GB），全部在電腦上跑，不上傳。
不用 transformers / torch：梅爾頻譜和 token 解碼都在這裡用 numpy 自己算。"""
import json
import os

import numpy as np

SR = 16000
N_FFT = 400
HOP = 160
N_MELS = 80
N_SAMPLES = 30 * SR   # Whisper 一次吃 30 秒


def _hz_to_mel(f):
    f = np.asarray(f, dtype=np.float64)
    m = f / (200.0 / 3)
    logstep = np.log(6.4) / 27.0
    return np.where(f >= 1000, 15.0 + np.log(np.maximum(f, 1e-10) / 1000.0) / logstep, m)


def _mel_to_hz(m):
    m = np.asarray(m, dtype=np.float64)
    logstep = np.log(6.4) / 27.0
    return np.where(m >= 15, 1000.0 * np.exp(logstep * (m - 15.0)), m * (200.0 / 3))


def mel_filters(n_mels=N_MELS):
    """和 librosa.filters.mel(sr=16000, n_fft=400, n_mels=80)（Slaney）相同"""
    fft = np.linspace(0, SR / 2, 1 + N_FFT // 2)
    mel = _mel_to_hz(np.linspace(_hz_to_mel(0), _hz_to_mel(SR / 2), n_mels + 2))
    fdiff = np.diff(mel)
    ramps = mel[:, None] - fft[None, :]
    w = np.zeros((n_mels, len(fft)))
    for i in range(n_mels):
        lower = -ramps[i] / fdiff[i]
        upper = ramps[i + 2] / fdiff[i + 1]
        w[i] = np.maximum(0, np.minimum(lower, upper))
    w *= (2.0 / (mel[2:n_mels + 2] - mel[:n_mels]))[:, None]
    return w.astype(np.float32)


_FILT = {}
_WIN = np.hanning(N_FFT + 1)[:-1].astype(np.float32)


def log_mel(audio: np.ndarray, n_mels: int = N_MELS) -> np.ndarray:
    """16kHz float32 → (80 或 128, 3000)，和 OpenAI Whisper 的特徵一致（不足 30 秒補零）"""
    if n_mels not in _FILT:
        _FILT[n_mels] = mel_filters(n_mels)
    x = np.zeros(N_SAMPLES, dtype=np.float32)
    a = audio[:N_SAMPLES]
    x[:len(a)] = a
    x = np.pad(x, N_FFT // 2, mode="reflect")
    n = 1 + (len(x) - N_FFT) // HOP
    frames = np.lib.stride_tricks.as_strided(x, (n, N_FFT), (x.strides[0] * HOP, x.strides[0]))
    spec = np.abs(np.fft.rfft(frames * _WIN, axis=1)) ** 2
    spec = spec[:-1].T                       # (201, 3000)
    m = np.log10(np.maximum(_FILT[n_mels] @ spec, 1e-10))
    m = np.maximum(m, m.max() - 8.0)
    return ((m + 4.0) / 4.0).astype(np.float32)


def _byte_decoder():
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


_BD = _byte_decoder()


def detok(tokens) -> str:
    raw = bytearray()
    for t in tokens:
        if t.startswith("<|") and t.endswith("|>"):
            continue
        for ch in t:
            b = _BD.get(ch)
            if b is not None:
                raw.append(b)
    return raw.decode("utf-8", errors="ignore").strip()


def _squash(t: str) -> str:
    """Whisper 偶爾會鬼打牆重複同一段，例如「好好好好好…」或同一句講三次"""
    for n in range(1, 13):
        i = 0
        out = []
        while i < len(t):
            seg = t[i:i + n]
            j = i + n
            rep = 1
            while t[j:j + n] == seg and len(seg) == n:
                j += n
                rep += 1
            lim = 4 if n <= 2 else 3
            out.append(seg * 2 if rep >= lim and not seg.isdigit() else t[i:j])
            i = j
        t = "".join(out)
    return t


class Taigi:
    PROMPT = ["<|startoftranscript|>", "<|zh|>", "<|transcribe|>", "<|notimestamps|>"]

    def __init__(self, model_dir: str, threads: int = 0):
        import ctranslate2
        self.n_mels = N_MELS
        try:  # large-v3 系列用 128 個梅爾頻帶
            with open(os.path.join(model_dir, "preprocessor_config.json"), encoding="utf-8") as fp:
                self.n_mels = int(json.load(fp).get("feature_size", N_MELS))
        except Exception:
            pass
        threads = threads or max(2, (os.cpu_count() or 4) - 1)
        self.m = ctranslate2.models.Whisper(model_dir, device="cpu", compute_type="int8", intra_threads=threads)

    def transcribe(self, audio: np.ndarray) -> str:
        import ctranslate2
        f = ctranslate2.StorageView.from_array(log_mel(audio, self.n_mels)[None])
        r = self.m.generate(f, [self.PROMPT], beam_size=1, max_length=224, suppress_blank=True,
                            repetition_penalty=1.1, no_repeat_ngram_size=0)
        return _squash(detok(r[0].sequences[0]))
