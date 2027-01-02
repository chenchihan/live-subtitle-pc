"""手動執行：旁邊小聲的碎語會不會混進字幕；正常大小聲不同的兩個人會不會被誤刪（走完整的辨識流程）"""
import difflib, io, json, os, random, re, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, pyarrow.parquet as pq
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import models, asr
from app.config import Config
P = lambda *a: print("ZK", *a, flush=True); rng = np.random.default_rng(3); random.seed(3)
r, fs = models.GROUPS["asr"]; d = models.group_dir("asr"); d.mkdir(parents=True, exist_ok=True)
for f in fs: subprocess.run(["curl", "-fsSL", "-o", str(d / f), models.urls(r, f)[0]], check=True)
Z = []
for l in json.load(urllib.request.urlopen("https://huggingface.co/api/datasets/kresnik/zeroth_korean/parquet/default/test"))[:1]:
    subprocess.run(["curl", "-fsSL", "-o", "/tmp/z.parquet", l], check=True)
    for q in pq.read_table("/tmp/z.parquet").to_pylist():
        x = sf.read(io.BytesIO(q["audio"]["bytes"]), dtype="float32")[0]; i = np.where(np.abs(x) > np.abs(x).max() * .03)[0]; x = x[i[0]:i[-1]]
        Z.append((q["speaker_id"], q["text"], x / np.sqrt((x ** 2).mean()) * .06))
sp = sorted({s for s, *_ in Z}); random.shuffle(Z); A = [z for z in Z if z[0] == sp[0]]; B = [z for z in Z if z[0] != sp[0]]
P("主要", len(A), "其他", len(B))
n = lambda t: "".join(c for c in t if c.isalnum())
def run(y, near, mode="stable"):
    c = Config(); c.update(lang="ko", target="zh", video=True, near=near, live_mode=mode, split_spk=True, use_gpu=False); out = []
    k = asr.Recognizer(c, lambda *a: None, lambda t, l, s, at: out.append(t), lambda t: "失敗" in t and (P("  ", t), os._exit(1))); k._load_hq = lambda: None; k._load_ear = lambda: None; k.start()
    for i in range(0, len(y), 1600):
        while k.q.qsize() > 15 or sum(map(len, list(k._segs))) > 5 * 16000: time.sleep(.02)
        k.feed(y[i:i + 1600])
    while k.q.qsize() or k._segs or k._busy: time.sleep(.1)
    time.sleep(4); k.stop(); return out
def scene(how, db):
    """how：接在後面／插在中間／重疊／輪流"""
    p, ma, mb = [], "", ""; g = 10 ** (db / 20)
    for i in range(12):
        _, t, x = A[i % len(A)]; _, u, y = B[i]; y = y[:16000 * 3] if how != "輪流" else y
        gap = np.zeros(int(16000 * rng.uniform(.5, .9)), "float32"); ma += n(t); mb += n(u) if how == "輪流" else ""
        if how in ("接在後面", "輪流"): p += [x, gap[:3200] if how == "接在後面" else gap, y * g, gap]
        elif how == "重疊": x = x.copy(); k = min(len(x), len(y)); x[:k] += y[:k] * g; p += [x, gap]
        elif how == "先碎語": p += [y * g, gap, x, gap]
        else: p += [x, gap]
    return (np.concatenate(p + [np.zeros(24000, "float32")]) + rng.normal(0, .0003, sum(map(len, p)) + 24000)).astype("float32"), ma, mb
def score(o, ref):
    h = n("".join(o)); m = sum(b.size for b in difflib.SequenceMatcher(None, ref, h, autojunk=False).get_matching_blocks() if b.size > 1); return f"對 {100 * m / len(ref):.0f}% 多出 {100 * (len(h) - m) / len(ref):.0f}% {len(o)}句"
for how, dbs in (("只有主要", (0,)), ("接在後面", (-24, -18, -14, -10)), ("先碎語", (-18,)), ("重疊", (-18, -12)), ("輪流", (-4, -8, -11))):
    for db in dbs:
        y, a, b = scene(how, db)
        for nr in (False, True):
            o = run(y, nr); P(how, db, "新" if nr else "舊", score(o, a) if how != "輪流" else ("主 " + score(o, a) + "；另一人 " + score(o, b) + "；合計字數 %.0f%%" % (100 * len(n("".join(o))) / len(a + b))))
y, a, _ = scene("只有主要", 0); P("整場很小聲", score(run(y * .03, True), a)); k = len(y) // 2; z = y.copy(); z[k:] *= .05; P("中途整個變小聲", score(run(z, False), a), "→", score(run(z, True), a))
os._exit(0)
