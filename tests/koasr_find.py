import json, urllib.request
G = lambda u: json.load(urllib.request.urlopen("https://huggingface.co/api/" + u, timeout=60))
for r in ("JacobLinCool/common_voice_25_zh-TW_taiwan_accent", "adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-zhtw-sample", "JacobLinCool/common_voice_19_0_zh-TW", "yaocl/Taiwan-Tongues-ASR-CE-dataset-zhtw-snapshot-20261203", "OpenFormosa/common_voice_25_zh-TW"):
    try: j = G(f"datasets/{r}/parquet"); print("ZK", r, {c: {s: len(v) for s, v in x.items()} for c, x in j.items()}, flush=True)
    except Exception as e: print("ZK", r, repr(e)[:100])
    try:
        x = G(f"datasets/{r}?blobs=true"); print("ZK  檔案", [(s["rfilename"], (s.get("size") or 0) >> 20) for s in x["siblings"]][:14])
        f = json.load(urllib.request.urlopen(f"https://datasets-server.huggingface.co/first-rows?dataset={r.replace('/', '%2F')}&config=default&split=" + ("test" if "common" in r else "train"), timeout=60)); print("ZK  欄位", [(q["name"], str(q["type"])[:60]) for q in f["features"]], [str({k: v for k, v in w["row"].items() if "audio" not in k})[:200] for w in f["rows"][:4]], flush=True)
    except Exception as e: print("ZK ", repr(e)[:150])
