import json, urllib.request
G = lambda u: json.load(urllib.request.urlopen("https://huggingface.co/api/" + u, timeout=60))
for k, q in (("datasets", "kspon"), ("datasets", "koala-bench"), ("datasets", "korean speech conversation"), ("datasets", "common_voice ko"), ("datasets", "korean asr"), ("models", "Qwen3-ASR GGUF"), ("models", "cohere-transcribe GGUF"), ("models", "qwen3_asr_1.7b_ko"), ("models", "cohere-transcribe-2"), ("models", "sherpa-onnx cohere"), ("models", "sherpa-onnx qwen3-asr")):
    try:
        for x in G(f"{k}?search={urllib.request.quote(q)}&limit=12&sort=downloads"): print("ZK", q, x["id"], x.get("gated"), x.get("downloads"), [t for t in x.get("tags", []) if "license" in t][:1], flush=True)
    except Exception as e: print("ZK", q, repr(e)[:100])
