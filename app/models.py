"""模型下載（續傳＋鏡像站）：SenseVoice 辨識（約 230MB）、NLLB 翻譯（約 630MB）、選用 Whisper 多語言辨識（約 375MB）、
選用台語辨識 Breeze-ASR-26（約 1.6GB，放在本專案 GitHub Releases）。"""
import hashlib
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import gpu
from .paths import MODEL_DIR

# 只從官方 Hugging Face 下載（移除第三方鏡像站 hf-mirror.com，避免拿到被竄改的檔案）
HOSTS = ["https://huggingface.co"]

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
    # 韓文高精準辨識（Apache 2.0）
    "qwen": ("csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25",
             ["conv_frontend.onnx", "encoder.int8.onnx", "decoder.int8.onnx",
              "tokenizer/merges.txt", "tokenizer/vocab.json", "tokenizer/tokenizer_config.json"]),
    # 中文口音高精準辨識 FireRedASR2（Apache 2.0），由 .github/workflows/accent-model.yml 發佈
    "accent": ("https://github.com/chenchihan/live-subtitle-pc/releases/download/accent-model-v1",
               ["tokens.txt", "encoder.int8.onnx", "decoder.int8.onnx"]),
    # 口語翻譯 Gemma 4（Apache 2.0）：看得懂前後文，用 llama.cpp 執行
    "gemma": ("ggml-org/gemma-4-E4B-it-GGUF", ["gemma-4-E4B-it-Q4_0.gguf"]),
    "gemma2": ("ggml-org/gemma-4-E2B-it-GGUF", ["gemma-4-E2B-it-Q4_0.gguf"]),
    # 韓文、日文重聽一次（Apache 2.0），在顯示卡上跑，見 ear.py
    "ear": ("ggml-org/cohere-transcribe-2.0-nano-GGUF", ["cohere-transcribe-2.0-nano-Q8_0.gguf", "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"]),
    # 台灣口音中文重聽一次（CC BY-SA 4.0，Maxkuo 由 Qwen3-ASR 0.6B 微調）
    "eartw": ("Maxkuo/Qwen3-ASR-0.6B-zh-TW-llama.cpp-GGUF", ["Qwen3-ASR-0.6B-zh-TW-Q8_0.gguf", "mmproj-Qwen3-ASR-0.6B-zh-TW-Q8_0.gguf"]),
    # 10GB 以上的獨立顯示卡才跑得動，最準
    "gemmax": ("ggml-org/gemma-4-12B-it-GGUF", ["gemma-4-12B-it-Q4_0.gguf"]),
    # 輕量翻譯（Apache 2.0）：遊戲模式、記憶體少的電腦用。hymt 是舊版，新的還沒下載時先頂著
    "hymt3": ("tencent/Hy-MT3-1.8B-GGUF", ["Hy-MT3-1.8B-Q4_K_M.gguf"]),
    "hymt": ("tencent/Hy-MT2-1.8B-GGUF", ["Hy-MT2-1.8B-Q4_K_M.gguf"]),
}
BASE = ["asr", "mt"]
SIZE_MB = {"asr": 230, "mt": 630, "whisper": 375, "taigi": 1600, "qwen": 940, "hymt": 1080, "hymt3": 1285, "gemmax": 6700, "ear": 450, "eartw": 970, "accent": 1180, "gemma": 4380, "gemma2": 2710}
NAME = {"asr": "辨識", "mt": "翻譯", "whisper": "多語言", "taigi": "台語", "qwen": "韓文高精準", "hymt": "輕量翻譯", "hymt3": "輕量翻譯", "gemmax": "口語翻譯", "ear": "韓日文聽寫", "eartw": "中文聽寫", "accent": "中文口音", "gemma": "口語翻譯", "gemma2": "口語翻譯"}
LLM = ["gemmax", "gemma", "gemma2", "hymt3", "hymt"]  # 準確度由高到低
HY = ("hymt3", "hymt")  # 騰訊的翻譯模型：提示寫法和 Gemma 不同
LLM_NAME = {"gemmax": "特大模型", "hymt3": "輕量", "gemma": "大模型", "gemma2": "小模型", "hymt": "舊輕量"}



