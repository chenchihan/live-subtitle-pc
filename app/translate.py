"""NLLB-200（CTranslate2 int8）電腦上離線翻譯：20 多種語言 → 繁體中文，再轉台灣用語。"""
import re
import threading

from . import glossary, models, phrases, s2t, zhko

NLLB = {
    "en": "eng_Latn", "ja": "jpn_Jpan", "ko": "kor_Hang",
    "fr": "fra_Latn", "de": "deu_Latn", "es": "spa_Latn", "pt": "por_Latn", "it": "ita_Latn",
    "ru": "rus_Cyrl", "uk": "ukr_Cyrl", "pl": "pol_Latn", "nl": "nld_Latn", "sv": "swe_Latn",
    "tr": "tur_Latn", "ar": "arb_Arab", "hi": "hin_Deva", "vi": "vie_Latn", "th": "tha_Thai",
    "id": "ind_Latn", "ms": "zsm_Latn", "tl": "tgl_Latn",
    # 其他 Whisper 認得、NLLB 也支援的常見語言
    "fa": "pes_Arab", "he": "heb_Hebr", "el": "ell_Grek", "cs": "ces_Latn", "hu": "hun_Latn",
    "ro": "ron_Latn", "da": "dan_Latn", "fi": "fin_Latn", "no": "nob_Latn", "bn": "ben_Beng",
    "ta": "tam_Taml", "ur": "urd_Arab", "my": "mya_Mymr", "km": "khm_Khmr", "lo": "lao_Laoo",
    "mn": "khk_Cyrl", "ne": "npi_Deva", "si": "sin_Sinh", "sw": "swh_Latn", "ca": "cat_Latn",
    "bg": "bul_Cyrl", "hr": "hrv_Latn", "sr": "srp_Cyrl", "sk": "slk_Latn",
}
NO_SPACE = {"ja", "zh", "th", "lo", "km", "my"}  # 不用空白分詞的語言


def lang_of(tag: str, text: str, setting: str) -> str:
    # 先看文字：夾雜的句子常被標成「中文」，但裡面其實有韓文、日文，照標記會整句漏翻
    if any("\uac00" <= c <= "\ud7a3" for c in text):
        return "ko"
    if any("\u3041" <= c <= "\u30ff" for c in text):
        return "ja"
    t = (tag or "").lower().strip("<|> ")
    if "zh" in t or "yue" in t:
        return "zh"
    if t in NLLB and t not in ("ko", "ja"):
        return t
    if any("\u4e00" <= c <= "\u9fff" for c in text) and (setting == "ja" or (setting == "auto" and t == "ja" and phrases.whole(text, "ja"))):
        return "ja"  # 「大丈夫」「了解」：沒有假名的日文，不要當成中文
    if setting in ("zh", "yue", "nan"):
        return "zh"
    if setting == "ko" or t in ("ko", "ja"):  # 沒有韓文、日文字：照實際文字決定
        if any("\u4e00" <= c <= "\u9fff" for c in text):
            return "zh"
        return "en" if any(c.isascii() and c.isalpha() for c in text) else "ko"
    if setting not in ("auto", "multi"):
        return setting
    if any("぀" <= c <= "ヿ" for c in text):
        return "ja"
    if any("가" <= c <= "힯" for c in text):
        return "ko"
    if any("一" <= c <= "鿿" for c in text):
        return "zh"
    if any("Ѐ" <= c <= "ӿ" for c in text):
        return "ru"
    if any("؀" <= c <= "ۿ" for c in text):
        return "ar"
    if any("฀" <= c <= "๿" for c in text):
        return "th"
    if any("ऀ" <= c <= "ॿ" for c in text):
        return "hi"
    return "en"


_SENT = re.compile(r"(?<=[.!?。！？])\s*")
_CLAUSE = re.compile(r"(?<=[,，、;；])\s*")
_TRAIL = "。．.，,、；;：: "
_HALF = {",": "，", "?": "？", "!": "！", ";": "；", ":": "："}


def pieces(text: str, lang: str):
    """NLLB 遇到多句或長句容易漏翻：先按句號切，長句再按逗號切。回傳 [(片段, 後面接的標點)]"""
    out = []
    for sent in [x for x in _SENT.split(text.strip()) if x.strip()]:
        spaced = lang not in NO_SPACE and lang != "ko"
        n = len(sent.split()) if spaced else len(sent)
        parts = [x for x in _CLAUSE.split(sent) if x.strip()] if n > (14 if spaced else 26) else [sent]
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

    def load(self, threads: int = 4):
        import ctranslate2
        import sentencepiece as spm
        d = models.group_dir("mt")
        self._sp = spm.SentencePieceProcessor(model_file=str(d / "sentencepiece.bpe.model"))
        self._tr = ctranslate2.Translator(str(d), device="cpu", compute_type="int8",
                                          inter_threads=1, intra_threads=threads)
        s2t.warm_up()

    def translate(self, text: str, lang: str, terms=()) -> str:
        """terms：自訂詞庫 [(原文, 中文)]"""
        if lang == "zh":
            return s2t.convert(text)
        masked, codes = glossary.mask(text, terms)
        if codes:
            zh = glossary.unmask(self._nllb(masked, lang), codes)
            if zh:
                return zh
        return self._nllb(text, lang)  # 沒用到詞庫，或代號被翻掉了：照原文翻

    def translate_ko(self, text: str, pats) -> str:
        """中文 → 韓文"""
        masked, codes = zhko.mask(text, pats)
        ko = zhko.unmask(self._ko(masked), codes) if codes else None
        return ko or self._ko(text)

    def _ko(self, text: str) -> str:
        ps = pieces(zhko.simp(text), "zh")
        outs = self._batch([p for p, _ in ps], "zho_Hans" if re.search("[\u4e00-\u9fff]", text) else "eng_Latn", "kor_Hang") if ps else []
        return " ".join(o.strip() for o in outs if o.strip())

    def _nllb(self, text: str, lang: str) -> str:
        src = NLLB.get(lang, "eng_Latn")
        ps = pieces(text, lang)
        if not ps:
            return ""
        # 實測：NLLB 輸出「簡體」比直接輸出繁體完整很多（繁體常漏翻），所以先翻簡體再轉台灣繁體
        outs = [tidy(o) for o in self._batch([p for p, _ in ps], src, "zho_Hans")]
        zh = "".join(o + ("" if o[-1] in "？！" else sep) for o, (_, sep) in zip(outs, ps) if o).rstrip("。，")
        return s2t.convert(zh)

    def _batch(self, ps, src, to):
        with self._lock:
            batch = [[src] + self._sp.encode(p, out_type=str) + ["</s>"] for p in ps]
            r = self._tr.translate_batch(batch, target_prefix=[[to]] * len(batch), beam_size=4,
                                         max_decoding_length=160, repetition_penalty=1.1,
                                         disable_unk=True)  # 不會的字不要輸出「⁇」
            return [self._sp.decode(x.hypotheses[0][1:]) for x in r]
