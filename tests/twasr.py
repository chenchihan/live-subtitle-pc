"""手動執行：台灣口音中文（含雜音、加快、英文夾雜）＋韓文、日文，聽寫模型比較。twasr.py <名稱>"""
import glob, io, json, os, re, subprocess, sys, tarfile, time, unicodedata, urllib.request, uuid
from pathlib import Path
import numpy as np, soundfile as sf, pyarrow.parquet as pq
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); from app import models, zhko
W = sys.argv[1]; H = "https://huggingface.co/"; P = lambda *a: print("ZK", W, *a, flush=True)
def dl(u, p):
    if not os.path.exists(p): Path(p).parent.mkdir(parents=True, exist_ok=True); subprocess.run(["curl", "-fsSL", "-o", p, u], check=True)
    return p
def audio(b):
    x, sr = sf.read(io.BytesIO(b), dtype="float32")
    if x.ndim > 1: x = x.mean(1)
    return x if sr == 16000 else np.interp(np.arange(0, len(x), sr / 16000), np.arange(len(x)), x).astype("float32")
rng = np.random.default_rng(0); S = {}
def hard(x):  # 講快一點、加底噪和悶音，像語音聊天
    x = np.interp(np.arange(0, len(x), 1.18), np.arange(len(x)), x); n = np.convolve(rng.normal(0, 1, len(x)), np.ones(6) / 6, "same")
    x = x + n / (n.std() + 1e-9) * x.std() * .18; return np.convolve(x, [.25, .5, .25], "same").astype("float32")
def pqset(name, repo, want, n):
    j = json.load(urllib.request.urlopen(f"{H}api/datasets/{repo}/parquet")); c = sorted(j)[0]; sp = next((s for s in ("test", "validation", "train") if s in j[c]), list(j[c])[0]); u = j[c][sp][0]
    t = pq.ParquetFile(dl(u, "/tmp/p/" + name)); cols = t.schema_arrow.names; k = next(x for x in cols if x.lower() in want)
    a = next(x for x in cols if "audio" in x.lower() or x == "wav"); out = []
    if W == "sv": P(name, c, sp, cols)
    for b in t.iter_batches(50, columns=[a, k]):
        for r in b.to_pylist():
            try: x = audio(r[a]["bytes"])
            except Exception: continue
            if 1.2 < len(x) / 16000 < 9 and r[k] and len(r[k]) > 2: out.append((x, r[k]))
            if len(out) >= n: return out
    return out
def pqf(url, key, n, step=1):
    t = pq.read_table(dl(f"{H}datasets/{url}", "/tmp/p/" + url.split("/")[-1])); c = t.column_names; k = next(x for x in c if x.lower() in key); a = next(x for x in c if "audio" in x.lower() and "path" not in x.lower()); o = []
    if W == "sv": P(url, t.num_rows, c)
    for i in range(0, t.num_rows, step):
        r = t.slice(i, 1).to_pylist()[0]; x = audio(r[a]["bytes"])
        if 1.2 < len(x) / 16000 < 9 and len(r[k] or "") > 2: o.append((x, r[k]))
        if len(o) >= n: break
    return o
S["台灣朗讀"] = (pqf("JacobLinCool/common_voice_19_0_zh-TW/resolve/main/data/test-00000-of-00001.parquet", ("sentence",), 130, 9), "zh")
o, tx = [], {}
with tarfile.open(dl(f"{H}datasets/adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample/resolve/main/test/test-000000.tar", "/tmp/tt.tar")) as z:
    for q in z:
        if q.isfile(): k, e = q.name.rsplit(".", 1); tx.setdefault(k, {})[e] = z.extractfile(q).read()
for k, v in tx.items():
    if "mp3" in v and "txt" in v:
        x = audio(v["mp3"])
        if 1.2 < len(x) / 16000 < 9: o.append((x, v["txt"].decode().strip()))
    if len(o) >= 130: break
S["台灣口語"] = (o, "zh")
S["大陸口音"] = (pqf("TwinkStart/KeSpeech/resolve/main/data/test-00003-of-00008.parquet", ("text", "answer", "sentence", "transcription", "gt"), 100, 5), "zh")
S["台灣加噪"] = ([(hard(x), r) for x, r in S["台灣口語"][0]], "zh")
t = pq.read_table(dl(f"{H}datasets/newmes/open-asr-leaderboard-korean/resolve/main/gigaspeechbench_ko/ko_test-00004-of-00005.parquet", "/tmp/ko.parquet")); o = []
for i in range(0, t.num_rows, 7):
    r = t.slice(i, 1).to_pylist()[0]; x = audio(r["audio"]["bytes"])
    if 1 < len(x) / 16000 < 9: o.append((x, r["text"]))
    if len(o) >= 40: break
S["韓文"] = (o, "ko")
R = {c[1]: c[2] for c in (x.split("\t") for x in urllib.request.urlopen(f"{H}datasets/google/fleurs/resolve/main/data/ja_jp/test.tsv").read().decode().splitlines())}; o = []
p = subprocess.Popen(f"curl -fsSL {H}datasets/google/fleurs/resolve/main/data/ja_jp/audio/test.tar.gz", shell=True, stdout=subprocess.PIPE)
with tarfile.open(fileobj=p.stdout, mode="r|gz") as z:
    for q in z:
        k = q.name.split("/")[-1]
        if q.isfile() and k in R:
            x = audio(z.extractfile(q).read())
            if len(x) < 9 * 16000: o.append((x, R[k]))
            if len(o) >= 30: break
