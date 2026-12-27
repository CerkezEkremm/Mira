"""Yankı giderme: Mira'nın hoparlörden çaldığı ses biliniyor; mikrofondaki kopyası tahmin edilip çıkarılır.

Bölümlü frekans alanı uyarlamalı süzgeç (PBFDAF, overlap-save, normalize LMS). Süzgeç ~0,5 sn geriye bakar:
hoparlör/mikrofon gecikmesi ve odanın yansımaları içinde kalır. Kullanıcı konuşurken (çift konuşma) öğrenme yavaşlar.
"""
from __future__ import annotations

import threading

import numpy as np


class EchoCanceller:
    """Oda değişmediği için süzgeç oturum boyunca korunur: ilk ~10 sn konuşmada öğrenir (benzetimde 28–31 dB).
    Yankıyı azaltmadığı sürece mikrofonu olduğu gibi geçirir: bu bilgisayarın mikrofon dizisi Mira'nın sesini zaten
    kendisi siliyor (2026-12-20 oda ölçümü), süzgeç o durumda sesi bozmamalı."""

    def __init__(self, block: int = 512, partitions: int = 16, mu: float = 0.5):
        self.B, self.P, self.mu = block, partitions, mu
        self.reset()

    def reset(self) -> None:
        B, P = self.B, self.P
        self.W = np.zeros((P, B + 1), np.complex128)          # süzgeç (her bölüm bir blok gecikme)
        self.X = np.zeros((P, B + 1), np.complex128)          # son P referans bloğunun spektrumu
        self.prev = np.zeros(B)                                # overlap-save: önceki referans bloğu
        self.erle = 0.0                                        # öğrenilen yankı azaltımı (dB, yumuşatılmış)
        self._mic = np.zeros(0)
        self._ref = np.zeros(0)

    def _block(self, d: np.ndarray, x: np.ndarray) -> np.ndarray:
        B = self.B
        Xf = np.fft.rfft(np.concatenate([self.prev, x]))
        self.prev = x
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = Xf
        y = np.fft.irfft((self.W * self.X).sum(axis=0))[B:]
        e = d - y
        ed, ee = float(np.dot(d, d)) + 1.0, float(np.dot(e, e)) + 1.0
        X2 = (np.abs(self.X) ** 2).sum(axis=0)
        if X2.sum() < 1e6 * len(X2):                            # Mira susuyor: öğrenecek bir şey yok
            return e
        talk = self.erle > 6 and ee > 0.5 * ed                  # süzgeç oturmuşken artık büyük: kullanıcı konuşuyor
        if not talk:
            self.erle = 0.95 * self.erle + 0.05 * 10 * np.log10(ed / ee)
        E = np.fft.rfft(np.concatenate([np.zeros(B), e]))
        W = self.W + np.conj(self.X) * (self.mu * (0.05 if talk else 1.0) * E / (X2 + 1e6))
        w = np.fft.irfft(W, axis=1)
        w[:, B:] = 0                                           # doğrusal evrişim kısıtı
        self.W = np.fft.rfft(w, axis=1)
        if self.erle < 3 or ee > ed:                           # yankı azalmıyor (ör. mikrofon sürücüsü zaten siliyor)
            return d                                           # sesi bozmaz, olduğu gibi geçirir
        return e

    def process(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        """mic ve ref aynı anın aynı uzunlukta parçaları (int16 ölçeğinde); temizlenmiş mic (int16) döner."""
        self._mic = np.concatenate([self._mic, np.asarray(mic, np.float64)])
        self._ref = np.concatenate([self._ref, np.asarray(ref, np.float64)])
        out = []
        while len(self._mic) >= self.B and len(self._ref) >= self.B:
            d, self._mic = self._mic[:self.B], self._mic[self.B:]
            x, self._ref = self._ref[:self.B], self._ref[self.B:]
            out.append(self._block(d, x))
        if not out:
            return np.zeros(0, np.int16)
        return np.clip(np.concatenate(out), -32768, 32767).astype(np.int16)


class Reference:
    """Hoparlöre giden sesin zaman çizelgesi (16 kHz): çalan sesi zaman damgasıyla yazar, mikrofon parçasıyla aynı anı
    okur. lead_ms: referans mikrofondan biraz önce başlasın (süzgeç yalnız geriye bakabilir)."""

    def __init__(self, sr: int = 16000, seconds: float = 120, lead_ms: int = 150):
        self.sr, self.lead = sr, int(lead_ms * sr / 1000)
        self.buf = np.zeros(int(seconds * sr), np.float32)
        self.t0: float | None = None
        self._lock = threading.Lock()

    def start(self, t: float) -> None:
        with self._lock:
            self.t0 = t
            self.buf[:] = 0

    def _pos(self, t: float) -> int:
        return int(round((t - self.t0) * self.sr))

    def write(self, t: float, samples: np.ndarray, sr: int) -> None:
        """t: bu sesin hoparlörden çıkmaya başlayacağı an (perf_counter)."""
        if self.t0 is None:
            return
        x = np.asarray(samples, np.float32).ravel()
        if sr != self.sr:
            n = int(len(x) * self.sr / sr)
            x = np.interp(np.arange(n) * sr / self.sr, np.arange(len(x)), x).astype(np.float32)
        with self._lock:
            p = self._pos(t)
            if p < 0 or p >= len(self.buf):
                return
            x = x[: len(self.buf) - p]
            self.buf[p:p + len(x)] = x * 32767

    def read(self, t: float, n: int) -> np.ndarray:
        """Mikrofonun t anında başlayan n örneklik parçasına karşılık gelen çalınan ses."""
        if self.t0 is None:
            return np.zeros(n, np.float32)
        with self._lock:
            p = self._pos(t) - self.lead
            out = np.zeros(n, np.float32)
            a, b = max(p, 0), min(p + n, len(self.buf))
            if b > a:
                out[a - p:b - p] = self.buf[a:b]
            return out
