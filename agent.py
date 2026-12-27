"""Ajan modu durumu: sesli parola akışı ve canlı ölçüm döngüsü. Yazılı ve sesli asistan aynı nesneyi paylaşır.

Akış: "ajan moduna geç" → Mira kodu sorar → "kod 4" → mod açılır; yanlış kodda yazışmaya dönülür.
"Kod 4" bir güvenlik kilidi değil, mod geçiş sözcüğüdür (yanında duyan herkes söyleyebilir); mod yalnız
izleme ve üreticinin izin verdiği performans ayarlarını yapar.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Callable

CODE = re.compile(r"\bkod\s*(4|dört)\b")
CODE_TIMEOUT_S = 30


class Agent:
    def __init__(self):
        self.active = False
        self._asked_at = 0.0
        self._loop: threading.Thread | None = None
        self._stop = threading.Event()
        self.mode: str | None = None

    # ---------- parola ----------
    def ask_code(self) -> None:
        self._asked_at = time.monotonic()

    @property
    def awaiting_code(self) -> bool:
        return self._asked_at > 0 and time.monotonic() - self._asked_at < CODE_TIMEOUT_S

    def check_code(self, folded_text: str) -> bool:
        """Bekleyen parola sorusunu kapatır; kod doğruysa modu açar."""
        self._asked_at = 0.0
        self.active = bool(CODE.search(folded_text))
        return self.active

    def leave(self) -> None:
        self.active, self._asked_at = False, 0.0

    # ---------- canlı ölçüm ----------
    def start_feed(self, push: Callable[[dict], None], period_s: float = 1.5, mode_period_s: float = 5.0,
                   log: Callable[[str], None] = print) -> None:
        """Mod açıkken ölçümleri `push`a gönder (arayüz). Performans modu ayrı iş parçacığında okunur (~2 sn sürer)."""
        if self._loop and self._loop.is_alive():
            return
        self._stop.clear()
        self.mode = None

        def read_mode():
            import pythoncom
            from tools import control_center

            pythoncom.CoInitialize()                  # UI Automation bu iş parçacığında COM ister
            while not self._stop.is_set():
                try:
                    key = control_center.current(launch=False)
                    self.mode = control_center.MODES[key][1] if key else "Kontrol Merkezi kapalı"
                except Exception as e:
                    log(f"Ajan: performans modu okunamadı ({e})")
                self._stop.wait(mode_period_s)

        def run():
            from tools.sysmon import Monitor

            mon = Monitor()
            while not self._stop.wait(period_s):
                snap = mon.snapshot()
                snap["mode"] = self.mode
                try:
                    push(snap)
                except Exception:
                    pass

        threading.Thread(target=read_mode, name="ajan mod", daemon=True).start()
        self._loop = threading.Thread(target=run, name="ajan ölçüm", daemon=True)
        self._loop.start()

    def stop_feed(self) -> None:
        self._stop.set()
