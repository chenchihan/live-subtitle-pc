"""CI 用（Windows）：用正式的下載器抓模型，走一遍「啟動 → 收音 → 辨識 → 翻譯 → 字幕條」，確認真的會出字幕。"""
import faulthandler
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np

faulthandler.dump_traceback_later(400, repeat=True)  # 卡住時印出每個執行緒停在哪
print("開始", flush=True)
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from app import main as m, models  # noqa: E402

print("載入完成", flush=True)
wav = Path(os.environ["LOCALAPPDATA"]) / "ko.wav"
urllib.request.urlretrieve("https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/test_wavs/ko.wav", wav)
with wave.open(str(wav)) as w:
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


loops = []


class Cap:  # CI 沒有音效裝置：用檔案代替喇叭
    def __init__(self, feed, *_):
        self.feed, self.on = feed, True

    def start(self):
        import threading

        def go():
            while self.on:
                loops.append(time.time())
                for i in range(0, len(x), 1600):
                    self.feed(x[i:i + 1600])
                    time.sleep(0.1)
                time.sleep(2)
        threading.Thread(target=go, daemon=True).start()

    def stop(self):
        self.on = False


m.LoopbackCapture = Cap
m.QMessageBox.information = lambda *a: print("對話框", a[-1], flush=True)
print("建立視窗", flush=True)
app = QApplication([])
c = m.Controller(app)
p = m.Panel(c)
print("視窗完成", flush=True)
shown = []
c.b.final.connect(lambda o, z, l: shown.append((o, z)))
c.b.notice.connect(lambda t: print("notice", t, flush=True))


HANGUL = lambda t: any("\uac00" <= c <= "\ud7a3" for c in t)  # noqa: E731


def get(**kw):
    c.cfg.update(live_mode="smooth", **kw)
    c.downloader.start()
    t0 = time.time()
    while c.downloader.running and time.time() - t0 < 2400:
        QTest.qWait(500)
    print("下載", kw, f"{time.time() - t0:.0f}s", c.downloader.done, c.downloader.current, c.downloader.error, flush=True)
    assert not c.downloader.running
    assert not c.downloader.error, c.downloader.error


def run(name, sec, done):
    shown.clear()
    c.start()
    t0 = time.time()
    while time.time() - t0 < sec and not (len(shown) >= 3 and done()):
        QTest.qWait(200)
    p.show_diag()
    print(name, f"{time.time() - t0:.0f}s", shown, p.diag.text(), flush=True)
    assert len(shown) >= 2 and all("조금만 생각을 하면서" in o and z for o, z in shown[:2]), name
    assert not any(HANGUL(z) or "⁇" in z for _, z in shown), name
    assert done(), name


def off():
    c.stop()
    QTest.qWait(500)


print("第一次開啟", p.btn.text(), "|", p.status.text(), flush=True)
assert c.cfg["video"] and not c.cfg["lock"] and c.cfg["live_mode"] == "stable" and c.cfg["hymt"] and c.cfg["only_proc"] == "auto" and models.missing(c.cfg["lang"], "audio", models.extras(c.cfg))[1] == {"gemma": "約 5.2GB", "gemma2": "約 3.6GB", "hymt3": "約 2.1GB"}[models.pick_llm(c.cfg)] and "下載並開始" in p.btn.text()
print("聲音程式清單", subprocess.run([str(m.asset("proccap.exe")), "list"], capture_output=True).stdout, flush=True)
from app import transcript  # noqa: E402
from PySide6.QtCore import QFile  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402
tf = transcript.TRANSCRIPT_DIR / "20260101_100000.tsv"
tf.write_text("1000\t2000\ta\t測試\n", encoding="utf-8")
p.reload_list(); p.show_lines(True)
assert "[10:00:01] 測試" in p.pages[0].toPlainText()
QMessageBox.question = staticmethod(lambda *a: QMessageBox.Yes)
p.tlist.selectAll(); p.delete_log(False)
assert not tf.exists() and p.tlist.count() == 0
q = transcript.TRANSCRIPT_DIR / "20260101_110000.tsv"; q.write_text("x", encoding="utf-8")
qf = QFile(str(q)); ok = qf.moveToTrash()
print("回收筒", ok, qf.fileName(), os.path.exists(qf.fileName()), flush=True)
assert ok and "$Recycle.Bin".lower() in qf.fileName().lower()
c.cfg.update(hymt=False, only_proc="")  # 以下先測原本的模型，聲音用測試檔
get(lang="auto")
run("預設：自動偵測＋原本的翻譯", 180, lambda: True)
from app import names  # noqa: E402
T = m.glossary.parse(c.cfg["glossary"])
kept = total = 0
for t in ["민수님 지금 어디세요?", "민수야 빨리 텔 타고 와.", "철수씨가 보스 잡았어요.", "나 Kevin 이랑 같이 갈게.", "Thank you so much, Kevin.", "아 진짜 짜증나네, 또 튕겼어.", "수고하셨습니다. 내일 봬요."]:
    lg = m.lang_of("", t, "auto")
    t = m.kspace.fix(t, T)
    k = names.keep_terms(t, lg)
    out = c._nllb(c.trans, t, lg, k + T)
    print("翻譯（原本的模型）", t, "→", out, flush=True)
    assert out and "⁇" not in out, t
    total += len(k)
    kept += sum(n in out for _, n in k)
