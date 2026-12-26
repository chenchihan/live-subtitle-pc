"""置頂透明字幕條：一次一句、一定一行，可中文＋原文雙語、描邊字、半透明底、可拖曳、可點擊穿透。"""
import time
from collections import deque

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

FONTS = [("黑體（標準清爽）", "Microsoft JhengHei UI", QFont.DemiBold),
         ("明體（電影質感）", "PMingLiU", QFont.Bold),
         ("粗黑體（醒目好讀）", "Microsoft JhengHei UI", QFont.Black)]
# 不同人的字幕顏色；白色＝還認不出是誰
VOICE = ["#FFD84D", "#6FD3FF", "#8CF28C", "#FF9EC7", "#FFA552", "#C9A6FF", "#5FF0D0", "#FF8A80"]
MARKS = "，。！？；：、,!?;: "


class SubtitleWindow(QWidget):
    def __init__(self, cfg):
        super().__init__(None)
        self.cfg = cfg
        self.zh = ""
        self.orig = ""
        self.who = None
        self.queue = deque()
        self.showing = False
        self._shown_at = 0.0
        self._sticky_w = 0.0
        self.sticky = False
        self._drag = None
        self._painted = []
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._apply_flags()
        self.hide_timer = QTimer(self, singleShot=True, timeout=self._clear)
        self.next_timer = QTimer(self, singleShot=True, timeout=self._next)
        self.restyle()

    # ---------- 視窗 ----------
    def _apply_flags(self):
        f = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        if self.cfg["lock"]:
            f |= Qt.WindowTransparentForInput
        vis = self.isVisible()
        self.setWindowFlags(f)
        if vis:
            self.show()

    def place(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        w = int(scr.width() * 0.92)
        h = int(self.zh_font.pixelSize() * 1.6 + self.or_font.pixelSize() * 1.7 + 24)
        self.resize(w, h)
        pos = self.cfg.get("pos")
        if pos:
            self.move(QPoint(*pos))
        else:
            self.move(scr.x() + (scr.width() - w) // 2, scr.y() + scr.height() - h - int(scr.height() * 0.06))

    def restyle(self):
        _, fam, wt = FONTS[self.cfg["font"] % 3]
        self.zh_font = QFont(fam)
        self.zh_font.setPixelSize(int(self.cfg["size"]))
        self.zh_font.setWeight(wt)
        self.zh_font.setLetterSpacing(QFont.PercentageSpacing, 104)
        self.or_font = QFont("Segoe UI")
        self.or_font.setPixelSize(int(self.cfg["size"] * 0.68))
        self._apply_flags()
        self.place()
        self.update()

    def max_text_w(self):
        return self.width() - 40

    # ---------- 斷句（一定一行） ----------
    def _fits(self, s, font):
        return QFontMetricsF(font).horizontalAdvance(s) <= self.max_text_w()

    def tail(self, s, font):
        if self._fits(s, font):
            return s
        i = 0
        while i < len(s) and not self._fits("…" + s[i:], font):
            i += 1
        return "…" + s[i:]

    def split(self, s):
        s = s.strip().rstrip("。.，,")
        out = []
        while s:
            if self._fits(s, self.zh_font):
                out.append(s)
                break
            e = 1
            while e < len(s) and self._fits(s[:e + 1], self.zh_font):
                e += 1
            cut = e
            for k in range(e, max(1, int(e * 0.55)) - 1, -1):
                if s[k - 1] in MARKS:
                    cut = k
                    break
            out.append(s[:cut].strip().rstrip("，,、"))
            s = s[cut:].lstrip("，。, 、")
        return [x for x in out if x.strip()]

    def _split_orig(self, orig, n):
        if not orig:
            return []
        if n <= 1:
            return [self.tail(orig, self.or_font)]
        spaced = " " in orig
        toks = orig.split() if spaced else list(orig)
        per = max(1, -(-len(toks) // n))
        return [self.tail((" " if spaced else "").join(toks[i:i + per]), self.or_font)
                for i in range(0, len(toks), per)]

    # ---------- 顯示 ----------
    def _set(self, zh, orig, who=None):
        self.who = who
        self.zh, self.orig = zh, (orig if self.cfg["bilingual"] else "")
        if not self.isVisible():
            self.show()
        self.update()

    def _clear(self):
        self.sticky = False
        self._sticky_w = 0
        self.zh = self.orig = ""
        self.update()

    def notice(self, msg):
        self.queue.clear(); self.next_timer.stop(); self.showing = False
        self.sticky = False
        self._set(self.tail(msg, self.zh_font)[:80], "")
        self.hide_timer.start(5000)

    def _hold(self):
        """整句字幕至少留 1 秒，還有排隊的句子就先播完，才不會看起來像漏掉"""
        return self.showing and (self.queue or time.time() - self._shown_at < 1.0)

    def live(self, orig, zh, who=None):
        if self._hold():
            return
        self.queue.clear(); self.next_timer.stop(); self.showing = False
        if orig.strip() == zh.strip():
            orig = ""
        self.sticky = True
        self._set(self.tail(zh or orig, self.zh_font), self.tail(orig, self.or_font) if zh else "", who)
        self.hide_timer.start(4000)

    def sentence(self, orig, zh, was_live=False, who=None):
        if not zh and not orig:
            return
        if orig.strip() == zh.strip():
            orig = ""
        parts = self.split(zh or orig)
        oparts = self._split_orig(orig, len(parts))
        hold = self._hold()
        if not hold:
            self.queue.clear(); self.next_timer.stop(); self.showing = False
        start = len(parts) - 1 if was_live else 0
        for i, p in enumerate(parts):
            if i >= start:
                ms = max(1000, min(4000, 700 + len(p) * 150))
                self.queue.append((p, oparts[i] if i < len(oparts) else "", ms, who))
        while len(self.queue) > 5:  # 落後太多：略過最舊的（紀錄裡仍找得到）
            self.queue.popleft()
        if hold:
            left = 1000 - int((time.time() - self._shown_at) * 1000)
            self.next_timer.start(max(1, min(left, max(0, self.next_timer.remainingTime()))))
        else:
            self._next()

    def _next(self):
        self.showing = False
        if not self.queue:
            return
        p, o, ms, who = self.queue.popleft()
        self.showing = True
        self.sticky = False
        self._sticky_w = 0
        self._shown_at = time.time()
        self._set(p, o, who)
        if self.queue:  # 後面還有句子就播快一點
            ms = max(1000, ms // (1 + len(self.queue)))
        self.next_timer.start(ms)
        self.hide_timer.start(ms + 2500)

    # ---------- 繪製：描邊字＋半透明圓角底 ----------
    def _draw_line(self, p, text, font, cy, fill, stroke_ratio):
        fm = QFontMetricsF(font)
        tw = fm.horizontalAdvance(text)
        box_w = tw + 28
        if self.sticky and font is self.zh_font:
            self._sticky_w = max(self._sticky_w, box_w)
            box_w = self._sticky_w
        x0 = (self.width() - box_w) / 2
        h = fm.height() + 8
        rect = QRectF(x0, cy, box_w, h)
        self._painted.append(rect)
        a = int(self.cfg["bg"] * 2.55)
        if a > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(rect, 8, 8)
        path = QPainterPath()
        path.addText(x0 + 14, cy + 4 + fm.ascent(), font, text)
        p.setPen(QPen(QColor(0, 0, 0, 230), font.pixelSize() * stroke_ratio, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawPath(path)
        return h

    def paintEvent(self, _):
        if not self.zh and not self.orig:
            return
        self._painted = []
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        zh_h = QFontMetricsF(self.zh_font).height() + 8
        y = self.height() - zh_h - 4
        if self.orig:
            oh = QFontMetricsF(self.or_font).height() + 8
            self._draw_line(p, self.orig, self.or_font, y - oh - 4, QColor(232, 232, 232), 0.14)
        if self.zh:
            self._draw_line(p, self.zh, self.zh_font, y, QColor("white" if self.who is None else VOICE[self.who % len(VOICE)]), 0.14)
        p.end()

    def drawn_rect(self):
        """目前畫出字幕的範圍（螢幕座標，邏輯像素）；沒有字幕回 None。讀畫面模式用來排除自己的字"""
        if not self.isVisible() or not (self.zh or self.orig) or not self._painted:
            return None
        r = self._painted[0]
        for x in self._painted[1:]:
            r = r.united(x)
        tl = self.mapToGlobal(r.topLeft().toPoint())
        return (tl.x(), tl.y(), r.width(), r.height())

    # ---------- 拖曳 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.cfg.set("pos", [self.x(), self.y()])
