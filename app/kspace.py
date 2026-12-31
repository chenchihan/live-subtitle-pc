"""韓文空格校正：語音辨識常把韓文亂拆（「조 금만 생각 을 하 면서」），翻譯就會整句歪掉。
用 Kiwi 斷詞器（Apache 2.0，離線、每句不到 1 毫秒）重排空格；裝不起來就原樣使用。"""
import re
import threading

_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_kiwi = None
_tried = False
_words = set()
_lock = threading.Lock()


def _get():
    global _kiwi, _tried
    if not _tried:
        _tried = True
        try:
            from kiwipiepy import Kiwi
            _kiwi = Kiwi(num_workers=1)
        except Exception:
            _kiwi = None
    return _kiwi


def fix(text: str, terms=()) -> str:
    """terms：自訂詞庫，裡面的韓文詞不會被拆開"""
    if not _HANGUL.search(text):
        return text
    with _lock:
        k = _get()
        if k is None:
            return text
        try:
            for a, _ in terms:
                if a not in _words and len(a) >= 2 and _HANGUL.fullmatch(a[0]) and " " not in a:
                    _words.add(a)
                    k.add_user_word(a, "NNG")
            longest = lambda t: max(map(len, t.split()), default=0)
            out = k.space(text, reset_whitespace=True)
            if longest(out) >= 7 and longest(out) > longest(text):  # 遇到不認識的名字會黏成一長串：保留原本的空格
                out = k.space(text)
            return re.sub(r" {2,}", " ", out).strip()
        except Exception:
            return text


def called(text: str):
    """被呼叫的人名：「민수야」「지훈아」→ [("민수야", "민수")]"""
    with _lock:
        k = _get()
        if k is None:
            return []
        try:
            t = k.tokenize(text)
        except Exception:
            return []
    return [(a.form + b.form, a.form) for a, b in zip(t, t[1:])
            if a.tag == "NNP" and b.tag == "JKV" and len(a.form) >= 2 and a.end == b.start]


def last_tag(text: str) -> str:
    """最後一個詞的詞性（判斷句子講完了沒）；不能分析就回空字串"""
    with _lock:
        k = _get()
        if k is None:
            return ""
        try:
            t = [x.tag for x in k.tokenize(text) if x.tag[0] != "S"]
        except Exception:
            return ""
    return t[-1] if t else ""
