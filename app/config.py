import base64
import json
import sys
from .paths import DATA_DIR

_SECRET_KEYS = ("gemini_key",)
_PREFIX = "dpapi:"


def _dpapi(data: bytes, protect: bool) -> bytes:
    """用 Windows DPAPI 加密／解密（綁定目前的 Windows 帳號，別人拿到設定檔也看不到 API key）"""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    dst = BLOB()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(dst)):  # 0x1 = UI_FORBIDDEN
        raise OSError("DPAPI 失敗")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def _enc(v: str) -> str:
    if not v or sys.platform != "win32":
        return v
    try:
        return _PREFIX + base64.b64encode(_dpapi(v.encode("utf-8"), True)).decode()
    except Exception:
        return v


def _dec(v: str) -> str:
    if not isinstance(v, str) or not v.startswith(_PREFIX):
        return v  # 舊版的明文 key：照用，下次存檔時自動改成加密
    try:
        return _dpapi(base64.b64decode(v[len(_PREFIX):]), False).decode("utf-8")
    except Exception:
        return ""

DEFAULTS = {
    "lang": "auto",          # 見 LANGS
    "target": "zh",          # 翻譯成：zh 繁體中文 / ko 韓文（反過來聽中文）
    "lang_zh": "auto",       # 切到韓文時，記住原本選的語言，切回來還原
    "ui": "zh",              # 介面語言 zh / ko
    "bilingual": True,       # 原文在上、中文在下
    "font": 0,               # 0 黑體 1 明體 2 粗黑體
    "size": 30,              # 中文字級（px）
    "bg": 45,                # 底色深淺 0~90
    "lock": False,           # 點擊穿透
    "live_mode": "stable",   # stable 講完一句才顯示 / smooth / fast
    "record": True,          # 字幕紀錄
    "pos": None,             # [x, y] 字幕視窗位置
    "hotkey": True,          # Ctrl+Alt+Z 開關字幕
    "source": "audio",       # audio 聽聲音 / screen 讀畫面字幕
    "region": None,          # 手動框的字幕範圍 [l, t, r, b]（比例），None = 自動找
    "region_auto": True,
    "only_proc": "auto",     # auto＝自動找正在播放的瀏覽器或播放器；程式名稱＝只聽它；空字串＝整台電腦
    "gemini_tr": False,      # Gemini 輔助翻譯（只送辨識好的文字）
    "gemini_key": "",
    "gemini_model": "gemini-3.5-flash-lite",
    "ver": 0,
    "hymt": True,            # 整句用大型語言模型翻譯（內建；還沒下載時先用 NLLB）
    "clean_seen": [],        # 已經問過要不要清理的舊檔案
    "use_gpu": True,         # 有獨立顯示卡就用來翻譯
    "mt_speed": {},          # 這台電腦試翻一句的秒數，用來挑模型
    "mt": "auto",            # 用哪個：auto 依電腦規格 / gemmax / gemma / gemma2 / hymt3
    "near": True,            # 略過旁邊小聲的碎語
    "split_spk": True,       # 依說話的人拆句
    "ko_hq": False,          # 韓文整句用 Qwen3-ASR（較準、較吃 CPU）
    "zh_hq": True,           # 翻成韓文時，中文整句用 FireRedASR2（各地口音較準）
    "glossary": "",          # 自訂詞庫，一行一個「原文=中文」
    "glossary_ver": 0,       # 內建遊戲用語已補到第幾版
    "topic": "",             # 內容說明（給 Gemini 參考，例如 HIT2 遊戲語音）
    "video": True,           # True＝一般（字幕較快）；False＝遊戲模式（省 CPU、讓遊戲優先）
    "eco": True,             # 遊戲模式：少用 CPU 執行緒＋降低程式優先順序，讓遊戲優先
}

_FILE = DATA_DIR / "config.json"


