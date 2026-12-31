"""前文與半句接續：不需要模型"""
import os, sys, tempfile, time
from pathlib import Path
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import flow, transcript
f = flow.Flow(); k = (1, "zh")
assert f.join("렉이 너무 심해서.", "ko", None, k) == ("렉이 너무 심해서.", False)
f.done("렉이 너무 심해서.", "ko", "太lag了", False)
assert f.join("한 번 껐다 켤게.", "ko", .4, k) == ("렉이 너무 심해서 한 번 껐다 켤게.", True)
assert f.context(True) == []
f.done("렉이 너무 심해서 한 번 껐다 켤게.", "ko", "太lag了，我重開", True)
assert len(f.past) == 1 and f.context() == [("렉이 너무 심해서 한 번 껐다 켤게.", "太lag了，我重開")]
f.done("걔가 먼저", "ko", "他先", False)
assert f.join("때렸어", "ko", 2.0, k)[1] is False and f.join("때렸어", "ko", None, k)[1] is False  # 隔太久、換人講：不接
f.done("걔가 먼저", "ko", "他先", False); assert f.join("때렸어", "ko", .3, (2, "zh")) == ("때렸어", False) and not f.past  # 重新開始：前文清掉
for t in ("안 받아", "밥 먹었어", "갈까?", "네"): assert not flow.unfinished(t, "ko"), t
assert flow.unfinished("昨日買った弓が", "ja") and not flow.unfinished("行くよ", "ja")
# 紀錄：接起來的句子取代上一筆
t = transcript.Transcript(); t.begin(); t.add("가", "一"); t.add("나", "二"); t.add("나 다", "二三", 1, True); t.add("라", "四")
L = transcript.lines(t.file); assert [x[3] for x in L] == ["一", "二三", "四"], L
# 整條流程
from PySide6.QtWidgets import QApplication
from app import main as m
app = QApplication([]); c = m.Controller(app); c.tr_ready.set(); got = []; seen = []
class LLM:
    ok = True
    def translate(self, text, lang, terms=(), on=None, past=()): seen.append((text, list(past))); return "譯" + str(len(seen))
    def stop(self): pass
c.llm = LLM(); c.cfg["lang"] = "ko"; c.b.final.connect(lambda o, z, w: got.append((o, z)))
for a in (("어제 산 활이", (0, 1)), ("생각보다 별로라서 다시 팔았어", (1.3, 3)), ("그래서 얼마 받았는데?", (6, 7))): c._on_final(a[0], "ko", 1.0, a[1])
t0 = time.time()
while len(got) < 3 and time.time() - t0 < 20: app.processEvents(); time.sleep(.01)
print(seen, got)
assert seen[1] == ("어제 산 활이 생각보다 별로라서 다시 팔았어", []) and seen[2][1] == [(seen[1][0], "譯2")]
print("OK 前文與半句"); os._exit(0)
