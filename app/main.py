"""即時繁中字幕 電腦版：電腦播放的任何聲音 → SenseVoice 辨識 → NLLB 翻成台灣繁中 → 置頂字幕。"""
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSlider, QStyle, QTabWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from . import cleanup, flow, glossary, gpu, hear, hotkey, kspace, models, names, numfix, phrases, s2t, transcript, webwin
from .audio import LoopbackCapture
from .config import LANG_LABEL, LANGS, Config, need_whisper, saving, translating
from . import i18n, zhko
from .i18n import L
from .proccap import BROWSERS
from .overlay import FONTS, SubtitleWindow
from .paths import DATA_DIR, APP_NAME, EXPORT_DIR, VERSION, BUILD, asset
from .translate import Translator, lang_of
from .config import threads as cfg_threads, apply_priority



class NoWheel(QObject):
    """捲動設定視窗時，滑鼠經過選單、滑桿不會誤改設定"""

    def eventFilter(self, w, e):
        if e.type() == QEvent.Wheel:
            e.ignore()
            return True
        return False


class Bridge(QObject):
    """背景執行緒 → UI 執行緒"""
    live = Signal(str, str)
    final = Signal(str, str, bool)
    notice = Signal(str)
    toggle = Signal()
    state = Signal()


class Controller:
    def __init__(self, app):
        self.cfg = Config()
        i18n.LANG = self.cfg["ui"]
        apply_priority(self.cfg)
        self.app = app
        self.b = Bridge()
        self.sub = SubtitleWindow(self.cfg)
        self.b.live.connect(self.sub.live)
        self.b.final.connect(self.sub.sentence)
        self.b.notice.connect(self.sub.notice)
        self.last_notice = ""
        self.b.notice.connect(lambda m: setattr(self, "last_notice", m))
        self.b.toggle.connect(self.toggle)
        self.running = False      # 字幕顯示中
        self.alive = False        # 引擎已載入（暫停中也算）
        self.paused = False
        self.trans = None
        self.tr_ready = threading.Event()  # 翻譯模型載入結束（成功或失敗）
        self.tr_ready.set()
        self.cap = None
        self.asr = None
        self._gen = 0                  # 每次啟動／停止 +1，舊的背景啟動執行緒看到不同就自行收掉
        self._lock = threading.Lock()
        self.tq = queue.Queue()
        from .gemini import GeminiTranslator
        self.gem = GeminiTranslator(self.cfg, lambda m: self.b.notice.emit(m))
        from .llm import LlmTranslator
        self.llm = LlmTranslator(self.cfg, lambda m: self.b.notice.emit(m))
        self.latest_live = None
        self.live_seq = 0
        self._live_shown = False
        self.log = transcript.Transcript()
        self.downloader = models.Downloader(self.cfg)
        self.screen = None
        self._own = None  # 自己字幕的範圍（比例），給讀畫面排除
        self.win = None                # 專用瀏覽器視窗的程序
        self.win_mode = False
        self._before = False       # 按之前字幕是不是本來就開著
        self.own_timer = QTimer(interval=300, timeout=self._update_own)
        self.own_timer.start()
        self.flow = flow.Flow()
        threading.Thread(target=lambda: (gpu.probe(), self.b.state.emit()), daemon=True).start()  # 看有沒有獨立顯示卡，決定要下載哪個翻譯模型
        threading.Thread(target=self._translate_worker, daemon=True).start()
        if self.cfg["hotkey"]:
            hotkey.start(lambda: self.b.toggle.emit())

    # ---------- 專用瀏覽器視窗 ----------
    def open_window(self, text):
        had = self.win and self.win.poll() is None
        p = webwin.launch(text)
        if had:
            if self.win_mode and self.alive:  # 已經在聽這個視窗：只是多開一頁
                if self.paused:
                    self.resume()
                return
        else:
            self.win = p
            self._before = self.running
        if self.alive:
            self.stop()
        self.win_mode = True
        self.start()
        if not self.alive:  # 模型還沒下載
            self.win_mode = False

    def _check_window(self):
        if self.win and self.win.poll() is not None:  # 視窗關掉了
            self.win = None
            if self.win_mode:
                self.stop()
                if self._before:
                    self.start()

    def source(self):
        return "audio" if self.win_mode else self.cfg["source"]

    # ---------- 開關 ----------
    def toggle(self):
        if self.running:
            self.pause()
        elif self.alive:
            self.resume()
        else:
            self.start()

    def start(self):
        if not models.all_ready(self.cfg["lang"], self.source()):
            self.panel.show_normal()
            name, size = models.missing(self.cfg["lang"], self.source())
            self.sub.notice(f"還沒下載{name}（{size}），請按「下載並開始字幕」")
            return
        self.sub.show()
        self.sub.notice("字幕啟動中…")
        self.alive = self.running = True
        self.paused = False
        self.log.begin(self.cfg["record"])

        with self._lock:
            self._gen += 1
            gen = self._gen

        source = self.source()
        win_pid = self.win.pid if self.win_mode and self.win else None

        def current():
            return gen == self._gen

        def adopt(attr, obj):
            """只有在這次啟動還有效時才把物件交給 Controller；否則立刻停掉，避免在背景偷偷繼續錄音"""
            with self._lock:
                if current():
                    setattr(self, attr, obj)
                    return True
            try:
                obj.stop()
            except Exception:
                pass
            return False

        if translating(self.cfg):
            self.llm.ensure()

        def boot():
            try:
                if self.trans is None and not (self.cfg["lang"] == "nan" and source != "screen"):
                    self.tr_ready.clear()
                    threading.Thread(target=self._load_trans, daemon=True).start()  # 和辨識模型同時載入，早點出字幕
                if not current():
                    return
                if source == "screen":
                    from .screen import ScreenReader
                    scr = ScreenReader(self.cfg, lambda t: self._on_final(t, "", 0.0),
                                       self.b.notice.emit, lambda: self._own)
                    if adopt("screen", scr):
                        scr.start()
                else:
                    from .asr import Recognizer
                    asr = Recognizer(self.cfg, self._on_live, self._on_final, self.b.notice.emit)
                    asr.llm_ready = lambda: self.llm.ok or self.llm.failed or not self.llm.wanted()
                    asr.llm_gpu = lambda: not self.llm.wanted() or bool(self.llm.ok and self.llm.gpu) or not (self.cfg["use_gpu"] and gpu.seen())
                    if not adopt("asr", asr):
                        return
                    asr.start()
                    if win_pid:
                        from .proccap import ProcessCapture
                        cap = ProcessCapture("專用視窗", asr.feed, self.b.notice.emit, pid=win_pid)
                    elif self.cfg.get("only_proc") == "auto":
                        from .proccap import AutoCapture
                        cap = AutoCapture(asr.feed, self.b.notice.emit)
                    elif self.cfg.get("only_proc"):
                        from .proccap import ProcessCapture
                        cap = ProcessCapture(self.cfg["only_proc"], asr.feed, self.b.notice.emit)
                    else:
                        cap = LoopbackCapture(asr.feed, self.b.notice.emit)
                    if adopt("cap", cap):
                        cap.start()
            except Exception as e:
                self.b.notice.emit(f"啟動失敗：{e}")
            finally:
                self.b.state.emit()

        threading.Thread(target=boot, daemon=True).start()
        self.b.state.emit()

    def pause(self):
        self.running, self.paused = False, True
        if self.asr:
            self.asr.paused = True
        if self.screen:
            self.screen.paused = True
        self.sub.hide()
        self.b.state.emit()

    def resume(self):
        self.running, self.paused = True, False
        if self.asr:
            self.asr.paused = False
        if self.screen:
            self.screen.paused = False
        self.sub.show()
        self.sub.notice("字幕繼續")
        self.b.state.emit()

    def stop(self):
        with self._lock:
            self._gen += 1
            objs = (self.cap, self.asr, self.screen)
            self.cap = self.asr = self.screen = None
        for x in objs:
            if x:
                try:
                    x.stop()
                except Exception:
                    pass
        self.llm.stop()
        self.running = self.alive = self.paused = False
        self.win_mode = False
        self.log.end()
        self.sub.hide()
        self.b.state.emit()

    def restart(self):
        win = self.win_mode
        self.stop()

        def go():
            self.win_mode = win
            self.start()
        QTimer.singleShot(300, go)

    def _update_own(self):
        self._check_window()
        from PySide6.QtGui import QGuiApplication
        r = self.sub.drawn_rect()
        if not r:
            self._own = None
            return
        g = QGuiApplication.primaryScreen().geometry()
        self._own = ((r[0] - g.x()) / g.width(), (r[1] - g.y()) / g.height(),
                     (r[0] + r[2] - g.x()) / g.width(), (r[1] + r[3] - g.y()) / g.height())

    # ---------- 辨識 → 翻譯 ----------
    def _on_live(self, text, tag):
        self.live_seq += 1
        self.latest_live = (self.live_seq, text, tag)
        self.tq.put(("live",))

    def _on_final(self, text, tag, dur, at=None):
        self.live_seq += 1
        self.latest_live = None
        self.utt += 1
        self.tq.put(("final", text, tag, dur, at))

    def _load_trans(self):
        try:
            self.b.notice.emit("載入翻譯模型中…")
            t = Translator()
            t.load(threads=cfg_threads(self.cfg, 4))
            self.trans = t
        except Exception as e:
            self.b.notice.emit(f"翻譯模型載入失敗：{e}")
        finally:
            self.tr_ready.set()

    @staticmethod
    def _nllb(tr, text, lang, terms):
        from .llm import clean
        if not tr:
            return ""
        run = lambda t: tr.translate(t, lang, terms)
        zh = phrases.splice(text, run, lang) if lang in ("ko", "ja") else run(text)
        return clean(zh, [b for _, b in terms], text) or ""

    _asked = False

    def _alive_now(self):
        gen = self._gen
        return lambda: self._gen == gen

    def _more(self, text, tag, dur, at):
        """翻譯塞車：把後面排隊的幾句接進來一次翻完（以前是改用又快又差的翻譯）"""
        end = re.compile(r"[.?!。？！…]\s*$")
        while self.llm.usable():
            with self.tq.mutex:
                q = self.tq.queue
                finals = [j for j in q if j[0] == "final"]
                if not finals or not self.llm.behind(len(finals)):
                    break
                j = finals[0]
                same = lang_of(j[2], j[1], self.cfg["lang"]) == lang_of(tag, text, self.cfg["lang"])
                if not same or len(text) + len(j[1]) > 70:
                    break
                while q.popleft() is not j:
                    pass
            zh = self.cfg["target"] == "ko"
            text = text.rstrip() + ("" if end.search(text) else "。" if zh else ".") + ("" if zh else " ") + j[1]
            dur += j[3]
            at = (at[0] if at else j[4][0], j[4][1]) if j[4] else None
        return text, dur, at

    def _filler(self, orig, zh) -> bool:
        """「응」「음」「아」這種應聲：不佔字幕，免得蓋掉前一句（紀錄照樣有）。前一句是問句時可能是回答，照常顯示"""
        core = lambda s: re.sub(r"[\W_]+", "", s)
        o, z = core(orig), core(zh)
        hide = re.fullmatch("[응음어아으흠嗯啊呃喔哦うんあえ]*", o) and re.fullmatch("[嗯啊呃喔哦欸蛤]+", z) and not self._asked
        self._asked = zh.rstrip().endswith(("？", "?"))
        return bool(hide)

    def _to_ko(self, text, tr, live, gap=None):
        """聽到中文（可以夾雜英文）→（中文原文, 韓文）；不是中文、英文就回 None"""
        text = zhko.read(text, self.cfg["glossary"])
        if not zhko.wanted(text):
            return None
        self._joined = False
        if live:
            return self._ko_text(text, tr, True)
        text, self._joined = self.flow.join(text, "zh", gap, (self._gen, "ko"))
        got = self._ko_text(text, tr, False)
        self.flow.done(text, "zh", got[1], self._joined)
        return got

    _joined = False

    def _ko_text(self, text, tr, live):
        pats = zhko.terms(self.cfg["glossary"])
        ko = zhko.direct(text, pats)
        if ko:
            return text, ko
        head, body = zhko.lead(text)
        waiting = lambda: sum(j[0] == "final" for j in list(self.tq.queue))

        def show(t):
            if live:
                if waiting():  # 整句已經講完：馬上讓路
                    raise InterruptedError
            elif not self._live_shown or len(t) >= self._live_len:
                self.b.live.emit(text, head + t)
                self._live_shown = True
        if not live:
            ko = self.gem.translate(body, "zh", 1.5 if self.cfg["video"] else 2.5 if self.llm.ok else 6)
        if not ko and self.llm.usable():
            if live and not self.llm.ok:
                return None
            if live and saving(self.cfg):
                return None
            work = lambda: self.llm.translate_ko(body, pats, show, self.flow.context(self._joined))
            ko = work() if live else self.llm.sure(work, self._alive_now())
            if live and not ko:
                return None
            if ko == "":  # 聽錯成沒意義的話：不顯示
                return text, ""
        if not ko and tr and not self.llm.usable():  # 有大模型就不用一般翻譯頂替：看不懂的字幕不如不顯示
            ko = zhko.clean(tr.translate_ko(body, pats), body)
        if not ko:
            return text, ""
        miss = [] if live else zhko.lost(body, ko)
        return text, head + ko + (f", {', '.join(miss)}" if miss else "")

    _live_llm = _live_next = 0.0
    _end = None  # 上一段話結束的時間
    _live_done = _live_len = utt = 0

    def _translate_worker(self):
        while True:
            job = self.tq.get()
            self.tr_ready.wait(180)  # 翻譯模型還在載入：先排隊，載好再翻，不要漏句
            try:
                if job[0] == "live":
                    lv = self.latest_live
                    if not lv or lv[0] == self._live_done or any(j[0] == "final" for j in list(self.tq.queue)):
                        continue  # 整句已經講完，或這段剛翻過
                    if time.time() < self._live_next:
                        continue  # 翻譯和休息各半，整句來的時候才不用等
                    self._live_done, utt, began = lv[0], self.utt, time.time()
                    _, text, tag = lv
                    tr = self.trans  # 先取一份，避免切換遊戲模式時中途被清掉
                    if self.cfg["target"] == "ko":
                        got = self._to_ko(text, tr, True)
                        self._live_next = time.time() + min(1.5, time.time() - began)
                        if got and got[1] and utt == self.utt:
                            self.b.live.emit(*got)
                            self._live_shown, self._live_len = True, len(got[1])
                        continue
                    terms = glossary.parse(self.cfg["glossary"])
                    lang = lang_of(tag, text, self.cfg["lang"])
                    text = numfix.fix(text, lang)
                    if lang == "ko" and self.source() == "audio":
                        text = kspace.fix(text, terms)
                    terms = names.with_names(text, lang, terms)
                    one = numfix.whole(text, lang) or names.single(text, lang, terms) if lang != "zh" else None
                    if one is None and lang in ("ko", "ja"):
                        one = phrases.whole(text, lang)  # 常用句：直接用內建的正確翻譯
                    if lang == "zh":
                        zh = glossary.zh_names(hear.fix(s2t.convert(text if self.cfg["lang"] == "yue" else s2t.mandarin(text)), hear.words(self.cfg["glossary"])), terms)
                    elif one:
                        zh = one
                    elif self.llm.ok:
                        # 高品質翻譯開著時，講到一半的字幕：遊戲模式不翻（省 CPU），否則也用它翻
                        # 日文句子長、動詞又在最後，等整句太久：最多每 2.5 秒先翻一次
                        if saving(self.cfg) and (lang != "ja" or time.time() - self._live_llm < 2.5):
                            continue
                        self._live_llm = time.time()

                        def stop(_):  # 整句已經講完：馬上讓路，不要拖慢正式字幕
                            if any(j[0] == "final" for j in list(self.tq.queue)):
                                raise InterruptedError
                        zh = self.llm.translate(text, lang, terms, stop, self.flow.context())
                    elif self.llm.usable():
                        continue  # 還在載入：不要先拿很差的翻譯出來
                    else:
                        zh = self._nllb(tr, text, lang, terms)
                    if not zh:
                        continue  # 沒翻出來就不顯示，不要拿外文頂替
                    self._live_next = time.time() + min(1.5, time.time() - began)
                    # 同一句還沒講完就顯示（以前要求「沒有更新的半句」，電腦慢時會翻好又全部丟掉）
                    if utt == self.utt:
                        self.b.live.emit("" if lang == "zh" else text, zh)
                        self._live_shown, self._live_len = True, len(zh)
                else:
                    _, text, tag, dur, at = job
                    if lang_of(tag, text, self.cfg["lang"]) != "zh" or self.cfg["target"] == "ko":
                        text, dur, at = self._more(text, tag, dur, at)
                    gap = at[0] - self._end if at and self._end is not None else None
                    self._end = at[1] if at and at[1] > at[0] else None
                    tr = self.trans
                    if self.cfg["target"] == "ko":
                        got = self._to_ko(text, tr, False, gap)
                        if got:
                            if got[1]:
                                self.b.final.emit(*got, self._live_shown)
                            self.log.add(*got, dur, self._joined)
                        self._live_shown, self._live_len = False, 0
                        continue
                    terms = glossary.parse(self.cfg["glossary"])
                    lang = lang_of(tag, text, self.cfg["lang"])
                    text = numfix.fix(text, lang)
                    if lang == "ko" and self.source() == "audio":
                        text = kspace.fix(text, terms)
                    text, joined = (text, False) if lang == "zh" else self.flow.join(text, lang, gap, (self._gen, "zh"))  # 上一段沒說完：接起來重翻
                    terms = names.with_names(text, lang, terms)
                    one = numfix.whole(text, lang) or names.single(text, lang, terms) if lang != "zh" else None
                    if one is None and lang in ("ko", "ja"):
                        one = phrases.whole(text, lang)  # 常用句：直接用內建的正確翻譯
                    # 整句講完：有開 Gemini 輔助翻譯就先用它（較通順），失敗再用電腦上的翻譯
                    from .llm import clean
                    zh = one or (self.gem.translate(text, lang, 1.5 if self.cfg["video"] else 2.5 if self.llm.ok else 6) if lang != "zh" else None)
                    zh = clean(zh, [b for _, b in terms], text) if zh else None
                    if zh is None and lang != "zh":
                        def partial(t, o=text):  # 邊翻邊顯示，不用等整句
                            if self._live_shown and len(t) < self._live_len:
                                return  # 畫面上已經有更長的半句：不要縮回去重新長
                            self.b.live.emit(o, t)
                            self._live_shown = True
                        ctx = self.flow.context(joined)
                        zh = self.llm.sure(lambda: self.llm.translate(text, lang, terms, partial, ctx), self._alive_now()) if self.llm.usable() else None
                        if zh is None and not self.llm.usable():  # 沒有大模型可用時才用一般翻譯
                            zh = self._nllb(tr, text, lang, terms)
                        zh = zh or ""
                    if lang == "zh":
                        zh = glossary.zh_names(hear.fix(s2t.convert(text if self.cfg["lang"] == "yue" else s2t.mandarin(text)), hear.words(self.cfg["glossary"])), terms)
                    elif zh and self.source() == "audio":
                        miss = [n + ("點" if re.search(rf"(?<!\d){n}\s?(?:시|時|o'?\s?clock)", text) else "") for n in numfix.lost(text, zh) if int(n)]  # 數字被翻掉了：補在後面，不要漏掉方位
                        if miss:
                            zh = zh.rstrip("。") + "，" + "、".join(miss)
                    orig = "" if lang == "zh" else text
                    if lang != "zh":
                        self.flow.done(text, lang, zh, joined)
                    # 前半句已經即時顯示過，長句才只播最後一段；沒顯示過就整句播完
                    if zh and not self._filler(orig, zh):
                        self.b.final.emit(orig, zh, self._live_shown)
                    self._live_shown, self._live_len = False, 0
                    self.log.add(orig, zh, dur, joined)
            except Exception as e:
                self.b.notice.emit(f"翻譯錯誤：{e}")


