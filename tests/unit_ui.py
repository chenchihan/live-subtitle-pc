"""不需要模型的檢查：自動選聲音來源、舊設定轉換"""
import json, os, sys, tempfile, time
from pathlib import Path
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from app import config, proccap as p
S = {}
p._sessions = lambda: list(S.items())
p.my_browser = lambda: BR[0]
BR = [None]
made = []


class Cap:
    def __init__(self, *a): self.name = a[0] if isinstance(a[0], str) else ""; self.live = False; made.append(self)
    def start(self): self.live = True
    def stop(self): self.live = False


p.ProcessCapture = p.LoopbackCapture = Cap
a = p.AutoCapture(lambda x: None); a.running = True
a.step(); assert a.name == "", "什麼都沒開：整台電腦"
S["HIT2.exe"] = True; BR[0] = "chrome.exe"; S["chrome.exe"] = False
a.step(); assert a.name == "", "瀏覽器沒在播：先不換"
S["chrome.exe"] = True; a.step(); assert a.name == "chrome.exe" and not made[0].live and made[1].live
S["PotPlayerMini64.exe"] = True; a._feed(np.ones(10)); a.step(); assert a.name == "chrome.exe", "還有聲音就不要換"
a.loud -= 10; a.step(); assert a.name == "potplayermini64.exe"
S["PotPlayerMini64.exe"] = False; a.loud -= 10; a.step(); assert a.name == "chrome.exe"
S["chrome.exe"] = False; a.loud -= 10; a.step(); assert a.name == "chrome.exe", "全都安靜：留在原地"
b = p.AutoCapture(lambda x: None); b.running = True; b.step(); assert b.name == "chrome.exe", "遊戲在播、瀏覽器只是開著：聽瀏覽器"
for old, want in (({"ver": 3, "only_proc": "", "hymt": False, "spk_color": True, "glossary": "민수"}, ("auto", True, True)),
                  ({"ver": 3, "only_proc": "chrome.exe", "eco": False}, ("chrome.exe", True, True)),
                  ({"ver": 3, "video": True}, ("auto", True, True))):
    config._FILE.write_text(json.dumps(old), encoding="utf-8")
    c = config.Config(); c = config.Config()
    assert (c["only_proc"], c["hymt"], c["video"]) == want and "spk_color" not in c and c["live_mode"] == "stable" and not c["lock"], (old, dict(c))
print("自動來源、設定轉換 ok")
