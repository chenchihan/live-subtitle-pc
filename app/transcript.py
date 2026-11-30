"""字幕紀錄：自動記下每一句（時間、原文、繁中），可匯出 TXT／SRT。時間從開始字幕起算。"""
import threading
import time
from datetime import datetime
from pathlib import Path

from .paths import EXPORT_DIR, TRANSCRIPT_DIR


class Transcript:
    def __init__(self):
        self.file = None
        self.start = 0.0
        self.last_end = 0
        self.lock = threading.Lock()

    def begin(self, enabled=True):
        with self.lock:
            if not enabled:
                self.file = None
                return
            self.file = TRANSCRIPT_DIR / (datetime.now().strftime("%Y%m%d_%H%M%S") + ".tsv")
            self.start = time.time()
            self.last_end = 0
            files = sorted(TRANSCRIPT_DIR.glob("*.tsv"), reverse=True)
            for old in files[50:]:
                old.unlink(missing_ok=True)

    def end(self):
        with self.lock:
            self.file = None

    def add(self, orig, zh, dur=0.0):
        with self.lock:
            if not self.file or not (orig or zh):
                return
            now = int((time.time() - self.start) * 1000)
            d = int(dur * 1000) if dur > 0 else min(6000, 800 + max(len(zh), len(orig) // 3) * 180)
            st = max(self.last_end, now - d - 300)
            en = max(st + 800, now + 1200)
            self.last_end = en
            clean = lambda s: s.replace("\t", " ").replace("\n", " ").strip()
            with open(self.file, "a", encoding="utf-8") as f:
                f.write(f"{st}\t{en}\t{clean(orig)}\t{clean(zh)}\n")


def sessions():
    return [f for f in sorted(TRANSCRIPT_DIR.glob("*.tsv"), reverse=True) if f.stat().st_size > 0]


def lines(f: Path):
    out = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        p = ln.split("\t")
        if len(p) >= 4:
            out.append((int(p[0]), int(p[1]), p[2], p[3]))
    return out


def label(f: Path):
    try:
        t = datetime.strptime(f.stem, "%Y%m%d_%H%M%S").strftime("%m/%d %H:%M")
    except ValueError:
        t = f.stem
    return f"{t}（{len(lines(f))} 句）"


def _hms(ms, srt):
    h, m, s, x = ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{x:03d}" if srt else f"{h:02d}:{m:02d}:{s:02d}"


def to_txt(f):
    out = [f"即時繁中字幕 紀錄 {label(f)}", "（時間從開始字幕起算）", ""]
    for st, en, o, z in lines(f):
        out.append(f"[{_hms(st, False)}] {z or o}")
        if o and z:
            out.append(f"           {o}")
    return "\n".join(out) + "\n"


def to_srt(f, bilingual=True):
    out = []
    for i, (st, en, o, z) in enumerate(lines(f), 1):
        out += [str(i), f"{_hms(st, True)} --> {_hms(en, True)}", z or o]
        if bilingual and o and z:
            out.append(o)
        out.append("")
    return "\n".join(out)


def export(f, kind):
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    if kind == "txt":
        dest, text = EXPORT_DIR / f"字幕_{f.stem}.txt", to_txt(f)
    elif kind == "srt2":
        dest, text = EXPORT_DIR / f"字幕_{f.stem}_雙語.srt", to_srt(f, True)
    else:
        dest, text = EXPORT_DIR / f"字幕_{f.stem}_中文.srt", to_srt(f, False)
    dest.write_text(text, encoding="utf-8-sig")  # 加 BOM，記事本與播放器都不會亂碼
    return dest
