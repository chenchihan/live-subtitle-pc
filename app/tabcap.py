"""只聽瀏覽器的「單一分頁」。

Windows 只能分到程式，分不到分頁，所以由附的瀏覽器擴充功能（assets/browser-ext）擷取分頁聲音，
經本機 WebSocket 送進來（16kHz、單聲道、16 位元 PCM）。只開在 127.0.0.1，而且只收擴充功能的連線，
一般網頁和其他電腦都連不進來。"""
import json
import re
import shutil
import threading
import time
from pathlib import Path

import numpy as np

from .paths import DATA_DIR, asset

PORT = 47632
GRACE = 3.0  # 換分頁時會先斷線再連上，等這麼久沒連回來才算停止


def refresh_extension():
    """裝過的人：開程式時順便把擴充功能更新成目前版本"""
    try:
        if (DATA_DIR / "browser-ext").exists():
            export_extension()
    except OSError:
        pass


def export_extension() -> Path:
    """把擴充功能複製到固定位置：瀏覽器會一直從這個資料夾載入，換新版程式也不用重裝"""
    dest = DATA_DIR / "browser-ext"
    shutil.copytree(asset("browser-ext"), dest, dirs_exist_ok=True)
    return dest


class TabServer:
    """程式開著就一直等：在分頁按「字」圖示 → on_begin(標題)；停止或關掉分頁 → on_end()"""

    def __init__(self, on_chunk, on_begin, on_end, port=PORT):
        self.on_chunk, self.on_begin, self.on_end = on_chunk, on_begin, on_end
        self.port = port
        self._active = None  # 最新的連線；換分頁時舊的就不再收
        self._began = False
        self._lock = threading.Lock()

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="tabcap").start()

    def _run(self):
        from websockets.sync.server import serve
        while True:
            try:
                with serve(self._client, "127.0.0.1", self.port, compression=None, max_size=1 << 20,
                           origins=[re.compile(r"chrome-extension://[a-p]{32}")]) as srv:
                    srv.serve_forever()
            except OSError:  # 連接埠被占用（例如舊版程式還開著）：晚點再試
                pass
            time.sleep(3)

    def _client(self, ws):
        with self._lock:
            self._active = ws
        try:
            for msg in ws:
                if self._active is not ws:
                    return
                if isinstance(msg, str):
                    title = str(json.loads(msg).get("title", ""))[:40]
                    self._began = True
                    self.on_begin(title)
                else:
                    self.on_chunk(np.frombuffer(msg[: len(msg) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768)
        except Exception:
            pass  # 斷線：擴充功能會自己重連
        finally:
            threading.Timer(GRACE, self._gone, args=(ws,)).start()

    def _gone(self, ws):
        with self._lock:
            if self._active is not ws or not self._began:
                return
            self._active, self._began = None, False
        self.on_end()
