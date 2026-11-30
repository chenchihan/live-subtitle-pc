"""CI 端對端測試：真的下載模型，測 SenseVoice 辨識與 NLLB 翻譯（在 Linux runner 上跑）。"""
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import models  # noqa: E402
from app.translate import Translator, lang_of  # noqa: E402

for g in ("asr", "mt"):
    (models.group_dir(g) / "ok").write_text("1")

t = Translator()
t.load()
for text, lang in [("How are you doing today? I can't believe we finally made it.", "en"),
                   ("今日はとても楽しかったです。また会いましょう。", "ja"),
                   ("오늘 정말 즐거웠어요. 다음에 또 만나요.", "ko"),
                   ("这个视频的软件质量很好", "zh"),
                   ("The tribal chieftain called for the boy and presented him with 50 pieces of gold, and then he left the village forever.", "en")]:
    zh = t.translate(text, lang)
    print(lang, "→", zh)
    assert zh and any("一" <= c <= "鿿" for c in zh), zh

import sherpa_onnx  # noqa: E402
d = models.group_dir("asr")
rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"),
                                                     num_threads=2, use_itn=True)
for wav in sorted(Path(sys.argv[1]).glob("*.wav")):
    with wave.open(str(wav)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        sr = w.getframerate()
    s = rec.create_stream()
    s.accept_waveform(sr, x)
    rec.decode_stream(s)
    r = s.result
    lang = lang_of(r.lang, r.text, "auto")
    print(wav.name, r.lang, r.text, "→", t.translate(r.text, lang))
print("e2e ok")
