"""Oyun modu: öndeki pencere bir oyunsa Mira sohbet modelini ekran kartı belleğinden boşaltır ve sessizleşir
("Başka isteğiniz var mı?" sormaz). "Hey Mira" ve komutlar çalışmaya devam eder. Oyun kapanınca normale döner.

Oyun tanıma: süreç yolu bilinen oyun kütüphanelerinde (Steam, Epic, EA, Riot, Ubisoft, GOG, Xbox) ya da
ayarlardaki listede; ya da tam ekran bir pencere ekran kartını yoğun kullanıyor.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

_LIBS = ("steamapps\\common", "epic games", "ea games", "riot games", "ubisoft game launcher\\games", "gog galaxy\\games",
         "\\xboxgames\\", "windowsapps\\microsoft.minecraft", "battle.net\\", "rockstar games")
_NOT_GAMES = ("steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "eadesktop.exe", "riotclientservices.exe",
              "upc.exe", "galaxyclient.exe", "battle.net.exe")
_u32 = ctypes.windll.user32


def _foreground() -> tuple[int, int]:
    hwnd = _u32.GetForegroundWindow()
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return hwnd, pid.value


def _fullscreen(hwnd: int) -> bool:
    r = wintypes.RECT()
    if not hwnd or not _u32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    w, h = _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)
    return r.left <= 0 and r.top <= 0 and r.right >= w and r.bottom >= h


def is_game(exe: str, extra: tuple[str, ...] = ()) -> bool:
    e = exe.lower()
    if e.rsplit("\\", 1)[-1] in _NOT_GAMES:
        return False
    return any(lib in e for lib in _LIBS) or any(x.lower() in e for x in extra if x)


def current_game(extra: tuple[str, ...] = ()) -> str:
    """Öndeki oyunun adı (exe), oyun değilse boş."""
    import psutil
    hwnd, pid = _foreground()
    try:
        exe = psutil.Process(pid).exe()
    except psutil.Error:
        return ""
    if is_game(exe, extra):
        return exe.rsplit("\\", 1)[-1].removesuffix(".exe")
    return ""


class GameWatch:
    """Her `every` saniyede öndeki pencereye bakar; oyun girişi/çıkışında on_change(oyun_adı | "") çağırır.
    Alt-Tab ile kısa süre çıkmak modu bozmaz: oyun süreci açık kaldıkça mod sürer."""

    def __init__(self, on_change: Callable[[str], None], extra: tuple[str, ...] = (), every: float = 5.0):
        self.on_change, self.extra, self.every = on_change, extra, every
        self.game = ""
        self._pid = 0
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="oyun-izleyici").start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        import psutil
        while not self._stop.wait(self.every):
            try:
                if self.game:
                    if not psutil.pid_exists(self._pid):              # oyun kapandı
                        self.game, self._pid = "", 0
                        self.on_change("")
                    continue
                hwnd, pid = _foreground()
                name = current_game(self.extra)
                if name:
                    self.game, self._pid = name, pid
                    self.on_change(name)
            except Exception:
                time.sleep(self.every)
