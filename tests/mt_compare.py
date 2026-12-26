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
t0 = time.time()
RES["NLLB"] = [nl.translate(s, "ko", T) for s in S]
TM = {"NLLB": (time.time() - t0) / len(S)}

P0 = "将以下文本翻译为中文，注意只需要输出翻译后的结果，不要额外解释：\n\n{}"
def prompt(s, i, style):
    h = glossary.hits(T, s)
    out = ""
    if style >= 1:
        ctx = S[max(0, i - 2):i]
        out += "以下是韩国网络游戏玩家的语音聊天，说话口语化。\n"
    if h:
        out += "参考下面的翻译：\n" + "\n".join(f"{a} 翻译成 {b}" for a, b in h) + "\n\n"
    if style == 2:
        return out + "将以下文本翻译为繁体中文（台湾口语），注意只需要输出翻译后的结果，不要额外解释：\n\n" + s
    return out + P0.format(s)

srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]
os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
for name, url in [("HY1.5-Q4", "tencent/HY-MT1.5-1.8B-GGUF/resolve/main/HY-MT1.5-1.8B-Q4_K_M.gguf"),
                  ("Hy2-Q4", "unsloth/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf"),
                  ("Hy2-Q4t", "tencent/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-Q4_K_M.gguf")]:
    f = f"/tmp/{name}.gguf"
    if subprocess.run(["curl", "-fsSL", "-o", f, "https://huggingface.co/" + url]).returncode:
        print("下載失敗", url)
        continue
    for th in (4, 2):
        p = subprocess.Popen([srv, "-m", f, "-t", str(th), "-c", "2048", "--port", "8099", "-np", "1", "--jinja"], stdout=subprocess.DEVNULL, stderr=open("/tmp/err", "w"))
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:8099/health"); break
            except Exception:
                time.sleep(1)
        for style in ((0, 1, 2) if th == 4 else (1,)):
            out = []
            t0 = time.time()
            for i, s in enumerate(S):
                b = json.dumps({"messages": [{"role": "user", "content": prompt(s, i, style)}], "temperature": 0, "repeat_penalty": 1.05, "max_tokens": 120}).encode()
                try:
                    r = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8099/v1/chat/completions", b, {"Content-Type": "application/json"}), timeout=60))
                    out.append(s2t.convert(r["choices"][0]["message"]["content"].strip().replace("\n", " / ")))
                except Exception as e:
                    out.append(repr(e))
            k = f"{name}/t{th}/s{style}"
            RES[k], TM[k] = out, (time.time() - t0) / len(S)
        print("RSS", name, [l for l in open(f"/proc/{p.pid}/status") if l.startswith("VmRSS")])
        p.kill(); p.wait()
for k, v in TM.items():
    print(f"TIME {k} {v:.2f}s/句")
for i, s in enumerate(S):
    print("KO", s)
    for k in RES:
        if "/t2" not in k:
            print(f"   {k:14s} {RES[k][i]}")
