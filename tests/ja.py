"""手動執行：真人日文錄音（FLEURS）比較語言設定；日文對話比較模型直翻與加上詞庫、常用句後"""
import io, random, re, subprocess, sys, tarfile, unicodedata, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf, sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary as g, models, names as n, numfix as f, phrases as p, translate
H = "https://huggingface.co/"
d = models.group_dir("mt"); d.mkdir(parents=True, exist_ok=True)
for x in ("model.bin", "config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model"):
    subprocess.run(["curl", "-fsSL", "-o", str(d / x), f"{H}JustFrederik/nllb-200-distilled-600M-ct2-int8/resolve/main/{x}"], check=True)
tr = translate.Translator(); tr.load(4)
T = g.parse(g.GAME_KO)
for t in """お疲れ様でした。また明日。|よろしくお願いします。|大丈夫です。|マジで？やばい！|ナイス、助かった！|ボスは7時に湧きます。|ボス湧いたよ、早く来て。|ギルドのみんなで8時からレイドやろう。|タンクがヘイト取って、ヒーラーは後ろ。|7時の方向から敵が来てる。|3時に集合して。|レアドロップ出た！|サーバーが重くてラグい。|田中さん、今どこにいますか？|ブロギのリスポーンまであと3分です。|課金しないと勝てないよ。|ちょっと待って、トイレ行ってくる。|それ、俺が拾ったやつだよ。|明日はメンテだからログインできない。|味方が全滅したから一回戻ろう。""".split("|"):
    x = f.fix(t, "ja"); terms = n.with_names(x, "ja", T)
    new = f.whole(x, "ja") or n.single(x, "ja", terms) or p.whole(x, "ja") or p.splice(x, lambda q: tr.translate(q, "ja", terms), "ja")
    print("JA MT", t, "| 原本", tr.translate(t, "ja", ()), "| 現在", new, flush=True)
ref = {}
for l in urllib.request.urlopen(H + "datasets/google/fleurs/resolve/main/data/ja_jp/test.tsv").read().decode().splitlines():
    c = l.split("\t"); ref[c[1]] = c[2]
subprocess.run(["curl", "-fsSL", "-o", "/tmp/a.tgz", H + "datasets/google/fleurs/resolve/main/data/ja_jp/audio/test.tar.gz"], check=True)
C = []
with tarfile.open("/tmp/a.tgz") as z:
    for m in z:
        k = m.name.split("/")[-1]
        if k in ref:
            C.append((sf.read(io.BytesIO(z.extractfile(m).read()), dtype="float32")[0], ref[k]))
random.seed(2); C = random.sample(C, min(200, len(C)))
M = "/tmp/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/"
N = lambda t: re.sub(r"[^\w]|_|ー", "", unicodedata.normalize("NFKC", t)).lower()


def ed(a, b):
    r = list(range(len(b) + 1))
    for i, q in enumerate(a, 1):
        o, r[0] = r[0], i
        for j, c in enumerate(b, 1):
            o, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, o + (q != c))
    return r[-1]


for l in ("auto", "ja", "ko"):
    R = so.OfflineRecognizer.from_sense_voice(model=M + "model.int8.onnx", tokens=M + "tokens.txt", num_threads=4, use_itn=True, language="" if l == "auto" else l)
    for cut in (0, 1.6, 0.9):
        e = t_ = 0; tag = {}; lang = {}; bad = []
        for x, t in C:
            for st in ((None,) if not cut else (1.0, 3.0)):
                y = x if st is None else x[int(st * 16000):int((st + cut) * 16000)]
                if len(y) < 8000: continue
                s = R.create_stream(); s.accept_waveform(16000, y); R.decode_stream(s)
                o = re.sub(r"<\|.*?\|>", "", s.result.text).strip()
                k = translate.lang_of(s.result.lang, o, l); lang[k] = lang.get(k, 0) + 1
                if k != "ja" and len(bad) < 8: bad.append(o)
                if not cut: e += ed(N(t), N(o)); t_ += len(N(t))
        print("JA ASR", l, cut or "整句", f"字錯誤率 {e / t_:.1%}" if t_ else "", "判定語言", lang, bad, flush=True)
