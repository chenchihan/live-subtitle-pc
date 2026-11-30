"""全域快捷鍵 Ctrl+Alt+Z：在任何程式裡開／關字幕（Windows）。"""
import ctypes
import sys
import threading
from ctypes import wintypes

MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY = 0x0312


def start(callback, vk=ord("Z")):
    if sys.platform != "win32":
        return False

    def run():
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, vk):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                callback()

    threading.Thread(target=run, daemon=True, name="hotkey").start()
    return True
