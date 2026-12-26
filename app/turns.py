"""一段聲音裡有兩個人接著講話時，依說話的人拆成幾句，避免兩個人的話被當成同一句翻譯。
（完全同時講話的聲音已經混在一起，拆不開。）"""
from pathlib import Path

import numpy as np

from .paths import asset


class TurnSplitter:
    def __init__(self):
        self.d = None
        seg, emb = asset("speaker/segmentation.int8.onnx"), asset("speaker/embedding.onnx")
        if not (Path(seg).exists() and Path(emb).exists()):
            return
        import sherpa_onnx as so
        self.d = so.OfflineSpeakerDiarization(so.OfflineSpeakerDiarizationConfig(
            segmentation=so.OfflineSpeakerSegmentationModelConfig(
                pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=seg), num_threads=1),
            embedding=so.SpeakerEmbeddingExtractorConfig(model=emb, num_threads=1),
            clustering=so.FastClusteringConfig(num_clusters=-1, threshold=0.5),
            min_duration_on=0.3, min_duration_off=0.3))

    def __call__(self, x: np.ndarray):
        if self.d is None or len(x) < 2 * 16000:
            return [x]
        turns = [(t.start, t.end, t.speaker) for t in self.d.process(x).sort_by_start_time()]
        cuts = []
        for (_, e0, s0), (b1, _, s1) in zip(turns, turns[1:]):
            if s0 != s1 and b1 >= e0 - 0.1:  # 重疊的不切
                cuts.append(int((e0 + b1) / 2 * 16000))
        parts = [p for p in np.split(x, cuts) if len(p) >= 0.4 * 16000]
        return parts or [x]
