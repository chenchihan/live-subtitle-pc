"""手動執行：用程式本身的翻譯流程（LlmTranslator）量口語翻譯：韓→中、日→中、英→中、中→韓。用法 talk_bench.py gemma|gemma2|hymt"""
import collections, glob, io, os, re, subprocess, sys, time, zipfile, random, urllib.request
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, llm, models, s2t, zhko
from app.config import Config
WHO = sys.argv[1]; P = lambda *a: print("ZK", WHO, *a, flush=True); random.seed(4)
src = (Path(__file__).parent / "context.py").read_text(encoding="utf-8")
raw = re.search(r'D = \[l\.strip\(\)\.splitlines\(\) for l in """(.*?)"""', src, re.S)[1]
D = [[tuple(x.split("|")) for x in d.strip().splitlines()] for d in raw.split("~\n")]
os.environ["LLAMA_SERVER"] = srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
d = models.group_dir(WHO); d.mkdir(parents=True, exist_ok=True); repo, fs = models.GROUPS[WHO]
subprocess.run(["curl", "-fsSL", "-o", str(d / fs[0]), models.urls(repo, fs[0])[0]], check=True); (d / "ok").write_text("1")
P("下載", (d / fs[0]).stat().st_size >> 20, "MB", "ready", models.ready(WHO))
JA = """ねえ、あの人まだ来てないの？|欸，那個人還沒來喔？
さっき連絡したけど、返事がない|剛剛有聯絡他，但沒回
また寝てるんじゃない？|該不會又在睡吧？
しょうがないな、先に始めよう|沒辦法，我們先開始吧
お前、それ本気で言ってる？|你是認真的嗎？
冗談に決まってるだろ|當然是開玩笑的啊
~
ここ、前にも来たことあるよね|這裡我們之前來過對吧
うん、去年の夏だったかな|嗯，好像是去年夏天
あの時は大変だったな|那時候真的很慘
道に迷って朝まで歩いたもんね|迷路走到天亮嘛
もう二度とごめんだよ|我再也不要了
~
敵が後ろに回ったぞ、気をつけろ|敵人繞到後面了，小心
分かってる、こっちは任せて|我知道，這邊交給我
弾がもうほとんどない|我快沒子彈了
だから節約しろって言ったのに|就叫你省著用了嘛
うるさい、今それどころじゃない|吵死了，現在不是講這個的時候"""
EN = """Did you see where he went?|你有看到他去哪了嗎？
No, I was too busy trying not to die|沒有，我光是保命就忙不過來了
Fair enough. Let's regroup first|也是，那先集合吧
Give me a sec, I'm out of potions|等我一下，我沒藥水了
You always run out of potions|你每次都沒藥水"""
JA = [[tuple(x.split("|")) for x in d.strip().splitlines()] for d in JA.split("~\n")]; EN = [[tuple(x.split("|")) for x in EN.splitlines()]]
def chrf(h, r):
    h, r = re.sub(r"\W", "", h), re.sub(r"\W", "", r); f = []
    for k in range(1, 5):
        a, b = (collections.Counter(s[i:i + k] for i in range(len(s) - k + 1)) for s in (h, r)); m = sum((a & b).values())
        if a and b: p, q = m / sum(a.values()), m / sum(b.values()); f.append(5 * p * q / (4 * p + q) if m else 0)
    return sum(f) / max(1, len(f))
T = glossary.parse(glossary.GAME_KO); Z = zhko.terms("")
def go(target, sets):
    c = Config(); c.update(target=target, mt=WHO, video=True, lang="auto"); t = llm.LlmTranslator(c, lambda m: P("通知", m)); t0 = time.time(); t.ensure()
    while not t.ok and not t.failed and time.time() - t0 < 300: time.sleep(.2)
    rss = sum(int(l.split()[1]) for l in open(f"/proc/{t.proc.pid}/status") if l.startswith("VmRSS")) >> 10
    P("啟動", target, t.kind, f"{time.time() - t0:.0f}s 試翻 {t.speed:.2f}s 記憶體 {rss}MB")
    for name, lang, ds in sets:
        s, tt, ex = [], [], []
        for dlg in ds:
            past = []
            for a, b in dlg:
                t1 = time.time(); first = [0]
                on = lambda _: first.__setitem__(0, first[0] or time.time() - t1)
                o = (t.translate_ko(a, Z, on, past[-3:]) if target == "ko" else t.translate(a, lang, T if lang == "ko" else (), on, past[-3:])) or ""
                tt.append(time.time() - t1); past.append((a, o)); s.append(chrf(o, b)); ex.append(f"\nZK    {a} ｜{b} ⇒ {o}")
        P(name, f"{np.mean(s):.3f} 平均 {np.mean(tt):.2f}s 最慢 {max(tt):.2f}s", *ex)
    st = {l.split(":")[0]: int(l.split()[1]) >> 10 for l in open(f"/proc/{t.proc.pid}/status") if l.startswith(("VmRSS", "RssAnon", "RssFile"))}
    P("用完記憶體", st)
    t.stop(); time.sleep(1)
def film(pair, ext, n):
    try:
        z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(f"https://object.pouta.csc.fi/OPUS-OpenSubtitles/v2018/moses/{pair}.txt.zip", timeout=300).read()))
        a, b = (z.read(next(x for x in z.namelist() if x.endswith(e))).decode().split("\n") for e in ext); out = []
        ok = lambda x, y: len(x) > 5 and 3 <= len(y) <= 40 and re.search("[가-힣ぁ-ん]", x) and re.search("[一-龥]", y)
        for _ in range(9000):
            i = random.randrange(len(a) - 8)
            if all(ok(a[j], b[j]) for j in range(i, i + 6)): out.append([(a[j].lstrip("- "), s2t.convert(b[j])) for j in range(i, i + 6)])
            if len(out) >= n: break
        return out
    except Exception as e: P("沒有字幕資料", repr(e)[:100]); return []
MIX = [[x for p in zip(D[0], JA[0], [e for e in EN[0]] + EN[0][:1]) for x in p]]
for n, e in (("原本", []), ("省記憶體", ["-cram", "0", "-lm", "none"]), ("省記憶體＋swa", ["-cram", "0", "-lm", "none", "--swa-full"]), ("省記憶體＋mmap", ["-cram", "0"])):
    llm.EXTRA = e; P("設定", n); go("zh", [("韓中", "ko", D[:8]), ("混語", "ko", MIX)])
os._exit(0)
