"""模型下載（續傳＋鏡像站）：SenseVoice 辨識（約 230MB）、NLLB 翻譯（約 630MB）、選用 Whisper 多語言辨識（約 375MB）、
選用台語辨識 Breeze-ASR-26（約 1.6GB，放在本專案 GitHub Releases）。"""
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
    # 由 .github/workflows/taigi-model.yml 從 MediaTek-Research/Breeze-ASR-26 轉成 CTranslate2 int8 後發佈
    "taigi": ("https://github.com/steve19860004/live-subtitle-pc/releases/download/taigi-model-v1",
              ["config.json", "vocabulary.json", "preprocessor_config.json", "model.bin"]),
}
BASE = ["asr", "mt"]
SIZE_MB = {"asr": 230, "mt": 630, "whisper": 375, "taigi": 1600}
NAME = {"asr": "辨識", "mt": "翻譯", "whisper": "多語言", "taigi": "台語"}


def needed(lang: str, source: str = "audio"):
    from .config import need_whisper
    if source == "screen":
        return ["mt"]  # 讀畫面只需要翻譯模型（文字辨識模型約 20MB 會自動下載）
    if lang == "nan":
        return ["taigi"]  # 台語直接辨識成中文字，不用翻譯
    return BASE + (["whisper"] if need_whisper(lang) else [])


def missing(lang: str, source: str = "audio"):
    """還沒下載的部分 → ("台語模型", "約 1.6GB")"""
    miss = [g for g in needed(lang, source) if not ready(g)]
    mb = sum(SIZE_MB[g] for g in miss)
    size = f"約 {mb / 1000:.1f}GB" if mb >= 1000 else f"約 {mb}MB"
    name = "模型" if set(miss) >= set(BASE) else "、".join(NAME[g] for g in miss) + "模型"
    return name, size


def urls(repo: str, f: str):
    if repo.startswith("https://"):
        return [f"{repo}/{f}"]
    return [f"{h}/{repo}/resolve/main/{f}" for h in HOSTS]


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
            w = "（含多語言模型）" if "whisper" in self.groups() else "（台語模型）" if "taigi" in self.groups() else ""
            return f"模型：已下載完成{w}"
        if self.running:
            mb = lambda b: b // 1_048_576
            pct = f"（{self.done * 100 // self.total}%）" if self.total else ""
            return f"下載中 {self.current}… {mb(self.done)} / {mb(self.total) or '?'} MB{pct}"
        if self.error:
            return f"下載失敗：{self.error}（再按一次會接續下載）"
        name, size = missing(self.cfg["lang"], self.cfg["source"])
        return f"尚未下載{name}（{size}），請按下載"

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
                for u in urls(repo, f):
                    try:
                        total += self._head(u)
                        break
                    except Exception:
                        pass
        return total

    def _fetch(self, repo, f, dest: Path):
        if dest.exists():
            self.done += dest.stat().st_size
            return
        last = None
        for u in urls(repo, f):
            try:
                self._fetch_one(u, dest)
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
