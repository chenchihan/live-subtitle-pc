import json
from .paths import DATA_DIR

DEFAULTS = {
    "lang": "auto",          # auto / en / ja / ko / zh
    "bilingual": True,       # 原文在上、中文在下
    "font": 0,               # 0 黑體 1 明體 2 粗黑體
    "size": 30,              # 中文字級（px）
    "bg": 45,                # 底色深淺 0~90
    "lock": False,           # 點擊穿透
    "live_mode": "smooth",   # smooth / fast / stable
    "record": True,          # 字幕紀錄
    "pos": None,             # [x, y] 字幕視窗位置
    "hotkey": True,          # Ctrl+Alt+Z 開關字幕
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


LANG_LABEL = {"auto": "自動偵測", "en": "英文", "ja": "日文", "ko": "韓文", "zh": "中文"}


def live_interval(mode: str) -> float:
    return {"fast": 0.6, "stable": 0.0}.get(mode, 1.5)
