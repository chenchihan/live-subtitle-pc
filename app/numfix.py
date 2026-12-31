"""數字修正：遊戲裡常用「7 點、3 點」報方位，辨識卻會寫成 7even、3ree、往起點、세 번으로。只做文字比對，不花時間。"""
import re

_EN = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
# 辨識把開頭換成數字、後面卻留著的殘字：7even、3ree
_HALF = re.compile(r"(?<![0-9])(?:(1)ne|(2)wo|(3)h?ree|(4)our|(5)ive|(6)ix|(7)e?ven|(8)i?ght|(9)ine|(10)en|(11)even|(12)elve)\b", re.I)
_EW = "|".join(sorted(_EN, key=len, reverse=True))
_KW = {"원": 1, "투": 2, "쓰리": 3, "스리": 3, "3리": 3, "포": 4, "파이브": 5, "식스": 6, "세븐": 7, "쎄븐": 7, "에잇": 8, "나인": 9, "텐": 10,
       "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열한": 11, "열두": 12, "열": 10,
       "칠": 7, "삼": 3, "육": 6, "구": 9}
_KN = "|".join(sorted(_KW, key=len, reverse=True))
_ZN = {"一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}
_JW = {"ワン": 1, "ツー": 2, "スリー": 3, "フォー": 4, "ファイブ": 5, "シックス": 6, "セブン": 7, "エイト": 8, "ナイン": 9, "テン": 10,
       "さん": 3, "しち": 7, "なな": 7, "ろく": 6, "はち": 8, "じゅう": 10}
_SK = "영일이삼사오육칠팔구"
_JN = "|".join(sorted(_JW, key=len, reverse=True))
_CLOCK = r"o'?\s?clock"


def fix(text: str, lang: str) -> str:
    t = _HALF.sub(lambda m: next(g for g in m.groups() if g), text)
    if lang == "en":
        t = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", t) if re.search(r"\b[A-Za-z]{2,}\d{1,2}\b(?!\w)", t) and not re.search(r"\b(?:hit|mp|ps)\d", t, re.I) else t
        t = re.sub(rf"\b({_EW})(?=\s+{_CLOCK})", lambda m: str(_EN[m[1].lower()]), t, flags=re.I)
        t = re.sub(rf"\b((?:go|come|move|run|back|head)(?:\s+to)?|at)\s+({_EW})(?=\s*(?:[.,!?]|$|now\b|go\b))", lambda m: f"{m[1]} {_EN[m[2].lower()]}", t, flags=re.I)
        t = re.sub(rf"^\s*({_EW})(?=[\s.,!?]*$)", lambda m: str(_EN[m[1].lower()]), t, flags=re.I)
    elif lang == "ko":
        # 「이 십 팔 분」空格切開的漢字數字＋分、秒、年、個：合成 28
        t = re.sub(r"(?<![가-힣])([이삼사오육칠팔구]?)\s?십\s?([일이삼사오육칠팔구]?)\s?(?=(?:분|초|년|개월|퍼|프로)(?!명|위|노|배|석))",
                   lambda m: str((_SK.index(m[1]) if m[1] else 1) * 10 + (_SK.index(m[2]) if m[2] else 0)), t)
        t = re.sub(rf"(?<![가-힣0-9])({_KN})\s?(?:시|어\s?클락)(?=\s|[.,!?]|$|에|로|으로|방향|쪽|반|부터|까지|정각)", lambda m: f"{_KW[m[1]]}시", t)
        # 「세븐으로 가」常被聽成「세 번으로 가」（三次），但韓文不會這樣講
        t = re.sub(r"(?<![가-힣])(?:세\s?번|세븐|쎄븐)(?=으로\s?(?:가|와|오|이동|빠|붙|모|갑|갈))", "7", t)
        t = re.sub(r"(?<![가-힣])(?:쓰리|스리|3리)(?=로\s?(?:가|와|오|이동|빠|붙|모|갑|갈))", "3", t)
        t = re.sub(r"(?<![가-힣])고\s?투\s?(세븐|쎄븐|쓰리|스리|3리)(?![가-힣])", lambda m: f"{_KW[m[1]]}로 가", t)
    elif lang == "ja":
        t = re.sub(rf"(?<![ぁ-んァ-ヶー一-龥])({_JN})\s?(?:時|じ|オクロック|オ・クロック)(?!間|代|期|々|ゃ|ゅ|ょ|め)", lambda m: f"{_JW[m[1]]}時", t)
        t = re.sub(r"(?<![一二三四五六七八九十第])(十一|十二|[二三四五六七八九十])時(?!間|代|期|々|的)", lambda m: f"{_ZN[m[1]]}時", t)
        t = re.sub(r"(?<![ァ-ヶー])(セブン|スリー)(?=[にへ](?:行|来|移動|集|向|寄))", lambda m: str(_JW[m[1]]), t)
    elif lang == "zh":
        t = re.sub(r"(?<=[往去到打守])起(?=[点點](?!站|线|線))", "7", t)
        t = re.sub(r"[网網](?=(?:[一二两兩三四五六七八九十起]|\d{1,2})[点點])", "往", t)
        t = re.sub(r"(?<=往)起(?=[点點])", "7", t)
        t = re.sub(r"(?<![一二三四五六七八九十第有快早晚差])(十[一二]|[二两兩三四五六七八九十])(?=[点點](?:钟|鐘|半|方向|集合|打|出|开|開|见|見|去|走|王|[，。！？,.!?\s]|$))", lambda m: str(_ZN[m[1]]), t)
        t = re.sub(rf"(?<![A-Za-z])({_EW})(?![A-Za-z])", lambda m: str(_EN[m[1].lower()]), t, flags=re.I)
        t = re.sub(rf"(?<=\d)\s*{_CLOCK}", "点", t, flags=re.I)
    return t


_GO = r"(?:가|가요|가자|갑시다|가세요|가주세요|가 주세요|갈게요|이동|이동해|이동해요|이동하세요|이동합시다|이동할게요)"
_COME = r"(?:와|와요|오세요|와주세요|와 주세요)"
_MEET = r"(?:모여|모여요|모이세요|모입시다|집결|집합|합류|합류하세요)"
_KO = re.compile(rf"(\d{{1,2}})(?:시(\s?(?:방향|쪽))?|(?=(?:으로|로)\s*{_GO}$))(?:으로|로|에|에서)?\s*(?:({_GO})|({_COME})|({_MEET})|(적|적 있어|적 있어요|적 와요|적 와|적 온다|적 옵니다))?")
_ENP = re.compile(rf"(?:(let'?s go|go|move|run|head)(?: to)?\s+|(come|back)(?: to)?\s+|(enn?em(?:y|ies)|boss)(?: is| are)? (?:at|on)\s+)?(\d{{1,2}})(\s*{_CLOCK})?(?:[\s,]*(?:now|go|please))*", re.I)


_JA = re.compile(r"(\d{1,2})(?:時(の?(?:方向|方|ほう))?|(?=[にへ]))(?:に|へ|で|から|です|だ)?\s*(?:"
                 r"(行って|行ってください|行く|行くよ|行くぞ|行こう|行きます|行きましょう|移動|移動して|移動してください|移動します|向かって|向かってください)|"
                 r"(来て|来てください)|(集合|集合して|集合してください|集合です|集まって|集まってください)|(敵|敵来た|敵来てる|敵が来た|敵いる|敵がいる|敵です))?")


def whole(text: str, lang: str):
    """整句就是在報方位（「7시로 가」「go to 7 o'clock」）：直接給中文，數字不會被翻錯"""
    t = text.strip(" .,!?。，！？~")
    q = "？" if text.rstrip().endswith("?") else ""
    if lang in ("ko", "ja"):
        m = (_KO if lang == "ko" else _JA).fullmatch(t)
        if m and int(m[1]) <= 24:
            n = m[1] + ("點" if "시" in t[:4] or "時" in t[:4] else "") + ("鐘方向" if m[2] else "")
            return (f"往{n}走" if m[3] else f"來{n}" if m[4] else f"{n}集合" if m[5] else f"{n}有敵人" if m[6] else n) + q
    elif lang == "en":
        m = _ENP.fullmatch(t)
        if m and int(m[4]) <= 24 and (m[5] or m[1] or m[2] or m[3] or t.isdigit()):
            n = m[4] + ("點" if m[5] else "")
            return (f"往{n}走" if m[1] else f"來{n}" if m[2] else (f"王在{n}" if m[3].lower() == "boss" else f"{n}有敵人") if m[3] else n) + q
    return None


_DIG = re.compile(r"\d+")
_CN = "零一二三四五六七八九十"


def _zh_num(v: int) -> str:
    return (_CN[v] if v <= 10 else ("" if v < 20 else _CN[v // 10]) + "十" + (_CN[v % 10] if v % 10 else ""))


def lost(src: str, zh: str):
    """原文裡有、譯文卻沒有的數字"""
    def has(n):
        v = int(n)
        return n in _DIG.findall(zh) or _zh_num(v) in zh or (v == 2 and re.search("[兩两]", zh)) or (v == 30 and "半" in zh) or (v == 15 and "刻" in zh)
    return [n for n in dict.fromkeys(_DIG.findall(src)) if len(n) <= 2 and not has(n)]
