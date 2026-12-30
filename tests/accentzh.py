"""手動執行：各地口音的普通話（KeSpeech 測試集）：辨識模型比較，並統計最常聽錯的音"""
import collections, glob, io, json, os, random, re, subprocess, sys, time, urllib.request
import numpy as np, soundfile as sf, soxr, sherpa_onnx as so, pyarrow.parquet as pq
H = "https://huggingface.co/"; REL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"; random.seed(5)
P = lambda *a: print("ZK", *a, flush=True)
sh = lambda c: subprocess.run(c, shell=True, check=True)
def au(b):
    x, sr = sf.read(io.BytesIO(b), dtype="float32"); x = x if x.ndim == 1 else x.mean(1)
    return x if sr == 16000 else soxr.resample(x, sr, 16000).astype("float32")
G = collections.defaultdict(list)
for i in (0, 2, 4, 6, 7):
    sh(f"curl -fsSL -o /tmp/k.parquet {H}datasets/TwinkStart/KeSpeech/resolve/main/data/test-0000{i}-of-00008.parquet")
    t = pq.read_table("/tmp/k.parquet"); rows = t.to_pylist()
    if i == 0: P({k: (str(v)[:80] if not isinstance(v, dict) else list(v)) for k, v in rows[0].items()}, len(rows))
    key = next((k for k in rows[0] if re.search("dialect|accent|domain|subset|task", k, re.I)), None)
    tx = next(k for k in rows[0] if re.search("text|trans|sentence|answer", k, re.I)); ak = next(k for k, v in rows[0].items() if isinstance(v, dict) and "bytes" in v)
    random.shuffle(rows)
    for r in rows[:150]: G[str(r.get(key)) if key else "全部"].append((au(r[ak]["bytes"]), r[tx]))
P({k: len(v) for k, v in G.items()})
names = [a["name"] for p in range(1, 9) for a in json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/116912398/assets?per_page=100&page={p}" if 0 else f"https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/asr-models", headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"]})).read())["assets"]][:2000]
P("可用", sorted({n for n in names if re.search("paraformer-zh|fire-red|funasr|dolphin|qwen3|sense-voice|zipformer.*zh", n) and not re.search("rk3|qnn|ascend|axera|stream|rknn", n)}))
def load(n):
    d = "/tmp/m/" + n; os.makedirs("/tmp/m", exist_ok=True)
    if not os.path.isdir(d): sh(f"curl -fsSL {REL}{n}.tar.bz2 | tar xj -C /tmp/m")
    f = lambda p: (sorted(glob.glob(f"{d}/{p}"), key=len) or [""])[0]
    kw = dict(num_threads=4)
    if "sense-voice" in n and "funasr" not in n: return so.OfflineRecognizer.from_sense_voice(model=f("model.int8.onnx"), tokens=f("tokens.txt"), use_itn=False, language="zh", **kw)
    if "paraformer" in n: return so.OfflineRecognizer.from_paraformer(paraformer=f("model*.int8.onnx"), tokens=f("tokens.txt"), **kw)
    if "qwen3" in n: return so.OfflineRecognizer.from_qwen3_asr(conv_frontend=f("conv_frontend*.onnx"), encoder=f("encoder*.onnx"), decoder=f("decoder*.onnx"), tokenizer=f("tokenizer"), max_total_len=1024, **kw)
    if "fire-red" in n and "ctc" in n: return so.OfflineRecognizer.from_fire_red_asr_ctc(model=f("model*.onnx"), tokens=f("tokens.txt"), **kw)
    if "fire-red" in n: return so.OfflineRecognizer.from_fire_red_asr(encoder=f("encoder*.onnx"), decoder=f("decoder*.onnx"), tokens=f("tokens.txt"), **kw)
    if "nano" in n: return so.OfflineRecognizer.from_funasr_nano(encoder_adaptor=f("encoder_adaptor*.onnx"), llm=f("llm*.onnx"), embedding=f("embedding*.onnx"), tokenizer=f("Qwen3*"), **kw)
from pypinyin import lazy_pinyin
norm = lambda t: re.sub(r"[\W_]", "", re.sub(r"<\|.*?\|>", "", t)).lower()
def ali(a, b):
    m, n = len(a), len(b); D = np.zeros((m + 1, n + 1), int); D[:, 0] = range(m + 1); D[0] = range(n + 1)
    for i in range(1, m + 1):
        for j in range(1, n + 1): D[i, j] = min(D[i - 1, j] + 1, D[i, j - 1] + 1, D[i - 1, j - 1] + (a[i - 1] != b[j - 1]))
    i, j, s = m, n, []
    while i and j:
        if D[i, j] == D[i - 1, j - 1] + (a[i - 1] != b[j - 1]):
            if a[i - 1] != b[j - 1]: s.append((a[i - 1], b[j - 1]))
            i -= 1; j -= 1
        elif D[i, j] == D[i - 1, j] + 1: i -= 1
        else: j -= 1
    return D[m, n], s
want = ["sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"] + sorted({n[:-8] for n in names if n.endswith(".tar.bz2") and re.search("paraformer-zh-int8|fire-red-asr2|funasr-nano-int8|qwen3-asr-0.6B-int8|sense-voice.*int8-2025|dolphin.*int8", n) and not re.search("rk3|qnn|ascend|axera|stream|rknn|seconds", n)})
for n in want:
    try:
        r = load(n)
        if r is None: continue
        E = collections.Counter(); T = collections.Counter(); S = collections.Counter(); sec = dur = 0; ex = []
        for g, L in G.items():
            for x, w in L:
                t0 = time.time(); s = r.create_stream(); s.accept_waveform(16000, x); r.decode_stream(s); sec += time.time() - t0; dur += len(x) / 16000
                a, b = norm(w), norm(s.result.text); e, sub = ali(a, b); E[g] += e; T[g] += len(a)
                if len(ex) < 8 and e: ex.append((a, b))
                if "2024-07-17" in n:
                    for p, q in sub:
                        u, v = lazy_pinyin(p)[0], lazy_pinyin(q)[0]; S[(u, v) if u != v else "同音"] += 1
        P("模型", n, f"全部 {sum(E.values()) / sum(T.values()):.1%}", {g: f"{E[g] / T[g]:.1%}" for g in T}, f"每秒聲音 {sec / dur:.3f}s", ex)
        if S: P("聽錯的音", S.most_common(60))
        del r
    except Exception as e: P("失敗", n, repr(e)[:300])
os._exit(0)
