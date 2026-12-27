"""Geçici ayarlar: "müziği 20 dakikalığına kıs", "yayın bitene kadar bildirimleri sustur", "oyun açıkken sesi kapat".

Komut yapılmadan önce eski durum okunur ve geri alma komutu (normal bir Türkçe komut) hazırlanır; süre bitince
zamanlayıcı ("task"), koşul bitince izleyici o komutu çalıştırır.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from textutil import fold

_DUR = re.compile(r"\b(\d+|yarım) (dakika|saat)(lığına|liğine|lık|lik|luğuna|boyunca)\b|\b(\d+) (dakika|saat) boyunca\b")
_TODAY = re.compile(r"\b(sadece bugün(?:lük)?|bugünlük|bugün boyunca|bu gün(?:lük)?)\b")
_UNTIL = re.compile(r"\b(.+?) (bitene|kapanana|sürene|bitinceye) kadar\b|\b(.+?) açıkken\b")
_SUBJECTS = {"yayın": ("obs64", "obs32", "obs", "streamlabs obs"), "toplantı": ("ms-teams", "teams", "zoom", "webex"),
             "film": ("vlc", "mpc-hc64", "potplayermini64"), "video": ("vlc", "mpc-hc64", "potplayermini64")}


@dataclass
class Temp:
    command: str
    seconds: int = 0
    until: str = ""             # konu: "yayın", "oyun", "toplantı" ya da uygulama adı
    procs: tuple[str, ...] = ()  # beklenen süreç adları (exe, uzantısız, küçük harf)


def parse(text: str) -> Temp | None:
    from tools.timers import words_to_digits
    t = re.sub(r"^(hey )?mira\b\s*", "", words_to_digits(fold(text))).strip(" .!?")
    today = _TODAY.search(t)
    if today:                                         # "sadece bugün sesi yüzde 30 yap": gece yarısı geri
        import datetime as dt
        now = dt.datetime.now()
        midnight = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time())
        command = " ".join(t.replace(today.group(0), " ").split())
        return Temp(command, int((midnight - now).total_seconds())) if command else None
    d, u = _DUR.search(t), _UNTIL.search(t)
    if d:
        unit = d.group(2) or d.group(5)
        secs = (1800 if unit == "saat" else 30) if d.group(1) == "yarım" else \
            int(d.group(1) or d.group(4)) * (3600 if unit == "saat" else 60)
        return Temp(" ".join(t.replace(d.group(0), " ").split()), secs)
    if u:
        subject = (u.group(1) or u.group(3)).strip()
        subject = re.sub(r"^(bu|şu|o)\s+", "", subject)
        command = " ".join(t.replace(u.group(0), " ").split())
        key = next((k for k in (*_SUBJECTS, "oyun") if subject.startswith(k)), "")
        procs = _SUBJECTS.get(key, ())
        if not key:                                   # "Spotify açıkken": uygulama adı
            from tools.apps import resolve
            label, cmd, check = resolve(subject)
            name = (check or subject.split()[0]).lower().removesuffix(".exe")
            key, procs = label or subject, (name,)
        return Temp(command, 0, key, procs) if command else None
    return None


def revert_command(intent) -> str | None:
    """Komut yapılmadan ÖNCE çağrılır: şimdiki durumu geri getirecek komut. Geri alınamıyorsa None."""
    from tools import volume
    n, a = intent.name, intent.args
    if n in ("volume_change", "volume_set", "mute", "unmute"):
        return f"sesi yüzde {volume.get()} yap"
    if n == "media_volume":
        now = volume.media_get()
        return f"müziğin sesini yüzde {now} yap" if now is not None else None
    if n == "dnd":
        return f"rahatsız etme modunu {'kapat' if a.get('on') else 'aç'}"
    if n == "night_light":
        return f"gece ışığını {'kapat' if a.get('on') else 'aç'}"
    if n in ("brightness_set", "brightness_change"):
        from tools import device
        b = device.brightness()
        return f"parlaklığı yüzde {b} yap" if b is not None else None
    return None


def running(procs: tuple[str, ...], game_pid: int = 0) -> bool:
    import psutil
    if game_pid:
        return psutil.pid_exists(game_pid)
    names = {(p.info["name"] or "").lower().removesuffix(".exe") for p in psutil.process_iter(["name"])}
    return any(p in names for p in procs)
