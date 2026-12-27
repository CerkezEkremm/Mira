"""Bilgisayarı kapat / yeniden başlat / uyut / oturumu kapat. Asistan önce onay alır (assistant._power).

Kapatma ve yeniden başlatma DELAY_S saniye sonra olur; bu sürede cancel() ile geri alınabilir.
"""
from __future__ import annotations

import ctypes
import subprocess

from tools import Result

DELAY_S = 15
ACTIONS = {
    "shutdown": "Bilgisayarı kapatıyorum",
    "restart": "Bilgisayarı yeniden başlatıyorum",
    "sleep": "Bilgisayarı uyku moduna alıyorum",
    "logoff": "Oturumu kapatıyorum",
}
QUESTIONS = {
    "shutdown": "Bilgisayarı kapatayım mı?",
    "restart": "Bilgisayarı yeniden başlatayım mı?",
    "sleep": "Bilgisayarı uyku moduna alayım mı?",
    "logoff": "Oturumu kapatayım mı? Açık işler kapanır.",
}


def _run(*args: str) -> bool:
    return subprocess.run(["shutdown", *args], capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0


def do(action: str) -> Result:
    if action == "shutdown":
        ok = _run("/s", "/t", str(DELAY_S), "/c", "Mira: bilgisayar kapaniyor.")
    elif action == "restart":
        ok = _run("/r", "/t", str(DELAY_S), "/c", "Mira: bilgisayar yeniden basliyor.")
    elif action == "logoff":
        ok = _run("/l")
    elif action == "sleep":
        # SetSuspendState(hibernate=False, force=False, wake_events=False); hazırda bekletme açıksa uyku yerine o olabilir
        ok = bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))
    else:
        return Result(False, "Bu güç işlemini bilmiyorum.")
    if not ok:
        return Result(False, "Windows bu işlemi kabul etmedi.")
    tail = f" {DELAY_S} saniye içinde iptal diyebilirsiniz." if action in ("shutdown", "restart") else ""
    return Result(True, ACTIONS[action] + "." + tail)


def cancel() -> Result:
    if _run("/a"):
        return Result(True, "Kapatmayı iptal ettim.")
    return Result(False, "İptal edilecek bir kapatma yok.")
