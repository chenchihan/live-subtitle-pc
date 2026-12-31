"""手動執行：選「韓文」時，整句中文／英文能不能認出來，會不會把韓文誤認。每種長度各量"""
import collections, io, os, re, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import models
sh = lambda c: subprocess.run(c, shell=True, check=True); H = "https://huggingface.co/"
Path("/tmp/sv").mkdir(exist_ok=True); repo, fs = models.GROUPS["asr"]
for f in fs: sh(f"curl -fsSL -o /tmp/sv/{f} {models.urls(repo, f)[0]}")
mk = lambda l: so.OfflineRecognizer.from_sense_voice(model="/tmp/sv/model.int8.onnx", tokens="/tmp/sv/tokens.txt", num_threads=2, use_itn=True, language=l)
A, K = mk(""), mk("ko"); TAG = re.compile(r"<\|[^|]*\|>")
def dec(r, x):
    s = r.create_stream(); s.accept_waveform(16000, x); r.decode_stream(s); return TAG.sub("", s.result.text).strip(), s.result.lang
HG, KN = re.compile("[가-힣]"), re.compile("[ぁ-んァ-ヶ]")
for l in ("ko_kr", "cmn_hans_cn", "en_us"):
    p = subprocess.Popen(f"curl -fsSL {H}datasets/google/fleurs/resolve/main/data/{l}/audio/test.tar.gz", shell=True, stdout=subprocess.PIPE); C = []
    with tarfile.open(fileobj=p.stdout, mode="r|gz") as z:
        for m in z:
            if m.isfile():
                C.append(sf.read(io.BytesIO(z.extractfile(m).read()), dtype="float32")[0])
                if len(C) >= 150: break
    p.kill()
    for sec in (1, 1.5, 2, 3, 4, 6):
        n = out = 0; tags = collections.Counter(); ex = []; ko = 0; tt = 0
        for i, x in enumerate(C):
            b = np.flatnonzero(np.abs(x) > .02); st = b[0] if len(b) else 0
            y = x[st:st + int(sec * 16000)]
            if len(y) < sec * 15000 or np.sqrt((y ** 2).mean()) < .005: continue
            t0 = time.time(); a, tag = dec(A, y); tt += time.time() - t0; k, _ = dec(K, y); n += 1; tags[tag] += 1
            hit = bool(a) and not HG.search(a) and not KN.search(a) and tag in ("<|zh|>", "<|en|>", "<|yue|>"); out += hit; ko += bool(HG.search(k))
            if hit == (l == "ko_kr") or i % 40 == 0: ex.append(f"\nZK      自動 {tag} {a} ｜韓文 {k}")
        print("ZK", l, f"{sec}s", f"{n} 句 自動判成中英 {100 * out / max(n, 1):.1f}% 韓文模式出韓文字 {100 * ko / max(n, 1):.1f}%", dict(tags), f"{tt / max(n, 1):.3f}s", *ex[:9], flush=True)
