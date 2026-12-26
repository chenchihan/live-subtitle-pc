"""手動執行：日文辨識、日翻中候選模型比較（準確度與速度，都用 2 條執行緒，和遊戲模式一樣）"""
import collections, glob, io, json, os, random, re, subprocess, sys, tarfile, time, unicodedata, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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
random.seed(2); C = random.sample(C, 250)
A = [l.split()[0] for l in os.popen("gh release view asr-models -R k2-fsa/sherpa-onnx --json assets --jq '.assets[]|.name+\" \"+(.size|tostring)'").read().splitlines() if re.search(r"ja|reazon", l, re.I)]
print("JA 可用", A, flush=True)
one = lambda d, p: (sorted(glob.glob(f"{d}/{p}")) or [None])[0]
R = {}
for a in ["sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"] + [x for x in A if "ja-reazonspeech" in x][:1]:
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

sh("curl -fsSL -o /tmp/vad.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx")
rng = np.random.default_rng(0)


def split(x):
    """和程式一樣的斷句"""
    c = so.VadModelConfig(); v = c.silero_vad; v.model = "/tmp/vad.onnx"; v.threshold = .35; v.min_silence_duration = .25; v.min_speech_duration = .12; v.max_speech_duration = 6.0; v.window_size = 512; c.sample_rate = 16000
    d = so.VoiceActivityDetector(c, buffer_size_in_seconds=60); out = []
    x = np.concatenate([x, np.zeros(16000, np.float32)])
    for i in range(0, len(x) - 511, 512): d.accept_waveform(x[i:i + 512])
    d.flush()
    while not d.empty(): out.append(np.array(d.front.samples, dtype=np.float32)); d.pop()
    return out


def dec(r, y, pad):
    z = np.zeros(int(pad * 16000), np.float32); y = np.concatenate([z, y, z])
    if len(y) < 16000: y = np.concatenate([y, np.zeros(16000 - len(y), np.float32)])
    s = r.create_stream(); s.accept_waveform(16000, y); r.decode_stream(s); return re.sub(r"<\|.*?\|>", "", s.result.text)


for cond in ("乾淨", "吵雜10dB"):
    D = [((x if cond == "乾淨" else (x + rng.standard_normal(len(x)) * np.sqrt((x ** 2).mean() / 10)).astype("float32")), w) for x, w in C]
    G = [(split(x), w) for x, w in D]
    ln = [len(y) / 16000 for a, _ in G for y in a]
    print("JA 斷句", cond, len(ln), "段，長度中位數", np.median(ln), "短於1.5秒", sum(q < 1.5 for q in ln))
    for name, r in R.items():
        for pad in (0, .25, .5):
            e = t = em = 0; c0 = time.time(); ex = []
            for a, w in G:
                p = [dec(r, y, pad) for y in a]; em += sum(not q.strip() for q in p); o = "".join(p)
                e += ed(N(w), N(o)); t += len(N(w)); ex.append(p)
            print(f"JA 實際斷句 {name} {cond} 補靜音{pad} 字錯誤率 {e / t:.1%} 空白段 {em} 時間 {time.time() - c0:.0f}s", ex[:3] if pad == 0.25 and cond == "乾淨" else "", flush=True)
