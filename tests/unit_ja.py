"""不需要模型的檢查：日文、韓文的固定翻譯、詞庫、方位"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary as g, names as n, numfix as f, phrases as p
from app.translate import lang_of
T = g.parse(g.GAME_KO)


def one(t, l):
    t = f.fix(t, l); k = n.with_names(t, l, T)
    return f.whole(t, l) or n.single(t, l, k) or p.whole(t, l)


J = {"お疲れ様です。": "辛苦了", "大丈夫。": "沒問題", "大丈夫？": "還好嗎", "了解です。": "收到", "はい、分かりました。": "是，好，知道了", "ボス湧いた！": "王出了",
     "7時に行って": "往7點走", "セブンオクロック": "7點", "3時方向に敵": "3點鐘方向有敵人", "三時の方向に集合": "3點鐘方向集合", "ブロギ": "布洛基", "ちょっと待って！": "等一下", "ナイス！": "漂亮"}
K = {"괜찮아요.": "沒關係", "괜찮아요?": "還好嗎", "땡큐": "謝啦", "7시로 가": "往7點走", "네": "嗯", "수고하셨습니다. 내일 봬요.": "辛苦了，明天見"}
bad = [(t, z, one(t, l)) for D, l in ((J, "ja"), (K, "ko")) for t, z in D.items() if one(t, l) != z]
print("不符", bad)
for t in ("ボストンに行きたい", "トレイドする", "3時間待った", "同時に行こう", "皆さんじゃあ始めます", "二時的なもの", "レイドボスのドロップ美味しい", "田中さん、ボスどこ？", "ギルドのみんなで7時からレイドやろう"):
    x = f.fix(t, "ja"); print(t, "→", x, one(t, "ja"), g.mask(x, n.with_names(x, "ja", T)), p.clauses(x, "ja"))
for tag, t, s in (("<|ja|>", "大丈夫", "ja"), ("<|ja|>", "大丈夫", "auto"), ("<|ja|>", "大丈夫", "ko"), ("<|zh|>", "大丈夫", "auto"), ("<|ja|>", "我们走吧", "auto"), ("<|zh|>", "我们走吧", "ja"), ("<|ja|>", "敵発見", "ja")):
    print(tag, t, s, lang_of(tag, t, s))
assert not bad
for l in ("ko", "ja"):
    for b in p._BOOKS[l]:
        assert not [k for k, z in b.items() if re.search("[가-힣ぁ-んァ-ヶ]", z)]
print("句數", {l: sum(map(len, b)) for l, b in p._BOOKS.items()})
