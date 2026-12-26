"""一段聲音裡有兩個人接著講話時，依說話的人拆成幾句，避免兩個人的話被當成同一句翻譯。
（完全同時講話的聲音已經混在一起，拆不開。）"""
import threading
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


class Voices:
    """認聲線：同一個人固定同一個編號（0 起算），給字幕換顏色。不確定時回 None（白色），不要亂猜。"""
    MAX = 8

    def __init__(self, same=0.5, new=0.35, min_new=1.2):
        self.same, self.new, self.min_new = same, new, min_new
        self.people = []  # [聲線總和, 累積秒數, 最後出現的順序]
        self.n = 0
        self.lock = threading.Lock()
        self.ex = None
        emb = asset("speaker/embedding.onnx")
        if Path(emb).exists():
            import sherpa_onnx as so
            self.ex = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=emb, num_threads=1))

    def vec(self, x):
        s = self.ex.create_stream()
        s.accept_waveform(16000, np.asarray(x, dtype=np.float32))
        s.input_finished()
        v = np.array(self.ex.compute(s), dtype=np.float32)
        return v / (np.linalg.norm(v) + 1e-9)

    def __call__(self, x, learn=True, v=None):
        """learn=False：句子還沒講完，只認人、不記新的人"""
        sec = len(x) / 16000
        if (self.ex is None and v is None) or sec < 1.0:  # 太短的句子實測分不出是誰
            return None
        v = self.vec(x[:48000]) if v is None else v  # 最多聽 3 秒就夠認人，省 CPU
        with self.lock:
            return self._match(v, sec, learn)

    def _match(self, v, sec, learn):
        sims = [float(p[0] @ v / (np.linalg.norm(p[0]) + 1e-9)) for p in self.people]
        k = int(np.argmax(sims)) if sims else -1
        best = sims[k] if sims else -1.0
        self.n += 1
        if best >= self.same:
            if learn:
                w = min(sec, 4.0)
                p = self.people[k]
                p[0], p[1], p[2] = p[0] + v * w, p[1] + w, self.n
            return k
        if not learn:
            return None
        if best < self.new and sec >= self.min_new:
            if len(self.people) < self.MAX:
                self.people.append([v * sec, sec, self.n])
                return len(self.people) - 1
            k = min(range(self.MAX), key=lambda i: self.people[i][2])  # 滿了：讓給最久沒講話的
            self.people[k] = [v * sec, sec, self.n]
            return k
        return None
