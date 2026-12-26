"""擷取「電腦正在播放的聲音」（Windows WASAPI loopback），轉成 16kHz 單聲道 float32。"""
import threading
import time
import warnings

import numpy as np

RATE = 16000
# 依序嘗試的取樣率：多數電腦是 48000，不少筆電內建喇叭是 44100（只用 48000 會出現「invalid argument」）
RATES = (48000, 44100, 96000, 88200, 32000, 16000)


def _lowpass(fs, taps=63, cutoff=7600.0):
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * min(cutoff, fs * 0.45) / fs * n) * np.hamming(taps)
    return (h / h.sum()).astype(np.float32)


class Resampler:
    """任意取樣率 → 16kHz：先低通，再用線性內插取樣（保留狀態，區塊之間不會有接縫雜音）"""

    def __init__(self, src):
        self.src = src
        self.step = src / RATE
        self.h = _lowpass(src)
        self.tail = np.zeros(len(self.h) - 1, dtype=np.float32)
        self.pos = 0.0      # 下一個輸出點在「本區塊濾波後資料」中的位置
        self.prev = 0.0     # 上一區塊最後一個濾波後樣本（內插跨區塊用）

    def __call__(self, x):
        if self.src == RATE:
            return x.astype(np.float32)
        y = np.concatenate([self.tail, x])
        self.tail = y[-(len(self.h) - 1):]
        f = np.convolve(y, self.h, mode="valid").astype(np.float32)
        g = np.concatenate([[self.prev], f])          # g[0] 是上一區塊的最後一點
        idx = np.arange(self.pos, len(f), self.step) + 1.0
        out = np.interp(idx, np.arange(len(g)), g)
        self.pos = (idx[-1] - 1.0 + self.step - len(f)) if len(idx) else self.pos - len(f)
        self.prev = float(f[-1]) if len(f) else self.prev
        return out.astype(np.float32)


def boost_thread():
    """收音很輕但不能等：就算開了遊戲模式，這個執行緒也要優先"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), 2)  # THREAD_PRIORITY_HIGHEST
    except Exception:
        pass


class LoopbackCapture:
    """on_chunk(samples: np.ndarray float32 16kHz) 約每 0.1 秒呼叫一次"""

    def __init__(self, on_chunk, on_error=None):
        self.on_chunk = on_chunk
        self.on_error = on_error or (lambda m: None)
        self.running = False

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="loopback").start()

    def stop(self):
        self.running = False

    @staticmethod
    def _loopback_of(sc, spk):
        # 用裝置 ID 找「喇叭的錄音（loopback）」。不能用名稱找：藍牙耳機的喇叭和麥克風常常同名，
        # 會誤抓到真的麥克風（電腦跳出麥克風使用中、又聽不到影片聲音）
        return next((m for m in sc.all_microphones(include_loopback=True)
                     if m.isloopback and m.id == spk.id), None)

    def _run(self):
        import soundcard as sc
        warnings.filterwarnings("ignore", module="soundcard")
        boost_thread()
        name = ""
        while self.running:
            try:
                spk = sc.default_speaker()
                name = spk.name
                mic = self._loopback_of(sc, spk)
                if mic is None:
                    raise RuntimeError(f"找不到「{name}」的播放錄音，請到 Windows 音效設定換一個輸出裝置試試")
                last_err = None
                for rate, buf in [(r, r // 2) for r in RATES] + [(r, r // 10) for r in RATES]:
                    try:
                        self._record(sc, mic, rate, name, buf)
                        last_err = None
                        break
                    except Exception as e:  # 這個取樣率開不起來 → 換下一個
                        last_err = e
                        if not self.running:
                            break
                if last_err is not None:
                    raise last_err
            except Exception as e:
                hint = ""
                if any(k in name for k in ("Hands-Free", "免持", "Headset")):
                    hint = "（藍牙耳機請在 Windows 音效設定選「立體聲／Stereo」那個輸出，不要選「免持／Hands-Free」）"
                self.on_error(f"擷取聲音失敗：{e}{hint}")
                time.sleep(2)

    def _record(self, sc, mic, rate, name, buf):
        rs = Resampler(rate)
        with mic.recorder(samplerate=rate, blocksize=buf) as rec:  # 大一點的緩衝：電腦忙的時候才不會掉聲音
            last_check = time.time()
            while self.running:
                data = rec.record(numframes=rate // 10)
                x = data.mean(axis=1) if data.ndim == 2 else data
                self.on_chunk(rs(x.astype(np.float32)))
                # 換了輸出裝置（插耳機、切喇叭）就重新接上
                if time.time() - last_check > 3:
                    last_check = time.time()
                    if sc.default_speaker().name != name:
                        return