def korean_windows() -> bool:
    try:
        import ctypes
        return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x12
    except Exception:
        return False


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        try:
            data = json.loads(_FILE.read_text(encoding="utf-8"))
            for k in _SECRET_KEYS:
                if k in data:
                    data[k] = _dec(data[k])
            self.update(data)
        except FileNotFoundError:
            if korean_windows():  # 韓國隊友第一次開：直接是韓文介面、翻成韓文
                self.update(ui="ko", target="ko", lang="zh")
        except Exception:
            pass
        if self["only_proc"] == "tab:":  # 舊版的「瀏覽器單一分頁」選項：現在改由分頁上的圖示自動切換
            self["only_proc"] = ""
        if self["ver"] < 3:  # 實際使用「自動偵測」比韓文高精準更準：預設關掉，需要的人再自己開
            self["ver"], self["ko_hq"] = 3, False
            self.save()
        if self["ver"] < 4:  # 介面整合：Hy-MT2 內建、聲音來源自動、遊戲模式預設關閉
            self["ver"], self["hymt"] = 4, True
            self["only_proc"] = self["only_proc"] or "auto"
            self["video"], self["eco"] = True, True  # 遊戲模式預設關閉
            self["live_mode"] = "stable"
            self.pop("spk_color", None)
            self.save()
        if self["mt"] == "hymt":  # 輕量模型換成新版
            self.set("mt", "hymt3")
        from . import glossary
        if self["glossary_ver"] < glossary.GAME_VER:
            self["glossary"] = glossary.with_game_terms(self["glossary"])
            self.set("glossary_ver", glossary.GAME_VER)

    def set_target(self, to: str):
        """切換翻譯方向：翻成韓文時固定聽中文，切回中文就還原原本選的語言"""
        if to == self["target"]:
            return
        if to == "ko":
            self["lang_zh"], self["lang"] = self["lang"], "zh"
        else:
            self["lang"] = self["lang_zh"]
        self["target"] = to
        self.save()

    def set(self, k, v):
        self[k] = v
        self.save()

    def save(self):
        try:
            data = dict(self)
            for k in _SECRET_KEYS:
                data[k] = _enc(data.get(k, ""))
            _FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass


# 影片原文選項（代碼 → 名稱）
LANGS = {
    "auto": "自動偵測（中英日韓粵，最快）",
    "multi": "自動偵測（全部語言）",
    "en": "英文", "ja": "日文", "ko": "韓文（整句中文、英文也會翻，Discord 推薦）", "zh": "中文（簡體影片轉繁體）", "yue": "粵語",
    "nan": "台語（直接出中文字幕，需較快的電腦）",
    "fr": "法文", "de": "德文", "es": "西班牙文", "pt": "葡萄牙文", "it": "義大利文",
    "ru": "俄文", "uk": "烏克蘭文", "pl": "波蘭文", "nl": "荷蘭文", "sv": "瑞典文",
    "tr": "土耳其文", "ar": "阿拉伯文", "hi": "印地文",
    "vi": "越南文", "th": "泰文", "id": "印尼文", "ms": "馬來文", "tl": "菲律賓文",
}
LANG_LABEL = {**LANGS, "ko": "韓文", "auto": "自動偵測", "multi": "自動偵測（全語言）", "zh": "中文", "nan": "台語"}

# SenseVoice 支援的語言；其他語言改用 Whisper 多語言模型
SENSE_LANGS = {"auto", "en", "ja", "ko", "zh", "yue"}


def saving(cfg) -> bool:
    """現在要不要省 CPU（遊戲模式有沒有開）"""
    return cfg.get("eco", True) and not cfg.get("video", False)


def threads(cfg, normal: int) -> int:
    """遊戲模式下每個模型最多用 2 條執行緒"""
    return min(normal, 2) if saving(cfg) else normal


def apply_priority(cfg):
    """遊戲模式：把本程式（含錄音小程式）優先順序調成「低於標準」，CPU 忙的時候 Windows 會先讓遊戲用"""
    try:
        import psutil
        low = getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", None)
        normal = getattr(psutil, "NORMAL_PRIORITY_CLASS", None)
        if low is None:
            return
        psutil.Process().nice(low if saving(cfg) else normal)
    except Exception:
        pass


def translating(cfg) -> bool:
    """需不需要翻譯模型（中文→中文只要簡轉繁）"""
    return cfg["target"] == "ko" or cfg["lang"] not in ("zh", "yue", "nan")


def need_whisper(lang: str) -> bool:
    return lang not in SENSE_LANGS and lang != "nan"


def live_interval(mode: str) -> float:
    return {"fast": 0.6, "stable": 0.0}.get(mode, 1.5)
