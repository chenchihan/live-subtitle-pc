"""手動執行（mt-compare.yml）：找出翻譯結果裡的冷僻字，比較不同修法"""
import glob, json, os, random, subprocess, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, llm, phrases, s2t, translate  # noqa: E402
import ctranslate2  # noqa: E402
import sentencepiece as spm  # noqa: E402

HF = "https://huggingface.co/"
S = [x for x in __import__("ast").literal_eval(next(l for l in open("tests/_lat.txt", encoding="utf-8").read().split("HEAD")[:1]).split("S = ")[1].split("\nT = ")[0])]
fl = urllib.request.urlopen(HF + "datasets/google/fleurs/resolve/main/data/ko_kr/test.tsv").read().decode()
seen = list(dict.fromkeys(l.split("\t")[2] for l in fl.splitlines()))[:60]
random.seed(1)


def noisy(t):  # 模擬聽錯：掉字、換字、切斷
    cs = [c for x in S for c in x if "가" <= c <= "힣"]
    return "".join(c if c == " " or random.random() > .15 else random.choice(["", random.choice(cs)]) for c in t).strip()


short = [" ".join(x.split()[i:i + 3]) for x in S + seen[:30] for i in range(0, len(x.split()) - 1, 3)][:90]
C = {"正常": S + seen, "聽錯": [noisy(x) for x in S * 3 + seen], "短句": short}


def common(c):
    if not "\u4e00" <= c <= "\u9fff":
        return c.isascii() or c in "，。！？、；：「」『』（）《》…—·～“”‘’％" or c.isdigit()
    if c in "欸啥唄":
        return True
    try:
        return 0xA4 <= c.encode("big5")[0] <= 0xC6
    except UnicodeEncodeError:
        return False


d = "/tmp/nllb"
os.makedirs(d, exist_ok=True)
from app import models  # noqa: E402
repo, files = models.GROUPS["mt"][:2] if hasattr(models, "GROUPS") else (None, None)
repo = repo or "JustFrederik/nllb-200-distilled-600M-ct2-int8"
for f in ("model.bin", "config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model"):
    subprocess.run(["curl", "-fsSL", "-o", f"{d}/{f}", f"{HF}{repo}/resolve/main/{f}"], check=True)
sp = spm.SentencePieceProcessor(model_file=d + "/sentencepiece.bpe.model")
tr = ctranslate2.Translator(d, device="cpu", compute_type="int8", intra_threads=4)
voc = [l.rstrip("\n") for l in open(d + "/shared_vocabulary.txt", encoding="utf-8")]
bad = [v for v in voc if v and not v.startswith("<") and "_" not in v and any(not common(c) for c in s2t.convert(v.replace("▁", "")))]
print("BAD", len(voc), len(bad), "其中漢字", sum(any("\u4e00" <= c <= "\u9fff" for c in v) for v in bad), flush=True)
hanbad = [v for v in bad if any("\u4e00" <= c <= "\u9fff" for c in v)]
print("BADHAN", " ".join(hanbad[:200]))


def run(texts, **k):
    out = []
    for t in texts:
        ps = translate.pieces(t, "ko")
        if not ps:
            out.append("")
            continue
        r = tr.translate_batch([["kor_Hang"] + sp.encode(p, out_type=str) + ["</s>"] for p, _ in ps], target_prefix=[["zho_Hans"]] * len(ps),
                               beam_size=4, max_decoding_length=160, repetition_penalty=1.1, **k)
        out.append(s2t.convert("，".join(translate.tidy(sp.decode(x.hypotheses[0][1:])) for x in r)))
    return out


W = {"更早（會有⁇）": {}, "目前": {"disable_unk": True}, "擋漢字": {"disable_unk": True, "suppress_sequences": [[v] for v in hanbad]},
     "全擋": {"disable_unk": True, "suppress_sequences": [[v] for v in bad]}}
for cn, texts in C.items():
    res = {}
    for w, k in W.items():
        t0 = time.time()
        res[w] = run(texts, **k)
        n = [(t, o) for t, o in zip(texts, res[w]) if any(not common(c) for c in o)]
        print("SUM", cn, w, f"{len(n)}/{len(texts)} 句有冷僻字", "".join(dict.fromkeys(c for _, o in n for c in o if not common(c))), f"{(time.time() - t0) / len(texts):.2f}s/句", flush=True)
    for i, t in enumerate(texts):
        if any(not common(c) for c in res["目前"][i]) or (cn != "正常" and i < 14):
            print("EX", cn, t)
            for w in W:
                print("EX    ", w, res[w][i])
srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]
f = "/tmp/m.gguf"
subprocess.run(["curl", "-fsSL", "-o", f, HF + "unsloth/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf"], check=True)
T = glossary.parse(glossary.GAME_KO)
p = subprocess.Popen([srv, "-m", f, "-t", "4", "-c", "2048", "-np", "1", "--jinja", "--port", "8099"], env={**os.environ, "LD_LIBRARY_PATH": os.path.dirname(srv)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(90):
    try:
        urllib.request.urlopen("http://127.0.0.1:8099/health")
        break
    except Exception:
        time.sleep(1)
for cn, texts in C.items():
    n = 0
    for i, t in enumerate(texts):
        b = json.dumps({"messages": [{"role": "user", "content": llm.prompt(t, "ko", T)}], "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 160, "cache_prompt": True}).encode()
        o = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099/v1/chat/completions", b, {"Content-Type": "application/json"})))["choices"][0]["message"]["content"]
        o = llm.clean(s2t.convert(" ".join(o.split())), [b for _, b in T]) or ""
        x = [c for c in o if not common(c)]
        n += bool(x)
        if x or (cn != "正常" and i < 14):
            print("HY", cn, t, "→", o, x)
    print("SUM", cn, "Hy-MT2", f"{n}/{len(texts)} 句有冷僻字", flush=True)
p.kill()
