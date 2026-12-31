"""清理舊檔案：只列沒在用的、先問、只進回收筒"""
import os, sys, tempfile
from pathlib import Path
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import cleanup, models, transcript
from app.config import Config
from app.paths import MODEL_DIR as M
models.memory_gb = lambda: 16; big = b"0" * 6_000_000
def put(g):
    for f in models.GROUPS[g][1]: p = M / g / f; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(big)
    (M / g / "ok").write_text("1")
c = Config(); c.update(lang="ko", target="zh"); pick = models.pick_llm(c); light = "hymt3"
(M / "很舊的模型").mkdir(); (M / "很舊的模型" / "a.bin").write_bytes(big); (M / "ocr").mkdir(); (M / "ocr" / "x").write_bytes(big)
for g in ("asr", "mt"): put(g)
assert cleanup.scan(c) == []                         # 新的翻譯模型還沒下載好：舊的都不動
put(pick); put("hymt"); assert not any(M / "hymt" in i["paths"] for i in cleanup.scan(c))   # 新的輕量還沒下載：舊的留著
for g in (light, "whisper", "accent"): put(g)
(M / "asr" / "old.onnx").write_bytes(big); (M / "asr" / "new.onnx.part").write_bytes(big)
got = {i["name"]: i for i in cleanup.scan(c)}
assert {k for k, i in got.items() if i["old"]} == {"舊版模型 很舊的模型", "舊版辨識模型", "舊版輕量翻譯模型"} and got["舊版辨識模型"]["paths"] == [M / "asr" / "old.onnx"], got
assert {k for k, i in got.items() if not i["old"]} == {"多語言模型", "中文口音模型"}   # 設定用不到：列出來但不預選
c["target"] = "ko"; assert "中文口音模型" not in {i["name"] for i in cleanup.scan(c)}; c["target"] = "zh"
other = next(k for k in models.LLM if k not in (pick, light, "hymt")); put(other)
assert any(M / other in i["paths"] for i in cleanup.scan(c)) and not any(M / other in i["paths"] for i in cleanup.scan(c, busy=other))  # 正在用的不列
bk = [M.parent / "b1"]; bk[0].mkdir(); (bk[0] / "x").write_bytes(big); assert cleanup.scan(c, backups=bk)[-1]["name"] == "更新前的舊程式備份"
# 移不進回收筒：留在原地，記號放回去
real, transcript.trash = transcript.trash, lambda fs: list(fs)
it = [got["多語言模型"]]; assert cleanup.remove(it) == [M / "whisper"] and models.ready("whisper")
transcript.trash = real; left = cleanup.remove(it); assert (M / "whisper").exists() == bool(left)
# 畫面：開程式只問一次；按「先不要」什麼都不動
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog
from app import main as m
app = QApplication([]); C = m.Controller(app); C.cfg.update(lang="ko"); p = m.Panel(C); p.show(); seen = []
def fake(d): seen.append([(b.text(), b.isChecked()) for b in d.findChildren(QCheckBox)]); return QDialog.Rejected
QDialog.exec = fake
before = sorted(M.rglob("*")); p.clean_old(True); p.clean_old(True); assert len(seen) == 1 and sorted(M.rglob("*")) == before, seen
assert any("很舊的模型" in t and on for t, on in seen[0]) and any("中文口音" in t and not on for t, on in seen[0]), seen
p.clean_old(); assert len(seen) == 2
print("OK 清理舊檔案"); os._exit(0)
