"""Genel klavye kısayolu (her uygulamada çalışır): "ctrl+alt+m" → Mira'yı uyandır."""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

_MODS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
_NOREPEAT, _WM_HOTKEY = 0x4000, 0x0312


def parse(combo: str) -> tuple[int, int]:
    """"ctrl+alt+m" → (değiştiriciler, tuş kodu)."""
    *mods, key = [p.strip().lower() for p in combo.split("+")]
    vk = {"space": 0x20, "boşluk": 0x20}.get(key) or (ord(key.upper()) if len(key) == 1 else
                                                     0x70 + int(key[1:]) - 1 if key[:1] == "f" else 0)
    if not vk or any(m not in _MODS for m in mods):
        raise ValueError(f"Kısayol anlaşılmadı: {combo}")
    return sum(_MODS[m] for m in mods) | _NOREPEAT, vk


def start(combo: str, on_press, log=print) -> None:
    mods, vk = parse(combo)

    def loop():
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, mods, vk):
            log(f"Kısayol {combo} alınamadı (başka bir uygulama kullanıyor olabilir).")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == _WM_HOTKEY:
                on_press()

    threading.Thread(target=loop, daemon=True, name="kısayol").start()