def use_qwen(lang: str, ko_hq: bool = False) -> bool:
    return lang == "ko" and ko_hq


def use_accent(cfg) -> bool:
    """翻成韓文時，整句中文用口音較準的模型；遊戲模式不用（省 CPU）"""
    return cfg["target"] == "ko" and cfg["zh_hq"]


def use_ear(cfg) -> bool:
    """有獨立顯示卡（6GB 以上）：韓文、日文用較準的模型重聽"""
    g = gpu.seen()
    return bool(cfg["use_gpu"] and g and g["total"] >= 5500 and cfg["target"] == "zh" and cfg["lang"] in ("auto", "ko", "ja") and not use_qwen(cfg["lang"], cfg["ko_hq"]))


def use_ear_tw(cfg) -> bool:
    """聽得到中文的時候：中文用台灣口音較準的模型重聽。電腦夠力才用"""
    return cfg["target"] == "zh" and cfg["lang"] in ("auto", "ko", "zh") and memory_gb() >= 11 and (os.cpu_count() or 4) >= 8


def memory_gb() -> float:
    try:
        import ctypes

        class Mem(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(7)]
        m = Mem()
        m.n = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.x0 / 2 ** 30
    except Exception:
        return 16.0


FAST = 1.2  # 試翻一句超過這個秒數，就換比較快的


def _tag(kind, g):
    return f"{kind}/{g['name'] if g else 'cpu'}"


def is_slow(cfg, kind, g) -> bool:
    """一週內量過太慢。會過期：可能只是當時剛好在忙"""
    sec, day = (cfg.get("mt_speed") or {}).get(_tag(kind, g), (0, 0))
    return sec > FAST and time.time() / 86400 - day < 7


def note_speed(cfg, kind, g, sec):
    cfg.set("mt_speed", {**(cfg.get("mt_speed") or {}), _tag(kind, g): [round(sec, 2), int(time.time() / 86400)]})


def _on_gpu(g, total=False):
    """顯示卡跑得動的，由好到輕。大模型有一半留在一般記憶體（約 2.5GB）"""
    return [k for k in ("gemmax", "gemma", "gemma2") if gpu.fits(k, g, total) and (k != "gemma" or memory_gb() >= 11)]


def pick_llm(cfg) -> str:
    """這台電腦要下載哪個翻譯模型：有獨立顯示卡就用最好的；只有 CPU 就用跑得動的"""
    if cfg["mt"] in LLM:
        return cfg["mt"]
    g = gpu.seen() if cfg["use_gpu"] else None
    for k in _on_gpu(g, total=True):
        if not is_slow(cfg, k, g):
            return k
    gb = memory_gb()
    if gb >= 23 and ready("gemma") and not is_slow(cfg, "gemma", None):
        return "gemma"
    return "gemma2" if gb >= 15 else "hymt3"


def llm_plans(cfg, saving=False, g=None):
    """依序要試的（模型, 顯示卡或 None）：顯示卡優先、模型由好到輕；只列下載好的"""
    if saving:  # 遊戲模式：顯示卡留給遊戲，用最輕的
        return [(k, None) for k in (*HY, "gemma2", "gemma") if ready(k)]
    g = g if cfg["use_gpu"] else None
    if cfg["mt"] in LLM:
        want = LLM.index(cfg["mt"])
        order = LLM[want:] + LLM[:want][::-1]
        # 指定的放不進顯示卡：先試放得進去的較小模型（快很多），都不行才用 CPU
        out = [(k, g) for k in order if gpu.fits(k, g)] + [(k, None) for k in order]
    else:
        out = [(k, g) for k in _on_gpu(g)]
        gb = memory_gb()
        cpu = ["gemma2", "gemma", *HY] if gb >= 15 else [*HY, "gemma2", "gemma"]
        if gb >= 23 and (os.cpu_count() or 4) >= 8:
            cpu = ["gemma", "gemma2", *HY]
        out += [(k, g) for k in HY if gpu.fits(k, g) and gb < 15]
        out += [(k, None) for k in cpu]
        out.sort(key=lambda p: is_slow(cfg, *p))  # 量過太慢的排到後面
    return [p for p in out if ready(p[0])]


