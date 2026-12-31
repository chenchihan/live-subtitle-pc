"""手動執行：同一台機器上比速度：Gemma 4 加上「先猜後驗」(MTP) 有沒有比較快、答案是否一樣；Hy-MT2 和 Hy-MT3 差多少"""
import glob, json, os, re, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, talk
P = lambda *a: print("ZK", *a, flush=True)
raw = re.search(r'D = \[l\.strip\(\)\.splitlines\(\) for l in """(.*?)"""', (Path(__file__).parent / "context.py").read_text(encoding="utf-8"), re.S)[1]
D = [[x.split("|")[0] for x in d.strip().splitlines()] for d in raw.split("~\n")][:8]
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
h = subprocess.run([srv, "--help"], capture_output=True, text=True); h = (h.stdout + h.stderr).splitlines()
for i, l in enumerate(h):
    if re.search("spec-|draft|-md", l): P("說明", l)
def get(r, f):
    p = f"/tmp/{f}"; subprocess.run(["curl", "-fsSL", "-o", p, f"https://huggingface.co/{r}/resolve/main/{f}"], check=True); P(f, os.path.getsize(p) >> 20, "MB"); return p
T = glossary.parse(glossary.GAME_KO)
def bench(name, model, extra, hy=False, plain=False):
    log = open("/tmp/log.txt", "w")
    p = subprocess.Popen([srv, "-m", model, "-t", "4", "-c", "4096", "-np", "1", "--jinja", "-cram", "0", "-lm", "none", "--swa-full", "--device", "none", *extra, "--port", "8099"], stdout=log, stderr=log)
    for _ in range(200):
        if p.poll() is not None: P(name, "起不來", *["\nZK   " + l.strip()[:200] for l in open("/tmp/log.txt").readlines()[-6:]]); return
        try: urllib.request.urlopen("http://localhost:8099/health", timeout=2); break
        except OSError: time.sleep(1)
    out, tt = [], []
    for d in [D[0][:1]] + D:
        past = []
        for a in d:
            m = [{"role": "user", "content": "将以下文本翻译为中文，注意只需要输出翻译后的结果，不要额外解释：\n\n" + a}] if plain else talk.messages(a, past[-3:], glossary.hits(T, a))
            b = {"messages": m, "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 160, "cache_prompt": True, **({} if hy else {"stop": ["\n"], "chat_template_kwargs": {"enable_thinking": False}})}
            t = time.time(); r = json.load(urllib.request.urlopen(urllib.request.Request("http://localhost:8099/v1/chat/completions", json.dumps(b).encode(), {"Content-Type": "application/json"}), timeout=300))
            tt.append(time.time() - t); o = r["choices"][0]["message"]["content"].strip(); out.append(o); past.append((a, o)); tm = r.get("timings", {})
    tt = tt[1:]; rss = [l.split()[1] for l in open(f"/proc/{p.pid}/status") if l.startswith("VmRSS")]
    P(name, f"平均 {sum(tt) / len(tt):.2f}s 最慢 {max(tt):.2f}s 記憶體 {int(rss[0]) >> 10}MB", {k: v for k, v in tm.items() if "draft" in k})
    p.kill(); p.wait(); return out
for g in ("E4B", "E2B"):
    r = f"ggml-org/gemma-4-{g}-it-GGUF"; m, d = get(r, f"gemma-4-{g}-it-Q4_0.gguf"), get(r, f"mtp-gemma-4-{g}-it-Q4_0.gguf"); base = bench(g, m, [])
    for ex in (["--spec-type", "draft-mtp", "-md", d], ["--spec-type", "draft-mtp", "-md", d, "--spec-draft-n-max", "2"], ["--spec-type", "draft-mtp", "-md", d, "--spec-draft-n-max", "4"]):
        o = bench(g + " " + " ".join(x for x in ex if x != d), m, ex)
        if o and base: P("  相同", sum(a == b for a, b in zip(base, o)), "/", len(base))
a, b = get("tencent/Hy-MT2-1.8B-GGUF", "Hy-MT2-1.8B-Q4_K_M.gguf"), get("tencent/Hy-MT3-1.8B-GGUF", "Hy-MT3-1.8B-Q4_K_M.gguf")
for n, m in (("Hy2", a), ("Hy3", b)):
    bench(n + " 直接", m, [], True, True); bench(n + " 範例", m, [], True)
os._exit(0)
