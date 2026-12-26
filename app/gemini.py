"""Gemini 輔助翻譯：辨識照樣在電腦上做，只把辨識好的「一句文字」送 Gemini 翻成台灣繁中。
失敗（額度用完、沒網路、Key 錯）就回 None，由呼叫端改用電腦上的 NLLB 翻譯。"""
import json
import re
import time
import urllib.error
import urllib.request

from .config import LANG_LABEL
from . import glossary, s2t

DEFAULT_MODEL = "gemini-3.5-flash-lite"


class GeminiTranslator:
    def __init__(self, cfg, on_notice):
        self.cfg = cfg
        self.on_notice = on_notice
        self.history = []        # 最近幾句（原文, 中文），給上下文
        self.pause_until = 0.0
        self.warned = False

    def enabled(self):
        return bool(self.cfg.get("gemini_tr")) and bool(self.cfg.get("gemini_key", "").strip())

    def translate(self, text, lang):
        if not self.enabled() or not text.strip() or time.time() < self.pause_until:
            return None
        key = self.cfg["gemini_key"].strip()
        model = (self.cfg.get("gemini_model") or DEFAULT_MODEL).strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", model):  # 模型名稱只允許安全字元
            model = DEFAULT_MODEL
        src = "外語" if lang in ("auto", "multi") else LANG_LABEL.get(lang, "外語")
        ctx = "\n".join(f"{a} → {b}" for a, b in self.history)
        terms = glossary.parse(self.cfg.get("glossary", ""))[:300]
        topic = self.cfg.get("topic", "").strip()[:200]
        extra = ""
        if lang == "ko":
            extra += ("韓文常省略主詞、語尾分敬語和半語：依上下文補出正確的人稱，不要亂加「我」或「你」，語氣照原文。"
                      "辨識常把發音相近的字寫錯（連音、收尾音），不通順時請用讀音推回原本的詞。\n")
        if topic:
            extra += f"內容情境：{topic}\n"
        if terms:
            extra += "固定詞彙（原文出現這些詞或讀音很像的詞時，一定用指定的中文）：\n" + "\n".join(
                f"{a} = {b}" for a, b in terms) + "\n"
        extra += "輸出只能是中文，不要夾雜韓文、日文或英文單字。\n"
        extra += "但人名、暱稱、遊戲 ID 照原文寫，不要翻譯或音譯。\n"
        prompt = (f"你是影片即時字幕翻譯。把下面這句{src}字幕翻成「台灣繁體中文」：口語自然、用台灣慣用詞、"
                  "不要簡體字、不要加註解或引號，只回翻譯本身。\n語音辨識可能有錯字，請依上下文推測正確意思。\n"
                  + extra
                  + (f"前面幾句（只供參考，不要重翻）：\n{ctx}\n" if ctx else "") + f"要翻的句子：{text}")
        body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                           "generationConfig": {"temperature": 0.2}}).encode()
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=body, headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=6) as r:
                res = json.loads(r.read().decode("utf-8"))
            out = res["candidates"][0]["content"]["parts"][0]["text"].strip().strip("「」\"")
            if not out:
                return None
            zh = s2t.convert(out)
            self.history = (self.history + [(text, zh)])[-8:]
            return zh
        except urllib.error.HTTPError as e:
            self.pause_until = time.time() + (60 if e.code == 429 else 20)
            if not self.warned or e.code != 429:
                self.warned = True
                self.on_notice({429: "Gemini 額度暫時用完，先改用電腦翻譯，1 分鐘後再試",
                                404: f"找不到 Gemini 模型 {model}，先改用電腦翻譯（請到設定改模型名稱）",
                                400: "Gemini API Key 有問題，先改用電腦翻譯",
                                403: "Gemini API Key 有問題，先改用電腦翻譯"}.get(e.code, f"Gemini 翻譯錯誤 {e.code}，先改用電腦翻譯"))
            return None
        except Exception:
            self.pause_until = time.time() + 10
            return None
