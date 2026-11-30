"""模型下載（續傳＋鏡像站）：SenseVoice 辨識（約 230MB）、NLLB 翻譯（約 630MB）、選用 Whisper 多語言辨識（約 375MB）。"""
import threading
import urllib.error
import urllib.request
from pathlib import Path

from .paths import MODEL_DIR

HOSTS = ["https://huggingface.co", "https://hf-mirror.com"]

GROUPS = {
    "asr": ("csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
            ["tokens.txt", "model.int8.onnx"]),
    "mt": ("JustFrederik/nllb-200-distilled-600M-ct2-int8",
           ["config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model", "model.bin"]),
    "whisper": ("csukuangfj/sherpa-onnx-whisper-small",
                ["small-tokens.txt", "small-encoder.int8.onnx", "small-decoder.int8.onnx"]),
}
BASE = ["asr", "mt"]


def needed(lang: str, source: str = "audio"):
    from .config import need_whisper
    if source == "screen":
        return ["mt"]  # 讀畫面只需要翻譯模型（文字辨識模型約 20MB 會自動下載）
    return BASE + (["whisper"] if need_whisper(lang) else [])


def group_dir(g: str) -> Path:
    return MODEL_DIR / g


def ready(g: str) -> bool:
    return (group_dir(g) / "ok").exists()


def all_ready(lang: str = "auto", source: str = "audio") -> bool:
    return all(ready(g) for g in needed(lang, source))


class Downloader:
    """背景下載全部模型，progress 給 UI 讀"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.running = False
        self.done = 0
        self.total = 0
        self.error = ""
        self.current = ""

    def groups(self):
        return needed(self.cfg["lang"], self.cfg["source"])

    def text(self) -> str:
        if all_ready(self.cfg["lang"], self.cfg["source"]):
            w = "（含多語言模型）" if "whisper" in self.groups() else ""
            return f"模型：已下載完成{w}"
        if self.running:
            mb = lambda b: b // 1_048_576
            pct = f"（{self.done * 100 // self.total}%）" if self.total else ""
            return f"下載中 {self.current}… {mb(self.done)} / {mb(self.total) or '?'} MB{pct}"
        if self.error:
            return f"下載失敗：{self.error}（再按一次會接續下載）"
        if all(ready(g) for g in BASE):
            return "這個語言需要多語言模型（約 375MB），請按下載"
        return "尚未下載模型（約 860MB，第一次使用需要）"

    def start(self, on_end=None):
        if self.running or all_ready(self.cfg["lang"], self.cfg["source"]):
            return
        groups = self.groups()
        self.running, self.error, self.done, self.total = True, "", 0, 0

        def run():
            try:
                self.total = self._sizes(groups)
                for g in groups:
                    repo, files = GROUPS[g]
                    if ready(g):
                        continue
                    d = group_dir(g)
                    d.mkdir(parents=True, exist_ok=True)
                    for f in files:
                        self.current = f
                        self._fetch(repo, f, d / f)
                    (d / "ok").write_text("1")
            except Exception as e:
                self.error = str(e)
            finally:
                self.running = False
                if on_end:
                    on_end(all_ready(self.cfg["lang"], self.cfg["source"]))

        threading.Thread(target=run, daemon=True).start()

    def _head(self, url):
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as r:
            return int(r.headers.get("Content-Length") or 0)

    def _sizes(self, groups):
        total = 0
        for g in groups:
            repo, files = GROUPS[g]
            if ready(g):
                continue
            for f in files:
                dest = group_dir(g) / f
                if dest.exists():
                    total += dest.stat().st_size
                    continue
                for h in HOSTS:
                    try:
                        total += self._head(f"{h}/{repo}/resolve/main/{f}")
                        break
                    except Exception:
                        pass
        return total

    def _fetch(self, repo, f, dest: Path):
        if dest.exists():
            self.done += dest.stat().st_size
            return
        last = None
        for h in HOSTS:
            try:
                self._fetch_one(f"{h}/{repo}/resolve/main/{f}", dest)
                return
            except Exception as e:
                last = e
        raise last or Exception("無法連線")

    def _fetch_one(self, url, dest: Path):
        part = dest.with_name(dest.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        base = self.done
        try:
            r = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code == 416 and part.exists():  # 已下載完整
                part.replace(dest)
                self.done = base + dest.stat().st_size
                return
            raise
        with r:
            if r.status == 200:
                have = 0
            mode = "ab" if have else "wb"
            with open(part, mode) as out:
                got = have
                while True:
                    b = r.read(256 * 1024)
                    if not b:
                        break
                    out.write(b)
                    got += len(b)
                    self.done = base + got
        part.replace(dest)
        self.done = base + dest.stat().st_size
