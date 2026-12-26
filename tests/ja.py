"""手動執行：日文辨識、日翻中候選模型比較（準確度與速度，都用 2 條執行緒，和遊戲模式一樣）"""
import collections, glob, io, json, os, random, re, subprocess, sys, tarfile, time, unicodedata, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary as g, models, s2t, translate
H = "https://huggingface.co/"
sh = lambda c: subprocess.run(c, shell=True, check=True)
tsv = lambda l: [x.split("\t") for x in urllib.request.urlopen(f"{H}datasets/google/fleurs/resolve/main/data/{l}/test.tsv").read().decode().splitlines()]
J = tsv("ja_jp"); ref = {c[1]: c[2] for c in J}
def kan(m):
    v = n = 0
    for c in m[0]:
        if c in "十百千": v += (n or 1) * {"十": 10, "百": 100, "千": 1000}[c]; n = 0
        else: n = n * 10 + "〇一二三四五六七八九".index(c)
    return str(v + n)


N = lambda t: re.sub(r"[〇一二三四五六七八九十百千]+", kan, re.sub(r"[^\w]|_|ー", "", unicodedata.normalize("NFKC", t)).lower())


def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1):
            o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]


# ---- 辨識
sh(f"curl -fsSL -o /tmp/a.tgz {H}datasets/google/fleurs/resolve/main/data/ja_jp/audio/test.tar.gz")
C = []
with tarfile.open("/tmp/a.tgz") as z:
    for m in z:
        k = m.name.split("/")[-1]
        if k in ref: C.append((sf.read(io.BytesIO(z.extractfile(m).read()), dtype="float32")[0], ref[k]))
