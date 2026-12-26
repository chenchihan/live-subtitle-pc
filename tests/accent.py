"""手動執行：韓國口音英文（arctic-hs：HKK、HJK，僅供測試）與真韓文（zeroth），比較各種辨識語言設定"""
import csv, io, json, random, re, subprocess, sys, tarfile, time, urllib.request, zipfile
from pathlib import Path
import numpy as np, soundfile as sf
import sherpa_onnx as so, soxr
API, HF = "https://huggingface.co/api/datasets/", "https://huggingface.co/datasets/"
D = "realnetworks-kontxt/arctic-hs"
get = lambda u: urllib.request.urlopen(u).read()


def walk(p):
    try:
        for x in json.loads(get(f"{API}{D}/tree/main/{p}?limit=1000")):
            if x["type"] == "directory":
                yield from walk(x["path"])
            else:
                yield x["path"], x.get("size", 0)
    except Exception as e:
        print("AC tree", p, e)


print("AC PY", get(f"{HF}{D}/raw/main/arctic-hs.py").decode()[2500:7000].replace("\n", " | "))
F = list(walk("data/l2/splits"))
print("AC FILES", len(F), F[:40], flush=True)
P = get(f"{HF}{D}/raw/main/data/prompts.csv").decode()
print("AC PROMPTS", P[:300].replace("\n", " | "))
prom = {r[0].lower(): r[-1] for r in csv.reader(P.splitlines()) if len(r) >= 2}
C = []
for path, size in F:
    n = path.lower()
    if "synth" in n or not (re.search("hkk|hjk|ydck|ykwk", n) or "human" in n or len(F) < 6):
        continue
    if not re.search(r"\.(tar|tgz|tar\.gz|zip)$", n):
        continue
    f = "/tmp/" + path.replace("/", "_")
    subprocess.run(["curl", "-fsSL", "-o", f, f"{HF}{D}/resolve/main/{path}"], check=True)
    if n.endswith("zip"):
        z = zipfile.ZipFile(f); it = ((m, lambda m=m: z.read(m)) for m in z.namelist())
    else:
        t = tarfile.open(f); it = ((m.name, lambda m=m: t.extractfile(m).read()) for m in t if m.isfile())
    k = 0
    for name, rd in it:
        full = (path + "/" + name).lower()
        if k < 3: print("AC MEMBER", path, name)
        k += 1
        s = re.search("hkk|hjk|ydck|ykwk", full)
        i = re.search(r"arctic_[ab]\d+", full)
        if s and i and "synth" not in full and re.search(r"\.(wav|flac|mp3|ogg)$", full):
            C.append((s[0], i[0], rd()))
print("AC CLIPS", len(C), flush=True)
random.seed(5)
en = []
for s, i, b in random.sample(C, min(200, len(C))):
    x, sr = sf.read(io.BytesIO(b), dtype="float32")
    x = x if x.ndim == 1 else x.mean(1)
    txt = prom.get(i) or prom.get(i.replace("arctic_", "")) or ""
    en.append((soxr.resample(x, sr, 16000).astype("float32"), txt))
import pyarrow.parquet as pq
ko = []
for i, l in enumerate(json.loads(get(API + "kresnik/zeroth_korean/parquet/default/test"))):
    subprocess.run(["curl", "-fsSL", "-o", "/tmp/z.parquet", l], check=True)
    for r in pq.read_table("/tmp/z.parquet").to_pylist():
        ko.append(r)
ko = [(sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32")[0], r["text"]) for r in random.sample(ko, 200)]
m = "/tmp/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/"
R = {l: so.OfflineRecognizer.from_sense_voice(model=m + "model.int8.onnx", tokens=m + "tokens.txt", num_threads=2, use_itn=True, language="" if l == "auto" else l) for l in ("ko", "auto", "en")}


def dec(l, x):
    s = R[l].create_stream(); s.accept_waveform(16000, x); R[l].decode_stream(s)
    return re.sub(r"<\|.*?\|>", "", s.result.text).strip(), s.result.lang


def ed(a, b):
    d = list(range(len(b) + 1))
    for i, p in enumerate(a, 1):
        q, d[0] = d[0], i
        for j, c in enumerate(b, 1):
            q, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, q + (p != c))
    return d[-1]


W = lambda t: re.findall(r"[a-z']+", t.lower())
K = lambda t: re.sub(r"[^가-힣a-z0-9]", "", t.lower())
han = lambda t: sum("가" <= c <= "힣" for c in t)
for name, S, U in (("韓腔英文", en, W), ("真韓文", ko, K)):
    for cut in (0, 1.6):
        for l in R:
            e = n = h = tg = 0; tags = {}; t0 = time.time(); ex = []
            for x, t in S:
                x = x if not cut else x[int(.2 * 16000):int((.2 + cut) * 16000)]
                o, tag = dec(l, x)
                tags[tag] = tags.get(tag, 0) + 1
                h += han(o) > 0
                e += ed(U(t), U(o)); n += len(U(t))
                ex.append((t[:70], o[:90]))
            print(f"AC SUM {name} {'短1.6s' if cut else '整句'} 設定{l}: 錯誤率 {e / max(n, 1):.1%} 含韓文字 {h}/{len(S)} 標記 {tags} {(time.time() - t0) / len(S) * 1000:.0f}ms", flush=True)
            for a, b in ex[:14] if l == "ko" or name == "韓腔英文" and l == "auto" else ex[:5]:
                print("AC EX ", name, cut, l, "|", a, "→", b)
