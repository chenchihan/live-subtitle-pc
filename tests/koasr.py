"""手動執行：韓文聽寫模型比較（真實錄音 GigaSpeechBench ko＋Common Voice）。koasr.py <名稱>"""
import glob, io, json, os, re, subprocess, sys, time, unicodedata, urllib.request, uuid
from pathlib import Path
import numpy as np, soundfile as sf, pyarrow.parquet as pq
W = sys.argv[1]; H = "https://huggingface.co/"; P = lambda *a: print("ZK", W, *a, flush=True)
def dl(u, p):
    if not os.path.exists(p): Path(p).parent.mkdir(parents=True, exist_ok=True); subprocess.run(["curl", "-fsSL", "-o", p, u], check=True)
    return p
S = []
for f, n in (("gigaspeechbench_ko/ko_test-00004-of-00005.parquet", 260), ("mcv_ko/ko_test.parquet", 90)):
    t = pq.read_table(dl(f"{H}datasets/newmes/open-asr-leaderboard-korean/resolve/main/{f}", "/tmp/" + f.replace("/", "_"))); c = t.column_names
    if W in ("sv", "nano"): P(f, t.num_rows, c)
    k = next(x for x in c if x in ("text", "sentence", "transcription", "norm_text")); got = 0
    for i in range(0, t.num_rows, max(1, t.num_rows // 1200)):
        r = t.slice(i, 1).to_pylist()[0]; x, sr = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32")
        if x.ndim > 1: x = x.mean(1)
        if sr != 16000: x = np.interp(np.arange(0, len(x), sr / 16000), np.arange(len(x)), x).astype("float32")
        d = len(x) / 16000
        if .6 <= d <= 9 and re.search("[가-힣]", r[k]): S.append((f[:4], x, r[k], d)); got += 1
        if got >= n: break
def norm(t): return re.sub(r"[\W_]", "", unicodedata.normalize("NFC", t).lower())
def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1): o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]
G = {"qwen17": ("ggml-org/Qwen3-ASR-1.7B-GGUF", "Qwen3-ASR-1.7B-Q8_0.gguf"), "qwen06": ("ggml-org/Qwen3-ASR-0.6B-GGUF", "Qwen3-ASR-0.6B-Q8_0.gguf"),
     "qwen17ko": ("Hamster/Qwen3-ASR-1.7B-ko-GGUF", "Qwen3-ASR-1.7B-ko-Q8_0.gguf"), "cohere": ("ggml-org/cohere-transcribe-2.0-GGUF", "cohere-transcribe-2.0-Q8_0.gguf"),
     "nano": ("ggml-org/cohere-transcribe-2.0-nano-GGUF", "cohere-transcribe-2.0-nano-Q8_0.gguf"), "gemma": ("ggml-org/gemma-4-E4B-it-GGUF", "gemma-4-E4B-it-Q4_0.gguf")}
if W in G:
    repo, f = G[W]; mm = "mmproj-" + f.replace("Q4_0", "Q8_0")
    m, v = (dl(f"{H}{repo}/resolve/main/{x}", f"/tmp/g/{x}") for x in (f, mm))
    srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
    log = open("/tmp/log.txt", "w"); p = subprocess.Popen([srv, "-m", m, "--mmproj", v, "-t", "4", "-c", "4096", "-np", "1", "--jinja", "-cram", "0", "--port", "8099"], stdout=log, stderr=log)
    for _ in range(200):
        if p.poll() is not None: P("起不來", *["\nZK   " + l[:200].rstrip() for l in open("/tmp/log.txt").readlines()[-12:]]); sys.exit()
        try: urllib.request.urlopen("http://localhost:8099/health", timeout=2); break
        except OSError: time.sleep(1)
    def asr(x):
        b = io.BytesIO(); sf.write(b, x, 16000, format="WAV", subtype="PCM_16"); b = b.getvalue()
        if W == "gemma":
            import base64
            d = {"messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": base64.b64encode(b).decode(), "format": "wav"}}, {"type": "text", "text": "Transcribe the following speech segment in Korean into Korean text. Only output the transcription, with no newlines."}]}], "temperature": 0, "max_tokens": 120, "chat_template_kwargs": {"enable_thinking": False}}
            r = urllib.request.Request("http://localhost:8099/v1/chat/completions", json.dumps(d).encode(), {"Content-Type": "application/json"})
            return json.load(urllib.request.urlopen(r, timeout=120))["choices"][0]["message"]["content"]
        u = uuid.uuid4().hex; F = lambda k, w: f'--{u}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{w}\r\n'.encode()
        d = F("language", "ko") + F("temperature", "0") + F("response_format", "json") + f'--{u}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + b + f"\r\n--{u}--\r\n".encode()
        r = urllib.request.Request("http://localhost:8099/v1/audio/transcriptions", d, {"Content-Type": "multipart/form-data; boundary=" + u})
        return json.load(urllib.request.urlopen(r, timeout=120))["text"]
else:
    import sherpa_onnx as so
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); from app import models
    if W == "sv":
        r, fs = models.GROUPS["asr"]; [dl(models.urls(r, f)[0], f"/tmp/sv/{f}") for f in fs]
        R = so.OfflineRecognizer.from_sense_voice(model="/tmp/sv/model.int8.onnx", tokens="/tmp/sv/tokens.txt", num_threads=4, use_itn=True, language="ko")
    elif W == "qwensh":
        r, fs = models.GROUPS["qwen"]; [dl(models.urls(r, f)[0], f"/tmp/q/{f}") for f in fs]
        R = so.OfflineRecognizer.from_qwen3_asr(conv_frontend="/tmp/q/conv_frontend.onnx", encoder="/tmp/q/encoder.int8.onnx", decoder="/tmp/q/decoder.int8.onnx", tokenizer="/tmp/q/tokenizer", num_threads=4)
    def asr(x):
        s = R.create_stream(); s.accept_waveform(16000, x); R.decode_stream(s); return re.sub(r"<\|[^|]*\|>", "", s.result.text)
asr(S[0][1]); E, L, T, ex = {}, {}, [], []; bad = 0
for src, x, ref, d in S:
    t0 = time.time()
    try: h = asr(x)
    except Exception as e:
        bad += 1; h = ""
        if bad < 3: P("錯", repr(e)[:200], getattr(e, "read", lambda: b"")()[:300])
    T.append(time.time() - t0); a, b = norm(h), norm(ref); e = min(ed(a, b), len(b) * 2)
    for k in (src, "2秒內" if d < 2 else "2-4秒" if d < 4 else "4秒上"): E[k] = E.get(k, 0) + e; L[k] = L.get(k, 0) + len(b)
    if len(ex) < 14 and src == "giga": ex.append(f"\nZK    {d:.1f}s {ref} ⇒ {h.strip()}")
P("錯字率", {k: f"{100 * E[k] / L[k]:.1f}% ({L[k]}字)" for k in E}, f"平均 {np.mean(T):.2f}s 句數 {len(S)} 失敗 {bad}", *ex); os._exit(0)
