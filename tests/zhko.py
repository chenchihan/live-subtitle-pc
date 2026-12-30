"""手動執行：中文（夾英文）→ 韓文：翻譯模型與詞庫用法比較"""
import collections, glob, io, json, os, random, re, subprocess, sys, tarfile, time, unicodedata, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, soxr, sherpa_onnx as so, pyarrow.parquet as pq
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import s2t
H = "https://huggingface.co/"; random.seed(3)
sh = lambda c: subprocess.run(c, shell=True, check=True)
get = lambda u: urllib.request.urlopen(u).read()
P = lambda *a: print("ZK", *a, flush=True)
tsv = lambda l: [x.split("\t") for x in get(f"{H}datasets/google/fleurs/resolve/main/data/{l}/test.tsv").decode().splitlines()]
def au(b):
    x, sr = sf.read(io.BytesIO(b), dtype="float32"); x = x if x.ndim == 1 else x.mean(1)
    return x if sr == 16000 else soxr.resample(x, sr, 16000).astype("float32")
Z = tsv("cmn_hans_cn")
# ---- 翻譯
CHAT = "王出來了，大家快過來|晨曦往七點走|先不要打，等我倒數三二一再開|敵人從三點鐘方向過來了，小心|補師呢？快點補我|我死了，等我復活跑回去|今天晚上八點打王，記得上線|你們先去佔位置，我等一下就到|這個裝備掉了，誰需要的說一下|不要亂打，先集火那個坦克|辛苦了，今天打得很好|明天公會戰有幾個人可以來|他剛剛斷線了，等他一下|我的boss timer說還有五分鐘重生|把buff先開好再進去|這個damage也太高了吧|你可以carry我嗎|OK那就go go go|我覺得這次不行，先撤退|誰拿到尾刀|哈哈哈你在搞笑喔|聽得到我說話嗎|我麥克風好像有問題|不好意思我剛剛在吃飯|你講慢一點，他們聽不懂|左邊那個不要打，那是隊友|再撐一下，馬上就好了|幹，又爆掉了|這週攻城戰我們跟他們聯盟|分鑽的部分我晚點再算給大家".split("|")
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]
sh(f"curl -fsSL -o /tmp/m.gguf {H}tencent/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf")
pr = subprocess.Popen([srv, "-m", "/tmp/m.gguf", "-t", "4", "-c", "2048", "-np", "1", "--jinja", "--port", "8099"], env={**os.environ, "LD_LIBRARY_PATH": os.path.dirname(srv)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(90):
    try: get("http://127.0.0.1:8099/health"); break
    except Exception: time.sleep(1)
def llm(c):
    b = json.dumps({"messages": [{"role": "user", "content": c}], "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 200, "cache_prompt": True}).encode()
    return json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099/v1/chat/completions", b, {"Content-Type": "application/json"})).read())["choices"][0]["message"]["content"].strip()
from app import zhko as z
P0 = z.terms("")
CHAT += "欸你們有沒有看到那個王在哪裡|我這邊有兩個敵對在追我|補師你的魔夠嗎|等王血量剩一半再開無敵|會長叫我們先不要動|今天的鑽石什麼時候分|我這個月已經課了三千塊了|有沒有人要一起打副本|我手機快沒電了，先下線|你剛剛說什麼我沒聽清楚|晨曦你在幹嘛，王要重生了|大家跟著指揮走，不要自己亂跑|對面有十個人，我們打不贏|這把武器強化到加七就爆了|明天要上班，我先去睡了|how are you guys doing, 今天還好嗎|他的ping超高的啦|布洛基大概還有十分鐘才出|古迪被別的公會搶走了|幫我cover一下，我要換裝備|不要再罵他了，他是新手|往左邊一點，對，就是那裡|可以請韓國的朋友幫忙守七點嗎|我們人不夠，再叫幾個人過來|打完王記得回城補藥水|這個boss很難打，大家要小心|我覺得應該先打右邊的補師|剛剛那波打得超漂亮|你有開語音嗎|他說他老婆在叫他吃飯".split("|")
def sub(t):
    o, q = "", 0
    for a, b, k in z.scan(P0, t): o += t[q:a] + k; q = b
    return o + t[q:]
HEAD = "将以下网络游戏玩家的语音聊天翻译为韩语，使用口语化的敬语（해요体），注意只需要输出翻译后的结果，不要额外解释。\n\n"
STD = "将以下文本翻译为韩语，注意只需要输出翻译后的结果，不要额外解释：\n\n"
def ref(t, head):
    return head + z.prompt(t, P0).split("\n\n", 1)[1]
W = {"提示": lambda t: llm(z.prompt(t, P0)), "標準+提示": lambda t: llm(ref(t, STD)), "代入": lambda t: llm(HEAD + z.simp(sub(t))), "標準+代入": lambda t: llm(STD + z.simp(sub(t)))}
import ctranslate2, sentencepiece as spm
os.makedirs("/tmp/n", exist_ok=True)
for f in ("model.bin", "config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model"): sh(f"curl -fsSL -o /tmp/n/{f} {H}JustFrederik/nllb-200-distilled-600M-ct2-int8/resolve/main/{f}")
sp = spm.SentencePieceProcessor(model_file="/tmp/n/sentencepiece.bpe.model"); tr = ctranslate2.Translator("/tmp/n", compute_type="int8", intra_threads=4)
nl = lambda t: sp.decode(tr.translate_batch([["zho_Hans"] + sp.encode(z.simp(t), out_type=str) + ["</s>"]], target_prefix=[["kor_Hang"]], beam_size=4, repetition_penalty=1.1, disable_unk=True)[0].hypotheses[0][1:])
def nm(t):
    m, c = z.mask(t, P0); return z.unmask(nl(m), c) or nl(t) + " (代號不見)"
W["NLLB 代號"] = nm; W["NLLB 代入"] = lambda t: nl(sub(t))
K = {c[0]: c[2] for c in tsv("ko_kr")}; F = list({c[0]: (c[2], K[c[0]]) for c in Z if c[0] in K}.values())[:60]
def chrf(h, r):
    h, r = re.sub(r"\W", "", h), re.sub(r"\W", "", r); f = []
    for k in range(1, 5):
        a, b = (collections.Counter(s[i:i + k] for i in range(len(s) - k + 1)) for s in (h, r)); m = sum((a & b).values())
        if a and b: p, q = m / sum(a.values()), m / sum(b.values()); f.append(5 * p * q / (4 * p + q) if m else 0)
    return sum(f) / max(1, len(f))
O = {}
for n, f in W.items():
    f(CHAT[0]); t0 = time.time(); O[n] = [f(t) for t in CHAT]; s = (time.time() - t0) / len(CHAT)
    P("翻譯", n, f"相似度 {np.mean([chrf(f(a), b) for a, b in F]):.3f} 每句 {s:.2f}s")
for i, t in enumerate(CHAT): P("句", t, *[f"\nZK    {n}: {O[n][i]}" for n in W])
os._exit(0)