def make_icon(on=False):
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#E0A800") if on else QColor("#3A3A3A"))
    p.setPen(QColor("white"))
    p.drawEllipse(3, 3, 58, 58)
    f = QFont("Microsoft JhengHei UI")
    f.setPixelSize(34)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("black") if on else QColor("white"))
    p.drawText(pm.rect(), Qt.AlignCenter, "字")
    p.end()
    return QIcon(pm)


def say(w, text):
    """顯示文字並記住中文原文，切換介面語言時才能重寫"""
    if w.property("zh") != text:
        w.setProperty("zh", text)
    if w.text() != L(text):
        w.setText(L(text))


class Panel(QWidget):
    def __init__(self, c: Controller):
        super().__init__()
        self.c = c
        c.panel = self
        self._auto_start = False
        cfg = c.cfg
        self.setWindowTitle(f"{L(APP_NAME)} v{VERSION}{BUILD}")
        self.setWindowIcon(make_icon(True))
        self.resize(520, 820)
        self.setStyleSheet("""
            QWidget{font-family:'Microsoft JhengHei UI','Malgun Gothic';font-size:14px}
            QGroupBox{font-weight:bold;color:#B07F00;border:1px solid #ddd;border-radius:10px;margin-top:14px;padding:12px 10px 8px}
            QGroupBox::title{subcontrol-origin:margin;left:10px;padding:0 4px}
            QPushButton{padding:8px;border-radius:8px;background:#E9EDF2;color:#1A1A1A;border:1px solid #C5CCD6}
            QPushButton:hover{background:#D7DEE8}
            QPushButton:pressed{background:#C3CCD9}
            QPushButton:disabled{background:#F2F4F7;color:#8A8F96}
            QPushButton#pick:checked{background:#FFE9A8;border:2px solid #E0A800;font-weight:bold}
            QPushButton#main{background:#E0A800;color:#1A1A1A;font-size:16px;font-weight:bold;padding:12px;border:none}
            QPushButton#main:hover{background:#F0B800}
            QLabel#hint{color:#8A8F96;font-size:12.5px}
            QFrame#card{border:1px solid #ddd;border-radius:10px}
            QPushButton#fold{background:transparent;border:none;text-align:left;font-weight:bold;color:#B07F00;padding:10px 6px 4px}
            QPushButton#fold:hover{color:#E0A800}
        """)
        outer = QVBoxLayout(self)
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        v = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        def hint(t):
            l = QLabel(t, wordWrap=True, objectName="hint")
            return l

        def section(title, opened=False):
            """可以收合的區塊：平常不用動的設定先收起來"""
            head = QPushButton(objectName="fold", checkable=True, checked=opened)
            box = QFrame(objectName="card")
            lay = QVBoxLayout(box)

            def show(on):
                box.setVisible(on)
                say(head, ("▾  " if on else "▸  ") + title)
            head.toggled.connect(show)
            show(opened)
            v.addWidget(head)
            v.addWidget(box)
            return lay

        # 開始
        g = QFrame(objectName="card")
        gl = QVBoxLayout(g)
        self.status = QLabel(wordWrap=True)
        self.btn = QPushButton(objectName="main", clicked=self.main_click)
        self.stop_btn = QPushButton("完全停止（釋放記憶體）", clicked=c.stop)
        self.diag = hint("")
        self.mlabel = hint("")
        self.bar = QProgressBar()
        self.dl_btn = QPushButton("下載模型", clicked=self.download)
        QTimer.singleShot(4000, lambda: self.clean_old(True))  # 更新後有用不到的舊檔案就問一次
        for w in (self.status, self.diag, self.btn, self.mlabel, self.bar, self.dl_btn, self.stop_btn):
            gl.addWidget(w)
        gl.addWidget(hint("在任何程式按 <b>Ctrl + Alt + Z</b> 開／關字幕。字幕條可以用滑鼠拖曳；關掉這個視窗會縮到右下角的「字」圖示。"))
        v.addWidget(g)

        # 平常只需要選翻譯方向和語言
        g = QFrame(objectName="card")
        gl = QVBoxLayout(g)
        gl.addWidget(QLabel("翻譯方向"))
        row = QHBoxLayout()
        self.to_btn = {}
        grp = QButtonGroup(self)
        for k, t in (("zh", "翻成中文（預設）"), ("ko", "翻成韓文（聽中文）")):
            b = self.to_btn[k] = QPushButton(t, objectName="pick", checkable=True, checked=cfg["target"] == k)
            b.clicked.connect(lambda _=False, k=k: self.set_target(k))
            grp.addButton(b)
            row.addWidget(b)
        gl.addLayout(row)
        self.lang_title = QLabel("聽到的語言")
        gl.addWidget(self.lang_title)
        lang = self.lang_box = QComboBox()
        keys = list(LANGS)
        for k in keys:
            lang.addItem(LANGS[k], k)
        lang.setCurrentIndex(keys.index(cfg["lang"]) if cfg["lang"] in keys else 0)
        lang.setVisible(cfg["target"] == "zh")
        self.lang_title.setVisible(cfg["target"] == "zh")
        self.lang_hint = hint("")
        lang.currentIndexChanged.connect(lambda i: (self.set_restart("lang", keys[i]), self.lang_note(), self.refresh_model()))
        gl.addWidget(lang)
        gl.addWidget(self.lang_hint)
        game = QCheckBox("遊戲模式（省 CPU，讓遊戲優先，字幕稍慢）", checked=not cfg["video"])
        game.toggled.connect(lambda x: self.set_video(not x))
        gl.addWidget(game)
        lock = QCheckBox("鎖定字幕（滑鼠可以點到後面，鎖定時不能拖曳）", checked=cfg["lock"])
        lock.toggled.connect(lambda x: (cfg.set("lock", x), self.restyle()))
        gl.addWidget(lock)
        row = QHBoxLayout()
        row.addWidget(QLabel("介面語言"))
        ui = self.ui_box = QComboBox()
        ui.addItem("繁體中文", "zh")
        ui.addItem("한국어", "ko")
        ui.setProperty("fixed", True)
        ui.setCurrentIndex(cfg["ui"] == "ko")
        ui.currentIndexChanged.connect(lambda i: self.set_ui(ui.itemData(i)))
        row.addWidget(ui, 1)
        gl.addLayout(row)
        v.addWidget(g)

        # 字幕紀錄
        gl = section("字幕紀錄", True)
        rec = QCheckBox("自動記錄字幕（原文＋翻譯，可匯出 TXT／SRT）", checked=cfg["record"])
        rec.toggled.connect(self.set_record)
        gl.addWidget(rec)
        self.tlist = QListWidget()
        self.tlist.setMaximumHeight(110)
        self.tlist.setSelectionMode(QListWidget.ExtendedSelection)
        self.tlist.currentRowChanged.connect(lambda _: self.show_lines(True))
        gl.addWidget(self.tlist)
        row = QHBoxLayout()
        row.addWidget(QPushButton("刪除選取的紀錄", clicked=lambda: self.delete_log(False)))
        row.addWidget(QPushButton("全部刪除", clicked=lambda: self.delete_log(True)))
        gl.addLayout(row)
        gl.addWidget(hint("按住 Ctrl 或 Shift 可以一次選多場。刪除的紀錄會進資源回收筒，可以救回。"))
        self.tabs = QTabWidget()
        self.pages = []
        for name in ("翻譯", "原文"):
            page = QPlainTextEdit(readOnly=True)
            page.setMinimumHeight(200)
            self.tabs.addTab(page, name)
            self.pages.append(page)
        self._shown = None  # 目前顯示的（檔案, 大小）
        gl.addWidget(self.tabs)
        row = QHBoxLayout()
        for t, k in (("存 TXT", "txt"), ("存 SRT 雙語", "srt2"), ("存 SRT 只要翻譯", "srt1")):
            row.addWidget(QPushButton(t, clicked=lambda _=False, k=k: self.export(k)))
        gl.addLayout(row)
        gl.addWidget(QPushButton("打開匯出資料夾", clicked=lambda: (EXPORT_DIR.mkdir(parents=True, exist_ok=True),
                                                                 os.startfile(str(EXPORT_DIR)))))

        # 字幕樣式
        gl = section("字幕樣式")
        bi = QCheckBox("翻譯＋原文雙語同步（原文在上，翻譯在下）", checked=cfg["bilingual"])
        bi.toggled.connect(lambda x: (cfg.set("bilingual", x), self.preview()))
        gl.addWidget(bi)
        font = QComboBox()
        for name, _, _ in FONTS:
            font.addItem("字型：" + name)
        font.setCurrentIndex(cfg["font"])
        font.currentIndexChanged.connect(lambda i: (cfg.set("font", i), self.restyle()))
        gl.addWidget(font)
        gl.addLayout(self.slider("字級", "size", 18, 60, "px"))
        gl.addLayout(self.slider("底色深淺", "bg", 0, 90, "%"))
        row = QHBoxLayout()
        row.addWidget(QPushButton("預覽字幕樣式", clicked=self.preview))
        row.addWidget(QPushButton("字幕位置重設", clicked=self.reset_pos))
        gl.addLayout(row)

        # 更多設定
        gl = section("更多設定（平常不用動）")
        gl.addWidget(QPushButton("自訂詞庫（固定人名、王名、遊戲用語的翻法）", clicked=self.edit_glossary))
        gl.addWidget(QLabel("字幕來源"))
        src = self.src = QComboBox()
        srcs = [("audio", "聽聲音"), ("screen", "讀畫面字幕（影片本身有字幕時用，最準）")]
        for k, t in srcs:
            src.addItem(t, k)
        src.setCurrentIndex(0 if cfg["source"] == "audio" else 1)
        gl.addWidget(src)
        self.scr_box = QWidget()
        sl = QVBoxLayout(self.scr_box)
        sl.setContentsMargins(0, 0, 0, 0)
        auto = QCheckBox("自動找字幕位置（推薦）", checked=cfg["region_auto"])
        auto.toggled.connect(lambda x: self.set_restart("region_auto", x))
        sl.addWidget(auto)
        row = QHBoxLayout()
        row.addWidget(QPushButton("手動框選（3 秒後出現）", clicked=self.pick_region))
        row.addWidget(QPushButton("清除手動範圍", clicked=lambda: (cfg.set("region", None), self.relock())))
        sl.addLayout(row)
        self.scr_status = hint("")
        sl.addWidget(hint("讀影片上原本的字幕再翻譯，1～3 句後會自動鎖定位置，找不準再手動框。"
                          "翻譯字幕請拖到不會蓋住原字幕的地方。第一次會自動下載文字辨識模型（約 20MB）。"))
        sl.addWidget(self.scr_status)
        gl.addWidget(self.scr_box)
        self.scr_box.setVisible(cfg["source"] == "screen")
        self.app_box = QWidget()
        al = QVBoxLayout(self.app_box)
        al.setContentsMargins(0, 0, 0, 0)
        row2 = QHBoxLayout()
        self.app_pick = QComboBox()
        self.app_pick.setMinimumWidth(240)
        # 可以直接打字搜尋（例如打 chrome、spotify），清單會篩出含這幾個字的程式
        self.app_pick.setEditable(True)
        self.app_pick.setInsertPolicy(QComboBox.NoInsert)
        self.app_pick.lineEdit().setPlaceholderText("打字搜尋程式，例如 chrome")
        comp = self.app_pick.completer()
        comp.setFilterMode(Qt.MatchContains)
        comp.setCompletionMode(comp.CompletionMode.PopupCompletion)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        row2.addWidget(self.app_pick, 1)
        row2.addWidget(QPushButton("重新整理", clicked=self.fill_apps))
        al.addLayout(row2)
        al.addWidget(hint("「自動」會聽正在播放的影片播放器或你平常的瀏覽器（已登入的就能用），不會聽遊戲；都沒開時才聽整台電腦。"
                          "瀏覽器裡所有分頁的聲音都會聽到，不想翻的分頁先靜音。抓錯時再從清單指定程式。"))
        row3 = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("只想翻一個網頁：貼上網址")
        self.url.returnPressed.connect(self.open_window)
        row3.addWidget(self.url, 1)
        row3.addWidget(QPushButton("另開視窗翻", clicked=self.open_window))
        al.addLayout(row3)
        al.addWidget(hint("另開的視窗沒有你平常的登入，需要登入的網站第一次要重新登入。"))
        self.app_pick.activated.connect(
            lambda i: i >= 0 and self.set_restart("only_proc", self.app_pick.itemData(i) or ""))
        self.app_pick.completer().activated[str].connect(self._app_from_text)
        self.app_pick.lineEdit().returnPressed.connect(lambda: self._app_from_text(self.app_pick.currentText()))
        self.fill_apps()
        gl.addWidget(self.app_box)
        self.app_box.setVisible(cfg["source"] == "audio")
        src.currentIndexChanged.connect(lambda i: (self.set_restart("source", srcs[i][0]),
                                                   self.scr_box.setVisible(srcs[i][0] == "screen"),
                                                   self.app_box.setVisible(srcs[i][0] == "audio"),
                                                   self.lang_note(), self.refresh_model()))
        gl.addWidget(QLabel("字幕更新方式"))
        mode = QComboBox()
        modes = [("stable", "講完一句才顯示（預設）"), ("smooth", "邊講邊顯示：約 1.5 秒更新"), ("fast", "邊講邊顯示：每 0.6 秒更新")]
        for k, t in modes:
            mode.addItem(t, k)
        mode.setCurrentIndex([k for k, _ in modes].index(cfg["live_mode"]))
        mode.currentIndexChanged.connect(lambda i: cfg.set("live_mode", modes[i][0]))
        gl.addWidget(mode)
        spk = QCheckBox("不同人接著講話時自動拆句", checked=cfg["split_spk"])
        spk.toggled.connect(lambda x: self.set_restart("split_spk", x))
        gl.addWidget(spk)
        near = QCheckBox("略過旁邊小聲的碎語（只翻主要講話的人）", checked=cfg["near"])
        near.toggled.connect(lambda x: self.set_restart("near", x))
        gl.addWidget(near)
        row = QHBoxLayout()
        row.addWidget(QLabel("翻譯模型"))
        mt = QComboBox()
        for t, k in (("自動（依電腦規格，推薦）", "auto"), ("最準（6.9GB，獨立顯示卡 10GB 以上）", "gemmax"), ("很口語、連貫（4.4GB，建議有獨立顯示卡）", "gemma"),
                     ("口語（2.7GB，記憶體 16GB 以上）", "gemma2"), ("輕量（1.3GB，單句直翻）", "hymt3")):
            mt.addItem(t, k)
        mt.setCurrentIndex(max(0, mt.findData(cfg["mt"])))
        mt.currentIndexChanged.connect(lambda i: (c.llm.slow.clear(), cfg.set("mt_speed", {}), self.set_restart("mt", mt.itemData(i)), self.refresh_model()))
        row.addWidget(mt, 1)
        gl.addLayout(row)
        vk = QCheckBox("用獨立顯示卡翻譯（比較快；遊戲變卡再關掉）", checked=cfg["use_gpu"])
        vk.toggled.connect(lambda x: (c.llm.slow.clear(), cfg.set("mt_speed", {}), self.set_restart("use_gpu", x), self.refresh_model()))
        gl.addWidget(vk)
        gl.addWidget(QPushButton("清理用不到的舊模型和備份", clicked=lambda: self.clean_old()))
        hq = QCheckBox("韓文高精準辨識（很吃 CPU，通常不需要）", checked=cfg["ko_hq"])
        hq.toggled.connect(lambda x: (self.set_restart("ko_hq", x), self.lang_note(), self.refresh_model()))
        gl.addWidget(hq)
        acc = self.acc_box = QCheckBox("中文口音高精準辨識（翻成韓文時用，每句約多 1 秒）", checked=cfg["zh_hq"])
        acc.toggled.connect(lambda x: (self.set_restart("zh_hq", x), self.refresh_model()))
        acc.setVisible(cfg["target"] == "ko")
        gl.addWidget(acc)
        gem = QCheckBox("Gemini 輔助翻譯（要自己申請免費金鑰）", checked=cfg["gemini_tr"])
        gem_box = QWidget()
        gb = QVBoxLayout(gem_box)
        gb.setContentsMargins(0, 0, 0, 0)
        key = QLineEdit(cfg["gemini_key"])
        key.setEchoMode(QLineEdit.Password)
        key.setPlaceholderText("Gemini API Key（到 aistudio.google.com 免費申請）")
        key.textChanged.connect(lambda t: cfg.set("gemini_key", t.strip()))
        mdl = QLineEdit(cfg["gemini_model"])
        mdl.setPlaceholderText("模型名稱")
        mdl.textChanged.connect(lambda t: cfg.set("gemini_model", t.strip()))
        gb.addWidget(key)
        gb.addWidget(mdl)
        gb.addWidget(hint("只送出辨識好的文字，不送聲音。額度用完會自動換 Gemma 4，再不行就用電腦上的翻譯。"
                          "免費版送出的文字，Google 可能用來改進產品。"))
        gem_box.setVisible(cfg["gemini_tr"])
        gem.toggled.connect(lambda x: (cfg.set("gemini_tr", x), gem_box.setVisible(x)))
        gl.addWidget(gem)
        gl.addWidget(gem_box)
        self.lang_note()

        gl = section("說明")
        gl.addWidget(hint("• 遊戲請用「無邊框視窗」模式，獨佔全螢幕時字幕可能被蓋住。\n"
                          "• 只聽單一程式需要 Windows 11（或 Windows 10 build 20348 以上），不支援時會自動改聽整台電腦。\n"
                          "• 匯出的字幕存在「文件 → 即時繁中字幕」，紀錄和 TXT 是電腦時間，SRT 從開始字幕起算，才能配影片。\n"
                          "• 辨識和翻譯都在電腦上執行，不上傳、不限次數（Gemini 除外）。\n"
                          "• GPLv3 開源｜原作者 steve19860004｜簡繁字典 OpenCC｜辨識 SenseVoice｜翻譯 Gemma 4、Hy-MT2、NLLB-200（CC-BY-NC，限非商業使用）"))
        v.addStretch(1)

        # 不同電腦的字型、縮放比例不一樣：視窗至少要放得下最寬的一行，右邊才不會被切掉
        for w in body.findChildren(QComboBox):
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(12)
        self._body, self._outer = body, outer
        self._nowheel = NoWheel(self)
        for w in body.findChildren(QComboBox) + body.findChildren(QSlider):
            w.installEventFilter(self._nowheel)

        # 工作列圖示
        self.tray = QSystemTrayIcon(make_icon(False), self)
        m = QMenu()
        self.menu = m
        self.act_toggle = QAction("開始字幕", self, triggered=self.main_click)
        m.addAction(self.act_toggle)
        m.addAction(QAction("設定", self, triggered=self.show_normal))
        m.addSeparator()
        m.addAction(QAction("結束程式", self, triggered=self.quit))
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and c.toggle())
        self.tray.setToolTip(APP_NAME)
        self.tray.show()

        c.b.state.connect(self.refresh)
        self.timer = QTimer(self, interval=500, timeout=self.refresh_model)
        self.timer.start()
        self.line_timer = QTimer(self, interval=1000, timeout=self.show_lines)
        self.line_timer.start()
        self.refresh()
        self.refresh_model()
        self.reload_list()
        if cfg["ui"] != "zh":
            self.translate_ui()

    def translate_ui(self):
        """把整個設定視窗換成目前的介面語言（原本的中文記在每個元件上）"""
        def put(w, get, set_, key="zh"):
            if w.property(key) is None:
                w.setProperty(key, get())
            set_(L(w.property(key)))
        self.setWindowTitle(f"{L(APP_NAME)} v{VERSION}{BUILD}")
        for w in self.findChildren(QLabel) + self.findChildren(QAbstractButton) + self.menu.actions():
            if w.text():
                put(w, w.text, w.setText)
        for w in self.findChildren(QLineEdit):
            if w.placeholderText():
                put(w, w.placeholderText, w.setPlaceholderText, "zh_hint")
        for w in self.findChildren(QComboBox):
            if w.property("fixed") or w is self.app_pick:
                continue
            put(w, lambda: [w.itemText(i) for i in range(w.count())], lambda _: None)
            for i, t in enumerate(w.property("zh")):
                w.setItemText(i, L(t))
        for i, t in enumerate(("翻譯", "原文")):
            self.tabs.setTabText(i, L(t))
        self.tray.setToolTip(L(APP_NAME))
        self.fill_apps()
        self.lang_note()
        self._shown = None
        self.refresh()
        self.refresh_model()

    def set_ui(self, k):
        self.c.cfg.set("ui", k)
        i18n.LANG = k
        self.ui_box.setCurrentIndex(k == "ko")
        self.translate_ui()

    def set_target(self, k):
        """切換翻譯方向：翻成中文，或反過來聽中文翻成韓文"""
        c = self.c
        if k == c.cfg["target"]:
            return
        c.cfg.set_target(k)
        for w in (self.lang_box, self.lang_title):
            w.setVisible(k == "zh")
        self.acc_box.setVisible(k == "ko")
        self.restyle()
        self.lang_note()
        self.refresh()
        self.refresh_model()
        if c.alive:
            c.restart()

    def showEvent(self, e):
        super().showEvent(e)
        m = self._outer.contentsMargins()
        need = self._body.minimumSizeHint().width() + self.style().pixelMetric(QStyle.PM_ScrollBarExtent) + m.left() + m.right() + 4
        room = self.screen().availableGeometry().width() - 40
        self.setMinimumWidth(min(need, room))

    def slider(self, label, key, lo, hi, unit):
        row = QHBoxLayout()
        lab = QLabel()
        say(lab, f"{label}：{self.c.cfg[key]}{unit}")
        s = QSlider(Qt.Horizontal, minimum=lo, maximum=hi, value=int(self.c.cfg[key]))

        def changed(x):
            say(lab, f"{label}：{x}{unit}")
            self.c.cfg.set(key, x)
            self.restyle()
        s.valueChanged.connect(changed)
        row.addWidget(lab)
        row.addWidget(s, 1)
        return row

    def set_video(self, on):
        self.c.cfg.set("video", on)
        apply_priority(self.c.cfg)
        self.c.trans = None  # 翻譯模型要用新的執行緒數重新載入
        if self.c.alive:
            self.c.restart()

    def main_click(self):
        """還沒下載就下載，必要的模型好了自動開始；下載好了就是開／關字幕"""
        c = self.c
        if c.alive or models.all_ready(c.cfg["lang"], c.cfg["source"]):
            c.toggle()
        else:
            self._auto_start = True
            self.download()
            self.refresh()

    def set_restart(self, k, v):
        self.c.cfg.set(k, v)
        if self.c.alive:
            self.c.restart()

    def _app_from_text(self, text):
        text = text.strip()
        i = self.app_pick.findText(text)
        if i < 0:  # 部分符合：選第一個含這幾個字的
            i = next((k for k in range(self.app_pick.count()) if text.lower() in self.app_pick.itemText(k).lower()), -1)
        if i >= 0:
            self.app_pick.setCurrentIndex(i)
            self.set_restart("only_proc", self.app_pick.itemData(i) or "")
        elif text.lower().endswith(".exe"):  # 清單裡還沒有（程式還沒出聲）：直接用打的程式名稱
            self.set_restart("only_proc", text)
            self.fill_apps()

    def fill_apps(self):
        from .proccap import audio_apps
        cur = self.c.cfg.get("only_proc", "")
        self.app_pick.blockSignals(True)
        self.app_pick.clear()
        self.app_pick.addItem(L("自動（播放器或瀏覽器，推薦）"), "auto")
        self.app_pick.addItem(L("整台電腦（全部，包含遊戲）"), "")
        names = audio_apps()
        if cur and cur != "auto" and cur not in names:
            names.insert(0, cur)
        for n in names:
            self.app_pick.addItem(L(f"只聽：{n}"), n)
        self.app_pick.setCurrentIndex(max(0, self.app_pick.findData(cur)))
        self.app_pick.blockSignals(False)

    def open_window(self):
        try:
            self.c.open_window(self.url.text())
        except Exception as e:
            QMessageBox.warning(self, L(APP_NAME), L(f"無法開啟專用視窗：{e}"))

    def edit_glossary(self):
        cfg = self.c.cfg
        d = QDialog(self)
        d.setWindowTitle(L("自訂詞庫"))
        d.resize(460, 520)
        v = QVBoxLayout(d)
        v.addWidget(QLabel(L("一行一個，格式：原文=翻譯，例如 보스=王。\n"
                             "翻成韓文時用「中文=韓文」，例如 布洛基=브로기。\n"
                             "只寫名字、不加等號，就會照原文顯示不翻譯，例如 민수。\n"
                             "辨識常聽錯的字也可以加，例如把聽錯的寫法也對到同一個翻譯。"), wordWrap=True))
        box = QPlainTextEdit(cfg["glossary"])
        v.addWidget(box)

        def add_game():
            box.setPlainText(glossary.with_game_terms(box.toPlainText()))
        v.addWidget(QPushButton(L("補回內建的韓文遊戲用語"), clicked=add_game))
        v.addWidget(QLabel(L("內容說明（選填，例如在玩什麼遊戲）")))
        topic = QLineEdit(cfg["topic"])
        topic.setPlaceholderText(L("例如：HIT2 遊戲的 Discord 語音，血盟成員討論打王"))
        v.addWidget(topic)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText(L("儲存"))
        bb.button(QDialogButtonBox.Cancel).setText(L("取消"))
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if d.exec():
            cfg.set("glossary", box.toPlainText().strip())
            cfg.set("topic", topic.text().strip())

    def pick_region(self):
        from .screen import RegionPicker
        self.showMinimized()
        QTimer.singleShot(3000, lambda: setattr(self, "_picker", RegionPicker(self.c.cfg, self.relock)))

    def relock(self):
        if self.c.screen:
            self.c.screen.relock()

    def lang_note(self):
        if self.c.cfg["target"] == "ko":
            say(self.lang_hint, "聽到中文就翻成韓文，夾雜的英文會一起翻；韓國人講韓文時不顯示。")
        elif self.c.cfg["source"] == "screen":
            say(self.lang_hint, "讀畫面支援：中、英、日、韓、俄、阿拉伯、印地、泰文，以及法德西越印尼等拉丁字母語言。"
                                   "「自動偵測」時拉丁字母一律當英文，看法文、西班牙文等請直接選該語言。")
        elif self.c.cfg["lang"] == "nan":
            say(self.lang_hint, "台語用聯發科 Breeze-ASR-26 模型，聽台語直接寫成中文字（夾雜華語也可以）。"
                                   "模型較大，講完一句才出字，建議 8 核心以上的電腦；第一次要下載約 1.6GB。準確度約七成，俗語、人名可能寫錯。")
        elif need_whisper(self.c.cfg["lang"]):
            say(self.lang_hint, "這個語言用 Whisper 多語言模型（約 99 種語言），比較慢，講完一句才出字。第一次要下載約 375MB。")
        elif self.c.cfg["lang"] == "ko" and self.c.cfg["ko_hq"]:
            say(self.lang_hint, "邊講邊出字用 SenseVoice，整句講完改用較準的 Qwen3-ASR。整句英文或中文也會自動分辨。"
                                   "要下載約 940MB，還沒下載時先用一般模型；遊戲變卡就到「更多設定」把「韓文高精準辨識」關掉。")
        else:
            say(self.lang_hint, ("選「韓文」時，整句中文、英文也會自動分辨，而且不會把短句誤聽成日文。" if self.c.cfg["lang"] == "ko" else "選「日文」時，短句比「自動偵測」不容易聽錯。" if self.c.cfg["lang"] == "ja" else "聽韓國人講話請選「韓文」，看日文請選「日文」，短句會準很多。" if self.c.cfg["lang"] == "auto" else ""))

    def restyle(self):
        self.c.sub.restyle()

    def reset_pos(self):
        self.c.cfg.set("pos", None)
        self.c.sub.place()
        self.preview()

    def preview(self):
        s = self.c.sub
        s.restyle()
        s.show()
        s.sentence(*(("這是字幕的樣子", "자막은 이렇게 보여요") if self.c.cfg["target"] == "ko" else ("This is how your subtitles will look.", "這是字幕的樣子，一次只會顯示一句")))
        if not self.c.running:
            QTimer.singleShot(6000, lambda: (not self.c.running) and s.hide())

    def download(self):
        self.c.downloader.start(lambda ok: self.c.alive and self.c.llm.ensure())

    def clean_old(self, auto=False):
        """列出用不到的檔案，勾選後移到資源回收筒。auto：開程式時自己檢查，同樣的東西只問一次"""
        c = self.c
        if c.downloader.running:
            if not auto:
                QMessageBox.information(self, L(APP_NAME), L("模型下載中，下載完再清理"))
            return
        items = cleanup.scan(c.cfg, busy=c.llm.kind if c.llm.ok else "")
        if auto:
            old = sorted(str(x) for i in items if i["old"] for x in i["paths"])
            if not old or not self.isVisible() or set(old) <= set(c.cfg["clean_seen"]):
                return
            c.cfg.set("clean_seen", old)
        elif not items:
            QMessageBox.information(self, L(APP_NAME), L("沒有用不到的檔案"))
            return
        d = QDialog(self)
        d.setWindowTitle(L(APP_NAME))
        v = QVBoxLayout(d)
        say_lab = QLabel(L("這些檔案目前用不到，勾選的會移到資源回收筒（可以救回；清空回收筒後才會真的空出空間）。\n設定、詞庫、字幕紀錄不會動。"))
        say_lab.setWordWrap(True)
        v.addWidget(say_lab)
        boxes = []
        for i in items:
            b = QCheckBox(f"{L(i['name'])}　{i['mb'] / 1000:.1f} GB　" + L("新版不再使用" if i["old"] else "目前設定用不到，以後要用得重新下載"), checked=i["old"])
            v.addWidget(b)
            boxes.append((b, i))
        bb = QDialogButtonBox()
        yes = bb.addButton(L("移到資源回收筒"), QDialogButtonBox.AcceptRole)
        no = bb.addButton(L("先不要"), QDialogButtonBox.RejectRole)
        no.setDefault(True)
        yes.setAutoDefault(False)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if d.exec() != QDialog.Accepted:
            return
        left = cleanup.remove([i for b, i in boxes if b.isChecked()])
        self.refresh_model()
        if left:
            QMessageBox.warning(self, L(APP_NAME), L(f"有 {len(left)} 個檔案沒辦法移到資源回收筒，所以沒有刪除。"))

    def show_diag(self):
        """一眼看出卡在哪：有沒有聲音進來、有沒有辨識到、最近的訊息"""
        c, a = self.c, self.c.asr
        out = []
        if c.running and a:
            listening = getattr(c.cap, "name", None) or c.cfg["only_proc"]
            if c.cfg["only_proc"] == "auto" and c.cap and not c.win_mode:
                out.append("聽：" + (getattr(c.cap, "name", None) or "整台電腦"))
            out.append("聲音：" + ("有收到" if a.level > 0.003 else "沒有（網頁沒放出聲音：在網頁按 F5 重新整理，或檢查網站的輸出裝置）" if c.win_mode or listening in BROWSERS else "沒有（播放看看；或來源選錯程式）"))
            out.append(f"已辨識 {a.count} 句")
            if self.c.cfg["lang"] == "ko" and self.c.cfg["ko_hq"]:
                out.append("韓文高精準：" + ("使用中" if a.hq else "未使用，先用一般模型"))
        if c.running and a and a.second and a.second.ok:
            out.append("韓日文重聽：使用中")
        if c.running and a and a.third and a.third.ok:
            out.append("中文重聽：使用中" + ("" if a.third.gpu else "（CPU）"))
        if c.running and a and models.use_accent(c.cfg):
            out.append("中文口音高精準：" + ("使用中" if a.hq else "未使用，先用一般模型"))
        if c.running and translating(c.cfg):
            out.append("高品質翻譯：" + (f"使用中（{'顯示卡' if c.llm.gpu else 'CPU，顯示記憶體不夠' if c.cfg['use_gpu'] and gpu.seen() else 'CPU'}，{models.LLM_NAME[c.llm.kind]}，約 {c.llm.speed:.1f} 秒）" if c.llm.ok else "載入中" if c.llm.wanted() and not c.llm.failed else "還沒下載，先用一般翻譯" if not c.llm.wanted() else "無法使用"))
        if c.running and c.gem.enabled():
            out.append("Gemini：" + c.gem.status())
        if c.last_notice:
            out.append("訊息：" + c.last_notice)
        self.diag.setText("｜".join(map(L, out)))

    def refresh_model(self):
        self.show_diag()
        d = self.c.downloader
        say(self.mlabel, d.text())
        if self.c.screen:
            say(self.scr_status, "狀態：" + self.c.screen.status)
        cfg = self.c.cfg
        base = models.all_ready(cfg["lang"], cfg["source"])
        full = models.all_ready(cfg["lang"], cfg["source"], models.extras(cfg))
        self.mlabel.setVisible(not full and (d.running or bool(d.error)))
        if base and not full and not d.running:  # 主要的模型有了，只差加強用的：不擋使用
            name, size = models.missing(cfg["lang"], cfg["source"], models.extras(cfg))
            say(self.dl_btn, f"補下載{name}（{size}，翻譯會更準）")
        self.dl_btn.setVisible(base and not full and not d.running)
        self.bar.setVisible(d.running)
        if d.total:
            self.bar.setMaximum(100)
            self.bar.setValue(int(d.done * 100 / d.total))
        if self._auto_start and base:  # 必要的模型好了就先開始，其餘的繼續在背景下載
            self._auto_start = False
            if not self.c.alive:
                self.c.start()
        if (base, d.running) != getattr(self, "_seen_dl", None):
            self._seen_dl = base, d.running
            self.refresh()

    def refresh(self):
        c = self.c
        if c.running:
            where = "，只聽專用視窗" if c.win_mode else ""
            say(self.status, f"● 字幕執行中（{LANG_LABEL[c.cfg['lang']]} → {'韓文' if c.cfg['target'] == 'ko' else '繁中'}{where}）")
            say(self.btn, "暫停字幕（Ctrl+Alt+Z）")
        elif c.alive:
            say(self.status, "● 字幕暫停中")
            say(self.btn, "繼續字幕（Ctrl+Alt+Z）")
        else:
            cfg, d = c.cfg, c.downloader
            if models.all_ready(cfg["lang"], cfg["source"]):
                say(self.status, "字幕未開啟")
                say(self.btn, "開始上字幕（Ctrl+Alt+Z）")
            elif d.running:
                say(self.status, "正在下載模型，好了會自動開始字幕")
                say(self.btn, "下載中…")
            else:
                say(self.status, "第一次使用：按一下就會下載好所有需要的模型，然後自動開始")
                say(self.btn, f"下載並開始字幕（{models.missing(cfg['lang'], cfg['source'], models.extras(cfg))[1]}）")
        self.btn.setEnabled(c.alive or not c.downloader.running or models.all_ready(c.cfg["lang"], c.cfg["source"]))
        self.stop_btn.setVisible(c.alive)
        say(self.act_toggle, self.btn.property("zh"))
        self.act_toggle.setEnabled(self.btn.isEnabled())
        self.tray.setIcon(make_icon(c.running))
        self.reload_list()

    def show_lines(self, force=False):
        """把選到的那一場字幕放進「翻譯」「原文」兩頁；正在錄的那場每秒更新"""
        if not force and (not self.isVisible() or self.isMinimized()):
            return
        from pathlib import Path
        f = self.c.log.file
        newest = self.tlist.item(0).data(Qt.UserRole) if self.tlist.count() else ""
        if not force and f and f.exists() and f.stat().st_size and newest != str(f):
            self.reload_list()  # 新的一場有第一句了
            return
        it = self.tlist.currentItem()
        if not it:
            for p in self.pages:
                p.setPlainText("")
            self._shown = None
            return
        f = Path(it.data(Qt.UserRole))
        try:
            key = (str(f), f.stat().st_size)
            if key == self._shown:
                return
            rows = transcript.lines(f)
        except OSError:
            return
        same = self._shown and self._shown[0] == key[0]
        self._shown = key
        it.setText(L(transcript.label(f)))
        for p, pick in zip(self.pages, (lambda o, z: z or o, lambda o, z: o or z)):
            bar = p.verticalScrollBar()
            old, bottom = bar.value(), bar.value() >= bar.maximum() - 4
            p.setPlainText("\n".join(f"[{transcript.clock(f, st)}] {pick(o, z)}" for st, _, o, z in rows))
            bar.setValue(old if same and not bottom else bar.maximum())  # 往上翻舊的時候不要被拉走

    def reload_list(self):
        self.tlist.clear()
        for f in transcript.sessions()[:200]:
            it = QListWidgetItem(L(transcript.label(f)))
            it.setData(Qt.UserRole, str(f))
            self.tlist.addItem(it)
        if self.tlist.count():
            self.tlist.setCurrentRow(0)

    def set_record(self, on):
        """字幕跑到一半勾選也馬上開始記，不用停止再重開"""
        c = self.c
        c.cfg.set("record", on)
        if not on:
            c.log.end()
        elif c.running and not c.log.file:
            c.log.begin()

    def delete_log(self, everything):
        from pathlib import Path
        files = transcript.sessions() if everything else [Path(i.data(Qt.UserRole)) for i in self.tlist.selectedItems()]
        if not files:
            QMessageBox.information(self, L(APP_NAME), L("還沒有字幕紀錄" if everything else "請先在清單選要刪除的紀錄"))
            return
        what = f"「{transcript.label(files[0])}」" if len(files) == 1 else f"這 {len(files)} 場紀錄"
        if QMessageBox.question(self, L(APP_NAME), L(f"要刪除{what}嗎？\n\n會移到資源回收筒，已匯出的 TXT／SRT 不受影響。")) != QMessageBox.Yes:
            return
        with self.c.log.lock:  # 正在記錄的那一場也能刪，之後的字幕會繼續記
            bad = transcript.trash(files)
        self._shown = None
        self.reload_list()
        self.show_lines(True)
        if bad:
            QMessageBox.warning(self, L(APP_NAME), L(f"有 {len(bad)} 場沒辦法移到資源回收筒，所以沒有刪除。"))

    def export(self, kind):
        it = self.tlist.currentItem()
        if not it:
            QMessageBox.information(self, L(APP_NAME), L("還沒有字幕紀錄"))
            return
        from pathlib import Path
        dest = transcript.export(Path(it.data(Qt.UserRole)), kind)
        QMessageBox.information(self, L(APP_NAME), L(f"已存到：\n{dest}"))

    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        e.ignore()
        self.hide()
        self.tray.showMessage(L(APP_NAME), L("已縮到右下角，按 Ctrl+Alt+Z 開關字幕"), make_icon(True), 3000)

    def quit(self):
        self.c.stop()
        self.tray.hide()
        QApplication.quit()


