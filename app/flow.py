"""讓字幕前後連貫：
1. 停頓太短、句子還沒說完的兩段，接成一句再翻（韓文、日文的動詞在最後，半句翻出來常常意思相反）
2. 記住前幾句，翻譯時給模型參考，省略的主詞、代名詞才接得上"""
import re
import time

from . import kspace

# 韓文還沒說完：連接語尾、修飾語尾、助詞、冠形詞、接續副詞
_KO_OPEN = {"EC", "ETM", "JKS", "JKO", "JKG", "JKC", "JX", "JC", "JKB", "MM", "MAJ", "XPN"}
_JA_OPEN = re.compile(r"(?:て|で|が|は|を|に|と|も|の|へ|や|から|けど|けれど|ので|のに|たら|れば|なら|って|とか|し|たり|ながら)$")
_ZH_OPEN = re.compile(r"(?:的|因為|所以|但是|可是|不過|然後|如果|還有|而且|或是|或者|就是|把|被|跟|和|在|要|是|讓|給|對|從|比)$")
_EDGE = " .,!。，、！…~"
_ASK = re.compile(r"[?？]\s*$")
MAX = {"ko": 60, "ja": 60, "zh": 45}


def unfinished(text: str, lang: str) -> bool:
    """這段話是不是講到一半"""
    if _ASK.search(text):
        return False
    t = text.strip(_EDGE)
    if not t:
        return False
    if lang == "ko":
        tag = kspace.last_tag(t)
        return tag.split("-")[0] in _KO_OPEN
    if lang == "ja":
        return bool(_JA_OPEN.search(t))
    if lang == "zh":
        return bool(_ZH_OPEN.search(t))
    return False


class Flow:
    """前文與半句。只有翻譯執行緒會用到，不需要鎖"""

    def __init__(self):
        self.clear()

    def clear(self):
        self.past = []       # [(原文, 翻譯, 時間)]
        self.head = ""       # 上一段還沒說完的原文
        self.lang = ""
        self.parts = 0
        self.key = None

    def join(self, text: str, lang: str, gap: float, key=None):
        """回傳（要翻的整句, 是不是接在上一段後面）。gap：和上一段隔幾秒；None 表示不知道或換人講"""
        if key != self.key or lang != self.lang:
            past = self.past if key == self.key else []
            self.clear()
            self.key, self.past, self.lang = key, past, lang
        if not self.head or gap is None or gap > 0.9 or self.parts >= 3 or len(self.head) + len(text) > MAX.get(lang, 0):
            self.parts = 1
            return text, False
        self.parts += 1
        return self.head.rstrip(_EDGE) + ("" if lang in ("ja", "zh") else " ") + text, True

    def done(self, text: str, lang: str, out: str, joined: bool):
        """翻完一句：記進前文；還沒說完就留著等下一段"""
        self.head = text if unfinished(text, lang) else ""
        if joined and self.past:
            self.past.pop()
        if out:
            self.past = (self.past + [(text, out, time.time())])[-4:]

    def context(self, joined=False):
        """最近一分鐘內的前幾句（原文, 翻譯）；接起來重翻時，不含正在重翻的那一句"""
        past = self.past[:-1] if joined else self.past
        now = time.time()
        return [(a, b) for a, b, t in past if now - t < 60][-3:]
