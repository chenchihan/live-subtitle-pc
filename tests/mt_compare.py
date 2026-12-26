"""手動執行（mt-compare.yml）：量 Hy-MT2 每句的延遲，比較提示順序、執行緒、量化格式"""
import glob
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, llm, s2t  # noqa: E402

S = ["지금 보스 앞에 적 길드 애들 와 있어요.", "그거 먹으면 안 돼, 분배해야 돼.", "야 뒤에 막피 온다 조심해.", "우리 언제 모여요? 열 시에 모이면 되나?",
     "이번 주 공성전 참여하실 분 손 들어주세요.", "아까 그 템 얼마에 팔렸어?", "명중이 딸려서 하나도 안 맞아.", "보스 피 십 퍼 남았어, 막타 조심.",
     "거기 통제 중이라서 들어가면 죽어.", "강화하다가 터졌어. 망했다.", "아니 그게 아니라 내가 먼저 때렸다니까.", "딜이 안 나와서 못 잡겠다, 다음에 하자.",
     "오늘 저녁 여덟 시에 보스 젠이에요.", "누가 먼저 맞았는지 모르겠어.", "다 죽었어, 부활하고 다시 모여.", "저쪽에서 사람들 많이 오는데요."]
T = glossary.parse(glossary.GAME_KO)
HEAD = "将以下韩国网络游戏玩家的语音聊天翻译为中文，说话口语化，注意只需要输出翻译后的结果，不要额外解释。"


def new(t):
    h = glossary.hits(T, t)
    ref = ("参考下面的翻译：\n" + "\n".join(f"{a} 翻译成 {b}" for a, b in h) + "\n\n") if h else ""
    return HEAD + "\n\n" + ref + t


def ask(content, port=8099):
    body = json.dumps({"messages": [{"role": "user", "content": content}], "temperature": 0, "repeat_penalty": 1.05,
                       "max_tokens": 160, "stream": True, "cache_prompt": True}).encode()
    t0 = time.time()
    first, out = None, ""
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", body, {"Content-Type": "application/json"})) as r:
        for ln in r:
            if ln.startswith(b"data: {"):
                d = json.loads(ln[6:])["choices"]
                c = d[0]["delta"].get("content") if d else None
                if c:
                    first = first or time.time() - t0
                    out += c
    return first or 0, time.time() - t0, s2t.convert(out.strip())


srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]
os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
res = {}
for q in ("Q4_K_M", "Q4_0"):
    f = f"/tmp/{q}.gguf"
    subprocess.run(["curl", "-fsSL", "-o", f, f"https://huggingface.co/unsloth/Hy-MT2-1.8B-GGUF/resolve/main/Hy-MT2-1.8B-{q}.gguf"], check=True)
    for th in (2, 4):
        p = subprocess.Popen([srv, "-m", f, "-t", str(th), "-c", "2048", "-np", "1", "--jinja", "--port", "8099"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(90):
            try:
                urllib.request.urlopen("http://127.0.0.1:8099/health")
                break
            except Exception:
                time.sleep(1)
        for name, fn in (("舊提示", lambda t: llm.prompt(t, "ko", T)), ("新提示", new)):
            ask(fn(S[0]))
            r = [ask(fn(t)) for t in S]
            res[q, name] = r
            print(f"TIME {q} {th}緒 {name}: 第一個字 {statistics.mean(x[0] for x in r):.2f}s 整句 {statistics.mean(x[1] for x in r):.2f}s 最慢 {max(x[1] for x in r):.2f}s", flush=True)
        p.kill()
        p.wait()
for i, t in enumerate(S):
    print("KO", t)
    for k, r in res.items():
        print("  ", *k, r[i][2])
