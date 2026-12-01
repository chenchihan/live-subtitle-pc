"""讀畫面字幕：截取螢幕 → 只看字幕範圍（自動找或手動框）→ RapidOCR 電腦上文字辨識 → 交給翻譯。

影片本身有字幕（YouTube CC、遊戲字幕）時最準，講話再快也不怕。
"""
import threading
import time

import numpy as np

from .paths import MODEL_DIR

# 影片語言 → RapidOCR（PP-OCRv5 mobile）文字辨識模型
OCR_LANG = {
    "auto": "ch", "multi": "ch", "ja": "ch", "zh": "ch", "yue": "ch", "nan": "ch",  # v5 中文模型同時認得中、日、英
    "en": "en", "ko": "korean",
    "ru": "cyrillic", "uk": "cyrillic", "ar": "arabic", "hi": "devanagari", "th": "th",
}


def ocr_lang(lang: str) -> str:
    return OCR_LANG.get(lang, "latin")  # 法德西越印尼等拉丁字母語言


def make_engine(lang: str, model_dir: str):
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    return RapidOCR(params={
        "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
        "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
        "Rec.lang_type": LangRec(ocr_lang(lang)),
        "Global.model_root_dir": model_dir, "Global.log_level": "error"})


def _norm(t: str) -> str:
    return "".join(c for c in t if c.isalnum()).lower()


class ScreenReader:
    def __init__(self, cfg, on_text, on_notice, own_rect):
        """own_rect()：回傳自己字幕在螢幕上的範圍（比例 l,t,r,b）或 None"""
        self.cfg = cfg
        self.on_text = on_text
        self.on_notice = on_notice
        self.own_rect = own_rect
        self.running = False
        self.paused = False
        self.status = "讀畫面：準備中…"
        self.frames = 0
        self.history = []      # 最近幾張畫面出現過的文字
        self.band = None       # 自動鎖定的字幕範圍（比例 l,t,r,b）
        self.cand = None
        self.cand_hits = 0
        self.prev_key = ""
        self.last_emit_key = ""
        self.last_emit = 0.0
        self.last_read = time.time()
        self.last_hash = None
        self.warned = False

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="screen-ocr").start()

    def stop(self):
        self.running = False

    def relock(self):
        self.band, self.cand, self.cand_hits, self.history = None, None, 0, []

    def _run(self):
        try:
            import mss
            self.on_notice("載入文字辨識模型中（第一次會自動下載約 20MB）…")
            (MODEL_DIR / "ocr").mkdir(parents=True, exist_ok=True)
            eng = make_engine(self.cfg["lang"], str(MODEL_DIR / "ocr"))
            self.on_notice("讀畫面字幕中：請把這行字幕拖到不會蓋住原字幕的地方")
        except Exception as e:
            self.status = f"讀畫面啟動失敗：{e}"
            self.on_notice(f"讀畫面啟動失敗：{e}")
            return
        with mss.mss() as sct:
            mon = sct.monitors[1]  # 主螢幕
            while self.running:
                t0 = time.time()
                if not self.paused:
                    try:
                        self._step(sct, mon, eng)
                    except Exception as e:
                        self.status = f"讀畫面錯誤：{e}"
                time.sleep(max(0.05, 0.5 - (time.time() - t0)))

    def _step(self, sct, mon, eng):
        W, H = mon["width"], mon["height"]
        manual = self.cfg.get("region")
        auto = self.cfg.get("region_auto", True) and not manual
        scanning = auto and self.band is None
        l, t, r, b = manual if not auto else (self.band or (0.0, 0.03, 1.0, 1.0))
        box = {"left": mon["left"] + int(l * W), "top": mon["top"] + int(t * H),
               "width": max(8, int((r - l) * W)), "height": max(8, int((b - t) * H))}
        img = np.array(sct.grab(box))[:, :, :3][:, :, ::-1].copy()  # BGRA → RGB
        ch, cw = img.shape[:2]

        # 把自己的字幕塗黑，避免讀到自己翻出來的字
        own = self.own_rect()
        if own:
            ox0, oy0 = int(own[0] * W) - box["left"] + mon["left"] - 6, int(own[1] * H) - box["top"] + mon["top"] - 6
            ox1, oy1 = int(own[2] * W) - box["left"] + mon["left"] + 6, int(own[3] * H) - box["top"] + mon["top"] + 6
            img[max(0, oy0):max(0, oy1), max(0, ox0):max(0, ox1)] = 0

        # 字幕範圍很矮時放大兩倍再辨識（小字比較不會認錯）；全畫面掃描用原解析度
        scale = 1.0
        if not scanning and ch < 140:
            img = np.ascontiguousarray(np.repeat(np.repeat(img, 2, axis=0), 2, axis=1))
            scale = 2.0
        h = hash(img[::8, ::8].tobytes())
        if h == self.last_hash:
            self._idle()
            return
        self.last_hash = h
        self.frames += 1

        res = eng(img)
        lines = []
        if res.txts:
            scores = res.scores or [1.0] * len(res.txts)
            for txt, bx, sc in zip(res.txts, res.boxes, scores):
                if sc < 0.6:  # 信心太低的多半是認錯，丟掉
                    continue
                xs, ys = [p[0] / scale for p in bx], [p[1] / scale for p in bx]
                lines.append((txt, min(xs), min(ys), max(xs), max(ys)))
        lines.sort(key=lambda x: x[2])

        if scanning:
            pick = self._detect(lines, cw, ch)
            if pick:
                top, bot = min(x[2] for x in pick), max(x[4] for x in pick)
                lh = max(x[4] - x[2] for x in pick)
                c = (0.02, (box["top"] - mon["top"] + top - lh * 1.6) / H, 0.98,
                     (box["top"] - mon["top"] + bot + lh * 0.8) / H)
                if self.cand and abs((self.cand[1] + self.cand[3]) / 2 - (c[1] + c[3]) / 2) < 0.08:
                    self.cand_hits += 1
                else:
                    self.cand_hits = 1
                self.cand = c
                if self.cand_hits >= 2:
                    self.band = (c[0], max(0.03, c[1]), c[2], min(1.0, c[3]))
                    self.on_notice("已自動找到字幕位置")
            use = pick
        else:
            use = lines

        joined = "".join(x[0] for x in use)
        latin = sum(c.isascii() and c.isalpha() for c in joined) > len(joined) / 2
        text = (" " if latin else "").join(x[0].strip() for x in use).strip()
        key = _norm(text)
        mode = "手動範圍" if not auto else ("自動（已找到字幕位置）" if self.band else "自動找字幕位置中")
        if len(key) >= 2:
            info = f"最後讀到：{text[:30]}"
        elif lines and scanning:
            info = "畫面上有字，但還沒找到在變動的字幕"
        elif lines:
            info = "範圍內的字太短"
        else:
            info = "範圍內沒有讀到字"
        self.status = f"已讀 {self.frames} 張畫面｜{mode}｜{info}"
        if len(key) < 2:
            self.prev_key = ""
            self._idle()
            return
        self.last_read = time.time()
        stable = key == self.prev_key
        self.prev_key = key
        if key == self.last_emit_key:
            return
        if not stable:  # 同一句連續讀到兩次一樣才顯示，避免抓到變到一半的字幕
            return
        self.last_emit_key, self.last_emit = key, time.time()
        self.on_text(text)

    def _detect(self, lines, w, h):
        """字幕的特徵：一直在換、左右置中；固定不動的標題、按鈕、留言會被排除"""
        keys = {_norm(x[0]) for x in lines if len(_norm(x[0])) >= 2}
        seen = set().union(*self.history) if self.history else set()
        self.history = (self.history + [keys])[-4:]
        if len(self.history) < 2:
            return []
        fresh = [x for x in lines
                 if len(_norm(x[0])) >= 2 and _norm(x[0]) not in seen
                 and abs((x[1] + x[3]) / 2 - w / 2) < w * 0.22
                 and (x[3] - x[1]) > w * 0.05 and (x[4] - x[2]) < h * 0.12]
        if not fresh:
            return []
        groups = []
        for x in fresh:
            if groups and x[2] - groups[-1][-1][4] < (groups[-1][-1][4] - groups[-1][-1][2]) * 1.5:
                groups[-1].append(x)
            else:
                groups.append([x])
        return max(groups, key=lambda g: sum(len(x[0]) for x in g))

    def _idle(self):
        if self.band and time.time() - self.last_read > 25:   # 25 秒讀不到：重新自動找
            self.relock()
            self.last_read = time.time()
        if not self.warned and time.time() - self.last_read > 20:
            self.warned = True
            self.on_notice("還沒讀到字幕：確認影片有開字幕，或在設定視窗「手動框選字幕範圍」")


