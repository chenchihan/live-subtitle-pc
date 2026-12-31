"""手動執行：比較新的翻譯模型在口語對話的表現。newmt.py <HF 專案> <檔名樣式>；每種提示寫法都量"""
import glob, json, os, re, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, s2t, talk, zhko
REPO, PAT = sys.argv[1], sys.argv[2]; HY = "Hy-MT" in REPO; TAG = REPO.split("/")[1].replace("-GGUF", "")
P = lambda *a: print("ZK", TAG, *a, flush=True); here = Path(__file__).parent
code = (here / "talk_bench.py").read_text(encoding="utf-8"); ns = {}
exec("import re, collections\n" + code[code.index('JA = """'):code.index("T = glossary")], ns); JA, EN, chrf = ns["JA"], ns["EN"], ns["chrf"]
raw = re.search(r'D = \[l\.strip\(\)\.splitlines\(\) for l in """(.*?)"""', (here / "context.py").read_text(encoding="utf-8"), re.S)[1]
D = [[tuple(x.split("|")) for x in d.strip().splitlines()] for d in raw.split("~\n")]
fs = [x["rfilename"] for x in json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{REPO}"))["siblings"]]
P("檔案", [f for f in fs if f.endswith(".gguf")]); f = next(f for f in fs if re.search(PAT, f) and "mmproj" not in f)
subprocess.run(["curl", "-fsSL", "-o", "/tmp/m.gguf", f"https://huggingface.co/{REPO}/resolve/main/{f}"], check=True)
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
p = subprocess.Popen([srv, "-m", "/tmp/m.gguf", "-t", "4", "-c", "4096", "-np", "1", "--jinja", "-cram", "0", "-lm", "none", "--swa-full", "--port", "8099"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(300):
    try: urllib.request.urlopen("http://localhost:8099/health", timeout=2); break
    except OSError: time.sleep(1)
def ask(m):
    b = {"messages": m, "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 160, "cache_prompt": True}
    if not HY: b.update(stop=["\n"], chat_template_kwargs={"enable_thinking": False})
    r = urllib.request.Request("http://localhost:8099/v1/chat/completions", json.dumps(b).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=300))["choices"][0]["message"]["content"].strip()
T = glossary.parse(glossary.GAME_KO); Z = zhko.terms("")
def msgs(style, a, lang, past, ko):
    found = zhko.hits(Z, a) if ko else glossary.hits(T, a) if lang == "ko" else []
    if style == "範例": return talk.messages(a, past, found, "", ko)
    to = "韩语" if ko else "繁体中文"
    ref = "参考下面的翻译：\n" + "\n".join(f"{x} 翻译成 {y}" for x, y in found) + "\n\n" if found else ""
    tone = "，用朋友聊天的口语" if "口語" in style else ""
    bg = "【背景信息】\n游戏玩家朋友之间的语音聊天。前面的对话：\n" + "\n".join(f"{x} → {y}" for x, y in past) + "\n\n" if "背景" in style and past else ""
    if bg: c = bg + ref + f"请结合背景信息将以下文本翻译为{to}{tone}，注意只需要输出翻译后的结果，不要额外解释。\n\n【待翻译文本】\n{a}"
    else: c = ref + f"将以下文本翻译为{to}{tone}，注意只需要输出翻译后的结果，不要额外解释：\n\n{a}"
    return [{"role": "user", "content": c}]
flip = lambda ds: [[(b, a) for a, b in d] for d in ds]
for style in (["範例", "直接", "背景", "背景口語"] if HY else ["範例"]):
    for name, lang, ds, ko in (("韓中", "ko", D, 0), ("日中", "ja", JA, 0), ("英中", "en", EN, 0), ("中韓", "zh", flip(D), 1)):
        s, tt, ex = [], [], []
        for d in ds:
            past = []
            for a, b in d:
                t = time.time(); o = ask(msgs(style, a, lang, past[-3:], ko)); tt.append(time.time() - t)
                o = talk.tidy(" ".join(o.split()), a); o = o if ko else s2t.convert(o)
                past.append((a, o)); s.append(chrf(o, b)); ex.append(f"\nZK    {a} ｜{b} ⇒ {o}")
        P(style, name, f"{sum(s) / len(s):.3f} 平均 {sum(tt) / len(tt):.2f}s", *ex)
P("記憶體", [l.strip() for l in open(f"/proc/{p.pid}/status") if l.startswith("VmRSS")]); os._exit(0)