for lg, t in [("ko", "보스 일곱 시에 떠요, 준비하세요."), ("ko", "세븐 시 쪽에 적 많아요."), ("ko", "적이 3시에서 오고 있어요."), ("en", "Everybody go to 7 o'clock and wait."),
              ("en", "Enemies are coming from 3 o'clock."), ("en", "Boss is at7."), ("ko", "3번 채널로 와 주세요.")]:
    fx = m.numfix.fix(t, lg)
    o = c._nllb(c.trans, fx, lg, names.with_names(fx, lg, T))
    print("翻譯 數字", t, "→", fx, "→", o, "漏", m.numfix.lost(fx, o), flush=True)
print(f"人名保留 {kept}/{total}", flush=True)
assert kept * 2 >= total
off()
get(lang="ko")
run("選韓文（Discord 建議）", 180, lambda: True)
off()
from app import phrases  # noqa: E402
assert phrases.whole("수고하셨습니다. 내일 봬요.") == "辛苦了，明天見"
print("翻譯 常用句＋模型", c._nllb(c.trans, "강화하다가 터졌어. 망했다.", "ko", T), flush=True)
# 專用視窗：真的開瀏覽器，確認是獨立程式、關掉後字幕會停
from app import proccap, webwin  # noqa: E402
import psutil  # noqa: E402
real = proccap.ProcessCapture
seen = []
proccap.ProcessCapture = lambda name, feed, err=None, pid=None: (seen.append(pid), Cap(feed))[1]
print("瀏覽器", webwin.find_browser(), flush=True)
c.open_window("about:blank")
QTest.qWait(8000)
proc = psutil.Process(c.win.pid)
t0 = time.time()
while not (kids := proc.children(recursive=True)) and time.time() - t0 < 30:
    QTest.qWait(500)  # 測試機很慢時，瀏覽器的子程序會晚一點才開
print("專用視窗", proc.name(), "優先順序", proc.nice(), "子程序", len(kids), "聽", seen, p.status.text(), flush=True)
assert c.win_mode and c.alive and seen == [proc.pid] and kids
c.open_window("https://example.com")  # 再開一頁：沿用同一個視窗程式
QTest.qWait(3000)
assert c.win.pid == proc.pid and c.alive
# 平常的瀏覽器和專用視窗同名：要能分得出來
import subprocess  # noqa: E402
mine = subprocess.Popen([webwin.find_browser(), "--user-data-dir=" + tempfile.mkdtemp(), "--no-first-run", "about:blank"])
QTest.qWait(5000)
print("平常的瀏覽器", proccap.my_browser(), proccap.root_pid("chrome.exe"), mine.pid, "專用", proc.pid, flush=True)
assert proccap.my_browser() == "chrome.exe" and proccap.root_pid("chrome.exe") == mine.pid
for k in psutil.Process(mine.pid).children(recursive=True) + [psutil.Process(mine.pid)]:
    try:
        k.kill()
    except psutil.Error:
        pass
for k in [proc, *kids]:
    try:
        k.kill()
    except psutil.Error:
        pass
t0 = time.time()
while (c.alive or c.win_mode) and time.time() - t0 < 15:
    QTest.qWait(100)
print("關掉視窗後", c.alive, c.win_mode, f"{time.time() - t0:.1f} 秒", "視窗程式", c.win and c.win.poll(), flush=True)
assert not c.alive and not c.win_mode
proccap.ProcessCapture = real
# 切換成「翻成韓文」：真的模型跑一輪，再切回中文
before = c.cfg["lang"]
p.set_target("ko")
assert c.cfg["lang"] == "zh"
KO = ["敌人从左边过来了，大家小心。", "我手机快没电了，先下线。", "补师你在哪里？", "把buff先开好再进去。", "Everybody wait for me."]
for t in KO:
    o, k = c._to_ko(t, c.trans, False)
    print("翻韓（備援模型）", o, "→", k, flush=True)
    assert HANGUL(k) and not re.search("[\u4e00-\u9fff]", k), t
assert c._to_ko("晨曦往七点走", c.trans, False)[1] == "천시, 7시로 가요"
get(lang="zh")
old_x = x  # 換成中文語音，中間夾韓文：中文要翻、韓文不顯示
urllib.request.urlretrieve("https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/test_wavs/zh.wav", wav)
with wave.open(str(wav)) as w:
    zx = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
x = np.concatenate([zx, np.zeros(16000, np.float32), old_x, np.zeros(16000, np.float32)])
shown.clear(); c.start(); t0 = time.time()
while time.time() - t0 < 240 and not (len(shown) >= 3 and c.asr.hq):
    QTest.qWait(200)
