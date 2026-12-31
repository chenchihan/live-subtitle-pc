"""中文聽錯的同音字修正：各地口音（平翹舌、前後鼻音、n/l、h/f、王黃不分）常把遊戲用語和名字聽成別的字。
只改「讀音和詞庫一樣、而且本來就不是常用詞」的地方，一般句子不動。每句不到 1 毫秒。"""
import re

from .paths import asset

_py = _common = None
_FUZZY = [(re.compile(a), b) for a, b in ((r"^zh", "z"), (r"^ch", "c"), (r"^sh", "s"), (r"^n(?=.)", "l"), (r"ng$", "n"), (r"^hu(?=[aeio])", "w"), (r"^hu$", "fu"))]
# 用語本身就和常用詞同音，要看前後文才知道
_RULES = [(re.compile(a), b) for a, b in (
    (r"[黃汪旺亡皇](?=出(?:來)?了|重生|死了|倒了|快出|要出|還沒出|的血)", "王"),
    (r"(?<=打)[黃汪旺皇](?=$|[，。！？,.!?了的嗎吧啊喔])", "王"),
    (r"[忘望王旺網](?=\d{1,2}[點点](?:鐘)?(?:方向)?(?:走|去|跑|衝|撤|移動|集合|前進|過去))", "往"),
    (r"(?<=[搶拿誰到])味道(?!很|真|不|好|怪)", "尾刀"),
    (r"不是(?=[，,]?(?:快點?|趕快)?(?:補我|補血|補他|加血))", "補師"),
    (r"工程(?=戰)", "攻城"),
    (r"(?<=[王呢還])[從蟲]生|從生(?=時間|點|了)", "重生"),
)]


def _load():
    global _py, _common
    _py = {}
    for ln in open(asset("pinyin.txt"), encoding="utf-8"):
        s, _, cs = ln.strip().partition("\t")
        for c in cs:
            _py.setdefault(c, s)
    _common = set(open(asset("words.txt"), encoding="utf-8").read().split())


def _loose(s):
    for a, b in _FUZZY:
        s = a.sub(b, s)
    return s


# 和一般句子太容易撞音的用語（只會、不是、四星…），用一百萬字的評論和新聞試過，只留這些
GAME = ["公會", "會長", "副會長", "公會戰", "血盟", "盟主", "攻城", "攻城戰", "守城", "布洛基", "古迪", "晨曦", "葛林戴伊摩斯", "重生", "重生時間", "復活",
        "集火", "滅團", "團滅", "秒殺", "坦克", "隊友", "課金", "掛機", "傳送", "尾刀手", "世界王", "練功區", "麥克風", "伺服器", "技能書",
        # 台版官方的首領、地名
        "恩特里溫", "飭令走獸", "赫爾金", "塔烏洛斯", "喀勒卡", "拉米亞", "雷米亞", "史萊姆女王", "貝特里溫", "德賽曼特羅", "里賽曼特羅", "時光行者", "蜈蚣女王", "鯊魚牙船長", "鯊魚牙", "貝努喀達", "庫爾塔曼", "蓋爾裴洛", "加納亞克", "薩亞帕倫", "亞拉克奈斯", "路米亞", "因費爾多斯", "克魯斯塔", "阿爾馬努斯", "塔希拉頓", "雷奧萊斯", "波里曼", "摩爾塔納", "墓庫拉", "卡爾扎拉克", "薩利爾", "格溫圖斯", "瑪雷莎", "羅德阿拉恩", "阿拉恩", "灰色漁夫", "陶洛斯", "亡靈君主", "骷髏勳爵", "茱莉亞", "克萊登", "奧芬多爾", "亞茲拉爾", "九頭龍", "領地首領", "深淵捕食者", "寶物獵人", "公會基地", "首領爭奪戰", "生存的戰場", "血色裂隙", "混沌的曠野", "跨區伺服器", "太初之森", "虛空之城", "茵特拉城", "朋土納斯", "瑞夕提", "金沙之濱", "啟示之塔", "黎明殿堂", "殉教者之森", "乾沙荒地", "霜氣高原", "波濤之島"]
_HAN = re.compile(r"[\u4e00-\u9fff]{2,5}")
_seen = ("", None)


def words(raw: str):
    """內建用語＋使用者詞庫裡的中文名字（等號兩邊都算；內建翻譯不算）"""
    global _seen
    if _seen[1] is None or _seen[0] != raw:
        from . import glossary, zhko
        old = {b for _, b in glossary.parse(glossary.GAME_KO)}
        mine = [w.strip() for ln in (raw or "").splitlines() if not ln.startswith("#") for w in ln.replace("＝", "=").split("=")]
        bad = {a for a, b in glossary.parse(raw) if a != b}  # 使用者自己列的「聽錯的寫法」不能當成正確的字
        _seen = raw, list(dict.fromkeys(GAME + [w for w in mine if _HAN.fullmatch(w) and w not in old and w not in zhko.BUILTIN and w not in bad]))
    return _seen[1]


_idx = {}


def _index(words):
    """讀音 → 正確的詞。三個字以上才用放寬的口音比對；兩個字的詞太容易撞，只放寬平翹舌和前後鼻音"""
    k = tuple(words)
    if k not in _idx:
        _idx.clear()
        d = {}
        for w in words:
            ps = [_py.get(c) for c in w]
            if len(w) >= 2 and all(ps):
                d.setdefault(tuple(map(_loose, ps)), w)
        _idx[k] = d
    return _idx[k]


def _near(a, b):
    """兩個字的詞：可以差平翹舌、前後鼻音，不接受 n/l、h/f、王黃"""
    f = lambda s: re.sub(r"ng$", "n", re.sub(r"^([zcs])h", r"\1", s))
    return f(a) == f(b)


def fix(text: str, words) -> str:
    """words：正確的中文詞（遊戲用語、使用者詞庫裡的名字）"""
    for a, b in _RULES:
        text = a.sub(b, text)
    if _py is None:
        _load()
    d = _index(words)
    ps = [_py.get(c) for c in text]
    ls = [p and _loose(p) for p in ps]
    out, i, n = "", 0, len(text)
    while i < n:
        for L in (6, 5, 4, 3, 2):
            if i + L > n or not all(ls[i:i + L]):
                continue
            w = d.get(tuple(ls[i:i + L]))
            s = text[i:i + L]
            if not w or w == s:
                if w:
                    out += s
                    i += L
                    break
                continue
            if L == 2 and not all(_near(a, _py[c]) for a, c in zip(ps[i:i + L], w)):
                continue
            # 本來就是常用詞，或切在別的詞中間（「的公|會場」）：不要動。四個字以上讀音全對，幾乎不會是巧合
            if L < 4 and any(text[a:b] in _common for a in range(max(0, i - 2), i + L) for b in range(max(a + 2, i + 1), min(n, i + L + 2) + 1) if b - a <= 4):
                continue
            out += w
            i += L
            break
        else:
            out += text[i]
            i += 1
    return out
