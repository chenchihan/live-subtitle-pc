"""NLLB-200（CTranslate2 int8）電腦上離線翻譯：英／日／韓 → 繁體中文，再轉台灣用語。"""
import re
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


_SENT = re.compile(r"(?<=[.!?。！？])\s*")
_CLAUSE = re.compile(r"(?<=[,，、;；])\s*")
_TRAIL = "。．.，,、；;：: "
_HALF = {",": "，", "?": "？", "!": "！", ";": "；", ":": "："}


def pieces(text: str, lang: str):
    """NLLB 遇到多句或長句容易漏翻：先按句號切，長句再按逗號切。回傳 [(片段, 後面接的標點)]"""
    out = []
    for sent in [x for x in _SENT.split(text.strip()) if x.strip()]:
        n = len(sent.split()) if lang == "en" else len(sent)
        parts = [x for x in _CLAUSE.split(sent) if x.strip()] if n > (14 if lang == "en" else 26) else [sent]
        for i, p in enumerate(parts):
            out.append((p.strip(), "，" if i < len(parts) - 1 else "。"))
    return out


def tidy(zh: str) -> str:
    zh = zh.strip().strip(_TRAIL)
    zh = "".join(_HALF.get(c, c) for c in zh)
    return re.sub(r"(?<=[\u4e00-\u9fff])\.(?=[\u4e00-\u9fff])", "。", zh)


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
        ps = pieces(text, lang)
        if not ps:
            return ""
        with self._lock:
            batch = [[src] + self._sp.encode(p, out_type=str) + ["</s>"] for p, _ in ps]
            # 實測：NLLB 輸出「簡體」比直接輸出繁體完整很多（繁體常漏翻），所以先翻簡體再轉台灣繁體
            r = self._tr.translate_batch(batch, target_prefix=[["zho_Hans"]] * len(batch), beam_size=4,
                                         max_decoding_length=160, repetition_penalty=1.1)
            outs = [tidy(self._sp.decode(x.hypotheses[0][1:])) for x in r]
        zh = "".join(o + ("" if o[-1] in "？！" else sep) for o, (_, sep) in zip(outs, ps) if o).rstrip("。，")
        return s2t.convert(zh)
