"""Çift alkış algılayıcı.

10 ms çerçevelerde enerji (dBFS) izlenir. Tek alkış =
  ani yükseliş (onset) + uyarlanır gürültü tabanının belirgin üstü + dar tepe
  + hızlı sönüm + yüksek frekans payı (konuşma/vurmalı bastan ayırır).
İki alkış arası min_gap..max_gap ms ise True döner.
"""
from __future__ import annotations

import numpy as np


class ClapDetector:
    LOOKAHEAD = 8  # çerçeve; sönüm kontrolü için 80 ms bekleme

    def __init__(self, sr: int = 16000, frame_ms: int = 10, rise_db: float = 18.0, onset_db: float = 10.0,
                 decay_db: float = 12.0, max_width_ms: int = 50, hf_cutoff_hz: float = 1500,
                 hf_ratio: float = 0.35, min_abs_dbfs: float = -40.0, min_gap_ms: int = 150,
                 max_gap_ms: int = 700, refractory_ms: int = 1200, **_):
        self.sr = sr
        self.flen = sr * frame_ms // 1000
        self.fms = frame_ms
        self.rise_db, self.onset_db, self.decay_db = rise_db, onset_db, decay_db
        self.max_width = max(1, max_width_ms // frame_ms)
        self.hf_ratio, self.min_abs = hf_ratio, min_abs_dbfs
        self.min_gap, self.max_gap, self.refr = min_gap_ms, max_gap_ms, refractory_ms
        freqs = np.fft.rfftfreq(self.flen * 2, 1 / sr)
        self._hf_mask = freqs >= hf_cutoff_hz
        self._win = np.hanning(self.flen * 2).astype(np.float32)
        self.reset()

    def reset(self) -> None:
        self._buf = np.zeros(0, np.float32)
        self._db: list[float] = []      # çerçeve enerjileri (son ~30)
        self._raw: list[np.ndarray] = []
        self._t = 0                     # işlenen çerçeve sayısı
        self.floor = -60.0
        self._last_clap_t: int | None = None
        self._block_until = 0
        self._skip_until = 0
        self.claps: list[int] = []      # hata ayıklama: tek alkış zamanları (ms)

    def _hf_share(self, a: np.ndarray, b: np.ndarray) -> float:
        x = np.concatenate([a, b]) * self._win
        p = np.abs(np.fft.rfft(x)) ** 2
        tot = p.sum() + 1e-12
        return float(p[self._hf_mask].sum() / tot)

    def process(self, chunk_i16: np.ndarray) -> bool:
        """Bir mikrofon parçası işle; çift alkış tamamlandıysa True."""
        x = chunk_i16.astype(np.float32) / 32768.0
        self._buf = np.concatenate([self._buf, x])
        fired = False
        while len(self._buf) >= self.flen:
            f, self._buf = self._buf[:self.flen], self._buf[self.flen:]
            rms = float(np.sqrt(np.mean(f * f)) + 1e-9)
            self._db.append(20 * np.log10(rms))
            self._raw.append(f)
            if len(self._db) > 32:
                self._db.pop(0)
                self._raw.pop(0)
            self._t += 1
            if self._evaluate():
                fired = True
        return fired

    def _evaluate(self) -> bool:
        db = self._db
        L = self.LOOKAHEAD
        if len(db) < L + 3:
            return False
        i = len(db) - 1 - L               # aday çerçeve (80 ms geride)
        t_i = self._t - 1 - L
        e = db[i]
        is_candidate = (
            t_i >= self._skip_until
            and e >= self.min_abs
            and e - self.floor >= self.rise_db
            and e - min(db[i - 1], db[i - 2]) >= self.onset_db
        )
        if not is_candidate:
            # gürültü tabanı: aşağı hızlı, yukarı yavaş
            a = 0.1 if e < self.floor else 0.005
            self.floor += a * (e - self.floor)
            return False
        # tepe: aday + sonraki 2 çerçeve
        peak = max(db[i:i + 3])
        width = sum(1 for v in db[i:i + L + 1] if v >= peak - 6.0)
        tail = max(db[i + L - 2:i + L + 1])
        hf = self._hf_share(self._raw[i], self._raw[i + 1])
        self._skip_until = t_i + 3        # aynı tepeyi iki kez sayma
        if width > self.max_width or peak - tail < self.decay_db or hf < self.hf_ratio:
            return False
        ms = t_i * self.fms
        self.claps.append(ms)
        if ms < self._block_until:
            return False
        if self._last_clap_t is not None and self.min_gap <= ms - self._last_clap_t <= self.max_gap:
            self._last_clap_t = None
            self._block_until = ms + self.refr
            return True
        self._last_clap_t = ms
        return False
