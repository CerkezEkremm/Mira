"""Tek giriş akışı: 16 kHz mono int16, 80 ms parçalar, ring buffer, yarım-dubleks susturma."""
from __future__ import annotations

import collections
import queue
import threading
import time

import numpy as np
import sounddevice as sd


class Mic:
    def __init__(self, samplerate: int = 16000, chunk: int = 1280, device: str | int | None = None,
                 ring_seconds: float = 5.0):
        self.sr = samplerate
        self.chunk = chunk
        self.device = device if device not in ("", None) else None
        self._q: queue.Queue[tuple[float, np.ndarray]] = queue.Queue(maxsize=200)
        self._ring = collections.deque(maxlen=int(ring_seconds * samplerate / chunk))
        self._lock = threading.Lock()
        self._muted = threading.Event()
        self._off = threading.Event()            # kullanıcı kapattı: konuşma bitince de açılmaz
        self._tap: queue.Queue[tuple[float, np.ndarray]] | None = None   # konuşurken araya girme dinleyicisi
        self.dropped = 0
        self.overflows = 0
        self._stream: sd.InputStream | None = None

    def _cb(self, indata, frames, t, status):
        if status.input_overflow:
            self.overflows += 1
        if self._off.is_set():
            return
        if self._muted.is_set():
            tap = self._tap
            if tap is not None:
                try:                             # parçanın başladığı an (yankı giderici çalınan sesle eşler)
                    latency = self._stream.latency if self._stream is not None else 0.0
                    tap.put_nowait((time.perf_counter() - frames / self.sr - latency, indata[:, 0].copy()))
                except queue.Full:
                    pass
            return
        x = indata[:, 0].copy()
        now = time.perf_counter()
        with self._lock:
            self._ring.append(x)
        try:
            self._q.put_nowait((now, x))
        except queue.Full:
            self.dropped += 1

    def start(self) -> None:
        self._stream = sd.InputStream(samplerate=self.sr, channels=1, dtype="int16",
                                      blocksize=self.chunk, device=self.device, callback=self._cb)
        self._stream.start()

    def stop(self) -> None:
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def read(self, timeout: float = 1.0) -> tuple[float, np.ndarray] | None:
        """(zaman damgası, int16 parça) ya da zaman aşımında None."""
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

    def preroll(self, ms: int) -> np.ndarray:
        n = max(0, int(ms * self.sr / 1000 / self.chunk))
        with self._lock:
            parts = list(self._ring)[-n:] if n else []
        return np.concatenate(parts) if parts else np.zeros(0, np.int16)

    def after_cue(self, tail_ms: int) -> None:
        """Bip hoparlörden çıkıp bitene kadar bekle, o sesi at: bip kayda karışmasın."""
        time.sleep(tail_ms / 1000)
        self.flush()

    def mute(self) -> None:
        """TTS/bip çalarken mikrofonu sustur ve kuyruğu boşalt."""
        self._muted.set()
        self.flush()

    def unmute(self) -> None:
        self.flush()
        self._muted.clear()

    def tap_start(self) -> queue.Queue:
        """Susturulmuşken gelen sesi ayrı kuyruğa ver (ana kuyruğa ve halka tampona girmez)."""
        self._tap = queue.Queue(maxsize=100)
        return self._tap

    def tap_stop(self) -> None:
        self._tap = None

    @property
    def off(self) -> bool:
        return self._off.is_set()

    def set_off(self, off: bool) -> bool:
        """Kullanıcının mikrofon düğmesi: kapalıyken "Hey Mira" ve alkış duyulmaz, ses kaydedilmez."""
        if off:
            self._off.set()
            self.flush()
            with self._lock:
                self._ring.clear()
        else:
            self._off.clear()
        return off

    def flush(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                return

    @property
    def device_name(self) -> str:
        idx = self.device if self.device is not None else sd.default.device[0]
        return sd.query_devices(idx)["name"]