class RegionPicker:
    """全螢幕半透明視窗，用滑鼠拉出原字幕所在的範圍"""

    def __init__(self, cfg, on_done=None):
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
        from PySide6.QtWidgets import QWidget

        outer = self

        class W(QWidget):
            def __init__(self):
                super().__init__(None)
                self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
                self.setAttribute(Qt.WA_TranslucentBackground)
                self.setCursor(Qt.CrossCursor)
                self.setGeometry(QGuiApplication.primaryScreen().geometry())
                r = cfg.get("region")
                g = self.rect()
                self.sel = QRect(int(r[0] * g.width()), int(r[1] * g.height()),
                                 int((r[2] - r[0]) * g.width()), int((r[3] - r[1]) * g.height())) if r else QRect()
                self.start = None

            def paintEvent(self, _):
                p = QPainter(self)
                p.fillRect(self.rect(), QColor(0, 0, 0, 110))
                if not self.sel.isNull():
                    p.setCompositionMode(QPainter.CompositionMode_Clear)
                    p.fillRect(self.sel, Qt.transparent)
                    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                    p.setPen(QPen(QColor("#E0A800"), 3))
                    p.drawRect(self.sel)
                p.setPen(QColor("white"))
                f = p.font()
                f.setPixelSize(22)
                p.setFont(f)
                p.drawText(self.rect().adjusted(0, 60, 0, 0), Qt.AlignHCenter | Qt.AlignTop,
                           "用滑鼠拉出「原本字幕」出現的範圍\nEnter 確定　R 改回自動找　Esc 取消")
                p.end()

            def mousePressEvent(self, e):
                self.start = e.position().toPoint()

            def mouseMoveEvent(self, e):
                if self.start is not None:
                    self.sel = QRect(self.start, e.position().toPoint()).normalized()
                    self.update()

            def mouseReleaseEvent(self, e):
                self.start = None

            def keyPressEvent(self, e):
                g = self.rect()
                if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                    s = self.sel
                    if s.width() > 40 and s.height() > 16:
                        cfg.set("region", [s.left() / g.width(), s.top() / g.height(),
                                           s.right() / g.width(), s.bottom() / g.height()])
                    self.close()
                    on_done and on_done()
                elif e.key() == Qt.Key_R:
                    cfg.set("region", None)
                    self.close()
                    on_done and on_done()
                elif e.key() == Qt.Key_Escape:
                    self.close()

        self.w = W()
        self.w.showFullScreen()
        self.w.activateWindow()
        self.w.setFocus()