random.seed(2); C = random.sample(C, 120)
A = [l.split()[0] for l in os.popen("gh release view asr-models -R k2-fsa/sherpa-onnx --json assets --jq '.assets[]|.name+\" \"+(.size|tostring)'").read().splitlines() if re.search(r"ja|reazon", l, re.I)]
print("JA 可用", A, flush=True)
one = lambda d, p: (sorted(glob.glob(f"{d}/{p}")) or [None])[0]
R = {}
for a in ["sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"] + [x for x in A if re.search(r"reazon|parakeet.*ja|0\.6b-ja", x)][:4]:
    n = a if a.startswith("sherpa") else f"sherpa-onnx-{a}.tar.bz2"
    try:
        sh(f"curl -fsSL https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{n} | tar xj -C /tmp")
        d = "/tmp/" + n.replace(".tar.bz2", ""); print("JA 檔案", d, [(os.path.basename(f), os.path.getsize(f) // 10**6) for f in glob.glob(d + "/*") if os.path.isfile(f)])
        if "sense" in n:
            R["SenseVoice"] = so.OfflineRecognizer.from_sense_voice(model=d + "/model.int8.onnx", tokens=d + "/tokens.txt", num_threads=2, use_itn=True, language="ja")
        elif "reazon" in n:
            R["Reazon"] = so.OfflineRecognizer.from_transducer(encoder=one(d, "encoder*int8.onnx"), decoder=one(d, "decoder*[0-9].onnx") or one(d, "decoder*"), joiner=one(d, "joiner*int8.onnx"), tokens=d + "/tokens.txt", num_threads=2)
        elif one(d, "encoder*"):
            R[n[12:45]] = so.OfflineRecognizer.from_transducer(encoder=one(d, "encoder*"), decoder=one(d, "decoder*"), joiner=one(d, "joiner*"), tokens=d + "/tokens.txt", num_threads=2, model_type="nemo_transducer")
        else:
            R[n[12:45]] = so.OfflineRecognizer.from_nemo_ctc(model=one(d, "model*.onnx"), tokens=d + "/tokens.txt", num_threads=2)
    except Exception as e:
        print("JA 失敗", n, repr(e)[:300], flush=True)
rng = np.random.default_rng(0)
for name, r in R.items():
    for cond in ("乾淨", "吵雜10dB", "切成6秒", "切成2秒"):
        e = t = 0; dur = cpu = 0; ex = []
        for x, w in C:
            if cond == "吵雜10dB": x = (x + rng.standard_normal(len(x)) * np.sqrt((x ** 2).mean() / 10)).astype("float32")
            seg = [x] if "切" not in cond else [x[i:i + (L := 16000 * int(cond[2]))] for i in range(0, len(x), 16000 * int(cond[2]))]
            o = ""; c0 = time.time()
            for y in seg:
                if len(y) < 16000: y = np.concatenate([y, np.zeros(16000 - len(y), np.float32)])
                s = r.create_stream(); s.accept_waveform(16000, y); r.decode_stream(s); o += re.sub(r"<\|.*?\|>", "", s.result.text)
            cpu += time.time() - c0; dur += len(x) / 16000
            e += ed(N(w), N(o)); t += len(N(w)); ex.append(o)
        print(f"JA 辨識 {name} {cond} 字錯誤率 {e / t:.1%} 每秒聲音 {cpu / dur * 1000:.0f}ms", ex[:2] if cond == "乾淨" else "", flush=True)
# ---- 翻譯
zh = collections.defaultdict(list)
for c in tsv("cmn_hans_cn"): zh[c[0]].append(c[2])
P = list({c[0]: (c[2], zh[c[0]][0]) for c in J if c[0] in zh}.values()); random.shuffle(P); P = P[:60]


def chrf(h, r):
    h, r = re.sub(r"\W", "", h), re.sub(r"\W", "", r); f = []
    for k in range(1, 5):
        a, b = (collections.Counter(s[i:i + k] for i in range(len(s) - k + 1)) for s in (h, r)); m = sum((a & b).values())
        if a and b: p, q = m / sum(a.values()), m / sum(b.values()); f.append(5 * p * q / (4 * p + q) if m else 0)
    return sum(f) / max(1, len(f))


CHAT = """サーバーが重くてラグい。|それ、俺が拾ったやつだよ。|タンクがヘイト取って、ヒーラーは後ろ。|味方が全滅したから一回戻ろう。|課金しないと勝てないよ。|明日仕事だから今日はもう落ちるわ。|さっきのボス、誰がラスト取ったの？|お前が先に突っ込むからみんな死んだじゃん。|別に怒ってるわけじゃないけど、次からは言ってほしい。|え、まだ寝てなかったの？|あいつ全然話聞いてないんだけど。|今週の攻城戦、出られる人いますか？|ちょっと声小さくて聞こえないかも。|だから言ったじゃん、そっちは罠だって。|手伝ってくれるなら後でなんか奢るよ。|そろそろご飯食べに行かない？""".split("|")
d = models.group_dir("mt"); d.mkdir(parents=True, exist_ok=True)
for x in ("model.bin", "config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model"):
    sh(f"curl -fsSL -o {d / x} {H}JustFrederik/nllb-200-distilled-600M-ct2-int8/resolve/main/{x}")
tr = translate.Translator(); tr.load(2)
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]
S = "你是一个轻小说翻译模型，可以流畅通顺地以日本轻小说的风格将日文翻译成简体中文，并联系上下文正确使用人称代词，不擅自添加原文中没有的代词。"
sk = [f["path"] for f in json.load(urllib.request.urlopen(H + "api/models/SakuraLLM/Sakura-1.5B-Qwen2.5-v1.0-GGUF/tree/main"))]
print("JA Sakura 檔案", sk)
sk = sorted((x for x in sk if x.endswith("gguf")), key=lambda x: ("q4" not in x.lower(), x))[0]


def llm(msgs):
    b = json.dumps({"messages": msgs, "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 200, "stream": True, "cache_prompt": True}).encode()
    out, first, t0 = "", 0, time.time()
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099/v1/chat/completions", b, {"Content-Type": "application/json"})) as r:
        for ln in r:
            if ln.startswith(b"data: {"):
                q = json.loads(ln[6:])["choices"]; c = q[0]["delta"].get("content") if q else None
                if c: first = first or time.time() - t0; out += c
    return out.strip(), first


hy = lambda t: llm([{"role": "user", "content": "将以下文本翻译为中文，说话口语化，注意只需要输出翻译后的结果，不要额外解释。\n\n" + t}])
sak = lambda t: llm([{"role": "system", "content": S}, {"role": "user", "content": "将下面的日文文本翻译成中文：" + t}])
res = {}
for name, url, fn in (("NLLB", "", lambda t: (tr.translate(t, "ja", ()), 0)), ("Hy-MT2", H + "tencent/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf", hy), ("Sakura-1.5B", H + "SakuraLLM/Sakura-1.5B-Qwen2.5-v1.0-GGUF/resolve/main/" + sk, sak)):
    pr = None
    if url:
        sh(f"curl -fsSL -o /tmp/m.gguf '{url}'"); print("JA 大小", name, os.path.getsize("/tmp/m.gguf") // 10**6, "MB")
        pr = subprocess.Popen([srv, "-m", "/tmp/m.gguf", "-t", "2", "-c", "2048", "-np", "1", "--jinja", "--port", "8099"], env={**os.environ, "LD_LIBRARY_PATH": os.path.dirname(srv)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(90):
            try: urllib.request.urlopen("http://127.0.0.1:8099/health"); break
            except Exception: time.sleep(1)
    fn(CHAT[0]); t0 = time.time(); o = [fn(t) for t in CHAT]; sec = (time.time() - t0) / len(CHAT); res[name] = [x[0] for x in o]
    sc = [chrf(s2t.convert(fn(a)[0] or ""), s2t.convert(b)) for a, b in P]
    print(f"JA 翻譯 {name} 相似度 {np.mean(sc):.3f} 對話每句 {sec:.2f}s 第一個字 {np.mean([x[1] for x in o]):.2f}s", flush=True)
    if pr: pr.kill(); pr.wait()
for i, t in enumerate(CHAT):
    print("JA 句", t, *[f"\nJA    {k}: {s2t.convert(v[i] or '')}" for k, v in res.items()])
