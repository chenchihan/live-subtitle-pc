"""手動執行：告訴模型「原文是聽寫、可能有同音錯字」有沒有用；正常句子會不會變差。mishear.py gemma|gemma2。句子都是自己編的"""
import glob, os, re, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, llm, models, talk
from app.config import Config
W = sys.argv[1]; P = lambda *a: print("ZK", W, *a, flush=True)
code = (Path(__file__).parent / "talk_bench.py").read_text(encoding="utf-8"); ns = {}
exec("import re, collections\n" + code[code.index("def chrf"):code.index("T = glossary")], ns); chrf = ns["chrf"]
raw = re.search(r'D = \[l\.strip\(\)\.splitlines\(\) for l in """(.*?)"""', (Path(__file__).parent / "context.py").read_text(encoding="utf-8"), re.S)[1]
D = [[tuple(x.split("|")) for x in d.strip().splitlines()] for d in raw.split("~\n")]
os.environ["LLAMA_SERVER"] = srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
d = models.group_dir(W); d.mkdir(parents=True, exist_ok=True); r, f = models.GROUPS[W]
subprocess.run(["curl", "-fsSL", "-o", str(d / f[0]), models.urls(r, f[0])[0]], check=True); (d / "ok").write_text("1")
# 前文（可空）｜聽錯的句子｜真正講的｜翻譯裡要出現（任一個）
M = """잠깐만 형|장식 좀 갔다 올게요|화장실|廁所,洗手間
다들 어디야|지합 장소가 어디예요|집합|集合
보스 언제 떠|곧 뜰 것 같은데 빨리 지합해|집합|集合
오늘 춥다|결울이라 그렇지 뭐|겨울|冬
밥 먹었어?|아니 이제 라면 끄리려고|끓이|泡麵,拉麵
마이크 소리 이상해|잠깐만 헤드섹 바꿔 볼게|헤드셋|耳機
언제 끝나|일월 중순부터 플려|풀려|解,回暖,好轉
몇 시에 자?|나 내일 출긍해야 돼서 일찍 자야 돼|출근|上班
형 어제 뭐 했어요|친구 만나서 수를 많이 마셨어|술|酒
뭐 먹을래|치긴 시켜 먹자|치킨|炸雞
컴퓨터 왜 그래|갑자기 팅겨서 다시 접송했어|접속|連,登,上線
왜 말이 없어|미안 천화 왔었어|전화|電話
저 사람 누구야|우리 길드 색로 들어온 사람|새로|新
이거 어떻게 잡아|탱거가 앞에서 버티고 힐로가 뒤에서 봐주면 돼|탱커|坦
날씨 어때|밖에 눈이 엉청 와|엄청|雪
어디 가?|편이점 가서 담배 사 올게|편의점|便利商店,超商
피곤해 보인다|어제 잠을 못 짰어|잤어|睡
아이템 뭐 나왔어|깔 하나 나왔는데 별로야|칼|刀,劍
너 어디 사냥해|나 그냥 자동 사냥 둘려 놨어|돌려|自動,掛
지금 뭐 해|샤와하고 올게 십 분만|샤워|洗澡""".splitlines()
M = [x.split("|") for x in M]; R0 = talk.RULE; S0 = list(talk.SHOTS); T = glossary.parse(glossary.GAME_KO)
A = "原文是機器聽寫的，常有同音、音近的錯字：先照上文和常理猜出他真正講的話再翻，不要照錯字硬翻；猜不出來才照字面。"
S1 = S0 + [("렉 걸려서 컴터 다시 껐다 킬게", "好卡，我電腦重開一下"), ("어 다녀와 물 좀 마시고 이쓸게", "好，去吧，我先喝個水")]
S2 = S0[:-1] + [("나 하장실 좀", "我去一下廁所"), ("어 갔다 와 우리 먼저 채널 온기고 있을게", "好，去吧，我們先換頻道")] + S0[-1:]
for name, rule, shots in (("原本", R0, S0), ("說明", R0 + A, S0), ("範例", R0, S2), ("說明＋範例", R0 + A, S2), ("說明＋範例2", R0 + A, S1)):
    talk.RULE, talk.SHOTS = rule, shots
    c = Config(); c.update(mt=W, lang="ko"); t = llm.LlmTranslator(c, lambda m: P("通知", m)); t.ensure()
    while not t.ok and not t.failed: time.sleep(.3)
    t.speed = 9; ok = 0; ex = []; tt = []
    for ctx, a, right, want in M:
        t1 = time.time(); o = t.translate(a, "ko", T, None, [(ctx, t.translate(ctx, "ko", T) or "")]) or ""; tt.append(time.time() - t1)
        h = any(w in o for w in want.split(",")); ok += h; ex.append(f"\nZK    {'○' if h else '×'} {a} （{right}）⇒ {o}")
    s = []; bad = []
    for dlg in D:
        past = []
        for a, b in dlg:
            o = t.translate(a, "ko", T, None, past[-3:]) or ""; past.append((a, o)); s.append(chrf(o, b)); bad.append(o)
    P(name, f"聽錯猜對 {ok}/{len(M)}  正常句 {sum(s) / len(s):.3f}  平均 {sum(tt) / len(tt) / 2:.2f}s", *ex, "\nZK    正常", " / ".join(bad[:60]))
    t.stop(); time.sleep(1)
os._exit(0)
