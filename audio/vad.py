"""Silero VAD (doğrudan onnxruntime, torch'suz) + konuşma sonu algılayıcı."""
from __future__ import annotations

import importlib.util
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort

WIN = 512   # 16 kHz'de 32 ms
CTX = 64


class SileroVAD:
    def __init__(self, sr: int = 16000):
        assert sr == 16000
        # paketi içe aktarmadan bul: silero_vad/__init__ torch yükler (~460 MB RAM)
        spec = importlib.util.find_spec("silero_vad")
        path = Path(spec.submodule_search_locations[0]) / "data" / "silero_vad.onnx"
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self._s = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        self._sr = np.array(sr, np.int64)
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), np.float32)
        self._ctx = np.zeros((1, CTX), np.float32)
        self._rest = np.zeros(0, np.float32)

    def probs(self, chunk_i16: np.ndarray) -> list[float]:
        """Parçayı 512'lik pencerelere böl; her pencere için konuşma olasılığı."""
        x = np.concatenate([self._rest, chunk_i16.astype(np.float32) / 32768.0])
        out = []
        n = len(x) // WIN
        for k in range(n):
            inp = np.concatenate([self._ctx, x[k * WIN:(k + 1) * WIN][None]], axis=1)
            p, self._state = self._s.run(None, {"input": inp, "state": self._state, "sr": self._sr})
            self._ctx = inp[:, -CTX:]
            out.append(float(p[0, 0]))
        self._rest = x[n * WIN:]
        return out


@dataclass
class Utterance:
    audio: np.ndarray        # int16
    speech_ms: int
    reason: str              # "sessizlik" | "azami_süre" | "konuşma_yok"
    t_last_speech: float     # son konuşma penceresinin perf_counter zamanı (tahmini)
    t_end: float             # konuşma sonu kararının zamanı


class Endpointer:
    """Uyandıktan sonra konuşmayı toplar; sessizlik/azami süre/zaman aşımında biter."""

    def __init__(self, vad: SileroVAD, sr: int = 16000, threshold: float = 0.5, silence_ms: int = 900,
                 min_speech_ms: int = 200, max_utterance_s: float = 15, start_timeout_s: float = 5, **_):
        self.vad, self.sr = vad, sr
        self.th = threshold
        self.win_ms = WIN * 1000 // sr
        self.silence_ms, self.min_speech_ms = silence_ms, min_speech_ms
        self.max_ms, self.start_timeout_ms = int(max_utterance_s * 1000), int(start_timeout_s * 1000)

    def start(self, preroll: np.ndarray | None = None) -> None:
        """preroll: uyanmadan hemen sonra halka tampondan alınan ses (ör. "Hey Mira, sesi aç")."""
        if preroll is None:
            preroll = np.zeros(0, np.int16)
        self.vad.reset()
        self._session = object()
        self._parts = [preroll] if len(preroll) else []
        self._elapsed = 0
        self._speech = 0
        self._sil = 0
        self._started = False
        self._t_last_speech = 0.0
        if len(preroll):
            self.feed(time.perf_counter(), preroll, collect=False)

    def feed(self, t: float, chunk: np.ndarray, collect: bool = True) -> Utterance | None:
        if collect:
            self._parts.append(chunk)
        for p in self.vad.probs(chunk):
            self._elapsed += self.win_ms
            if p >= self.th:
                self._speech += self.win_ms
                self._sil = 0
                self._t_last_speech = t
                if self._speech >= self.min_speech_ms:
                    self._started = True
            else:
                self._sil += self.win_ms
        if not collect:
            return None
        if self._started and self._sil >= self.silence_ms:
            return self._done("sessizlik", t)
        if self._elapsed >= self.max_ms:
            return self._done("azami_süre" if self._started else "konuşma_yok", t)
        if not self._started and self._elapsed >= self.start_timeout_ms:
            return self._done("konuşma_yok", t)
        return None

    def quiet_key(self, ms: int):
        """Söz başladı ve en az ms sessizlik geçtiyse o ana kadarki konuşmanın anahtarı; yeniden konuşulursa değişir."""
        return (self._session, self._speech) if self._started and self._sil >= ms else None

    def audio(self) -> np.ndarray:
        return np.concatenate(self._parts) if self._parts else np.zeros(0, np.int16)

    def _done(self, reason: str, t: float) -> Utterance:
        return Utterance(self.audio(), self._speech, reason, self._t_last_speech, t)
