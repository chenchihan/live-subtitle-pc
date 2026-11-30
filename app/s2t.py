"""簡體 → 台灣繁體（含台灣慣用詞）。字典取自 OpenCC（Apache 2.0），最長詞優先比對。"""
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
    return _apply(cu, _apply(tw, _apply(st, s)))