p.kill(); S["日文"] = (o, "ja")
def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1): o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]
N = lambda t: re.sub(r"[\W_ー]", "", zhko.simp(unicodedata.normalize("NFKC", t)).lower())
G = {"nano": ("ggml-org/cohere-transcribe-2.0-nano-GGUF", "cohere-transcribe-2.0-nano-Q8_0.gguf"), "cohere": ("ggml-org/cohere-transcribe-2.0-GGUF", "cohere-transcribe-2.0-Q8_0.gguf"), "q06": ("ggml-org/Qwen3-ASR-0.6B-GGUF", "Qwen3-ASR-0.6B-Q8_0.gguf"),
     "q06tw": ("Maxkuo/Qwen3-ASR-0.6B-zh-TW-llama.cpp-GGUF", "Qwen3-ASR-0.6B-zh-TW-Q8_0.gguf"), "q17tw": ("Maxkuo/Qwen3-ASR-1.7B-zh-TW-llama.cpp-GGUF", "Qwen3-ASR-1.7B-zh-TW-Q8_0.gguf")}
if W in G:
    repo, f = G[W]
    if "tw" in W: P(json.load(urllib.request.urlopen(f"{H}api/models/{repo}"))["cardData"].get("license"), [(s["rfilename"], s.get("size", 0) >> 20) for s in json.load(urllib.request.urlopen(f"{H}api/models/{repo}?blobs=true"))["siblings"]])
    m, v = (dl(f"{H}{repo}/resolve/main/{x}", f"/tmp/g/{x}") for x in (f, "mmproj-" + f)); srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
    p = subprocess.Popen([srv, "-m", m, "--mmproj", v, "-t", "4", "-c", "2048", "-np", "1", "--jinja", "-cram", "0", "--port", "8099"], stdout=open("/tmp/log.txt", "w"), stderr=subprocess.STDOUT)
    for _ in range(200):
        if p.poll() is not None: P("起不來", open("/tmp/log.txt").read()[-900:]); sys.exit()
        try: urllib.request.urlopen("http://localhost:8099/health", timeout=2); break
        except OSError: time.sleep(1)
    def asr(x, l):
        b = io.BytesIO(); sf.write(b, x, 16000, format="WAV", subtype="PCM_16"); u = uuid.uuid4().hex; F = lambda k, w: f'--{u}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{w}\r\n'.encode()
        d = F("language", l) + F("temperature", "0") + F("response_format", "json") + f'--{u}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + b.getvalue() + f"\r\n--{u}--\r\n".encode()
        return json.load(urllib.request.urlopen(urllib.request.Request("http://localhost:8099/v1/audio/transcriptions", d, {"Content-Type": "multipart/form-data; boundary=" + u}), timeout=200))["text"]
else:
    import sherpa_onnx as so
    if W == "sv":
        r, fs = models.GROUPS["asr"]; [dl(models.urls(r, f)[0], f"/tmp/sv/{f}") for f in fs]
        K = {l: so.OfflineRecognizer.from_sense_voice(model="/tmp/sv/model.int8.onnx", tokens="/tmp/sv/tokens.txt", num_threads=4, use_itn=True, language=l) for l in ("zh", "ko", "ja")}
    else:
        r, fs = models.GROUPS["accent"]; d = [dl(models.urls(r, f)[0], f"/tmp/fr/{f}") for f in fs]; k = so.OfflineRecognizer.from_fire_red_asr(encoder="/tmp/fr/encoder.int8.onnx", decoder="/tmp/fr/decoder.int8.onnx", tokens="/tmp/fr/tokens.txt", num_threads=4); K = {"zh": k}
    def asr(x, l): s = K[l].create_stream(); s.accept_waveform(16000, x); K[l].decode_stream(s); return re.sub(r"<\|[^|]*\|>", "", s.result.text)
for name, (C, l) in S.items():
    if W == "fire" and l != "zh": continue
    e = n = 0; ex = []; t0 = time.time()
    for x, ref in C:
        h = asr(x, l); a, b = N(h), N(ref); d = min(ed(a, b), 2 * len(b)); e += d; n += len(b)
        if d and len(ex) < 14 and l == "zh": ex.append(f"\nZK    {ref} ⇒ {h.strip()}")
    P(name, f"錯字率 {100 * e / max(n, 1):.1f}% 平均 {(time.time() - t0) / max(1, len(C)):.2f}s {len(C)}句", *ex)
if W != "fire":
    for nm, y in (("靜音", np.zeros(24000)), ("白噪", rng.normal(0, .05, 24000)), ("爆音", rng.normal(0, .3, 24000) * np.exp(-np.arange(24000) / 2600))): P("雜音", nm, *[repr(asr(y.astype("float32"), l)) for l in ("zh", "ko", "ja")])
os._exit(0)
