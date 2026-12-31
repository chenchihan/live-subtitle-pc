import json, urllib.request
G = lambda u: json.load(urllib.request.urlopen("https://huggingface.co/api/" + u, timeout=60))
for q in ("common_voice zh-TW", "taiwanese mandarin asr", "taiwan mandarin speech", "zh-TW speech", "taiwan tongues", "mandarin code-switching taiwan", "formosa asr", "ASCEND code-switching"):
    try:
        for x in G(f"datasets?search={urllib.request.quote(q)}&limit=12&sort=downloads"): print("ZK", q, "|", x["id"], x.get("gated"), x.get("downloads"), [t for t in x.get("tags", []) if "license" in t][:1], flush=True)
    except Exception as e: print("ZK", q, repr(e)[:100])
