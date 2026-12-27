"""即時繁中字幕 電腦版：電腦播放的任何聲音 → SenseVoice 辨識 → NLLB 翻成台灣繁中 → 置頂字幕。"""
import os
import queue
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QRadioButton, QScrollArea, QSlider, QStyle, QTabWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from . import glossary, hotkey, kspace, models, names, numfix, phrases, s2t, tabcap, transcript, webwin
from .audio import LoopbackCapture
from .config import LANG_LABEL, LANGS, Config, need_whisper, saving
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
    live = Signal(str, str, object)
    final = Signal(str, str, bool, object)
    notice = Signal(str)
    toggle = Signal()
    state = Signal()
    tab_on = Signal(str)
    tab_off = Signal()


class Controller:
    def __init__(self, app):
        self.cfg = Config()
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
        # 在瀏覽器分頁按「字」→ 自動開字幕、只聽那一頁；再按一次 → 回到原本的狀態
        self.tab_mode = False
        self.win = None                # 專用瀏覽器視窗的程序
        self.win_mode = False
        self.tab_title = ""
        self._before_tab = False       # 按之前字幕是不是本來就開著
        self.b.tab_on.connect(self._tab_on)
        self.b.tab_off.connect(self._tab_off)
        tabcap.refresh_extension()
        self.tab = tabcap.TabServer(self._tab_feed, self.b.tab_on.emit, self.b.tab_off.emit)
        self.tab.start()
        self.own_timer = QTimer(interval=300, timeout=self._update_own)
        self.own_timer.start()
        threading.Thread(target=self._translate_worker, daemon=True).start()
        if self.cfg["hotkey"]:
            hotkey.start(lambda: self.b.toggle.emit())

    # ---------- 瀏覽器單一分頁 ----------
    def _tab_feed(self, x):
        asr = self.asr
        if self.tab_mode and asr:
            asr.feed(x)

    def _tab_on(self, title):
        self.tab_title = title
        if self.tab_mode and self.alive:  # 只是換分頁：引擎不用重開
            if self.paused:
                self.resume()
            self.sub.notice(f"正在聽分頁：{title}")
            self.b.state.emit()
            return
        self._before_tab = self.running
        if self.alive:
            self.stop()
        self.tab_mode = True
        self.start()
        if not self.alive:  # 模型還沒下載
            self.tab_mode = False

    def _tab_off(self):
        if not self.tab_mode:
            return
        self.stop()
        if self._before_tab:
            self.start()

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
            self._before_tab = self.running and not self.tab_mode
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
                if self._before_tab:
                    self.start()

    def source(self):
        return "audio" if self.tab_mode or self.win_mode else self.cfg["source"]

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
            msg = f"目前選的語言是「{LANG_LABEL[self.cfg['lang']]}」。\n請先在 ② 按「下載{name}」（{size}），下載完成後就能開字幕。"
            QMessageBox.information(self.panel, APP_NAME, msg)
            return
        self.sub.show()
        self.sub.notice("字幕啟動中…")
        self.alive = self.running = True
        self.paused = False
        self.log.begin(self.cfg["record"])

        with self._lock:
            self._gen += 1
            gen = self._gen

        source, tab_mode = self.source(), self.tab_mode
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

        if self.cfg["lang"] not in ("zh", "yue", "nan"):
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
                    if not adopt("asr", asr):
                        return
                    asr.start()
                    if tab_mode:
                        return  # 聲音由分頁送進來（finally 會更新畫面）
                    if win_pid:
                        from .proccap import ProcessCapture
                        cap = ProcessCapture("專用視窗", asr.feed, self.b.notice.emit, pid=win_pid)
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
        self.tab_mode = self.win_mode = False
        self.log.end()
        self.sub.hide()
        self.b.state.emit()

    def restart(self):
        tab, win = self.tab_mode, self.win_mode
        self.stop()

        def go():
            self.tab_mode, self.win_mode = tab, win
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
    def _on_live(self, text, tag, who=None):
        self.live_seq += 1
        self.latest_live = (self.live_seq, text, tag, who)
        self.tq.put(("live",))

    def _on_final(self, text, tag, dur, who=None):
        self.live_seq += 1
        self.latest_live = None
        self.utt += 1
        self.tq.put(("final", text, tag, dur, who))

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
        return clean(zh, [b for _, b in terms]) or ""

    _live_llm = _live_next = 0.0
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
                    _, text, tag, who = lv
                    tr = self.trans  # 先取一份，避免切換遊戲模式時中途被清掉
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
                        zh = glossary.zh_names(s2t.convert(text if self.cfg["lang"] == "yue" else s2t.mandarin(text)), terms)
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
                        zh = self.llm.translate(text, lang, terms, stop)
                    else:
                        zh = self._nllb(tr, text, lang, terms)
                    if not zh:
                        continue  # 沒翻出來就不顯示，不要拿外文頂替
                    self._live_next = time.time() + min(1.5, time.time() - began)
                    # 同一句還沒講完就顯示（以前要求「沒有更新的半句」，電腦慢時會翻好又全部丟掉）
                    if utt == self.utt:
                        self.b.live.emit("" if lang == "zh" else text, zh, who)
                        self._live_shown, self._live_len = True, len(zh)
                else:
                    _, text, tag, dur, who = job
                    tr = self.trans
                    terms = glossary.parse(self.cfg["glossary"])
                    lang = lang_of(tag, text, self.cfg["lang"])
                    text = numfix.fix(text, lang)
                    if lang == "ko" and self.source() == "audio":
                        text = kspace.fix(text, terms)
                    terms = names.with_names(text, lang, terms)
                    one = numfix.whole(text, lang) or names.single(text, lang, terms) if lang != "zh" else None
                    if one is None and lang in ("ko", "ja"):
                        one = phrases.whole(text, lang)  # 常用句：直接用內建的正確翻譯
                    # 整句講完：有開 Gemini 輔助翻譯就先用它（較通順），失敗再用電腦上的翻譯
                    from .llm import clean
                    zh = one or (self.gem.translate(text, lang, 1.5 if self.cfg["video"] else 2.5 if self.llm.ok else 6) if lang != "zh" else None)
                    zh = clean(zh, [b for _, b in terms]) if zh else None
                    if zh is None and lang != "zh":
                        def partial(t, o=text, w=who):  # 邊翻邊顯示，不用等整句
                            if self._live_shown and len(t) < self._live_len:
                                return  # 畫面上已經有更長的半句：不要縮回去重新長
                            self.b.live.emit(o, t, w)
                            self._live_shown = True
                        behind = sum(j[0] == "final" for j in list(self.tq.queue)) > 2  # 塞車時先用快的
                        zh = (None if behind else self.llm.translate(text, lang, terms, partial)) or self._nllb(tr, text, lang, terms)
                    if lang == "zh":
                        zh = glossary.zh_names(s2t.convert(text if self.cfg["lang"] == "yue" else s2t.mandarin(text)), terms)
                    elif zh and self.source() == "audio":
                        miss = numfix.lost(text, zh)  # 數字被翻掉了：補在後面，不要漏掉方位
                        if miss:
                            zh += "（" + "、".join(miss) + "）"
                    orig = "" if lang == "zh" else text
                    # 前半句已經即時顯示過，長句才只播最後一段；沒顯示過就整句播完
                    if zh:
                        self.b.final.emit(orig, zh, self._live_shown, who)
                    self._live_shown, self._live_len = False, 0
                    self.log.add(orig, zh, dur)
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


