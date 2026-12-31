"""手動執行：Cohere nano 的日文、雜音、短句、顯示卡記憶體"""
import glob, io, json, os, re, subprocess, sys, tarfile, time, unicodedata, urllib.request, uuid
from pathlib import Path
import numpy as np, soundfile as sf, sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); from app import models
H = "https://huggingface.co/"; P = lambda *a: print("ZK", *a, flush=True)
def dl(u, p):
    if not os.path.exists(p): Path(p).parent.mkdir(parents=True, exist_ok=True); subprocess.run(["curl", "-fsSL", "-o", p, u], check=True)
    return p
R = "ggml-org/cohere-transcribe-2.0-nano-GGUF"; m, v = (dl(f"{H}{R}/resolve/main/{f}", f"/tmp/g/{f}") for f in ("cohere-transcribe-2.0-nano-Q8_0.gguf", "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"))
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; ENV = {**os.environ, "LD_LIBRARY_PATH": os.path.dirname(srv)}
def serve(extra, env={}):
    p = subprocess.Popen([srv, "-m", m, "--mmproj", v, "-t", "4", "-c", "2048", "-np", "1", "--jinja", "-cram", "0", "-lm", "none", *extra, "--port", "8099"], stdout=open("/tmp/log.txt", "w"), stderr=subprocess.STDOUT, env={**ENV, **env})
    for _ in range(100):
        if p.poll() is not None: P("起不來", open("/tmp/log.txt").read()[-1500:]); return None
        try: urllib.request.urlopen("http://localhost:8099/health", timeout=2); return p
        except OSError: time.sleep(1)
def asr(x, lang):
    b = io.BytesIO(); sf.write(b, x, 16000, format="WAV", subtype="PCM_16"); u = uuid.uuid4().hex; F = lambda k, w: f'--{u}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{w}\r\n'.encode()
    d = F("language", lang) + F("temperature", "0") + F("response_format", "json") + f'--{u}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + b.getvalue() + f"\r\n--{u}--\r\n".encode()
    return json.load(urllib.request.urlopen(urllib.request.Request("http://localhost:8099/v1/audio/transcriptions", d, {"Content-Type": "multipart/form-data; boundary=" + u}), timeout=200))["text"]
def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1): o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]
N = lambda t: re.sub(r"[\W_ー]", "", unicodedata.normalize("NFKC", t).lower())
r, fs = models.GROUPS["asr"]; [dl(models.urls(r, f)[0], f"/tmp/sv/{f}") for f in fs]
def sv(l):
    k = so.OfflineRecognizer.from_sense_voice(model="/tmp/sv/model.int8.onnx", tokens="/tmp/sv/tokens.txt", num_threads=4, use_itn=True, language=l)
    def f(x): s = k.create_stream(); s.accept_waveform(16000, x); k.decode_stream(s); return re.sub(r"<\|[^|]*\|>", "", s.result.text)
    return f
def fleurs(l, n, sec=9):
    t = {c[1]: c[2] for c in (x.split("\t") for x in urllib.request.urlopen(f"{H}datasets/google/fleurs/resolve/main/data/{l}/test.tsv").read().decode().splitlines())}; C = []
    p = subprocess.Popen(f"curl -fsSL {H}datasets/google/fleurs/resolve/main/data/{l}/audio/test.tar.gz", shell=True, stdout=subprocess.PIPE)
    with tarfile.open(fileobj=p.stdout, mode="r|gz") as z:
        for q in z:
            k = q.name.split("/")[-1]
            if q.isfile() and k in t:
                x = sf.read(io.BytesIO(z.extractfile(q).read()), dtype="float32")[0]
                if len(x) < sec * 16000: C.append((x, t[k]))
                if len(C) >= n: break
    p.kill(); return C
p = serve(["--device", "none", "--no-mmproj-offload"]); rng = np.random.default_rng(1)
for l, k in (("ja_jp", "ja"), ("cmn_hans_cn", "zh"), ("ko_kr", "ko")):
    C = fleurs(l, int(os.environ.get("N", "120"))); s = sv(k)
    for name, f in (("SenseVoice", s), ("nano", lambda x: asr(x, k))):
        e = n = 0; t0 = time.time()
        for x, ref in C: a, b = N(f(x)), N(ref); e += ed(a, b); n += len(b)
        P(l, name, f"{100 * e / n:.1f}% {(time.time() - t0) / len(C):.2f}s")
    if k == "ko":
        for sec in (.8, 1.2, 2):
            ex = []
            for x, ref in C[:14]:
                i = int(np.argmax(np.abs(x) > np.abs(x).max() * .2)); y = np.concatenate([np.zeros(4800, "float32"), x[i:i + int(sec * 16000)], np.zeros(3200, "float32")]); ex.append(f"\nZK    {s(y)!r} ｜ {asr(y, 'ko')!r} ｜ {ref[:16]}")
            P("切短", sec, *ex)
        t = np.arange(24000) / 16000
        for n, y in (("靜音", np.zeros(24000)), ("白噪", rng.normal(0, .05, 24000)), ("嗶", .2 * np.sin(2 * np.pi * 440 * t)), ("爆音", rng.normal(0, .3, 24000) * np.exp(-t * 6)), ("和弦", sum(.1 * np.sin(2 * np.pi * f * t) for f in (220, 277, 330)))):
            P("雜音", n, repr(s(y.astype("float32"))), "｜", repr(asr(y.astype("float32"), "ko")))
if p: p.kill(); p.wait()
