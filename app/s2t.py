"""簡體 → 台灣繁體（含台灣慣用詞）。字典取自 OpenCC（Apache 2.0），最長詞優先比對。"""
import re

from .paths import asset

_dicts = None


def _load(name):
    m, mx = {}, 1
    with open(asset(name), encoding="utf-8") as f:
        for line in f:
            i = line.find("\t")
            if i > 0:
                k = line[:i]
                m[k] = line[i + 1:].rstrip("\n")
                mx = max(mx, len(k))
    return m, mx


def warm_up():
    global _dicts
    if _dicts is None:
        _dicts = (_load("s2t.txt"), _load("tw.txt"), _load("custom.txt"))


def _apply(d, s):
    m, mx = d
    out, i, n = [], 0, len(s)
    while i < n:
        for L in range(min(mx, n - i), 0, -1):
            v = m.get(s[i:i + L])
            if v is not None:
                out.append(v)
                i += L
                break
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def convert(s: str) -> str:
    if not s:
        return s
    warm_up()
    st, tw, cu = _dicts
    return re.sub("(?<=[我你他她誰們])乾的", "幹的", _apply(cu, _apply(tw, _apply(st, s))))  # 他干的


_YUE = [("佢哋", "他們"), ("我哋", "我們"), ("你哋", "你們"), ("唔係", "不是"), ("係唔係", "是不是"), ("點解", "為什麼"), ("乜嘢", "什麼"),
        ("而家", "現在"), ("邊個", "誰"), ("邊度", "哪裡"), ("嗰個", "那個"), ("呢個", "這個"), ("冇", "沒有"), ("嘅", "的"), ("喺", "在"),
        ("佢", "他"), ("咗", "了"), ("唔", "不"), ("啲", "些"), ("嚟", "來"), ("咁", "這樣"), ("嗰", "那"), ("俾", "給"), ("睇", "看"),
        ("嘢", "東西"), ("咩", "什麼"), ("喎", "喔"), ("㗎", "的"), ("嘞", "了"), ("噉", "這樣"), ("攞", "拿"), ("搵", "找")]
_YUE_ONLY = re.compile("[嘅喺佢哋咗嗰啲嚟冇咁嘢㗎噉攞搵睇]")


def mandarin(s: str) -> str:
    """沒有選粵語時，辨識偶爾會寫成粵語字（嘅、喺、佢哋…）：換成一般中文"""
    if not _YUE_ONLY.search(s):
        return s
    s = re.sub(r"(?<![關关联聯])係", "是", s.replace("唔係", "不是"))
    for a, b in _YUE:
        s = s.replace(a, b)
    return s
