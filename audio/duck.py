"""Mira dinlerken ve konuşurken diğer uygulamaların sesini kıs (müzik, video), beklemeye dönünce geri aç.

Ana ses düzeyine dokunmaz: yalnız uygulama başına ses (Windows ses karıştırıcısı). Mira'nın kendi sesi hariç.
"""
from __future__ import annotations

import os
import threading


class Ducker:
    def __init__(self, level: float = 0.25, log=print):
        self.level = level              # kısılınca kalan oran
        self.log = log
        self._saved: dict[int, tuple[object, float]] = {}   # pid → (ses arayüzü, eski düzey)
        self._lock = threading.Lock()
        self._want = False

    def duck(self) -> None:
        if not self._want:
            self._want = True
            threading.Thread(target=self._apply, daemon=True, name="ses-kısma").start()

    def restore(self) -> None:
        if self._want:
            self._want = False
            threading.Thread(target=self._apply, daemon=True, name="ses-kısma").start()

    def _apply(self) -> None:
        with self._lock:
            try:
                import comtypes
                from pycaw.pycaw import AudioUtilities
                comtypes.CoInitialize()
                if self._want and not self._saved:
                    me = os.getpid()
                    for s in AudioUtilities.GetAllSessions():
                        if not s.Process or s.ProcessId == me or s.State != 1:     # 1: şu an ses çalıyor
                            continue
                        vol = s.SimpleAudioVolume
                        old = vol.GetMasterVolume()
                        if old > self.level:
                            vol.SetMasterVolume(old * self.level, None)
                            self._saved[s.ProcessId] = (vol, old)
                elif not self._want and self._saved:
                    for vol, old in self._saved.values():
                        try:
                            vol.SetMasterVolume(old, None)
                        except Exception:       # uygulama bu arada kapandı
                            pass
                    self._saved.clear()
            except Exception as e:
                self.log(f"Ses kısma çalışmadı: {type(e).__name__}: {e}")
