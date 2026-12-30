"""手動執行：口音模型在中英夾雜、短句、韓文上的表現（和程式同一套流程）"""
import collections, glob, io, json, os, random, re, subprocess, sys, time, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, soxr, sherpa_onnx as so, pyarrow.parquet as pq
H = "https://huggingface.co/"; REL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"; random.seed(5)
P = lambda *a: print("ZK", *a, flush=True)
sh = lambda c: subprocess.run(c, shell=True, check=True)
def au(b):
    x, sr = sf.read(io.BytesIO(b), dtype="float32"); x = x if x.ndim == 1 else x.mean(1)
    return x if sr == 16000 else soxr.resample(x, sr, 16000).astype("float32")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import s2t
from app.asr import punct
def ds(name, n, pick):
    j = json.loads(urllib.request.urlopen(f"{H}api/datasets/{name}/parquet").read()); c = list(j)[0]
    sh(f"curl -fsSL -o /tmp/p.parquet '{j[c]['test'][0]}'"); t = [r for r in pq.read_table("/tmp/p.parquet").to_pylist() if pick(r)]; random.shuffle(t)
    return [(au(r["audio"]["bytes"]), r["transcription"]) for r in t[:n]]
sh(f"cd /tmp && for n in sense-voice-zh-en-ja-ko-yue-int8-2024-07-17 fire-red-asr2-zh_en-int8-2026-02-26; do curl -fsSL {REL}sherpa-onnx-$n.tar.bz2 | tar xj; done")
A = "/tmp/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/"; B = "/tmp/sherpa-onnx-fire-red-asr2-zh_en-int8-2026-02-26/"
sv = so.OfflineRecognizer.from_sense_voice(model=A + "model.int8.onnx", tokens=A + "tokens.txt", num_threads=2, use_itn=True, language="zh")
fr = so.OfflineRecognizer.from_fire_red_asr(encoder=B + "encoder.int8.onnx", decoder=B + "decoder.int8.onnx", tokens=B + "tokens.txt", num_threads=4)
def dec(r, x):
    s = r.create_stream(); s.accept_waveform(16000, x); r.decode_stream(s); return re.sub(r"<\|.*?\|>", "", s.result.text).strip()
tok = lambda t: re.findall(r"[a-z0-9']+|[^\W_a-z0-9]", s2t.convert(t).lower())
def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1): o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]
han = lambda t: re.search("[一-龥]", t); lat = lambda t: re.search("[A-Za-z]{2}", t)
for n, pick in {"中英夾雜": lambda r: han(r["transcription"]) and lat(r["transcription"]), "短句": lambda r: han(r["transcription"]) and len(r["transcription"]) <= 5, "一般聊天": lambda r: han(r["transcription"]) and len(r["transcription"]) > 8}.items():
    L = ds("CAiRE/ASCEND", 150, pick); E = [0, 0]; T = eng = 0; hit = [0, 0]; ts = d = 0; ex = []
    for x, w in L:
        p = dec(sv, x); t0 = time.time(); q = dec(fr, x); ts += time.time() - t0; d += len(x) / 16000; m = punct(q.lower(), p)
        T += len(tok(w)); e = [ed(tok(w), tok(y)) for y in (p, m)]; E = [a + b for a, b in zip(E, e)]
        ws = re.findall("[a-z]{2,}", w.lower()); eng += len(ws); hit = [h + sum(k in y.lower() for k in ws) for h, y in zip(hit, (p, m))]
        if len(ex) < 14 and p != m: ex.append((w, p, m))
    P(n, f"錯誤率 原本 {E[0] / T:.1%} 口音模型 {E[1] / T:.1%}", f"英文聽對 {hit}/{eng}", f"平均 {ts / len(L):.2f}s（聲音 {d / len(L):.1f}s）", ex)
os._exit(0)
