"""手動執行：成語提示有沒有用；「영」這類字、翻不出來的名字會變成什麼。idiom.py gemma2|hymt3|hymt"""
import glob, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import glossary, idioms, llm, models
from app.config import Config
W = sys.argv[1]; P = lambda *a: print("ZK", W, *a, flush=True)
os.environ["LLAMA_SERVER"] = srv = glob.glob("/tmp/l/**/llama-server", recursive=True)[0]; os.environ["LD_LIBRARY_PATH"] = os.path.dirname(srv)
d = models.group_dir(W); d.mkdir(parents=True, exist_ok=True); r, f = models.GROUPS[W]
subprocess.run(["curl", "-fsSL", "-o", str(d / f[0]), models.urls(r, f[0])[0]], check=True); (d / "ok").write_text("1")
c = Config(); c.update(mt=W, lang="ko"); t = llm.LlmTranslator(c, lambda m: P(m)); t.ensure()
while not t.ok and not t.failed: time.sleep(.3)
A = """그건 식은 죽 먹기지
쟤는 진짜 눈치가 없어
호랑이도 제 말 하면 온다더니 왔네
걔 입이 가벼우니까 말하지 마
이거 완전 일석이조네
또 뒤통수 맞았어
소 잃고 외양간 고치냐
발등에 불 떨어졌어 빨리 와
고래 싸움에 새우 등 터지네
김칫국부터 마시지 마
원숭이도 나무에서 떨어진다잖아
우리 길드 완전 산 넘어 산이다
간 보지 말고 그냥 들어가
그거 물 건너갔어 포기해
괜히 나만 독박 썼네""".splitlines()
B = """영 별로인데
영이 안 나와
영 하나 더 붙여
영의 숫자가 이상해
영영이한테 말해
영 안 되겠다 그냥 가자
영재가 했대
영혼석 몇 개 있어?
영웅 등급 떴어
화면에 비친 거 봤어?
영상 봤어?
뽀로리 방금 죽었어
깜찍이가 보스 막타 쳤어
또리한테 물어봐
쪼꼬님 어디 계세요?
두부찌개님이랑 같이 가""".splitlines()
T = glossary.parse(glossary.GAME_KO); real = idioms.hits
from app import names
for n, h in (("沒提示", lambda *a: []), ("有提示", real)):
    idioms.hits = h; P(n, *[f"\nZK    {x} ⇒ {t.translate(x, 'ko', T)}" for x in A])
P("字", *[f"\nZK    {x} ⇒ {t._ask(t._content(x, False, 'ko', names.with_names(x, 'ko', T)), 30)!r} → {t.translate(x, 'ko', names.with_names(x, 'ko', T))}" for x in B])
c["target"] = "ko"; P("中韓", *[f"\nZK    {x} ⇒ {t.translate_ko(x, __import__('app.zhko', fromlist=['x']).terms(''))}" for x in ("說曹操曹操到", "你這是對牛彈琴", "他就是三分鐘熱度", "這個小菜一碟啦", "不要扯後腿")])
os._exit(0)
