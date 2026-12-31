"""手動執行：韓→中 上下文與口語：帶前文的幾種寫法、半句接起來翻、不同模型。用法 context.py <模型代號>"""
import collections, glob, io, json, os, random, re, subprocess, sys, time, urllib.request, zipfile
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, llm as L, s2t, talk
H = "https://huggingface.co/"; random.seed(11); WHO = sys.argv[1]
P = lambda *a: print("ZK", WHO, *a, flush=True)
get = lambda u: urllib.request.urlopen(u, timeout=60).read()
sh = lambda c: subprocess.run(c, shell=True, check=True)
REPO = {"hy18": ["tencent/Hy-MT2-1.8B-GGUF"], "hy7": ["tencent/Hy-MT2-7B-GGUF"], "gemma": ["ggml-org/gemma-4-E4B-it-GGUF", "unsloth/gemma-4-E4B-it-GGUF"],
        "gemma2": ["ggml-org/gemma-4-E2B-it-GGUF", "unsloth/gemma-4-E2B-it-GGUF"], "qwen": ["unsloth/Qwen3.5-4B-GGUF", "ggml-org/Qwen3.5-4B-GGUF"]}[WHO]
for r in REPO:
    try:
        fs = [x["rfilename"] for x in json.loads(get(f"{H}api/models/{r}"))["siblings"]]
        f = next((x for x in fs if re.search("Q4_K_M.*gguf$", x) and "mmproj" not in x), None) or next(x for x in fs if re.search("Q4.*gguf$", x) and "mmproj" not in x)
        sh(f"curl -fsSL -o /tmp/m.gguf {H}{r}/resolve/main/{f}"); P("模型", r, f, os.path.getsize("/tmp/m.gguf") >> 20, "MB"); break
    except Exception as e: P("跳過", r, repr(e)[:150])
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]
subprocess.Popen([srv, "-m", "/tmp/m.gguf", "-t", "4", "-c", "4096", "-np", "1", "--jinja", "--port", "8099"], env={**os.environ, "LD_LIBRARY_PATH": os.path.dirname(srv)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(120):
    try: get("http://127.0.0.1:8099/health"); break
    except Exception: time.sleep(1)
def chat(msgs):
    b = json.dumps({"messages": msgs, "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 120, "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}}).encode()
    t = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099/v1/chat/completions", b, {"Content-Type": "application/json"}), timeout=120).read())["choices"][0]["message"]["content"]
    return s2t.convert(" ".join(re.sub(r"(?s)<think>.*?</think>", "", t).split()))
U = lambda c: [{"role": "user", "content": c}]
T = glossary.parse(glossary.GAME_KO)
def ref(x):
    f = glossary.hits(T, x); return "参考下面的翻译：\n" + "\n".join(f"{a} 翻译成 {b}" for a, b in f) + "\n\n" if f else ""
STY = "将以下韩语{w}翻译成中文。要像台湾人平常聊天那样自然口语，依照上下文补上省略的主语，不要逐字直译，只输出翻译结果。\n\n"
# 每種寫法：(前文 [(韓,中)], 這句, 情境) → 訊息
def base(h, x, w): return U(L.prompt(x, "ko", T, w))
def off(h, x, w):  # 官方的上下文寫法：只給韓文前文
    return base(h, x, w) if not h else U("\n".join(a for a, _ in h) + "\n参考上面的信息，把下面的文本翻译成中文，注意不需要翻译上文，也不要额外解释：\n" + ref(x) + x)
def off_say(h, x, w):
    return base(h, x, w) if not h else U("\n".join(a for a, _ in h) + f"\n参考上面的{w}，把下面这句话翻译成口语化的中文，注意不需要翻译上文，也不要额外解释：\n" + ref(x) + x)
def turns(h, x, w):  # 前文當成已經翻過的對話
    m = []
    for a, b in h: m += [{"role": "user", "content": L.prompt(a, "ko", (), w)}, {"role": "assistant", "content": b}]
    return m + base(h, x, w)
def pairs(h, x, w): return U(STY.format(w=w) + ("前文：\n" + "\n".join(f"{a} → {b}" for a, b in h) + "\n\n" if h else "") + ref(x) + "请翻译这一句：\n" + x)
def style(h, x, w): return U(STY.format(w=w) + ref(x) + x)
def shot(h, x, w): return talk.messages(x, [], glossary.hits(T, x))
def shot_h(h, x, w): return talk.messages(x, h, glossary.hits(T, x))
def shot_u(h, x, w):  # 沒有 system 的模型：規則放在第一句
    m = talk.messages(x, h, glossary.hits(T, x)); m[1]["content"] = m[0]["content"] + "\n\n" + m[1]["content"]; return m[1:]
def shot_s(h, x, w):  # 前文只給韓文，放在這句裡
    m = talk.messages(x, [], glossary.hits(T, x))
    if h: m[-1]["content"] = "（上文：" + " / ".join(a for a, _ in h[-3:]) + "）\n" + m[-1]["content"]
    return m
V = {"現在": base, "官方前文": off, "官方前文口語": off_say, "雙語前文": pairs, "範例": shot, "範例＋前文": shot_h, "範例＋前文u": shot_u, "範例＋韓文前文": shot_s}
V.pop("官方前文口語")
def chrf(h, r):
    h, r = re.sub(r"\W", "", h), re.sub(r"\W", "", r); f = []
    for k in range(1, 5):
        a, b = (collections.Counter(s[i:i + k] for i in range(len(s) - k + 1)) for s in (h, r)); m = sum((a & b).values())
        if a and b: p, q = m / sum(a.values()), m / sum(b.values()); f.append(5 * p * q / (4 * p + q) if m else 0)
    return sum(f) / max(1, len(f))
# ---- 自編對話（語音聊天的樣子：省略主詞、代名詞、講到一半）
D = [l.strip().splitlines() for l in """
민수 형 어디 갔어?|민수哥跑哪去了？
아까 밥 먹으러 갔는데 아직 안 왔어|剛剛去吃飯，還沒回來
또? 맨날 보스 뜰 때만 없어지네|又來？每次王要出就不見
전화해 봐|打給他看看
안 받아|他沒接
그럼 그냥 우리끼리 하자|那我們自己打好了
~
야 너 그거 먹었어?|欸你撿到那個了嗎？
뭐? 활?|什麼？弓嗎？
어 그거 아까 떨어졌잖아|對啊，剛剛不是掉了嗎
아니 난 못 봤는데|沒有，我沒看到
그럼 누가 가져간 거야|那是誰拿走了
로그 보면 나오지 않아?|看紀錄不就知道了
~
쟤네 왜 안 들어와?|他們怎麼不進來？
눈치 보는 거지 뭐|在觀望吧
우리가 먼저 칠까?|我們先打嗎？
아니 기다려 먼저 들어가면 우리가 손해야|不要，等一下，先進去是我們吃虧
알았어 그럼 말해 줘|好，那你再跟我說
지금 지금 들어가|現在現在，進去
~
이거 강화 해도 될까?|這個可以強化嗎？
몇인데 지금?|現在加幾？
칠이야|加七
그냥 써 터지면 어떡하려고|直接用啦，爆了怎麼辦
근데 팔 가면 진짜 좋거든|可是上到八真的很強
난 말렸다 나중에 울지 마|我勸過你了喔，到時候別哭
~
오늘 회사에서 진짜 짜증 났어|今天在公司真的很煩
왜 또 그 팀장이야?|怎麼了，又是那個主管？
어 퇴근 십 분 전에 일을 주는 거야|對啊，下班前十分鐘丟工作給我
미쳤다 진짜 그래서 했어?|太扯了吧，那你有做嗎？
어떡해 해야지|能怎麼辦，只能做啊
나 같으면 그냥 갔다|換作是我就直接走人
~
내일 공성 몇 명이나 와?|明天攻城會來幾個？
스무 명은 넘을 것 같은데|應該有二十個以上
힐러는?|補師呢？
두 명밖에 없어 그게 문제야|只有兩個，這才是問題
하나만 더 구하면 되겠네|再找一個就夠了吧
내가 아는 사람한테 물어볼게|我去問問我認識的人
~
소리 안 들려 너 마이크 껐어?|聽不到聲音，你麥克風關了嗎？
아 미안 꺼져 있었네|啊抱歉，原來是關著的
혼자 십 분 동안 떠든 거야?|所以你自己講了十分鐘？
그러니까 왜 아무도 대답 안 하나 했어|對啊，我還在想怎麼都沒人回
진짜 웃겨 죽겠다|真的笑死我了
~
이거 얼마에 팔면 돼?|這個賣多少好？
시세가 오백쯤 하던데|行情大概五百吧
너무 싸게 올리지 마 바로 사 가|不要掛太便宜，馬上就會被買走
그럼 육백에 올려 볼까|那掛六百看看
안 팔리면 그때 내리면 되지|賣不掉到時候再降就好
~
아까 걔 누구야? 처음 보는데|剛剛那個是誰？第一次看到
새로 온 사람이래|聽說是新來的
말 되게 많더라|話有夠多的
그래도 착한 것 같던데|不過人好像不錯
너는 다 착하대|你看誰都說不錯
~
나 내일 못 들어올 수도 있어|我明天可能沒辦法上線
왜 무슨 일 있어?|怎麼了，有什麼事嗎？
엄마 생신이라 집에 가야 돼|我媽生日，要回家一趟
그건 가야지 여기는 우리가 알아서 할게|那一定要回去啊，這邊我們會處理
고마워 미리 말해서 다행이다|謝啦，還好有先講
~
뒤에 뒤에 뒤에 온다|後面後面，有人來了
몇 명인데?|幾個人？
하나 아니 둘이다|一個，不對，兩個
잡을 수 있겠는데?|應該打得贏吧？
나 피 없어 먼저 버텨 줘|我沒血了，你先撐一下
아이고 늦었다 죽었어|哎呀來不及了，我死了
~
너 요즘 왜 이렇게 바빠?|你最近怎麼這麼忙？
이직 준비하느라|在準備換工作
헐 언제부터?|蛤，什麼時候開始的？
한 달 됐나 아직 회사에는 말 안 했어|一個月了吧，還沒跟公司講
비밀로 할게 걱정 마|我會保密的，放心
""".split("~\n")]
D = [[tuple(x.split("|")) for x in d] for d in D]
# 半句：分開辨識出來的兩段
CUT = [t.split("|") for t in """나는 저번에 거기서 죽어 가지고|이번에는 안 가려고 했거든|我上次死在那裡，這次本來不想去的
보스가 뜨려면 아직 십 분 정도|남았으니까 화장실 갔다 와도 돼|王還要十分鐘左右才出，你可以先去上廁所
걔가 먼저 우리를 친 게 아니라|우리가 먼저 쳤어|不是他先打我們，是我們先打的
어제 산 활이|생각보다 너무 안 좋아서 다시 팔았어|昨天買的弓比想像中爛，又賣掉了
네가 아까 말한 그 사람|우리 길드 아니야|你剛剛說的那個人不是我們公會的
렉이 너무 심해서|한 번 껐다 켤게|太lag了，我重開一下
다이아 분배는 내일 하는 걸로|하고 오늘은 그냥 쉬자|分鑽明天再弄，今天先休息吧
힐러가 먼저 죽으면|우리 다 죽으니까 힐러부터 살려|補師先死我們就全滅，先救補師
돈이 없는 게 아니라|쓰기 싫은 거야|不是沒錢，是不想花
나 지금 운전 중이라서|이따가 들어갈게|我現在在開車，等等再上線""".splitlines()]
W = "韩国网络游戏玩家的语音聊天"
chat(base([], "안녕하세요", W))
R = {}
for n, f in V.items():
    s, tt, k = [], 0, 0; R[n] = []
    for d in D:
        h = []
        for a, b in d:
            t0 = time.time(); z = chat(f(h[-4:], a, W)); tt += time.time() - t0; k += 1
            h.append((a, z)); s.append(chrf(z, b)); R[n].append(z)
    P("自編", n, f"{np.mean(s):.3f} 每句 {tt / k:.2f}s")
i = 0
for d in D:
    for a, b in d:
        P("句", a, "｜參考", b, *[f"\nZK    {n}: {R[n][i]}" for n in V]); i += 1
J1 = np.mean([chrf(chat(base([], a, W)) + chat(base([], b, W)), r) for a, b, r in CUT]); J2 = np.mean([chrf(chat(base([], a + " " + b, W)), r) for a, b, r in CUT])
P("半句 分開翻", f"{J1:.3f}", "接起來翻", f"{J2:.3f}")
for a, b, r in CUT: P("半句", a, "/", b, "｜參考", r, "\nZK    分開:", chat(base([], a, W)), "/", chat(base([], b, W)), "\nZK    接起來:", chat(base([], a + " " + b, W)))
# ---- 電影字幕：連續對白
try:
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen("https://object.pouta.csc.fi/OPUS-OpenSubtitles/v2018/moses/ko-zh_tw.txt.zip", timeout=300).read()))
    ko, zh = (z.read(next(n for n in z.namelist() if n.endswith(e))).decode().split("\n") for e in (".ko", ".zh_tw"))
    ok = lambda a, b: re.search("[가-힣]{2}", a) and len(a) > 5 and 2 <= len(b) <= 40 and re.search("[一-龥]", b) and .15 < len(b) / len(a) < 1.6
    runs = []
    for _ in range(4000):
        i = random.randrange(len(ko) - 8)
        if all(ok(ko[j], zh[j]) for j in range(i, i + 6)): runs.append([(ko[j].lstrip("- "), zh[j]) for j in range(i, i + 6)])
        if len(runs) >= (40 if WHO in ("hy18", "gemma2") else 20): break
    P("電影對白", len(runs), "段", len(ko), "句")
    for n in ("現在", "官方前文", "範例", "範例＋前文", "範例＋前文u"):
        s = []; w = "电影对白"; ex = []
        for r in runs:
            h = []
            for a, b in r: o = chat(V[n](h[-4:], a, w)); h.append((a, o)); s.append(chrf(o, s2t.convert(b))); ex.append((a, o, b))
        P("電影", n, f"{np.mean(s):.3f}", ex[:12] if n in ("現在", "範例＋前文") else "")
except Exception as e: P("電影失敗", repr(e)[:200])
os._exit(0)
