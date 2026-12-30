"""Gemini 輔助翻譯：辨識照樣在電腦上做，只把辨識好的「一句文字」送出去翻成台灣繁中。

省額度：常用句（phrases.py）和翻過的句子不送；詞庫只附這句用到的詞。
設定的模型額度用完時，自動換同一把金鑰的 Gemma 4（免費次數多很多）；都不行才回 None，改用電腦翻譯。"""
import datetime
import json
import re
import time
import urllib.error
import urllib.request

from .config import LANG_LABEL
from . import glossary, s2t, zhko

DEFAULT_MODEL = "gemini-3.5-flash-lite"
BACKUP_MODEL = "gemma-4-26b-a4b-it"


def _tomorrow() -> float:
    """每日額度在太平洋時間午夜重置（取 UTC 08:05，夏令時間也已過）"""
    now = datetime.datetime.now(datetime.timezone.utc)
    t = now.replace(hour=8, minute=5, second=0, microsecond=0)
    return (t if t > now else t + datetime.timedelta(days=1)).timestamp()


class GeminiTranslator:
    def __init__(self, cfg, on_notice):
        self.cfg = cfg
        self.on_notice = on_notice
        self.history = []        # 最近幾句（原文, 中文），給上下文
        self.to = cfg["target"]
        self.cache = {}          # 翻過的句子（只在記憶體，關掉程式就沒了）
        self.pause = {}          # 模型 → 暫停到什麼時候
        self.why = {}            # 模型 → 暫停原因（給設定視窗顯示）
        self.used = 0            # 這次開程式送出的次數
        self.last = ""           # 最近成功的模型

    def enabled(self):
        return bool(self.cfg.get("gemini_tr")) and bool(self.cfg.get("gemini_key", "").strip())

    def models(self):
        m = (self.cfg.get("gemini_model") or DEFAULT_MODEL).strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", m):  # 模型名稱只允許安全字元
            m = DEFAULT_MODEL
        return list(dict.fromkeys([m, BACKUP_MODEL]))

    def status(self) -> str:
        now = time.time()
        ok = [m for m in self.models() if self.pause.get(m, 0) <= now]
        s = f"已送 {self.used} 次，" + (f"使用 {ok[0]}" if ok else "額度用完，改用電腦翻譯")
        off = [f"{m} {self.why.get(m, '')}" for m in self.models() if m not in ok]
        return s + (f"（{'、'.join(off)}）" if off else "")

    def _prompt(self, text, lang):
        if self.cfg["target"] == "ko":
            p = ("把這句中文語音字幕（可能夾雜英文）翻成韓文：自然的口語，用해요체，只回翻譯，不要註解或引號，不要留下中文字；"
                 "語音辨識可能有錯字，依讀音和上下文推測。\n")
            topic = self.cfg.get("topic", "").strip()[:100]
            p += f"情境：{topic}\n" if topic else ""
            found = zhko.hits(zhko.terms(self.cfg.get("glossary", "")), text)
            p += "用語：" + "、".join(f"{a}={b}" for a, b in found) + "\n" if found else ""
            p += "前文：" + " / ".join(f"{a}→{b}" for a, b in self.history) + "\n" if self.history else ""
            return p + "句子：" + text
        src = "外語" if lang in ("auto", "multi") else LANG_LABEL.get(lang, "外語")
        p = (f"把這句{src}語音字幕翻成台灣繁體中文：口語自然，只回翻譯，不要註解或引號，不要夾雜外文單字；"
             "人名、暱稱、遊戲 ID 照原文。語音辨識可能有錯字，依讀音和上下文推測。\n")
        if lang == "ko":
            p += "韓文常省略主詞，依上下文判斷人稱，不要亂加「我」或「你」。\n"
        topic = self.cfg.get("topic", "").strip()[:100]
        if topic:
            p += f"情境：{topic}\n"
        found = glossary.hits(glossary.parse(self.cfg.get("glossary", "")), text)
        if found:
            p += "用語：" + "、".join(f"{a}={b}" for a, b in found) + "\n"
        if self.history:
            p += "前文：" + " / ".join(f"{a}→{b}" for a, b in self.history) + "\n"
        return p + "句子：" + text

    def translate(self, text, lang, timeout=6):
        """timeout：電腦上有好的備援時，不用等 Gemini 太久"""
        text = text.strip()
        if not self.enabled() or not text:
            return None
        to = self.cfg["target"]
        if to != self.to:  # 切換翻譯方向：前文不能混用
            self.to, self.history = to, []
        k = (to, lang, re.sub(r"\W+", "", text).lower())
        if k in self.cache:
            return self.cache[k]
        for m in self.models():
            if self.pause.get(m, 0) > time.time():
                continue
            zh = self._ask(m, self._prompt(text, lang), timeout)
            if zh:
                zh = zhko.clean(zh, text) if to == "ko" else s2t.convert(zh)
                if not zh:
                    return None
                self.last = m
                self.history = (self.history + [(text, zh)])[-4:]
                if len(self.cache) > 3000:
                    self.cache.clear()
                self.cache[k] = zh
                return zh
        return None

    def _stop(self, m, sec, why, notice=True):
        first = self.pause.get(m, 0) < time.time() - 600
        self.pause[m], self.why[m] = time.time() + sec, why
        if notice and first:
            rest = [x for x in self.models() if self.pause.get(x, 0) <= time.time()]
            self.on_notice(f"{m} {why}，" + (f"改用 {rest[0]}" if rest else "改用電腦翻譯"))

    def _ask(self, m, prompt, timeout):
        conf = {"temperature": 0.2, "maxOutputTokens": 200}
        if m.startswith("gemma-4"):
            conf["thinkingConfig"] = {"thinkingLevel": "minimal"}  # 不要先思考，字幕才來得及
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
            data=json.dumps({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": conf}).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.cfg["gemini_key"].strip()})
        self.used += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                parts = json.loads(r.read().decode("utf-8"))["candidates"][0]["content"]["parts"]
            out = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return " ".join(out.split()).strip("「」\" ") or None
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", "ignore")
            except Exception:
                body = ""
            if e.code == 429 and re.search(r"per_?day", body, re.I):
                self._stop(m, _tomorrow() - time.time(), "今天額度用完")
            elif e.code == 429:
                d = re.search(r'"retryDelay":\s*"(\d+)', body)
                self._stop(m, min(120, int(d[1]) + 1 if d else 30), "太頻繁", notice=False)
            elif e.code == 404:
                self._stop(m, 86400, "找不到這個模型")
            elif e.code in (400, 401, 403):
                self._stop(m, 600, "金鑰或設定有問題")
            else:
                self._stop(m, 20, f"錯誤 {e.code}", notice=False)
        except Exception:
            self._stop(m, 10, "連線逾時", notice=False)
        return None
