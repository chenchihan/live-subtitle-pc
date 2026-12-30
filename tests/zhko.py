"""手動執行：中文（夾英文）→ 韓文：辨識設定與翻譯模型比較"""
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
S = {}
Z = tsv("cmn_hans_cn"); ref = {c[1]: c[2] for c in Z}
sh(f"curl -fsSL -o /tmp/a.tgz {H}datasets/google/fleurs/resolve/main/data/cmn_hans_cn/audio/test.tar.gz")
L = []
with tarfile.open("/tmp/a.tgz") as z:
    for m in z:
        k = m.name.split("/")[-1]
        if k in ref: L.append((au(z.extractfile(m).read()), ref[k]))
        if len(L) >= 150: break
S["中文"] = L
def ds(name, n, pick=lambda r: True):
    try:
        j = json.loads(get(f"{H}api/datasets/{name}/parquet")); P(name, json.dumps(j)[:300])
        cfg = list(j)[0]; sp = "test" if "test" in j[cfg] else list(j[cfg])[0]
        sh(f"curl -fsSL -o /tmp/p.parquet '{j[cfg][sp][0]}'")
        t = pq.read_table("/tmp/p.parquet").to_pylist(); P(name, len(t), {k: str(v)[:60] for k, v in t[0].items() if k != "audio"})
        t = [r for r in t if pick(r)]; random.shuffle(t); out = []
        for r in t[:n]:
            tx = r.get("transcription") or r.get("text") or r.get("sentence") or r.get("transcript") or ""
            out.append((au((r.get("audio") or r.get("file"))["bytes"]), tx))
        return out
    except Exception as e:
        P("失敗", name, repr(e)[:200]); return []
mix = lambda r: re.search("[A-Za-z]{2}", str(r.get("transcription") or r.get("text") or r.get("transcript") or "")) and re.search("[一-龥]", str(r))
S["中英夾雜（香港台灣）"] = ds("CAiRE/ASCEND", 150, mix)
S["中英夾雜（台大課堂）"] = ds("ky552/ML2021_ASR_ST", 120, mix)
S["韓文"] = ds("kresnik/zeroth_korean", 100)
M = "/tmp/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/"
R = {l: so.OfflineRecognizer.from_sense_voice(model=M + "model.int8.onnx", tokens=M + "tokens.txt", num_threads=4, use_itn=False, language=l if l != "auto" else "") for l in ("zh", "auto")}
def dec(l, x):
    s = R[l].create_stream(); s.accept_waveform(16000, x); R[l].decode_stream(s); return re.sub(r"<\|.*?\|>", "", s.result.text).strip(), s.result.lang
tok = lambda t: re.findall(r"[a-z0-9']+|[^\W_a-z0-9]", s2t.convert(unicodedata.normalize("NFKC", t)).lower())
def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1): o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]
for n, L in S.items():
    if not L: continue
    for l in R:
        for cut in (0, 1.6, .8):
            e = t = 0; tag = collections.Counter(); ex = []; eng = engok = 0
            for x, w in L:
                y = x if not cut else x[8000:8000 + int(cut * 16000)]
                if len(y) < 6000: continue
                o, g_ = dec(l, y); tag[g_] += 1; tag["有韓文字"] += bool(re.search("[가-힣]", o)); tag["有假名"] += bool(re.search("[ぁ-ヶ]", o))
                if not cut:
                    e += ed(tok(w), tok(o)); t += len(tok(w)); ew = re.findall("[a-z]{2,}", w.lower()); eng += len(ew); engok += sum(q in o.lower() for q in ew)
                ex.append((w[:50], o[:60]))
            P("辨識", n, l, cut or "整句", f"錯誤率 {e / t:.1%}" if t else "", f"英文字聽對 {engok}/{eng}" if eng else "", dict(tag), ex[:5] if not cut or n == "韓文" else "")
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
import opencc
T2S = opencc.OpenCC("tw2sp").convert
W = {"Hy 標準": lambda t: llm("将以下文本翻译为韩语，注意只需要输出翻译后的结果，不要额外解释：\n\n" + T2S(t)),
     "Hy 口語": lambda t: llm("将以下韩国网络游戏玩家的语音聊天翻译为韩语，说话口语化，使用해요체，注意只需要输出翻译后的结果，不要额外解释。\n\n" + T2S(t)),
     "Hy 隊友": lambda t: llm("将以下网络游戏队友之间的语音聊天翻译为自然的韩语口语（해요체），注意只需要输出翻译后的结果，不要额外解释。\n\n" + T2S(t)),
     "Hy 繁體": lambda t: llm("將以下網路遊戲隊友之間的語音聊天翻譯為自然的韓語口語（해요체），注意只需要輸出翻譯後的結果，不要額外解釋。\n\n" + t)}
import ctranslate2, sentencepiece as spm
os.makedirs("/tmp/n", exist_ok=True)
for f in ("model.bin", "config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model"): sh(f"curl -fsSL -o /tmp/n/{f} {H}JustFrederik/nllb-200-distilled-600M-ct2-int8/resolve/main/{f}")
sp = spm.SentencePieceProcessor(model_file="/tmp/n/sentencepiece.bpe.model"); tr = ctranslate2.Translator("/tmp/n", compute_type="int8", intra_threads=4)
W["NLLB"] = lambda t: sp.decode(tr.translate_batch([["zho_Hans"] + sp.encode(T2S(t), out_type=str) + ["</s>"]], target_prefix=[["kor_Hang"]], beam_size=4, repetition_penalty=1.1, disable_unk=True)[0].hypotheses[0][1:])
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
