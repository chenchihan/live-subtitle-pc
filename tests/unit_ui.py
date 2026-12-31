"""不需要模型的檢查：自動選聲音來源、舊設定轉換"""
import json, os, sys, tempfile, time
from pathlib import Path
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from app import config, proccap as p
S = {}
p._sessions = lambda: list(S.items())
p.my_browser = lambda: BR[0]
BR = [None]
made = []


class Cap:
    def __init__(self, *a): self.name = a[0] if isinstance(a[0], str) else ""; self.live = False; made.append(self)
    def start(self): self.live = True
    def stop(self): self.live = False


p.ProcessCapture = p.LoopbackCapture = Cap
a = p.AutoCapture(lambda x: None); a.running = True
a.step(); assert a.name == "", "什麼都沒開：整台電腦"
S["HIT2.exe"] = True; BR[0] = "chrome.exe"; S["chrome.exe"] = False
a.step(); assert a.name == "", "瀏覽器沒在播：先不換"
S["chrome.exe"] = True; a.step(); assert a.name == "chrome.exe" and not made[0].live and made[1].live
S["PotPlayerMini64.exe"] = True; a._feed(np.ones(10)); a.step(); assert a.name == "chrome.exe", "還有聲音就不要換"
a.loud -= 10; a.step(); assert a.name == "potplayermini64.exe"
S["PotPlayerMini64.exe"] = False; a.loud -= 10; a.step(); assert a.name == "chrome.exe"
S["chrome.exe"] = False; a.loud -= 10; a.step(); assert a.name == "chrome.exe", "全都安靜：留在原地"
b = p.AutoCapture(lambda x: None); b.running = True; b.step(); assert b.name == "chrome.exe", "遊戲在播、瀏覽器只是開著：聽瀏覽器"
for old, want in (({"ver": 3, "only_proc": "", "hymt": False, "spk_color": True, "glossary": "민수"}, ("auto", True, True)),
                  ({"ver": 3, "only_proc": "chrome.exe", "eco": False}, ("chrome.exe", True, True)),
                  ({"ver": 3, "video": True}, ("auto", True, True))):
    config._FILE.write_text(json.dumps(old), encoding="utf-8")
    c = config.Config(); c = config.Config()
    assert (c["only_proc"], c["hymt"], c["video"]) == want and "spk_color" not in c and c["live_mode"] == "stable" and not c["lock"], (old, dict(c))
print("自動來源、設定轉換 ok")

# 字幕紀錄：電腦時間、刪除只進回收筒
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from app import transcript as t
from app.paths import TRANSCRIPT_DIR as D
f = D / "20261228_235950.tsv"; g = D / "20261227_100000.tsv"
f.write_text("5000\t6000\t안녕\t你好\n15000\t16000\t가자\t走吧\n", encoding="utf-8"); g.write_text("61000\t62000\t\t嗨\n", encoding="utf-8")
assert [t.clock(f, x[0]) for x in t.lines(f)] == ["23:59:55", "12/29 00:00:05"] and "[10:01:01] 嗨" in t.to_txt(g)
assert "00:00:05,000 --> 00:00:06,000" in t.to_srt(f)
bad = t.trash([g])  # 有的 Linux 測試機沒有回收筒：移不進去就要留著，不能永久刪除
assert g.exists() == (bad == [g]) and f.exists()
left = len(t.sessions())
for i in range(60): (D / f"20260101_0000{i:02d}.tsv").write_text("0\t1\ta\tb\n", encoding="utf-8")
t.Transcript().begin(); assert len(t.sessions()) == left + 60, "不再自動刪舊紀錄"
print("字幕紀錄 ok")
# 翻不出來的名字：顯示原文，不要只剩空引號；大半沒翻到的還是不要
from app import zhko
from app.llm import clean as cl
assert cl("'뽀로리' 剛剛死了", (), "뽀로리 방금 죽었어") == "'뽀로리' 剛剛死了" and cl("뽀로리來了", (), "뽀로리 왔어") == "뽀로리來了"
assert cl("'뽀로리' 剛剛死了", (), "다른 말") == "剛剛死了" and cl("他說「」來了") == "他說來了" and cl("I'm 'OK' 啦") == "I'm 'OK' 啦"
assert cl("뽀로리 방금 죽었어", (), "뽀로리 방금 죽었어") is None and cl("王 방금 죽었어 진짜", (), "보스 방금 죽었어 진짜") is None
assert cl("ポロリ先衝了", (), "ポロリが先に行った") == "ポロリ先衝了"
assert zhko.clean("'小布丁' 왔어요", "小布丁來了") == "'小布丁' 왔어요" and zhko.clean("'出來' 보스가 나왔어요", "王") == "보스가 나왔어요"
print("名字照原文 ok")

