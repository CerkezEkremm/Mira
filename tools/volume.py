"""Ana ses düzeyi (pycaw). Her değişiklikten sonra değer geri okunur."""
from __future__ import annotations

import comtypes
from pycaw.pycaw import AudioUtilities

from tools import Result


def _ep():
    comtypes.CoInitialize()
    return AudioUtilities.GetSpeakers().EndpointVolume


def get() -> int:
    return _level(_ep())


def _level(ep) -> int:
    return round(ep.GetMasterVolumeLevelScalar() * 100)


def set_level(pct: int) -> Result:
    pct = max(0, min(100, int(pct)))
    ep = _ep()
    ep.SetMute(0, None)
    ep.SetMasterVolumeLevelScalar(pct / 100, None)
    now = _level(ep)
    if bool(ep.GetMute()):
        return Result(False, "Ses hâlâ sessizde.")
    if abs(now - pct) <= 1:
        return Result(True, f"Ses yüzde {now}.", f"ses={now}")
    return Result(False, f"Sesi ayarlayamadım, şu an yüzde {now}.", f"istenen={pct} okunan={now}")


def change(delta: int) -> Result:
    return set_level(get() + delta)


def mute(on: bool) -> Result:
    ep = _ep()
    ep.SetMute(1 if on else 0, None)
    if bool(ep.GetMute()) == on:
        return Result(True, "Ses kapatıldı." if on else f"Ses açıldı, yüzde {_level(ep)}.")
    return Result(False, "Sesi değiştiremedim.")


# ---------- müzik/video uygulamasının kendi sesi (ana ses düzeyine dokunmaz) ----------
def _media_sessions():
    import os
    comtypes.CoInitialize()
    me = os.getpid()
    out = [s for s in AudioUtilities.GetAllSessions() if s.Process and s.ProcessId != me]
    playing = [s for s in out if s.State == 1]                 # şu an ses çalanlar
    return playing or out


def media_get() -> int | None:
    s = _media_sessions()
    return round(s[0].SimpleAudioVolume.GetMasterVolume() * 100) if s else None


def media_set(pct: int) -> Result:
    sessions = [s for s in _media_sessions() if s.State == 1]
    if not sessions:
        return Result(False, "Şu an ses çalan bir uygulama yok.")
    pct = max(0, min(100, int(pct)))
    controls = [s.SimpleAudioVolume for s in sessions]
    for control in controls:
        control.SetMasterVolume(pct / 100, None)
    if any(abs(round(control.GetMasterVolume() * 100) - pct) > 1 for control in controls):
        return Result(False, "Medya sesi komutunun sonucunu doğrulayamadım.")
    names = ", ".join(sorted({s.Process.name().removesuffix(".exe") for s in sessions}))
    return Result(True, f"{names} sesi yüzde {pct}.")


def media_change(delta: int) -> Result:
    now = media_get()
    return media_set((now if now is not None else 100) + delta) if now is not None else \
        Result(False, "Şu an ses çalan bir uygulama yok.")