def extras(cfg, source: str = ""):
    """選用的模型：沒下載也能用，只是翻譯或辨識比較差"""
    from .config import translating
    out = [pick_llm(cfg)] if cfg["hymt"] and translating(cfg) else []
    if use_qwen(cfg["lang"], cfg["ko_hq"]) and (source or cfg["source"]) != "screen":
        out.append("qwen")
    if use_accent(cfg) and (source or cfg["source"]) != "screen":
        out.append("accent")
    if use_ear(cfg) and (source or cfg["source"]) != "screen":
        out.append("ear")
    if use_ear_tw(cfg) and (source or cfg["source"]) != "screen":
        out.append("eartw")
    return out


def needed(lang: str, source: str = "audio", extra=()):
    from .config import need_whisper
    if source == "screen":
        return ["mt", *extra]  # 讀畫面只需要翻譯模型（文字辨識模型約 20MB 會自動下載）
    if lang == "nan":
        return ["taigi"]  # 台語直接辨識成中文字，不用翻譯
    return BASE + (["whisper"] if need_whisper(lang) else []) + list(extra)


def missing(lang: str, source: str = "audio", extra=()):
    """還沒下載的部分 → ("台語模型", "約 1.6GB")"""
    miss = [g for g in needed(lang, source, extra) if not ready(g)]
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


def all_ready(lang: str = "auto", source: str = "audio", extra=()) -> bool:
    return all(ready(g) for g in needed(lang, source, extra))


