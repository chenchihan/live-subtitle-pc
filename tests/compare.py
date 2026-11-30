"""比較翻譯品質：zho_Hant 直出 vs zho_Hans＋簡轉繁，600M vs 1.3B"""
import sys
from pathlib import Path

import ctranslate2
import sentencepiece as spm

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import s2t  # noqa
from app.translate import NLLB, pieces, tidy  # noqa

TESTS = [("The tribal chieftain called for the boy and presented him with 50 pieces of gold.", "en"),
         ("How are you doing today? I can't believe we finally made it.", "en"),
         ("If you don't bring a lunch box, you have to buy bread at the school store for 50 yen.", "en"),
         ("うちの中学は弁当制で持っていきない場合は、50円の学校販売のパンを買う。", "ja"),
         ("今日はとても楽しかったです。また会いましょう。", "ja"),
         ("조금만 생각을 하면서 살면 훨씬 편할 거야.", "ko"),
         ("Thanks for watching, don't forget to like and subscribe!", "en")]

for d in sys.argv[1:]:
    if not Path(d, "model.bin").exists():
        continue
    sp = spm.SentencePieceProcessor(model_file=str(Path(d, "sentencepiece.bpe.model")))
    tr = ctranslate2.Translator(d, device="cpu", compute_type="int8", intra_threads=4)
    for tgt in ("zho_Hant", "zho_Hans"):
        print(f"===== {Path(d).name} {tgt}")
        for text, lang in TESTS:
            ps = pieces(text, lang)
            b = [[NLLB[lang]] + sp.encode(p, out_type=str) + ["</s>"] for p, _ in ps]
            r = tr.translate_batch(b, target_prefix=[[tgt]] * len(b), beam_size=4, max_decoding_length=160,
                                   repetition_penalty=1.1)
            zh = "，".join(tidy(sp.decode(x.hypotheses[0][1:])) for x in r)
            print(f"{lang}: {s2t.convert(zh)}")
