"""手動執行：韓國口音英文（arctic-hs：HKK、HJK…）與真韓文（zeroth），比較各種辨識語言設定"""
import glob, io, json, os, random, re, subprocess, sys, time, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf
import sherpa_onnx as so
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
API = "https://huggingface.co/api/datasets/"
D = "realnetworks-kontxt/arctic-hs"


def tree(p=""):
    try:
        return json.load(urllib.request.urlopen(f"{API}{D}/tree/main/{p}?recursive=false&limit=1000"))
    except Exception as e:
        print("AC tree", p, e); return []


def walk(p="", d=0):
    for x in tree(p):
        if d < 3 or "hkk" in x["path"].lower() or "hjk" in x["path"].lower():
            if x["type"] == "directory":
                n = x["path"].lower()
                print("AC DIR", x["path"], flush=True)
                if d < 5 and (d < 3 or any(s in n for s in ("hkk", "hjk", "ydck", "ykwk"))): yield from walk(x["path"], d + 1)
            else:
                yield x["path"], x.get("size", 0)


F = list(walk())
print("AC FILES", len(F), F[:25], [f for f in F if re.search("hkk|hjk|ydck|ykwk", f[0].lower())][:20], flush=True)
print("AC README", urllib.request.urlopen(f"https://huggingface.co/datasets/{D}/raw/main/README.md").read().decode()[:3500].replace("\n", " | "))
for f, _ in [f for f in F if f[0].endswith("hkk.csv") or f[0].endswith(".csv")][:3]:
    print("AC CSV", f, urllib.request.urlopen(f"https://huggingface.co/datasets/{D}/raw/main/{f}").read().decode()[:500].replace("\n", " | "))
