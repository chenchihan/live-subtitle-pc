import json, urllib.request
G = lambda u: json.load(urllib.request.urlopen("https://huggingface.co/api/" + u, timeout=60))
for r in ("datasets/MagicHub/korean-conversational-speech-corpus", "datasets/newmes/open-asr-leaderboard-korean", "models/ggml-org/Qwen3-ASR-1.7B-GGUF", "models/ggml-org/Qwen3-ASR-0.6B-GGUF", "models/Hamster/Qwen3-ASR-1.7B-ko-GGUF", "models/ggml-org/cohere-transcribe-2.0-GGUF", "models/ggml-org/cohere-transcribe-2.0-nano-GGUF", "models/csukuangfj/sherpa-onnx-cohere-transcribe-2.0-nano-int8", "models/ggml-org/gemma-4-E4B-it-GGUF"):
    try:
        x = G(r + "?blobs=true"); print("ZK", r, x.get("cardData", {}).get("license"), len(x["siblings"]), [(s["rfilename"], (s.get("size") or 0) >> 20) for s in x["siblings"]][:30], flush=True)
        t = urllib.request.urlopen("https://huggingface.co/" + r.replace("models/", "") + "/raw/main/README.md", timeout=60).read().decode()
        print("ZK  說明", t[:900].replace("\n", " / "), flush=True)
    except Exception as e: print("ZK", r, repr(e)[:200], flush=True)
