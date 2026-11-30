"""擷取「電腦正在播放的聲音」（Windows WASAPI loopback），轉成 16kHz 單聲道 float32。"""
import threading
import time
import warnings

import numpy as np

RATE = 16000
SRC_RATE = 48000


def _lowpass(taps=63, cutoff=7600.0, fs=SRC_RATE):
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cutoff / fs * n) * np.hamming(taps)
    return (h / h.sum()).astype(np.float32)


class LoopbackCapture:
    """on_chunk(samples: np.ndarray float32 16kHz) 約每 0.1 秒呼叫一次"""

    def __init__(self, on_chunk, on_error=None):
        self.on_chunk = on_chunk
        self.on_error = on_error or (lambda m: None)
        self.running = False
        self._h = _lowpass()
        self._tail = np.zeros(len(self._h) - 1, dtype=np.float32)
        self._phase = 0

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="loopback").start()

    def stop(self):
        self.running = False

    def _resample(self, x):
        # 48k → 16k：先低通再每 3 點取 1 點（保留濾波器狀態避免接縫雜音）
        y = np.concatenate([self._tail, x])
        self._tail = y[-(len(self._h) - 1):]
        f = np.convolve(y, self._h, mode="valid")
        out = f[self._phase::3]
        self._phase = (self._phase - len(f)) % 3
        return out.astype(np.float32)

    def _run(self):
        import soundcard as sc
        warnings.filterwarnings("ignore", module="soundcard")
        while self.running:
            try:
                spk = sc.default_speaker()
                mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
                name = spk.name
                with mic.recorder(samplerate=SRC_RATE, blocksize=SRC_RATE // 10) as rec:
                    last_check = time.time()
                    while self.running:
                        data = rec.record(numframes=SRC_RATE // 10)
                        x = data.mean(axis=1) if data.ndim == 2 else data
                        self.on_chunk(self._resample(x.astype(np.float32)))
                        # 換了輸出裝置（插耳機、切喇叭）就重新接上
                        if time.time() - last_check > 3:
                            last_check = time.time()
                            if sc.default_speaker().name != name:
                                break
            except Exception as e:
                self.on_error(f"擷取聲音失敗：{e}")
                time.sleep(2)
