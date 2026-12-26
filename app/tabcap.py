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
TAB = "tab:"  # 設定 only_proc 用這個值代表「瀏覽器單一分頁」


def export_extension() -> Path:
    """把擴充功能複製到固定位置：瀏覽器會一直從這個資料夾載入，換新版程式也不用重裝"""
    dest = DATA_DIR / "browser-ext"
    shutil.copytree(asset("browser-ext"), dest, dirs_exist_ok=True)
    return dest


class TabCapture:
    def __init__(self, on_chunk, on_notice=None, port=PORT):
        self.on_chunk = on_chunk
        self.on_notice = on_notice or (lambda m: None)
        self.port = port
        self.running = False
        self.server = None
        self._active = None  # 最新的連線；換分頁時舊的就不再收

    def start(self):
        self.running = True
        threading.Thread(target=self._run, daemon=True, name="tabcap").start()

    def stop(self):
        self.running = False
        if self.server:
            self.server.shutdown()

    def _run(self):
        from websockets.sync.server import serve
        warned = False
        while self.running:
            try:
                with serve(self._client, "127.0.0.1", self.port, compression=None, max_size=1 << 20,
                           origins=[re.compile(r"chrome-extension://[a-p]{32}")]) as srv:
                    self.server = srv
                    if not self.running:
                        return
                    self.on_notice("等待分頁：到要翻譯的分頁，按一下瀏覽器右上角的「字」圖示")
                    srv.serve_forever()
                return
            except OSError as e:  # 剛重新啟動時，舊的可能還沒放開連接埠
                if not warned:
                    warned = True
                    self.on_notice(f"分頁連線準備中…（{e}）")
                time.sleep(1)

    def _client(self, ws):
        self._active = ws
        try:
            for msg in ws:
                if not self.running or self._active is not ws:
                    break
                if isinstance(msg, str):
                    title = str(json.loads(msg).get("title", ""))[:40]
                    self.on_notice(f"正在聽分頁：{title}")
                else:
                    x = np.frombuffer(msg[: len(msg) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
                    self.on_chunk(x)
        except Exception:
            pass  # 斷線：擴充功能會自己重連
