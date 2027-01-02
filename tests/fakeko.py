"""手動執行：選「韓文」時，短的中文有多少會變成假韓文；哪種檢查擋得住、又不會誤擋真韓文"""
import glob, io, json, os, re, subprocess, sys, tarfile, time, urllib.request, uuid, collections
from pathlib import Path
import numpy as np, soundfile as sf, pyarrow.parquet as pq, sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); from app import models
from app.ear import agree
H = "https://huggingface.co/"; P = lambda *a: print("ZK", *a, flush=True); rng = np.random.default_rng(0)
def dl(u, p):
    if not os.path.exists(p): Path(p).parent.mkdir(parents=True, exist_ok=True); subprocess.run(["curl", "-fsSL", "-o", p, u], check=True)
    return p
def audio(b):
    x, sr = sf.read(io.BytesIO(b), dtype="float32")
    if x.ndim > 1: x = x.mean(1)
    return x if sr == 16000 else np.interp(np.arange(0, len(x), sr / 16000), np.arange(len(x)), x).astype("float32")
def hard(x):
    x = np.interp(np.arange(0, len(x), 1.18), np.arange(len(x)), x); n = np.convolve(rng.normal(0, 1, len(x)), np.ones(6) / 6, "same")
    return np.convolve(x + n / (n.std() + 1e-9) * x.std() * .18, [.25, .5, .25], "same").astype("float32")
Z, K = [], []
tx = {}
with tarfile.open(dl(f"{H}datasets/adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample/resolve/main/test/test-000000.tar", "/tmp/tt.tar")) as z:
    for q in z:
        if q.isfile() and q.name.endswith("mp3") and len(Z) < 160: Z.append(audio(z.extractfile(q).read()))
t = pq.read_table(dl(f"{H}datasets/newmes/open-asr-leaderboard-korean/resolve/main/gigaspeechbench_ko/ko_test-00004-of-00005.parquet", "/tmp/ko.parquet"))
for i in range(0, t.num_rows, max(1, t.num_rows // 160)): K.append(audio(t.slice(i, 1).to_pylist()[0]["audio"]["bytes"]))
r, fs = models.GROUPS["asr"]; [dl(models.urls(r, f)[0], f"/tmp/sv/{f}") for f in fs]
def sv(l):
    k = so.OfflineRecognizer.from_sense_voice(model="/tmp/sv/model.int8.onnx", tokens="/tmp/sv/tokens.txt", num_threads=2, use_itn=True, language=l)
    def f(x): s = k.create_stream(); s.accept_waveform(16000, x); k.decode_stream(s); return re.sub(r"<\|[^|]*\|>", "", s.result.text).strip(), s.result.lang
    return f
ko, au = sv("ko"), sv("")
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
def serve(g, port):
    repo, (m, v) = models.GROUPS[g]; a, b = (dl(f"{H}{repo}/resolve/main/{x}", f"/tmp/g/{x}") for x in (m, v))
    subprocess.Popen([srv, "-m", a, "--mmproj", b, "-t", "2", "-c", "1024", "-np", "1", "--jinja", "-cram", "0", "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        try: urllib.request.urlopen(f"http://localhost:{port}/health", timeout=2); return
        except OSError: time.sleep(1)
serve("ear", 8098); serve("eartw", 8099)
def ask(x, port, lang=None):
    b = io.BytesIO(); sf.write(b, x, 16000, format="WAV", subtype="PCM_16"); u = uuid.uuid4().hex; F = lambda k, w: f'--{u}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{w}\r\n'.encode()
    d = (F("language", lang) if lang else b"") + F("temperature", "0") + F("response_format", "json") + f'--{u}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + b.getvalue() + f"\r\n--{u}--\r\n".encode()
    try: return json.load(urllib.request.urlopen(urllib.request.Request(f"http://localhost:{port}/v1/audio/transcriptions", d, {"Content-Type": "multipart/form-data; boundary=" + u}), timeout=60))["text"].strip()
    except Exception as e: return "ERR" + repr(e)[:80]
HG, HAN, KN = re.compile("[가-힣]"), re.compile("[\u4e00-\u9fff]"), re.compile("[ぁ-んァ-ヶ]")
def scr(s): return "ko" if HG.search(s) else "ja" if KN.search(s) else "zh" if HAN.search(s) else "en" if re.search("[A-Za-z]", s) else "-"
halluc = collections.Counter()
for name, C in (("中文", Z), ("韓文", K)):
    for noisy in (0, 1):
        for sec in (.8, 1.2, 1.7, 2.5, 3.5):
            n = fake = 0; T = collections.Counter(); ex = []
            for x in C:
                if len(x) < (sec + .5) * 16000: continue
                i = int(rng.integers(0, len(x) - int(sec * 16000))); y = x[i:i + int(sec * 16000)]
                if np.sqrt((y ** 2).mean()) < .01: continue
                if noisy: y = hard(y)
                y = np.concatenate([np.zeros(2400, "float32"), y, np.zeros(3200, "float32")]); n += 1
                a, _ = ko(y)
                if not HG.search(a): T["第一次就不是韓文"] += 1; continue
                fake += 1; b, tag = au(y); q = ask(y, 8099); m = ask(y, 8098, "ko"); sb, sq = scr(b), scr(q); hz = len(HAN.findall(b))
                T["自動=" + sb] += 1; T["Qwen=" + sq] += 1
                T["自動中2字"] += sb == "zh" and hz >= 2; T["自動中3字"] += sb == "zh" and hz >= 3
                T["兩個都說中"] += sb == "zh" and sq == "zh"; T["自動非韓且Qwen中"] += sb != "ko" and sq == "zh"; T["自動非韓且Qwen非韓"] += sb != "ko" and sq != "ko"
                T["第一次就混中文"] += bool(HAN.search(a)); T["nano採用"] += agree(m, a)
                if agree(m, a) and name == "中文": halluc[m] += 1
                if len(ex) < 7: ex.append(f"\nZK      {a} ｜自動 {b} ｜Qwen {q} ｜nano {m}")
            P(name, "加噪" if noisy else "乾淨", sec, f"{n}句 韓文字 {fake}", dict(T), *ex)
P("nano 對中文編的韓文", halluc.most_common(15)); os._exit(0)
