"""NLLB-200（CTranslate2 int8）電腦上離線翻譯：英／日／韓 → 繁體中文，再轉台灣用語。"""
import threading

from . import models, s2t

NLLB = {"en": "eng_Latn", "ja": "jpn_Jpan", "ko": "kor_Hang"}


def lang_of(tag: str, text: str, setting: str) -> str:
    t = (tag or "").lower()
    for k in ("ja", "ko", "en"):
        if k in t:
            return k
    if "zh" in t or "yue" in t:
        return "zh"
    if setting != "auto":
        return setting
    if any("぀" <= c <= "ヿ" for c in text):
        return "ja"
    if any("가" <= c <= "힯" for c in text):
        return "ko"
    if any("一" <= c <= "鿿" for c in text):
        return "zh"
    return "en"


class Translator:
    def __init__(self):
        self._tr = None
        self._sp = None
        self._lock = threading.Lock()

    def load(self):
        import ctranslate2
        import sentencepiece as spm
        d = models.group_dir("mt")
        self._sp = spm.SentencePieceProcessor(model_file=str(d / "sentencepiece.bpe.model"))
        self._tr = ctranslate2.Translator(str(d), device="cpu", compute_type="int8",
                                          inter_threads=1, intra_threads=4)
        s2t.warm_up()

    def translate(self, text: str, lang: str) -> str:
        if lang == "zh":
            return s2t.convert(text)
        src = NLLB.get(lang, "eng_Latn")
        with self._lock:
            toks = [src] + self._sp.encode(text, out_type=str) + ["</s>"]
            r = self._tr.translate_batch([toks], target_prefix=[["zho_Hant"]], beam_size=2,
                                         max_decoding_length=200, repetition_penalty=1.1)
            out = r[0].hypotheses[0][1:]
            zh = self._sp.decode(out)
        return s2t.convert(zh)
