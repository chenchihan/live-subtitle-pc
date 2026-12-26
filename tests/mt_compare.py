"""比較翻譯模型：現在的 NLLB 與 llama.cpp 上的 Hy-MT 系列（mt-compare.yml 手動執行）"""
import glob
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, s2t  # noqa: E402
from app.translate import Translator  # noqa: E402

S = ["지금 보스 앞에 적 길드 애들 와 있어요.", "힐러님 저 좀 살려주세요.", "아 진짜 짜증나네, 또 튕겼어.", "그거 먹으면 안 돼, 분배해야 돼.",
     "야 뒤에 막피 온다 조심해.", "우리 언제 모여요? 열 시에 모이면 되나?", "나 밥 먹고 올게, 잠깐만.", "이번 주 공성전 참여하실 분 손 들어주세요.",
     "아까 그 템 얼마에 팔렸어?", "명중이 딸려서 하나도 안 맞아.", "보스 피 십 퍼 남았어, 막타 조심.", "너 지금 어디야? 빨리 텔 타고 와.",
     "거기 통제 중이라서 들어가면 죽어.", "강화하다가 터졌어. 망했다.", "형 마이크 소리 너무 작아요.", "오케이 렛츠고, 다 같이 들어갑시다.",
     "아니 그게 아니라 내가 먼저 때렸다니까.", "다음 젠 몇 시라고 했지?", "수고하셨습니다. 내일 봬요.", "딜이 안 나와서 못 잡겠다, 다음에 하자."]
T = glossary.parse(glossary.GAME_KO)
RES = {}
nl = Translator()
nl.load(threads=4)
S += ["오늘 저녁 여덟 시에 보스 젠이에요.", "마이크 켜져 있어요, 꺼주세요.", "어제 왜 안 왔어요?", "저 먼저 가볼게요, 다들 고생하셨어요.", "잠깐만요, 물약 좀 사고 올게요.",
      "누가 먼저 맞았는지 모르겠어.", "이거 진짜 말이 안 된다.", "다 죽었어, 부활하고 다시 모여.", "저쪽에서 사람들 많이 오는데요.", "괜찮아요, 신경 쓰지 마세요."]


def run(text, src, tgt, beam=4, rp=1.1, lp=1.0):
    from app.translate import pieces, tidy
    masked, codes = glossary.mask(text, T) if src == "kor_Hang" else (text, [])
    ps = pieces(masked, "ko" if src == "kor_Hang" else "en")
    b = [[src] + nl._sp.encode(p, out_type=str) + ["</s>"] for p, _ in ps]
    r = nl._tr.translate_batch(b, target_prefix=[[tgt]] * len(b), beam_size=beam, max_decoding_length=160,
                               repetition_penalty=rp, length_penalty=lp, disable_unk=True)
    outs = [nl._sp.decode(x.hypotheses[0][1:]) for x in r]
    return outs, codes


def pivot(text):
    en, codes = run(text, "kor_Hang", "eng_Latn")
    en = " ".join(en)
    zh, _ = run(en, "eng_Latn", "zho_Hans")
    zh = s2t.convert("，".join(zh))
    return en, glossary.unmask(zh, codes) or "x " + zh


def direct(text, **k):
    zh, codes = run(text, "kor_Hang", "zho_Hans", **k)
    zh = s2t.convert(" ".join(zh))
    return glossary.unmask(zh, codes) or "x " + zh


for t in S:
    print("KO", t)
    print("   目前  ", nl.translate(t, "ko", T))
    print("   beam8 ", direct(t, beam=8))
    print("   rp1   ", direct(t, rp=1.0, lp=1.2))
    en, zh = pivot(t)
    print("   經英文", zh, " <<", en)
