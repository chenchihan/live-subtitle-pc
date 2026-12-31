"""顯示卡優先、太慢才換：用假的翻譯引擎，不需要模型也不需要顯示卡"""
import json, os, stat, sys, tempfile, time
from pathlib import Path
os.environ["LOCALAPPDATA"] = T = tempfile.mkdtemp(); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
fake = Path(T) / "llama-server"; plan = Path(T) / "plan.json"
fake.write_text(f"#!{sys.executable}\n" + r'''
import json, sys, time, http.server
P = json.load(open(%r)); a = sys.argv
if "--list-devices" in a:
    print("Available devices:"); [print("  " + x) for x in P["dev"] or ["(none)"]]; sys.exit()
kind = a[a.index("-m") + 1].split("/")[-1].split(".")[0]; dev = a[a.index("--device") + 1]
do = P["do"].get(kind + "/" + dev, P["do"].get(dev, 0))
open(P["log"], "a").write(kind + "/" + dev + "\n")
if do == "crash": sys.exit(3)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s, *x): pass
    def do_GET(s): s.send_response(200); s.end_headers()
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"])); s.send_response(200); s.end_headers()
        if do != "bad": time.sleep(do)
        t = "is) translation" if do == "bad" else "明天幾點開始我會晚到"
        s.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n").encode())
http.server.HTTPServer(("127.0.0.1", int(a[a.index("--port") + 1])), H).serve_forever()
''' % str(plan))
fake.chmod(fake.stat().st_mode | stat.S_IEXEC); os.environ["LLAMA_SERVER"] = str(fake)
from app import gpu, llm, models
from app.config import DEFAULTS
D = lambda n, tot=6144, free=5600, i=0: f"Vulkan{i}: {n} ({tot} MiB, {free} MiB free)"
name = lambda *x: (gpu.parse("\n".join(x)) or {}).get("name")
for n in ("NVIDIA GeForce GTX 1660 Ti with Max-Q Design", "AMD Radeon RX 6600M", "AMD Radeon RX Vega 56", "Intel(R) Arc(TM) A770 Graphics", "Intel(R) Arc(TM) B580 Graphics"):
    assert name(D(n)) == n, n
for n in ("Intel(R) UHD Graphics 630", "Intel(R) Iris(R) Xe Graphics", "Intel(R) Arc(TM) Graphics", "AMD Radeon(TM) Graphics", "AMD Radeon 780M Graphics", "AMD Radeon(TM) Vega 8 Graphics",
          "AMD Radeon RX Vega 10 Graphics", "Microsoft Basic Render Driver", "llvmpipe (LLVM 22.1.2, 256 bits)"):
    assert name(D(n, 16000, 15000)) is None, n
NV = "NVIDIA GeForce GTX 1660 Ti"
assert gpu.parse(D("AMD Radeon(TM) Graphics", 16000, 15000) + "\n" + D(NV, i=1))["dev"] == "Vulkan1" and gpu.parse("Available devices:\n  (none)") is None

have, ram = set(), [16]
models.ready = lambda k: k in have
models.memory_gb = lambda: ram[0]
root = Path(T) / "m"; models.group_dir = lambda k: root / k
models.GROUPS = {**models.GROUPS, **{k: ("", [k + ".gguf"]) for k in models.LLM}}
class Cfg(dict):
    def set(self, k, v): self[k] = v
def cfg(**k): return Cfg({**DEFAULTS, "mt_speed": {}, **k})
log = Path(T) / "log"; notes = []
def run(dev, do, c, tr=None):
    """啟動到好為止，回傳（用的模型, 顯示卡, 依序試過的）"""
    plan.write_text(json.dumps(dict(dev=dev, do=do, log=str(log)))); log.write_text("")
    tr = tr or llm.LlmTranslator(c, notes.append); tr.ensure(); t0 = time.time()
    while not (tr.ok or tr.failed) and time.time() - t0 < 40: time.sleep(.05)
    time.sleep(.1)
    return tr, tr.kind if tr.ok else None, tr.gpu["name"] if tr.gpu else None, log.read_text().split()

