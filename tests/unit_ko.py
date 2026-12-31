"""反向翻譯（中文→韓文）與韓文介面：不需要模型"""
import os, re, sys, tempfile
from pathlib import Path
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, i18n, zhko as z
P = z.terms("團長=단장\n아하오=阿豪\n보스=王")
d = lambda t: z.direct(z.read(t), P)
for a, b in {"往七点走": "7시로 가요", "三点钟方向有敌人": "3시 방향에 적 있어요", "大家去7點集合": "7시로 모여요", "晨曦往7点走": "천시, 7시로 가요", "谢谢大家，辛苦了": "고마워요, 수고하셨어요",
             "快补我": "힐 좀 주세요", "王出来了": "보스 떴어요", "聽得到嗎": "제 말 들려요?", "好喔": "네, 좋아요", "布洛基": "브로기"}.items():
    assert d(a) == b, (a, d(a), b)
for a in ("今天晚上8点打王", "下午3点", "我国的国王", "不是你去补他吗"):
    assert d(a) is None, (a, d(a))
hit = lambda t: [b for _, b in z.hits(P, z.read(t))]
assert hit("补师在哪，王先生也来了") == ["힐러"] and hit("團長跟阿豪去攻城战") == ["단장", "아하오", "공성전"] and hit("你可以carry我吗") == ["캐리"], hit("團長跟阿豪去攻城战")
assert not z.wanted("오늘") and not z.wanted("うちの") and not z.wanted("嗯。") and z.wanted("go left") and z.wanted("我的boss timer")
assert z.unmask("NBA이 나왔고 DNA를 CEO으로", [("NBA", "보스"), ("DNA", "막타"), ("CEO", "길드")]) == "보스가 나왔고 막타를 길드로"
assert [z.direct(w, z.terms("")) for w in ("Enemy!", "後面", "boss")] == ["적", "뒤", "보스"]
assert z.clean("보스가 나왔어요 出來.", "王出來") == "보스가 나왔어요" and z.clean("王出來了", "王出來了") is None and z.clean("OK", "好的吧") is None
assert z.lost("8點3個", "여덟 시에") == ["3"]
f = glossary.parse("布洛基=브로기\n보스=王\n민수")
assert dict(f) == {"보스": "王", "민수": "민수"}  # 「中文=韓文」不影響翻成中文
from app import hear
H = hear.words("민수=小明明\n阿豪\n陳曦=晨曦")
assert "阿豪" in H and "小明明" in H and "陳曦" not in H
for a, b in {"黃出來了": "王出來了", "我們工匯今天打公成": "我們公會今天打攻城", "陳西往7點走": "晨曦往7點走", "不落機快出了": "布洛基快出了", "王7點走": "往7點走", "誰搶味道": "誰搶尾刀",
             "葛林代伊摩斯出來了": "葛林戴伊摩斯出來了", "去打貝努卡達": "去打貝努喀達",
             "這個味道很好": "這個味道很好", "他是工程師": "他是工程師", "這不是我的": "這不是我的", "黃先生出來了": "黃先生出來了", "如果只會打四星": "如果只會打四星"}.items():
    assert hear.fix(a, H) == b, (a, hear.fix(a, H))
from app.asr import punct
assert punct("补师呢快点补我", "不是呢？快点补我。") == "补师呢？快点补我。"
G = glossary.parse(glossary.GAME_KO)
for a, b in {"배누카달 몇 시야": "貝努喀達", "오더 워커 떴어": "飭令走獸", "캡틴 샤크투스 언제": "鯊魚牙船長"}.items():
    assert b in [y for _, y in glossary.hits(G, a)], a
assert hit("喀勒卡幾點出") == ["쿠르카"] and hit("走獸快出了") == ["오더워커"]
# 介面
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit
from app import main as m, models
app = QApplication([]); c = m.Controller(app); p = m.Panel(c); HAN = re.compile("[\u4e00-\u9fff]")
def texts():
    out = [w.text() for w in p.findChildren(QLabel) + p.findChildren(QAbstractButton) + p.menu.actions()]
    out += [w.placeholderText() for w in p.findChildren(QLineEdit)] + [w.itemText(i) for w in p.findChildren(QComboBox) for i in range(w.count()) if not w.property("fixed")]
    return out + [p.windowTitle()] + [p.tabs.tabText(i) for i in range(2)]
zh0 = texts()
c.cfg.set("lang", "ja"); p.set_target("ko")
assert (c.cfg["lang"], c.cfg["target"]) == ("zh", "ko") and models.pick_llm(c.cfg) in models.extras(c.cfg) and p.lang_box.isHidden() and m.translating(c.cfg)
p.set_ui("ko")
bad = []
def look(n): bad.extend((n, t) for t in texts() if HAN.search(t))
look("翻韓")
for k in m.LANGS:
    p.set_target("zh"); c.cfg.set("lang", k); p.lang_note(); p.refresh(); p.refresh_model(); look(k)
p.set_target("ko")
for g in ("asr", "mt"): (models.group_dir(g)).mkdir(parents=True, exist_ok=True); (models.group_dir(g) / "ok").write_text("1")
c.running = c.alive = True; c.last_notice = "載入翻譯模型中…"; p.refresh(); p.refresh_model(); look("執行中")
c.running = False; p.refresh(); look("暫停"); c.alive = False
c.downloader.running, c.downloader.total, c.downloader.done, c.downloader.current = True, 9 << 20, 3 << 20, "model.bin"; p.refresh_model(); look("下載")
src = Path(m.__file__).parent
for f in src.glob("*.py"):  # 程式裡會跳出來的訊息都要有韓文
    for q in re.findall(r'(?:on_notice|on_error|notice\.emit|sub\.notice|QMessageBox\.\w+\([^,]+, L\(APP_NAME\),|L)\(\s*f?"([^"]*[\u4e00-\u9fff][^"]*)"', f.read_text(encoding="utf-8")):
        t = re.sub(r"\{[^}]*\}", "X", q.replace("\\n", "\n"))
        if HAN.search(i18n.L(t)) and not t.startswith("一行一個") and "王" not in t: bad.append((f.name, t))
assert not bad, list(dict.fromkeys(bad))
p.set_target("zh"); assert c.cfg["lang"] == "tl"; c.cfg.set("lang", "auto")
p.set_ui("zh"); c.downloader.running = False
assert not any(re.search("[가-힣]", t) for t in texts() if "보스" not in t), [t for t in texts() if re.search("[가-힣]", t)]
# 整條流程：模型用假的
class T:
    def translate_ko(self, t, pats): return "모델 " + str(len(z.hits(pats, t)))
c.cfg.set_target("ko")
assert c._to_ko("补师的魔够吗", T(), False)[1] == "모델 1" and c._to_ko("가자", T(), False) is None and c._to_ko("王出来了", T(), False) == ("王出來了", "보스 떴어요")
print("OK 反向翻譯與韓文介面"); os._exit(0)