class Downloader:
    """背景下載全部模型，progress 給 UI 讀"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.running = False
        self.done = 0
        self.total = 0
        self.error = ""
        self.current = ""
        self._metas = {}

    def groups(self):
        return needed(self.cfg["lang"], self.cfg["source"], extras(self.cfg))

    def text(self) -> str:
        if all_ready(self.cfg["lang"], self.cfg["source"], extras(self.cfg)):
            w = "（含多語言模型）" if "whisper" in self.groups() else "（台語模型）" if "taigi" in self.groups() else ""
            return f"模型：已下載完成{w}"
        if self.running:
            mb = lambda b: b // 1_048_576
            pct = f"（{self.done * 100 // self.total}%）" if self.total else ""
            return f"下載中 {self.current}… {mb(self.done)} / {mb(self.total) or '?'} MB{pct}"
        if self.error:
            return f"下載失敗：{self.error}（再按一次會接續下載）"
        name, size = missing(self.cfg["lang"], self.cfg["source"], extras(self.cfg))
        return f"尚未下載{name}（{size}）"

    def start(self, on_end=None):
        if self.running or all_ready(self.cfg["lang"], self.cfg["source"], extras(self.cfg)):
            return
        groups = self.groups()
        self.running, self.error, self.done, self.total = True, "", 0, 0

        def run():
            try:
                self._check_disk(groups)
                self.total = self._sizes(groups)
                for g in groups:
                    repo, files = GROUPS[g]
                    if ready(g):
                        continue
                    d = group_dir(g)
                    d.mkdir(parents=True, exist_ok=True)
                    for f in files:
                        self.current = f
                        (d / f).parent.mkdir(parents=True, exist_ok=True)
                        self._fetch(repo, f, d / f)
                    (d / "ok").write_text("1")
            except Exception as e:
                self.error = str(e)
            finally:
                self.running = False
                if on_end:
                    on_end(all_ready(self.cfg["lang"], self.cfg["source"], extras(self.cfg)))

        threading.Thread(target=run, daemon=True).start()

    def _meta(self, url):
        """取得檔案的 (大小, sha256)。Hugging Face 的大檔會在轉址回應裡附上 X-Linked-Size / X-Linked-Etag（sha256）；
        拿不到 sha256 時回傳空字串，只檢查大小。"""
        if url in self._metas:
            return self._metas[url]
        req = urllib.request.Request(url, method="HEAD")
        size, sha = 0, ""
        try:
            r = _NOREDIR.open(req, timeout=20)
            size = int(r.headers.get("Content-Length") or 0)
            r.close()
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308):
                raise
            h = e.headers
            et = (h.get("X-Linked-Etag") or "").replace("W/", "").strip('"').lower()
            if re.fullmatch(r"[0-9a-f]{64}", et):
                sha = et
            if h.get("X-Linked-Size"):
                size = int(h["X-Linked-Size"])
            else:  # 一般轉址（例如 GitHub Releases）：跟著轉址再問一次大小；問不到就只靠下載時的長度檢查
                try:
                    with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=20) as r2:
                        size = int(r2.headers.get("Content-Length") or 0)
                except Exception:
                    size = 0
        self._metas[url] = (size, sha)
        return size, sha

    def _sizes(self, groups):
        total = 0
        for g in groups:
            repo, files = GROUPS[g]
            if ready(g):
                continue
            for f in files:
                for u in urls(repo, f):
                    try:
                        total += self._meta(u)[0]
                        break
                    except Exception:
                        pass
        return total

    def _check_disk(self, groups):
        """下載前先確認硬碟空間夠（多留 300MB）"""
        need = 0
        for g in groups:
            if ready(g):
                continue
            repo, files = GROUPS[g]
            for f in files:
                dest = group_dir(g) / f
                part = dest.with_name(dest.name + ".part")
                have = dest.stat().st_size if dest.exists() else part.stat().st_size if part.exists() else 0
                try:
                    need += max(0, self._meta(urls(repo, f)[0])[0] - have)
                except Exception:
                    pass
        free = shutil.disk_usage(MODEL_DIR).free
        if need and free < need + 300 * 1_048_576:
            raise Exception(f"硬碟空間不足：還需要約 {need // 1_048_576} MB，"
                            f"目前剩 {free // 1_048_576} MB")

    @staticmethod
    def _verify(path: Path, size: int, sha: str):
        """檢查大小與 sha256，不符就刪掉並丟出錯誤"""
        if size and path.stat().st_size != size:
            got = path.stat().st_size
            path.unlink(missing_ok=True)
            raise Exception(f"{path.name} 下載不完整（{got}/{size} bytes），請再按一次下載")
        if sha:
            h = hashlib.sha256()
            with open(path, "rb") as fp:
                for b in iter(lambda: fp.read(4 * 1_048_576), b""):
                    h.update(b)
            if h.hexdigest() != sha:
                path.unlink(missing_ok=True)
                raise Exception(f"{path.name} 檔案檢查碼不符（可能損壞或被竄改），已刪除，請再按一次下載")

    def _fetch(self, repo, f, dest: Path):
        last = None
        for u in urls(repo, f):
            try:
                size, sha = self._meta(u)
            except Exception:
                size, sha = 0, ""  # 查不到檔案資訊：照舊下載，下載時仍會比對伺服器回報的長度
            if dest.exists():
                # 舊版留下的檔案也檢查一次：大小不對就刪掉重抓
                if size and dest.stat().st_size != size:
                    dest.unlink()
                else:
                    self.done += dest.stat().st_size
                    return
            try:
                self._fetch_one(u, dest, size, sha)
                return
            except Exception as e:
                last = e
        raise last or Exception("無法連線")

    def _fetch_parallel(self, url, part: Path, size: int, have: int) -> bool:
        """大檔分段、多條連線一起抓（單線有時只有每秒幾百 KB）。完成的段記在 .map，中斷後可接續。
        伺服器不支援分段就回 False，改用單線"""
        from concurrent.futures import ThreadPoolExecutor
        mp = part.with_name(part.name + ".map")
        n = -(-size // CHUNK)
        try:
            ok = {int(x) for x in mp.read_text().split()} if have == size else set()
        except (OSError, ValueError):
            ok = set()
        if have and not ok and have < size:  # 舊版單線抓到一半的檔案：前面完整的段可以沿用
            ok = set(range(have // CHUNK))
        length = lambda i: min(CHUNK, size - i * CHUNK)
        base, lock, no_range = self.done, threading.Lock(), threading.Event()
        errors, flying = [], {}
        with open(part, "r+b" if part.exists() else "w+b") as out:
            # 先寫進度檔再放大檔案：檔案大小等於完整大小時，一定要靠 .map 判斷哪些段真的完成
            mp.write_text(" ".join(map(str, sorted(ok))))
            out.truncate(size)
            self.done = base + sum(map(length, ok))

            def get(i):
                for attempt in range(4):
                    if no_range.is_set() or errors:
                        return
                    try:
                        a, ln = i * CHUNK, length(i)
                        req = urllib.request.Request(url, headers={"Range": f"bytes={a}-{a + ln - 1}"})
                        with urllib.request.urlopen(req, timeout=30) as r:
                            if r.status != 206:
                                no_range.set()
                                return
                            data = bytearray()
                            while len(data) < ln:
                                b = r.read(min(256 * 1024, ln - len(data)))
                                if not b:
                                    break
                                data += b
                                flying[i] = len(data)  # 還沒抓完的段也算進度
                                self.done = base + sum(map(length, list(ok))) + sum(list(flying.values()))
                        if len(data) != ln:
                            raise OSError("連線中斷")
                        with lock:
                            out.seek(a)
                            out.write(data)
                            out.flush()
                            ok.add(i)
                            flying.pop(i, None)
                            mp.write_text(" ".join(map(str, sorted(ok))))
                            self.done = base + sum(map(length, ok)) + sum(list(flying.values()))
                        return
                    except Exception as e:
                        flying.pop(i, None)
                        if attempt == 3:
                            errors.append(e)
                        time.sleep(1 + attempt)

            with ThreadPoolExecutor(CONNS) as ex:
                list(ex.map(get, [i for i in range(n) if i not in ok]))
        if no_range.is_set():
            self.done = base
            part.unlink(missing_ok=True)
            mp.unlink(missing_ok=True)
            return False
        if errors:
            raise errors[0]
        mp.unlink(missing_ok=True)
        return True

    def _fetch_one(self, url, dest: Path, size: int, sha: str):
        part = dest.with_name(dest.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        if size and have > size:  # 比應有的還大：一定壞了，重抓
            part.unlink()
            have = 0
        base = self.done
        if size and have == size and not part.with_name(part.name + ".map").exists():  # 上次其實已下載完
            self._verify(part, size, sha)
            part.replace(dest)
            self.done = base + size
            return
        if size > 2 * CHUNK and self._fetch_parallel(url, part, size, have):
            self._verify(part, size, sha)
            part.replace(dest)
            self.done = base + size
            return
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            r = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code == 416 and part.exists():
                # 伺服器說範圍不對：不再直接當成完成，交給大小／檢查碼判斷
                self._verify(part, size, sha)
                part.replace(dest)
                self.done = base + dest.stat().st_size
                return
            raise
        with r:
            if r.status == 200:
                have = 0
            if not size:
                cl = int(r.headers.get("Content-Length") or 0)
                size = have + cl if cl else 0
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
        self._verify(part, size, sha)
        part.replace(dest)
        self.done = base + dest.stat().st_size


CHUNK = 8 * 1_048_576
CONNS = 8


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NOREDIR = urllib.request.build_opener(_NoRedirectHandler)