def selftest():
    """CI 用：確認所有元件都能載入（結果寫到 selftest.log，用結束碼回報）"""
    log = os.path.join(os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ".", "selftest.log")
    try:
        _selftest()
        open(log, "w", encoding="utf-8").write("ok\n")
        os._exit(0)
    except BaseException as e:
        import traceback
        open(log, "w", encoding="utf-8").write("FAIL\n" + traceback.format_exc())
        os._exit(1)


def _selftest():
    import ctranslate2  # noqa
    import sentencepiece  # noqa
    import sherpa_onnx  # noqa
    import soundcard  # noqa
    import mss  # noqa
    import rapidocr  # noqa
    import os as _os
    import psutil  # noqa
    import websockets.sync.server  # noqa
    assert kspace.fix("조 금만 생각 을 하 면서") == "조금만 생각을 하면서", "韓文斷詞器沒有作用"
    for f in ("llama/llama-server.exe", "speaker/segmentation.int8.onnx", "speaker/embedding.onnx"):
        assert _os.path.exists(asset(f)), "缺少 " + f
    assert _os.path.exists(asset("browser-ext/manifest.json")), "缺少瀏覽器擴充功能"
    assert _os.path.exists(asset("proccap.exe")), "缺少 proccap.exe"
    # sherpa-onnx 與 onnxruntime 同時載入要能共存（讀畫面＋聽聲音切換時會在同一個程式裡）
    vc = sherpa_onnx.VadModelConfig()
    vc.silero_vad.model = asset("silero_vad.onnx")
    vc.sample_rate = 16000
    sherpa_onnx.VoiceActivityDetector(vc, buffer_size_in_seconds=5)
    import onnxruntime
    onnxruntime.InferenceSession(asset("silero_vad.onnx"), providers=["CPUExecutionProvider"])
    assert s2t.convert("视频软件") == "影片軟體", s2t.convert("视频软件")
    import numpy as _np
    from .taigi import log_mel
    assert log_mel(_np.zeros(16000, dtype=_np.float32)).shape == (80, 3000)
    assert os.path.exists(asset("silero_vad.onnx"))
    app = QApplication.instance() or QApplication(sys.argv)
    w = SubtitleWindow(Config())
    w.sentence("Hello world.", "你好世界")
    print("selftest ok", ctranslate2.__version__, sherpa_onnx.__file__)


def main():
    if "--selftest" in sys.argv:
        selftest()
        return
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if getattr(sys, "frozen", False):  # 記下安裝位置，更新程式才找得到
        try:
            (DATA_DIR / "install.txt").write_text(str(Path(sys.executable).parent), encoding="utf-8")
        except OSError:
            pass
    c = Controller(app)
    p = Panel(c)
    p.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