p.show_diag()
print("翻成韓文", f"{time.time() - t0:.0f}s", shown, p.status.text(), p.diag.text(), flush=True)
assert len(shown) >= 3 and c.asr.ear and all(HANGUL(k) and not HANGUL(o) and re.search("[九9五5]點", o) for o, k in shown)
assert models.ready("accent") and c.asr.hq  # 口音模型真的用正式下載器抓到、載得起來
n = len(shown); t0 = time.time()
while time.time() - t0 < 180 and len(shown) < n + 2:
    QTest.qWait(200)
print("口音模型", shown[n:], flush=True)
assert len(shown) > n and all(HANGUL(k) and not HANGUL(o) for o, k in shown[n:])
x = old_x
off()
p.set_target("zh")
assert c.cfg["lang"] == before
if not os.environ.get("FULL_TEST"):
    print("win ok（略過選用模型）", flush=True)
    os._exit(0)
get(lang="auto", hymt=True, mt="gemma2")
run("高品質翻譯", 240, lambda: c.llm.ok)
terms = m.glossary.parse(c.cfg["glossary"])
t0 = time.time()
S = ["아 진짜 짜증나네, 또 튕겼어.", "수고하셨습니다. 내일 봬요.", "지금 보스 앞에 적 길드 애들 와 있어요.", "我们现在去打王，不是 잡으러 갑시다。", "Let's go to the boss room."]
for t in S:
    out = c.llm.translate(t, m.lang_of("<|zh|>" if "我" in t else "", t, "auto"), terms)
    print("翻譯", t, "→", out, flush=True)
    assert out and not HANGUL(out), t
print(f"平均 {(time.time() - t0) / len(S):.2f} 秒", f"{c.llm.speed:.2f}", flush=True)
c.cfg["target"] = "ko"
for t in KO:
    t1 = time.time(); o, k = c._to_ko(t, c.trans, False)
    print("翻韓（Gemma）", o, "→", k, f"{time.time() - t1:.2f}s", flush=True)
    assert HANGUL(k) and not re.search("[\u4e00-\u9fff]", k), t
c.cfg["target"] = "zh"
# 連著講的對話：帶前文、半句接起來
got = []
c.b.final.connect(lambda o, z, w: got.append((o, z)))
c.cfg["lang"] = "ko"
for t, at in (("이거 강화 해도 될까?", (0, 1.5)), ("몇 강인데 지금?", (3, 4)), ("어제 산 활이", (6, 7)), ("생각보다 별로라서 다시 팔았어.", (7.4, 9)), ("얼마에 팔았는데?", (11, 12))):
    c._on_final(t, "<|ko|>", 1.0, at)
t0 = time.time()
while not any("얼마에" in o for o, _ in got) and time.time() - t0 < 60:
    QTest.qWait(50)
print("對話", c.llm.kind, *[f"\n    {o} → {z}" for o, z in got], flush=True)
assert c.llm.kind == "gemma2" and any(o.endswith("얼마에 팔았는데?") for o, _ in got) and any("어제 산 활이 생각보다" in o for o, _ in got) and all(z and not HANGUL(z) for _, z in got)
c.cfg["lang"] = "auto"
steps, t0 = [], time.time()
out = c.llm.translate("거기 통제 중이라서 들어가면 죽어요, 조심하세요.", "ko", terms, lambda z: steps.append((round(time.time() - t0, 2), z)))
print("翻譯 邊翻邊顯示", steps[:3], "…", len(steps), "→", out, f"{time.time() - t0:.2f}s", flush=True)
assert len(steps) >= 2
# 日文＋遊戲模式：講到一半就先有字；整句講完時要馬上讓路
old = c.cfg["lang"], c.cfg["video"]
c.cfg.update(lang="ja", video=False)
seen = []
c.b.live.connect(lambda o, z: seen.append(("半句", round(time.time() - t0, 2), z)))
c.b.final.connect(lambda o, z, s: seen.append(("整句", round(time.time() - t0, 2), z)))
for half_, full in [("味方が全滅したから", "味方が全滅したから一回戻ろう。"), ("お前が先に突っ込むから", "お前が先に突っ込むからみんな死んだじゃん。"), ("だから言ったじゃん", "だから言ったじゃん、そっちは罠だって。")]:
    for wait in (1500, 50):
        c._live_llm = 0
        seen.clear(); t0 = time.time()
        c._on_live(half_, "<|ja|>"); QTest.qWait(wait)
        t1 = time.time() - t0; c._on_final(full, "<|ja|>", 3.0); lim = max(3, c.llm.speed * 4)  # 測試機有快有慢
        QTest.qWait(int(lim * 1000))
        end = [x for x in seen if x[0] == "整句"]
        print("翻譯 日文", "講完時間", round(t1, 2), "先出", [x for x in seen if x[1] < t1], "整句", end, flush=True)
        assert end and end[-1][1] - t1 < lim + .2
c.cfg.update(lang=old[0], video=old[1])
pid = c.llm.proc.pid
off()
import psutil  # noqa: E402
time.sleep(1)
assert not psutil.pid_exists(pid), "翻譯引擎沒有關掉"
get(lang="ko", ko_hq=True)
run("韓文高精準模型", 240, lambda: bool(c.asr and c.asr.hq))
off()
print("win ok", flush=True)
os._exit(0)