class Panel(QWidget):
    def __init__(self, c: Controller):
        super().__init__()
        self.c = c
        c.panel = self
        cfg = c.cfg
        self.setWindowTitle(f"{APP_NAME} 電腦版 v{VERSION}{BUILD}")
        self.setWindowIcon(make_icon(True))
        self.resize(520, 820)
        self.setStyleSheet("""
            QWidget{font-family:'Microsoft JhengHei UI';font-size:14px}
            QGroupBox{font-weight:bold;color:#B07F00;border:1px solid #ddd;border-radius:10px;margin-top:14px;padding:12px 10px 8px}
            QGroupBox::title{subcontrol-origin:margin;left:10px;padding:0 4px}
            QPushButton{padding:8px;border-radius:8px;background:#E9EDF2;color:#1A1A1A;border:1px solid #C5CCD6}
            QPushButton:hover{background:#D7DEE8}
            QPushButton:pressed{background:#C3CCD9}
            QPushButton:disabled{background:#F2F4F7;color:#8A8F96}
            QPushButton#main{background:#E0A800;color:#1A1A1A;font-size:16px;font-weight:bold;padding:12px;border:none}
            QPushButton#main:hover{background:#F0B800}
            QLabel#hint{color:#8A8F96;font-size:12.5px}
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

        # ① 開始
        g = QGroupBox("① 開始")
        gl = QVBoxLayout(g)
        self.status = QLabel(wordWrap=True)
        self.btn = QPushButton(objectName="main", clicked=c.toggle)
        self.stop_btn = QPushButton("完全停止（釋放記憶體）", clicked=c.stop)
        self.diag = hint("")
        gl.addWidget(self.status)
        gl.addWidget(self.diag)
        gl.addWidget(self.btn)
        gl.addWidget(self.stop_btn)
        gl.addWidget(hint("快捷鍵：在任何程式按 <b>Ctrl + Alt + Z</b> 開／關字幕；也可以點右下角工作列的「字」圖示。\n"
                          "字幕條可以用滑鼠拖曳位置。關掉這個視窗會縮到右下角，不會結束程式。"))
        v.addWidget(g)

        # ② 模型
        g = QGroupBox("② 模型（第一次需要下載）")
        gl = QVBoxLayout(g)
        self.mlabel = QLabel(wordWrap=True)
        self.bar = QProgressBar()
        self.dl_btn = QPushButton("下載模型（約 860MB）", clicked=self.download)
        gl.addWidget(self.mlabel)
        gl.addWidget(self.bar)
        gl.addWidget(self.dl_btn)
        gl.addWidget(hint("辨識：SenseVoice（中／英／日／韓／粵，自動判斷語言）；其他語言用 Whisper 多語言模型（選到才需要下載，約 375MB）；台語用 Breeze-ASR-26（選到才下載，約 1.6GB）。"
                          "翻譯：Meta NLLB-200（可選用騰訊 Hy-MT2）。全部在電腦上執行，不上傳、不限次數。下載中斷再按一次會接續。"))
        v.addWidget(g)

        # ③ 語言
        g = QGroupBox("③ 影片語言")
        gl = QVBoxLayout(g)
        src = self.src = QComboBox()
        srcs = [("audio", "字幕來源：聽聲音（影片沒有字幕時用）"), ("screen", "字幕來源：讀畫面字幕（影片本身有字幕時用，最準）")]
        for k, t in srcs:
            src.addItem(t, k)
        src.setCurrentIndex(0 if cfg["source"] == "audio" else 1)
        gl.addWidget(src)
        vid = QCheckBox("看影片低延遲（多用 CPU，玩遊戲時關掉）", checked=cfg["video"])
        vid.toggled.connect(lambda x: self.set_eco(x, "video"))
        gl.addWidget(vid)
        self.scr_box = QWidget()
        sl = QVBoxLayout(self.scr_box)
        sl.setContentsMargins(0, 0, 0, 0)
        auto = QCheckBox("自動找字幕位置（推薦）", checked=cfg["region_auto"])
        auto.toggled.connect(lambda x: self.set_restart("region_auto", x))
        sl.addWidget(auto)
        row = QHBoxLayout()
        row.addWidget(QPushButton("手動框選字幕範圍（3 秒後出現）", clicked=self.pick_region))
        row.addWidget(QPushButton("清除手動範圍", clicked=lambda: (cfg.set("region", None), self.relock())))
        sl.addLayout(row)
        self.scr_status = hint("")
        sl.addWidget(hint("讀影片上原本的字幕（YouTube CC、遊戲字幕）再翻成繁中，講話再快也不怕。"
                          "自動模式會找畫面上「一直在換、左右置中」的字，1～3 句後鎖定。找不準再手動框。"
                          "記得把翻譯字幕拖到不會蓋住原字幕的地方。第一次會自動下載文字辨識模型（約 20MB）。"))
        sl.addWidget(self.scr_status)
        gl.addWidget(self.scr_box)
        self.scr_box.setVisible(cfg["source"] == "screen")
        # 只聽某個程式（例如邊聽音樂邊看影集，只翻其中一個）
        self.app_box = QWidget()
        al = QVBoxLayout(self.app_box)
        al.setContentsMargins(0, 0, 0, 0)
        row2 = QHBoxLayout()
        self.app_pick = QComboBox()
        self.app_pick.setMinimumWidth(260)
        # 可以直接打字搜尋（例如打 chrome、spotify），清單會篩出含這幾個字的程式
        self.app_pick.setEditable(True)
        self.app_pick.setInsertPolicy(QComboBox.NoInsert)
        self.app_pick.lineEdit().setPlaceholderText("打字搜尋程式，例如 chrome")
        comp = self.app_pick.completer()
        comp.setFilterMode(Qt.MatchContains)
        comp.setCompletionMode(comp.CompletionMode.PopupCompletion)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        row2.addWidget(self.app_pick)
        row2.addWidget(QPushButton("重新整理", clicked=self.fill_apps))
        al.addLayout(row2)
        al.addWidget(QPushButton("聽我平常的瀏覽器（不用登入）", clicked=self.listen_browser))
        al.addWidget(hint("直接翻你現在開著的 Chrome／Edge，例如已經登入的 Discord 網頁。會聽到裡面所有分頁的聲音，"
                          "其他分頁不要播聲音，或在分頁上按右鍵選「將網站設為靜音」。"))
        row3 = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("貼上網址（留空＝YouTube）")
        self.url.returnPressed.connect(self.open_window)
        row3.addWidget(self.url, 1)
        row3.addWidget(QPushButton("另開視窗翻", clicked=self.open_window))
        al.addLayout(row3)
        al.addWidget(hint("另開獨立視窗，只聽那一頁，關掉就停止。它沒有你平常的登入，需要登入的網站第一次要重新登入。"))
        al.addWidget(hint("選「整台電腦」就是全部聲音都翻。選某個程式就只翻它的聲音（例如只翻 Chrome，不翻 Spotify 的音樂）。"
                          "清單是目前有開著聲音的程式，找不到就先讓它播放再按「重新整理」。"
                          "需要 Windows 11（或 Windows 10 build 20348 以上），不支援時會自動改回整台電腦。"
                          ""))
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
        lang = QComboBox()
        keys = list(LANGS)
        for k in keys:
            lang.addItem(LANGS[k], k)
        lang.setCurrentIndex(keys.index(cfg["lang"]) if cfg["lang"] in keys else 0)
        self.lang_hint = hint("")
        lang.currentIndexChanged.connect(lambda i: (self.set_restart("lang", keys[i]), self.lang_note(), self.refresh_model()))
        gl.addWidget(lang)
        gl.addWidget(self.lang_hint)
        gem = QCheckBox("Gemini 輔助翻譯（翻得比較通順自然）", checked=cfg["gemini_tr"])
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
        gb.addWidget(hint("辨識照樣在電腦上做，只把辨識好的「一句文字」送給 Gemini 翻譯，不送聲音、額度很省。"
                          "講到一半的字幕先用電腦翻譯，整句講完再換成 Gemini 的版本；常用句和重複的句子不會送出。額度用完會自動換 Gemma 4（同一把金鑰），再不行才用電腦翻譯。免費版送出的文字，Google 可能用來改進產品。"))
        gem_box.setVisible(cfg["gemini_tr"])
        gem.toggled.connect(lambda x: (cfg.set("gemini_tr", x), gem_box.setVisible(x)))
        gl.addWidget(QPushButton("自訂詞庫（固定人名、王名、遊戲用語的翻法）", clicked=self.edit_glossary))
        hq = QCheckBox("韓文高精準辨識（很吃 CPU，通常不需要）", checked=cfg["ko_hq"])
        mt = QCheckBox("改用 Hy-MT2 翻譯（較準，需下載 1.1GB）", checked=cfg["hymt"])
        mt.toggled.connect(lambda x: (self.set_restart("hymt", x), self.refresh_model()))
        gl.addWidget(mt)
        gl.addWidget(hint("Gemini 額度用完時由它接手，語意最接近 Gemini。會多用約 2GB 記憶體。"))
        col = QCheckBox("不同聲線用不同顏色", checked=cfg["spk_color"])
        col.toggled.connect(lambda x: self.set_restart("spk_color", x))
        gl.addWidget(col)
        spk = QCheckBox("不同人接著講話時自動拆句", checked=cfg["split_spk"])
        spk.toggled.connect(lambda x: self.set_restart("split_spk", x))
        gl.addWidget(spk)
        hq.toggled.connect(lambda x: (self.set_restart("ko_hq", x), self.lang_note(), self.refresh_model()))
        gl.addWidget(hq)
        gl.addWidget(gem)
        gl.addWidget(gem_box)
        gl.addWidget(QPushButton("進階：用擴充功能翻平常的分頁", clicked=self.install_ext))
        gl.addWidget(hint("想更準的小技巧：① 韓國人的 Discord 或直播請選「韓文」，短句才不會被聽成日文；日文影片或日本人的語音請選「日文」；其他用「自動偵測」；"
                          "② 影片有 CC 字幕時改用「讀畫面字幕」；③ 打開 Gemini 輔助翻譯。"))
        self.lang_note()
        v.addWidget(g)

        # ④ 字幕樣式
        g = QGroupBox("④ 字幕樣式")
        gl = QVBoxLayout(g)
        bi = QCheckBox("中文＋原文雙語同步（原文在上，中文在下）", checked=cfg["bilingual"])
        bi.toggled.connect(lambda x: (cfg.set("bilingual", x), self.preview()))
        gl.addWidget(bi)
        gl.addWidget(QLabel("字幕更新方式"))
        mode = QComboBox()
        modes = [("smooth", "平穩（推薦）：約 1.5 秒更新、字幕框不縮放"), ("fast", "最快：每 0.6 秒更新"),
                 ("stable", "講完一句才顯示：最不晃眼")]
        for k, t in modes:
            mode.addItem(t, k)
        mode.setCurrentIndex([k for k, _ in modes].index(cfg["live_mode"]))
        mode.currentIndexChanged.connect(lambda i: cfg.set("live_mode", modes[i][0]))
        gl.addWidget(mode)
        eco = QCheckBox("遊戲模式（省 CPU、讓遊戲優先，字幕會稍慢）", checked=cfg.get("eco", True))
        eco.toggled.connect(self.set_eco)
        gl.addWidget(eco)
        gl.addWidget(QLabel("字型"))
        font = QComboBox()
        for name, _, _ in FONTS:
            font.addItem(name)
        font.setCurrentIndex(cfg["font"])
        font.currentIndexChanged.connect(lambda i: (cfg.set("font", i), self.restyle()))
        gl.addWidget(font)
        gl.addLayout(self.slider("字級", "size", 18, 60, "px"))
        gl.addLayout(self.slider("底色深淺", "bg", 0, 90, "%"))
        lock = QCheckBox("鎖定字幕（滑鼠點擊穿透，不擋操作）", checked=cfg["lock"])
        lock.toggled.connect(lambda x: (cfg.set("lock", x), self.restyle()))
        gl.addWidget(lock)
        row = QHBoxLayout()
        row.addWidget(QPushButton("預覽字幕樣式", clicked=self.preview))
        row.addWidget(QPushButton("字幕位置重設", clicked=self.reset_pos))
        gl.addLayout(row)
        v.addWidget(g)

        # ⑤ 字幕紀錄
        g = QGroupBox("⑤ 字幕紀錄")
        gl = QVBoxLayout(g)
        rec = QCheckBox("自動記錄字幕（原文＋繁中，可匯出 TXT／SRT）", checked=cfg["record"])
        rec.toggled.connect(lambda x: cfg.set("record", x))
        gl.addWidget(rec)
        self.tlist = QListWidget()
        self.tlist.setMaximumHeight(80)
        self.tlist.currentRowChanged.connect(lambda _: self.show_lines(True))
        gl.addWidget(self.tlist)
        self.tabs = QTabWidget()
        self.pages = []
        for name in ("翻譯", "原文"):
            page = QPlainTextEdit(readOnly=True)
            page.setMinimumHeight(220)
            self.tabs.addTab(page, name)
            self.pages.append(page)
        self._shown = None  # 目前顯示的（檔案, 大小）
        gl.addWidget(self.tabs)
        row = QHBoxLayout()
        for t, k in (("存 TXT", "txt"), ("存 SRT 雙語", "srt2"), ("存 SRT 中文", "srt1")):
            row.addWidget(QPushButton(t, clicked=lambda _=False, k=k: self.export(k)))
        gl.addLayout(row)
        gl.addWidget(QPushButton("打開匯出資料夾", clicked=lambda: (EXPORT_DIR.mkdir(parents=True, exist_ok=True),
                                                                 os.startfile(str(EXPORT_DIR)))))
        gl.addWidget(hint("存到「文件 → 即時繁中字幕」。時間從開始字幕起算，SRT 搭配原影片時可能需在播放器調整延遲。"))
        v.addWidget(g)

        g = QGroupBox("說明")
        gl = QVBoxLayout(g)
        gl.addWidget(hint("• 抓的是「電腦正在播放的聲音」：瀏覽器、PotPlayer、VLC、LINE 通話、遊戲都可以。\n"
                          "• 有些串流平台的影片聲音照樣會被抓到，但請尊重各平台使用規範。\n"
                          "• 遊戲請用「無邊框視窗」模式，獨佔全螢幕時字幕可能被蓋住。\n"
                          f"• GPLv3 開源｜簡繁字典 OpenCC｜辨識 SenseVoice｜翻譯 NLLB-200（CC-BY-NC，限非商業使用）"))
        v.addWidget(g)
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
        self.act_toggle = QAction("開始字幕", self, triggered=c.toggle)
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

    def showEvent(self, e):
        super().showEvent(e)
        m = self._outer.contentsMargins()
        need = self._body.minimumSizeHint().width() + self.style().pixelMetric(QStyle.PM_ScrollBarExtent) + m.left() + m.right() + 4
        room = self.screen().availableGeometry().width() - 40
        self.setMinimumWidth(min(need, room))

    def slider(self, label, key, lo, hi, unit):
        row = QHBoxLayout()
        lab = QLabel(f"{label}：{self.c.cfg[key]}{unit}")
        s = QSlider(Qt.Horizontal, minimum=lo, maximum=hi, value=int(self.c.cfg[key]))

        def changed(x):
            lab.setText(f"{label}：{x}{unit}")
            self.c.cfg.set(key, x)
            self.restyle()
        s.valueChanged.connect(changed)
        row.addWidget(lab)
        row.addWidget(s, 1)
        return row

    def set_eco(self, on, key="eco"):
        self.c.cfg.set(key, on)
        apply_priority(self.c.cfg)
        self.c.trans = None  # 翻譯模型要用新的執行緒數重新載入
        if self.c.alive:
            self.c.restart()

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
        self.app_pick.addItem("要聽的聲音：整台電腦（全部）", "")
        names = audio_apps()
        if cur and cur not in names:
            names.insert(0, cur)
        for n in names:
            self.app_pick.addItem(f"只聽：{n}", n)
        self.app_pick.setCurrentIndex(max(0, self.app_pick.findData(cur)))
        self.app_pick.blockSignals(False)

    def listen_browser(self):
        from .proccap import my_browser
        name = my_browser()
        if not name:
            QMessageBox.information(self, APP_NAME, "沒有找到開著的瀏覽器，請先打開 Chrome 或 Edge。")
            return
        c = self.c
        self.src.setCurrentIndex(0)
        c.cfg.set("source", "audio")
        c.cfg.set("only_proc", name)
        self.fill_apps()
        if c.alive:
            c.stop()
        QTimer.singleShot(300, c.start)

    def open_window(self):
        try:
            self.c.open_window(self.url.text())
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"無法開啟專用視窗：{e}")

    def install_ext(self):
        try:
            path = tabcap.export_extension()
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"無法建立擴充功能資料夾：{e}")
            return
        QApplication.clipboard().setText(str(path))
        QMessageBox.information(self, APP_NAME, (
            "只要裝一次：\n\n"
            "1. Chrome 網址列輸入 chrome://extensions（Edge 是 edge://extensions）\n"
            "2. 打開右上角的「開發人員模式」\n"
            "3. 按「載入未封裝項目」，在資料夾欄位貼上路徑（已經幫你複製好）：\n"
            f"{path}\n"
            "4. 按瀏覽器右上角的拼圖圖示，把「字」釘選出來\n\n"
            "使用：只要這個程式開著，到要翻的分頁按一下「字」，字幕就會自動開始，只聽那一頁。"
            "再按一次停止，在別的分頁按就會換過去。"))

    def edit_glossary(self):
        cfg = self.c.cfg
        d = QDialog(self)
        d.setWindowTitle("自訂詞庫")
        d.resize(460, 520)
        v = QVBoxLayout(d)
        v.addWidget(QLabel("一行一個，格式：原文=中文，例如 보스=王。\n"
                           "只寫名字、不加等號，就會照原文顯示不翻譯，例如 민수。\n"
                           "辨識常聽錯的字也可以加，例如把聽錯的寫法也對到同一個中文。", wordWrap=True))
        box = QPlainTextEdit(cfg["glossary"])
        v.addWidget(box)

        def add_game():
            box.setPlainText(glossary.with_game_terms(box.toPlainText()))
        v.addWidget(QPushButton("補回內建的韓文遊戲用語", clicked=add_game))
        v.addWidget(QLabel("內容說明（選填，只有開 Gemini 輔助翻譯時有用）"))
        topic = QLineEdit(cfg["topic"])
        topic.setPlaceholderText("例如：HIT2 遊戲的 Discord 語音，血盟成員討論打王")
        v.addWidget(topic)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("儲存")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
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
        if self.c.cfg["source"] == "screen":
            self.lang_hint.setText("讀畫面支援：中、英、日、韓、俄、阿拉伯、印地、泰文，以及法德西越印尼等拉丁字母語言。"
                                   "「自動偵測」時拉丁字母一律當英文，看法文、西班牙文等請直接選該語言。")
        elif self.c.cfg["lang"] == "nan":
            self.lang_hint.setText("台語用聯發科 Breeze-ASR-26 模型，聽台語直接寫成中文字（夾雜華語也可以）。"
                                   "模型較大，講完一句才出字，建議 8 核心以上的電腦；第一次要在 ② 下載約 1.6GB。準確度約七成，俗語、人名可能寫錯。")
        elif need_whisper(self.c.cfg["lang"]):
            self.lang_hint.setText("這個語言用 Whisper 多語言模型（約 99 種語言），比較慢，講完一句才出字。第一次要在 ② 下載約 375MB。")
        elif self.c.cfg["lang"] == "ko" and self.c.cfg["ko_hq"]:
            self.lang_hint.setText("邊講邊出字用 SenseVoice，整句講完改用較準的 Qwen3-ASR。整句英文或中文也會自動分辨。"
                                   "要在 ② 下載約 940MB，還沒下載時先用一般模型；遊戲變卡就把下面的「韓文高精準辨識」關掉。")
        else:
            self.lang_hint.setText(("選「韓文」時，整句中文、英文也會自動分辨，而且不會把短句誤聽成日文。" if self.c.cfg["lang"] == "ko" else "選「日文」時，短句比「自動偵測」不容易聽錯。日文建議到 ② 開啟高品質翻譯（Hy-MT2），語意會準很多。" if self.c.cfg["lang"] == "ja" else "") + "中英日韓粵用 SenseVoice，快、可以邊講邊出字。其他語言請在選單選擇，或選「自動偵測（全部語言）」。")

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
        s.sentence("This is how your subtitles will look.", "這是字幕的樣子，一次只會顯示一句")
        if not self.c.running:
            QTimer.singleShot(6000, lambda: (not self.c.running) and s.hide())

    def download(self):
        self.c.downloader.start(lambda ok: self.c.alive and self.c.llm.ensure())

    def show_diag(self):
        """一眼看出卡在哪：有沒有聲音進來、有沒有辨識到、最近的訊息"""
        c, a = self.c, self.c.asr
        out = []
        if c.running and a:
            out.append("聲音：" + ("有收到" if a.level > 0.003 else "沒有（網頁沒放出聲音：在網頁按 F5 重新整理，或檢查網站的輸出裝置）" if c.win_mode or (c.cfg["only_proc"] or "") in BROWSERS else "沒有（播放看看；或來源選錯程式）"))
            out.append(f"已辨識 {a.count} 句")
            if self.c.cfg["lang"] == "ko" and self.c.cfg["ko_hq"]:
                out.append("韓文高精準：" + ("使用中" if a.hq else "未使用，先用一般模型"))
        if c.running and c.cfg["hymt"] and c.cfg["lang"] not in ("zh", "yue", "nan"):
            out.append("高品質翻譯：" + (f"使用中（約 {c.llm.speed:.1f} 秒）" if c.llm.ok else "載入中" if models.ready("hymt") and not c.llm.failed else "還沒下載，先用一般翻譯" if not models.ready("hymt") else "無法使用"))
        if c.running and c.gem.enabled():
            out.append("Gemini：" + c.gem.status())
        if c.last_notice:
            out.append("訊息：" + c.last_notice)
        self.diag.setText("｜".join(out))

    def refresh_model(self):
        self.show_diag()
        d = self.c.downloader
        self.mlabel.setText(d.text())
        if self.c.screen:
            self.scr_status.setText("狀態：" + self.c.screen.status)
        ready = models.all_ready(self.c.cfg["lang"], self.c.cfg["source"], models.extras(self.c.cfg))
        name, size = models.missing(self.c.cfg["lang"], self.c.cfg["source"], models.extras(self.c.cfg))
        self.dl_btn.setText(f"下載{name}（{size}）")
        self.dl_btn.setVisible(not ready)
        self.dl_btn.setEnabled(not d.running)
        self.bar.setVisible(d.running)
        if d.total:
            self.bar.setMaximum(100)
            self.bar.setValue(int(d.done * 100 / d.total))

    def refresh(self):
        c = self.c
        if c.running:
            where = f"，只聽分頁：{c.tab_title}" if c.tab_mode else "，只聽專用視窗" if c.win_mode else ""
            self.status.setText(f"● 字幕執行中（{LANG_LABEL[c.cfg['lang']]} → 繁中{where}）")
            self.btn.setText("暫停字幕（Ctrl+Alt+Z）")
        elif c.alive:
            self.status.setText("● 字幕暫停中")
            self.btn.setText("繼續字幕（Ctrl+Alt+Z）")
        else:
            self.status.setText("字幕未開啟")
            self.btn.setText("開始上字幕（Ctrl+Alt+Z）")
        self.stop_btn.setVisible(c.alive)
        self.act_toggle.setText(self.btn.text())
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
        it.setText(transcript.label(f))
        for p, pick in zip(self.pages, (lambda o, z: z or "（沒有翻出來）", lambda o, z: o or z)):
            bar = p.verticalScrollBar()
            old, bottom = bar.value(), bar.value() >= bar.maximum() - 4
            p.setPlainText("\n".join(f"[{transcript._hms(st, False)}] {pick(o, z)}" for st, _, o, z in rows))
            bar.setValue(old if same and not bottom else bar.maximum())  # 往上翻舊的時候不要被拉走

    def reload_list(self):
        self.tlist.clear()
        for f in transcript.sessions()[:20]:
            it = QListWidgetItem(transcript.label(f))
            it.setData(Qt.UserRole, str(f))
            self.tlist.addItem(it)
        if self.tlist.count():
            self.tlist.setCurrentRow(0)

    def export(self, kind):
        it = self.tlist.currentItem()
        if not it:
            QMessageBox.information(self, APP_NAME, "還沒有字幕紀錄")
            return
        from pathlib import Path
        dest = transcript.export(Path(it.data(Qt.UserRole)), kind)
        QMessageBox.information(self, APP_NAME, f"已存到：\n{dest}")

    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        e.ignore()
        self.hide()
        self.tray.showMessage(APP_NAME, "已縮到右下角，按 Ctrl+Alt+Z 開關字幕", make_icon(True), 3000)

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
