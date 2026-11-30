"""CI 端對端測試：真的下載模型，測 SenseVoice 辨識與 NLLB 翻譯（在 Linux runner 上跑）。"""
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import models  # noqa: E402
from app.translate import Translator, lang_of  # noqa: E402

for g in ("asr", "mt", "whisper"):
    (models.group_dir(g) / "ok").write_text("1")

t = Translator()
t.load()
for text, lang in [("How are you doing today? I can't believe we finally made it.", "en"),
                   ("今日はとても楽しかったです。また会いましょう。", "ja"),
                   ("오늘 정말 즐거웠어요. 다음에 또 만나요.", "ko"),
                   ("这个视频的软件质量很好", "zh"),
                   ("Bonjour, comment allez-vous aujourd'hui ? Il fait très beau.", "fr"),
                   ("Hôm nay trời rất đẹp, chúng ta đi dạo nhé.", "vi"),
                   ("Сегодня очень хорошая погода.", "ru"),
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

# Whisper 多語言：自動判斷語言＋語言識別
w = models.group_dir("whisper")
enc, dec = str(w / "small-encoder.int8.onnx"), str(w / "small-decoder.int8.onnx")
wr = sherpa_onnx.OfflineRecognizer.from_whisper(encoder=enc, decoder=dec, tokens=str(w / "small-tokens.txt"),
                                                language="", task="transcribe", num_threads=2)
slid = sherpa_onnx.SpokenLanguageIdentification(sherpa_onnx.SpokenLanguageIdentificationConfig(
    whisper=sherpa_onnx.SpokenLanguageIdentificationWhisperConfig(encoder=enc, decoder=dec), num_threads=2))
for wav in sorted(Path(sys.argv[1]).glob("*.wav")):
    with wave.open(str(wav)) as f:
        x = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        sr = f.getframerate()
    s = wr.create_stream()
    s.accept_waveform(sr, x)
    wr.decode_stream(s)
    ls = slid.create_stream()
    ls.accept_waveform(sr, x)
    tag = slid.compute(ls)
    text = s.result.text
    print("whisper", wav.name, repr(getattr(s.result, "lang", "")), tag, text, "→", t.translate(text, lang_of(tag, text, "multi")))
    assert text.strip(), wav.name
print("whisper ok")

# 讀畫面字幕：RapidOCR 讀出畫面上的日文／英文字幕
import subprocess  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from rapidocr import LangRec, RapidOCR  # noqa: E402
from app.screen import ocr_lang  # noqa: E402
font = subprocess.run(["fc-match", "-f", "%{file}", ":lang=ja"], capture_output=True, text=True).stdout
for txt, lang in [("今日はとても楽しかったです", "ja"), ("I can't believe we finally made it", "en"),
                  ("Bonjour, comment allez-vous", "fr")]:
    img = Image.new("RGB", (1000, 160), (20, 20, 20))
    ImageDraw.Draw(img).text((40, 50), txt, fill="white", font=ImageFont.truetype(font, 44))
    eng = RapidOCR(params={"Rec.lang_type": LangRec(ocr_lang(lang)), "Global.model_root_dir": str(models.MODEL_DIR / "ocr"),
                           "Global.log_level": "error"})
    (models.MODEL_DIR / "ocr").mkdir(parents=True, exist_ok=True)
    r = eng(np.array(img))
    got = "".join(r.txts or [])
    print("ocr", lang, got, "→", t.translate(got, lang_of("", got, lang)))
    assert got, lang
print("ocr ok")
