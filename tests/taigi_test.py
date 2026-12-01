"""台語模型測試：梅爾頻譜要和 Whisper 官方特徵一致，並實際辨識一段語音"""
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.taigi import Taigi, log_mel  # noqa: E402

model_dir, wav_dir = sys.argv[1], Path(sys.argv[2])


def read(p):
    with wave.open(str(p)) as w:
        assert w.getframerate() == 16000 and w.getsampwidth() == 2, (w.getframerate(), w.getsampwidth())
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        return x.reshape(-1, w.getnchannels()).mean(1)


x = read(wav_dir / "zh.wav")
from transformers import WhisperFeatureExtractor  # noqa: E402
fe = WhisperFeatureExtractor.from_pretrained(model_dir)
print("梅爾頻帶", fe.feature_size)
ref = fe(x, sampling_rate=16000, return_tensors="np").input_features[0]
mine = log_mel(x, fe.feature_size)
diff = float(np.abs(ref - mine).max())
print("mel 差異", diff, ref.shape, mine.shape)
assert ref.shape == mine.shape and diff < 2e-3

t0 = time.time()
tg = Taigi(model_dir)
print(f"載入 {time.time() - t0:.1f}s")
ok = 0
for p in sorted(wav_dir.glob("*.wav")):
    a = read(p)
    t0 = time.time()
    t = tg.transcribe(a)
    print(f"{p.name}（{len(a) / 16000:.1f} 秒音訊，辨識 {time.time() - t0:.1f}s）：{t}")
    if p.name.startswith("zh"):
        assert sum("一" <= c <= "鿿" for c in t) >= 4, t
        ok += 1
assert ok
print("taigi ok")
