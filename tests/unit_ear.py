"""重聽：對得上才採用、太慢或亂編就用原本的、沒有顯示卡不啟動"""
import json, os, stat, sys, tempfile, time
from pathlib import Path
os.environ["LOCALAPPDATA"] = T = tempfile.mkdtemp(); sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
F = Path(T) / "srv"; S = Path(T) / "say.json"
F.write_text(f"#!{sys.executable}\n" + r'''
import json, sys, time, http.server
a = sys.argv; P = lambda: json.load(open(%r))
if "--list-devices" in a: print("Available devices:"); [print("  " + x) for x in P()["dev"]]; sys.exit()
assert a[a.index("--device") + 1] in ("Vulkan0", "none")
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s, *x): pass
    def do_GET(s): s.send_response(200); s.end_headers()
    def do_POST(s):
        b = s.rfile.read(int(s.headers["Content-Length"])); assert b"RIFF" in b and b'name="language"' in b and s.headers["Authorization"]; p = P(); time.sleep(p["sleep"])
        s.send_response(200); s.end_headers(); s.wfile.write(json.dumps({"text": p["say"]}).encode())
http.server.HTTPServer(("127.0.0.1", int(a[a.index("--port") + 1])), H).serve_forever()
''' % str(S)); F.chmod(F.stat().st_mode | stat.S_IEXEC); os.environ["LLAMA_SERVER"] = str(F)
import numpy as np
from app import gpu, models
from app.config import Config
from app.ear import Ear, agree
GPU = "Vulkan0: NVIDIA GeForce GTX 1660 Ti (6144 MiB, {} MiB free)"
say = lambda t="", sleep=0, dev=(GPU.format(3000),): S.write_text(json.dumps(dict(say=t, sleep=sleep, dev=list(dev))))
c = Config(); c.update(lang="ko", target="zh"); say(); gpu.probe()
os.cpu_count = lambda: 4; assert not models.use_ear_tw(c); os.cpu_count = lambda: 16; models.memory_gb = lambda: 16
assert models.extras(c)[-2:] == ["ear", "eartw"]; xx = Config(); xx.update({**c, "lang": "ja"}); assert "eartw" not in models.extras(xx)
assert models.use_ear(c) and "ear" in models.extras(c) and not Ear.wanted(c)          # 還沒下載
d = models.group_dir("ear"); d.mkdir(parents=True); (d / "ok").write_text("1"); assert Ear.wanted(c)
for k, v in (("lang", "zh"), ("target", "ko"), ("use_gpu", False), ("video", False)): x = Config(); x.update({**c, k: v}); assert not Ear.wanted(x), k
def up(cfg=c):
    e = Ear(cfg); e.start(); t = time.time()
    while not e.ok and not e.stopped and time.time() - t < 8: time.sleep(.05)
    return e
x = np.zeros(32000, dtype=np.float32); e = up(); assert e.ok
say("화장실 좀 갔다 올게요."); assert e.again(x, "장식 좀 갔다 올게요") == "화장실 좀 갔다 올게요."
assert e.again(x[:8000], "응.") == "응." and e.again(x, "hello there") == "hello there" and e.again(x, "我们走吧") == "我们走吧"   # 太短、英文、中文：不重聽
say("시청해 주셔서 감사합니다 구독과 좋아요 부탁드립니다"); assert e.again(x, "어 그래") == "어 그래"      # 差太多：雜音編成的話
say(""); assert e.again(x, "가자 빨리") == "가자 빨리" and e.again(x, "뭐.") == ""
say("가자 빨리", 3); [e.again(x, "가자 빨리") for _ in range(6)]; assert not e.ok and e.stopped; e.stop()    # 一直太慢：關掉
say(dev=[GPU.format(600)]); e = up(); assert not e.ok; e.stop()                                             # 顯示記憶體不夠
e = Ear(c, llm_gpu=lambda: False); say(dev=[GPU.format(5000)]); e.start(); time.sleep(1); assert e.stopped and not e.proc   # 翻譯沒擠進顯示卡：重聽不搶
say(dev=[]); gpu.probe(); assert not models.use_ear(c)
assert agree("ボスが来た", "ボスがきた") and not agree("보스 왔다", "ボスが来た")
# 中文重聽：顯示記憶體夠就用顯示卡，不夠用 CPU；韓文不碰
d = models.group_dir("eartw"); d.mkdir(parents=True); (d / "ok").write_text("1")
for free, on in ((3000, True), (600, False)):
    say(dev=[GPU.format(free)]); e = Ear(c, group="eartw"); e.start(); t0 = time.time()
    while not e.ok and not e.stopped and time.time() - t0 < 8: time.sleep(.05)
    assert e.ok and e.gpu == on; say("我每次上班都要四十分鐘"); assert e.again(x, "我每次上班到40分钟") == "我每次上班都要四十分鐘" and e.again(x, "가자 빨리") == "가자 빨리"; e.stop()
# 選韓文時整句講中文：改用自動偵測的結果
from types import SimpleNamespace as NS
from app.asr import Recognizer
def rec(text, lang="<|zh|>"):
    r = Recognizer(c, None, None, None)
    r.auto = NS(create_stream=lambda: NS(accept_waveform=lambda *a: None, result=NS(text=text, lang=lang)), decode_stream=lambda s: None); return r
long, short = np.zeros(48000, dtype=np.float32), np.zeros(20000, dtype=np.float32)
assert rec("那应该是网络问题呀。")._chinese(long, "那应该 왕 络问题야.") == "那应该是网络问题呀。" and rec("先去我们这边。")._chinese(short, "그 사 先 가 是 우리.") == "先去我们这边。"
assert rec("那应该是网络问题呀。")._chinese(short, "나 이거 왕인데") is None and rec("화장실 갔다 올게", "<|ko|>")._chinese(long, "장식 갔다 올게") is None
assert rec("嗯。")._chinese(long, "응.") is None and rec("ボスが来た", "<|ja|>")._chinese(long, "보스 왔다") is None and rec("好的。")._chinese(short, "계段。") == "好的。"
r = Recognizer(c, None, None, None); assert r._chinese(long, "那应该") is None
print("OK 重聽"); os._exit(0)
