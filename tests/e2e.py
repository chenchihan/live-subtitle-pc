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

# 自訂詞庫：印出有無詞庫的差別；指定的中文要出現
from app import glossary  # noqa: E402
terms = glossary.parse(glossary.GAME_KO)
ko = ["보스 언제 나와요?", "오늘 저녁에 길드 레이드 있어요.", "힐러가 부족해요. 빨리 와주세요.",
      "공성전 준비 다 됐어?", "이 사냥터는 사람이 너무 많아.", "다이아로 버프 샀어요."]
good = 0
for text in ko:
    a, b = t.translate(text, "ko"), t.translate(text, "ko", terms)
    good += all(w in b for _, w in glossary.hits(terms, text))
    print("詞庫", text, "| 無：", a, "| 有：", b)
print(f"詞庫命中 {good}/{len(ko)}")
assert good >= len(ko) - 1

# 韓文高精準模型：用程式自己的下載器真的抓一次（含檢查碼），再走一遍完整收音流程，小聲也要聽得到
import time  # noqa: E402
import urllib.request  # noqa: E402
from app import asr, config  # noqa: E402
cfg = config.Config()
cfg.update(lang="ko", source="audio", live_mode="stable", ko_hq=True, hymt=False)
dl = models.Downloader(cfg)
dl.start()
while dl.running:
    time.sleep(1)
assert not dl.error and models.all_ready("ko", "audio", models.extras(cfg)), dl.error
vad = Path(asr.asset("silero_vad.onnx"))
if not vad.exists():
    urllib.request.urlretrieve("https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx", vad)
with wave.open(str(Path(sys.argv[1]) / "ko.wav")) as w:
    ko_wav = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
got = []
r = asr.Recognizer(cfg, lambda *a: None, lambda x, tag, dur, who=None: got.append(x), lambda m: print("notice", m))
r.start()
time.sleep(15)
for lv in (1.0, 0.05):  # 第二次小聲，而且播完就完全沒有資料
    for i in range(0, len(ko_wav), 1600):
        r.feed(ko_wav[i:i + 1600] * lv)
        time.sleep(0.1)
    time.sleep(6)
r.stop()
print("韓文收音", got)
assert sum("생각" in x for x in got) >= 2, got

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

# 讀畫面字幕準確度：模擬 1080p 影片上的字幕（雜亂背景＋半透明黑底白字），字元正確率要 ≥ 90% 才算過
import difflib  # noqa: E402
import subprocess  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from app.screen import make_engine  # noqa: E402

font_path = subprocess.run(["fc-match", "-f", "%{file}", ":lang=ja"], capture_output=True, text=True).stdout
rng = np.random.default_rng(1)
bg = (rng.random((1080, 1920, 3)) * 255).astype(np.uint8)  # 雜亂背景
bg = np.array(Image.fromarray(bg).resize((1920, 1080)).resize((96, 54)).resize((1920, 1080), Image.BILINEAR))
cases = [("今日はとても楽しかったです。また会いましょう", "ja"),
         ("I can't believe we finally made it here", "en"),
         ("오늘 정말 즐거웠어요 다음에 또 만나요", "ko"),
         ("Bonjour, comment allez-vous aujourd'hui", "fr"),
         ("这个视频的软件质量很好", "zh"),
         ("Сегодня очень хорошая погода", "ru")]
(models.MODEL_DIR / "ocr").mkdir(parents=True, exist_ok=True)
worst = 1.0
for txt, lang in cases:
    img = Image.fromarray(bg.copy()).convert("RGBA")
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    f = ImageFont.truetype(font_path, 40)  # YouTube 預設字幕在 1080p 約這個大小
    w = d.textlength(txt, font=f)
    x, y = (1920 - w) / 2, 960
    d.rectangle([x - 10, y - 6, x + w + 10, y + 52], fill=(0, 0, 0, 190))
    d.text((x, y), txt, fill="white", font=f)
    frame = np.array(Image.alpha_composite(img, ov).convert("RGB"))
    crop = frame[900:1060]  # 字幕範圍（和程式一樣：矮範圍放大兩倍）
    crop = np.repeat(np.repeat(crop, 2, axis=0), 2, axis=1)
    r = make_engine(lang, str(models.MODEL_DIR / "ocr"))(crop)
    got = (" " if lang in ("en", "fr", "ru", "ko") else "").join(r.txts or [])
    norm = lambda s: "".join(c for c in s if c.isalnum()).lower()
    acc = difflib.SequenceMatcher(None, norm(txt), norm(got)).ratio()
    worst = min(worst, acc)
    print(f"ocr {lang} 正確率 {acc:.0%}：{got} → {t.translate(got, lang_of('', got, lang))}")
assert worst >= 0.9, f"讀畫面字幕正確率太低：{worst:.0%}"
print("ocr ok")