have.update(set(models.LLM) - {"hymt"})
tr, k, g, tried = run([D(NV)], {}, cfg()); assert (k, g, tried) == ("gemma", NV, ["gemma/Vulkan0"]), tried   # 有顯示卡：最好的模型＋顯示卡
assert models.pick_llm(tr.cfg) == "gemma"
gpu._seen[0] = {**gpu.seen(), "free": 700}; tr.ensure(); assert tr.ok and tr.kind == "gemma"   # 自己佔掉的顯示記憶體不能當成不夠
tr.ensure(); assert tr.ok; tr.stop()                                                                          # 不會自己換來換去
tr, k, g, tried = run([D(NV, 12288, 11000)], {}, cfg()); assert tried == ["gemmax/Vulkan0"] and models.pick_llm(tr.cfg) == "gemmax"; tr.stop()
tr, k, g, tried = run([D(NV, 12288, 11000)], {"gemmax/Vulkan0": 2}, cfg()); assert (k, g) == ("gemma", NV); tr.stop()
have.discard("hymt3"); have.add("hymt"); tr, k, g, tried = run([], {}, cfg(video=False)); assert tried == ["hymt/none"]; have.discard("hymt"); have.add("hymt3"); tr.stop()  # 新的還沒下載：舊的先頂著
tr, k, g, tried = run([D(NV, 4096, 2200)], {}, cfg()); assert (k, g) == ("gemma2", NV); tr.stop()               # 放不下大的：小模型＋顯示卡
tr, k, g, tried = run([D(NV, 6144, 500)], {}, cfg()); assert (k, g) == ("gemma2", None); tr.stop()              # 顯示記憶體被遊戲吃滿：CPU
tr, k, g, tried = run([], {}, cfg()); assert (k, g, tried) == ("gemma2", None, ["gemma2/none"]); assert models.pick_llm(tr.cfg) == "gemma2"; tr.stop()
tr, k, g, tried = run([D(NV)], {}, cfg(use_gpu=False)); assert tried == ["gemma2/none"]; tr.stop()
tr, k, g, tried = run([D(NV)], {}, cfg(video=False)); assert tried == ["hymt3/none"]; tr.stop()                  # 遊戲模式：不碰顯示卡
for bad in ("crash", "bad"):                                                                                  # 驅動壞掉、翻出亂字：自動改 CPU
    tr, k, g, tried = run([D(NV)], {"Vulkan0": bad}, cfg()); assert (k, g) == ("gemma2", None) and tried == ["gemma/Vulkan0", "gemma2/Vulkan0", "gemma2/none"], tried
    tr.ensure(); assert tr.ok; tr.stop()
c = cfg(); tr, k, g, tried = run([D(NV)], {"gemma/Vulkan0": 1.5}, c); assert (k, g, tried) == ("gemma2", NV, ["gemma/Vulkan0", "gemma2/Vulkan0"]), tried  # 太慢：換小的
assert models.pick_llm(c) == "gemma2"; tr.ensure(); assert tr.ok; tr.stop()
tr, k, g, tried = run([D(NV)], {"gemma/Vulkan0": 1.5}, c); assert tried == ["gemma2/Vulkan0"]; tr.stop()         # 下次開程式直接用量好的
c["mt_speed"] = {k: [s, d - 8] for k, (s, d) in c["mt_speed"].items()}; assert models.pick_llm(c) == "gemma"   # 一週後再試
c = cfg(); tr, k, g, tried = run([], {"gemma2/none": 1.4, "gemma/none": 2, "hymt3/none": 1.7}, c); assert (k, tried[-1]) == ("gemma2", "gemma2/none") and len(tried) == 4, tried  # 全部都慢：用最快的
tr.ensure(); time.sleep(.2); assert tr.ok; tr.stop()
c = cfg(mt="gemma"); tr, k, g, tried = run([D(NV)], {"Vulkan0": 1.5}, c); assert (k, g, tried) == ("gemma", NV, ["gemma/Vulkan0"]); tr.stop()  # 自己指定的：照指定
c = cfg(mt="gemma"); tr, k, g, tried = run([D(NV, 6144, 2500)], {}, c); assert (k, g) == ("gemma2", NV), tried; tr.stop()   # 指定的放不進顯示卡：用放得進去的，不要掉到 CPU
c = cfg(mt="gemma"); tr, k, g, tried = run([D(NV, 6144, 900)], {}, c); assert (k, g) == ("gemma", None), tried; tr.stop()
# 用到一半變慢（遊戲吃滿顯示卡）：連 5 句太慢就換
tr, k, g, _ = run([D(NV)], {}, cfg()); assert k == "gemma"; notes.clear()
for _ in range(5): tr._pace(3)
t0 = time.time()
while not tr.ok and time.time() - t0 < 20: time.sleep(.05)
assert (tr.kind, bool(tr.gpu)) == ("gemma2", True) and notes == ["翻譯變慢，已自動換成較快的方式"], (tr.kind, notes); tr.stop()
have.discard("gemma2"); tr, k, g, tried = run([], {}, cfg()); assert k == "gemma"                             # 小的還沒下載：先用手上的
have.add("gemma2"); tr.ensure(); t0 = time.time()
while not tr.ok and time.time() - t0 < 20: time.sleep(.05)
assert tr.kind == "gemma2"; tr.stop()
print("OK 顯示卡優先"); os._exit(0)
