"""手動執行：用真人韓文語音（zeroth_korean，有說話者編號）校正認聲線的門檻"""
import threading, io, itertools, random, subprocess, sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import turns  # noqa: E402
import json, urllib.request, pyarrow.parquet as pq, soundfile as sf  # noqa: E402
u = json.load(urllib.request.urlopen("https://huggingface.co/api/datasets/kresnik/zeroth_korean/parquet/default/test"))
D = {}
for i, l in enumerate(u):
    subprocess.run(["curl", "-fsSL", "-o", f"/tmp/z{i}.parquet", l], check=True)
    t = pq.read_table(f"/tmp/z{i}.parquet").to_pylist()
    for r in t:
        D.setdefault(r["speaker_id"], []).append(r["audio"]["bytes"])
print("VO 說話者", {k: len(v) for k, v in D.items()}, flush=True)
V = turns.Voices()
random.seed(3)
clips = []
t0 = time.time(); n = 0
for s, L in D.items():
    for b in random.sample(L, min(24, len(L))):
        x, sr = sf.read(io.BytesIO(b), dtype="float32")
        x = x[int(sr * .3):]
        for d in (.8, 1.5, 2.2, 3.0):
            k = random.randrange(0, max(1, len(x) - int(d * sr)))
            c = x[k:k + int(d * sr)]
            if len(c) >= d * sr * .95:
                clips.append((s, d, c, V.vec(c))); n += 1
print(f"VO {n} 段，每段 {(time.time() - t0) / n * 1000:.0f}ms")
for d in (.8, 1.5, 2.2, 3.0):
    c = [x for x in clips if x[1] == d]
    a = [float(p[3] @ q[3]) for p, q in itertools.combinations(c, 2) if p[0] == q[0]]
    b = [float(p[3] @ q[3]) for p, q in itertools.combinations(c, 2) if p[0] != q[0]]
    print(f"VO {d}s 同一人 {np.percentile(a, [5, 25, 50])} 不同人 {np.percentile(b, [50, 95, 99])}")
spk = list(D)
for same, new, mn in itertools.product((.42, .46, .5, .54, .58), (.3, .36, .42, .46, .5), (1.2, 2.0)):
    if new > same:
        continue
    ok = wrong = white = extra = tot = 0
    for trial in range(40):
        rr = random.Random(trial)
        who = rr.sample(spk, min(4, len(spk)))
        pool = [x for x in clips if x[0] in who]
        seq = rr.sample(pool, min(60, len(pool)))
        v = turns.Voices.__new__(turns.Voices)
        v.same, v.new, v.min_new, v.people, v.n, v.ex, v.lock = same, new, mn, [], 0, None, threading.Lock()
        out = [(s, v(c, v=e)) for s, d, c, e in seq]
        m = {}
        for s in who:  # 每個人最常拿到的顏色
            h = [k for q, k in out if q == s and k is not None]
            m[s] = max(set(h), key=h.count) if h else None
        tot += len(out)
        for s, k in out:
            if k is None: white += 1
            elif k == m[s] and list(m.values()).count(k) == 1: ok += 1
            else: wrong += 1
        extra += len(v.people) - len(who)
    print(f"VO {ok / tot - 2 * wrong / tot:.3f} same {same} new {new} 最短 {mn}: 對 {ok / tot:.1%} 錯 {wrong / tot:.1%} 白 {white / tot:.1%} 多出 {extra / 40:.1f} 人")