# 成語、俗語：換成中文的講法；長得像但不是的不要亂換
from app import idioms
H = lambda t, l="ko": [b for _, b in idioms.hits(t, l)]
for t, z in (("식은죽 먹기지", "小菜一碟"), ("걔는 눈치가 없어", "白目"), ("쟤 또 뒤통수쳤어", "被背刺"), ("이거 완전 일석이조네", "一舉兩得"), ("거기서 거기야", "半斤八兩"), ("입이 가벼워서", "大嘴巴")): assert H(t) == [z], (t, H(t))
for t in ("배가 아파서 화장실 가", "바람 맞으러 가자", "거기서 거기까지 가", "시간 보니까 늦었네", "간이 부족해", "보스 언제 떠?", "눈이 나빠"): assert H(t) == [], (t, H(t))
assert H("それ朝飯前だよ", "ja") == ["小菜一碟"] and H("It's a piece of cake", "en") == ["小菜一碟"] and H("根本對牛彈琴", "zh") == ["소 귀에 경 읽기"]
from app import llm as _l
tr = _l.LlmTranslator(__import__("app.config", fromlist=["Config"]).Config(), print); tr.kind = "gemma2"
assert "식은 죽 먹기지=小菜一碟" in tr._content("그건 식은 죽 먹기지")[-1]["content"]; tr.kind = "hymt3"
assert "식은 죽 먹기지 翻译成 小菜一碟" in tr._content("그건 식은 죽 먹기지") and "자업자득" in tr._content("自作自受啦", True)
print("成語 ok")

# 單獨一個英文單字：一般單字要翻，名字才照原文
from app import names
assert names.single("She", "en", []) == "她" and names.single("Kevin.", "en", []) == "Kevin"
assert names.single("Enemy!", "en", []) == "敵人" and names.single("에너미", "ko", __import__("app.glossary", fromlist=["x"]).parse(__import__("app.glossary", fromlist=["x"]).GAME_KO)) == "敵人"
# 紀錄：錄到一半刪掉，後面的要能繼續存、不能壞掉
from app import transcript as ts
x = ts.Transcript(); x.begin(); x.add("a", "一"); x.add("b", "二", 1); fx = x.file; fx.unlink()
x.add("b c", "二三", 1, True); x.add("d", "四", 1); assert [r[3] for r in ts.lines(fx)] == ["二三", "四"]
# 字幕跑到一半才勾「自動記錄」：馬上開始記
from types import SimpleNamespace as NS
from app import main as mm
lg = ts.Transcript(); P = NS(c=NS(cfg=__import__("app.config", fromlist=["Config"]).Config(), log=lg, running=True))
mm.Panel.set_record(P, True); assert lg.file; mm.Panel.set_record(P, False); assert lg.file is None
print("紀錄開關、刪除後續記 ok")

# 模型寫的說明不是翻譯：不要顯示
from app import talk
for x in ("（這句語意不夠完整，無法準確翻譯，可能需要更多上下文）", "（沒聽懂，請提供更多上下文）", "（無語）", "（這句語意", "抱歉，這句無法翻譯", "(沒聲音)"): assert talk.tidy(x, "정립 증 안죠.") == "", x
assert talk.tidy("我先去洗半小時（笑）", "씻고 올게") == "我先去洗半小時" and talk.tidy("無法指定", "지정이 안 돼") == "無法指定" and talk.tidy("這個翻譯不出來", "번역이 안 돼") and talk.tidy("（Kevin）來了", "(Kevin) 왔어")
class F(_l.LlmTranslator):
    def _ask(self, *a, **k): return "（沒聽懂，請提供更多上下文）"
q = F(tr.cfg, print); q.ok = True; q.kind = "gemma"; q.speed = 1; assert q.translate("빵고.", "ko") == "" and q.translate_ko("嗯那個", ()) == ""
print("不顯示說明 ok")

assert cl("先去洗澡（笑）", (), "씻고 올게") == "先去洗澡" and cl("先去洗澡（這句", (), "씻고 올게") == "先去洗澡" and cl("（沒聽清楚）", (), "기라고.") is None and cl("王(大)來了", (), "보스(대) 왔어") == "王(大)來了"
print("不出現括號 ok")
