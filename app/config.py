import json
from .paths import DATA_DIR

DEFAULTS = {
    "lang": "auto",          # 見 LANGS
    "bilingual": True,       # 原文在上、中文在下
    "font": 0,               # 0 黑體 1 明體 2 粗黑體
    "size": 30,              # 中文字級（px）
    "bg": 45,                # 底色深淺 0~90
    "lock": False,           # 點擊穿透
    "live_mode": "smooth",   # smooth / fast / stable
    "record": True,          # 字幕紀錄
    "pos": None,             # [x, y] 字幕視窗位置
    "hotkey": True,          # Ctrl+Alt+Z 開關字幕
    "source": "audio",       # audio 聽聲音 / screen 讀畫面字幕
    "region": None,          # 手動框的字幕範圍 [l, t, r, b]（比例），None = 自動找
    "region_auto": True,
    "only_proc": "",         # 只聽這個程式的聲音（例如 chrome.exe），空字串＝整台電腦
    "gemini_tr": False,      # Gemini 輔助翻譯（只送辨識好的文字）
    "gemini_key": "",
    "gemini_model": "gemini-3.5-flash-lite",
}

_FILE = DATA_DIR / "config.json"


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        try:
            self.update(json.loads(_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass

    def set(self, k, v):
        self[k] = v
        self.save()

    def save(self):
        try:
            _FILE.write_text(json.dumps(self, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass


# 影片原文選項（代碼 → 名稱）
LANGS = {
    "auto": "自動偵測（中英日韓粵，最快）",
    "multi": "自動偵測（全部語言）",
    "en": "英文", "ja": "日文", "ko": "韓文", "zh": "中文（簡體影片轉繁體）", "yue": "粵語",
    "nan": "台語（直接出中文字幕，需較快的電腦）",
    "fr": "法文", "de": "德文", "es": "西班牙文", "pt": "葡萄牙文", "it": "義大利文",
    "ru": "俄文", "uk": "烏克蘭文", "pl": "波蘭文", "nl": "荷蘭文", "sv": "瑞典文",
    "tr": "土耳其文", "ar": "阿拉伯文", "hi": "印地文",
    "vi": "越南文", "th": "泰文", "id": "印尼文", "ms": "馬來文", "tl": "菲律賓文",
}
LANG_LABEL = {**LANGS, "auto": "自動偵測", "multi": "自動偵測（全語言）", "zh": "中文", "nan": "台語"}

# SenseVoice 支援的語言；其他語言改用 Whisper 多語言模型
SENSE_LANGS = {"auto", "en", "ja", "ko", "zh", "yue"}


def need_whisper(lang: str) -> bool:
    return lang not in SENSE_LANGS and lang != "nan"


def live_interval(mode: str) -> float:
    return {"fast": 0.6, "stable": 0.0}.get(mode, 1.5)
