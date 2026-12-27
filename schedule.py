"""Zamanlanmış komutlar: "her cuma güncellemeleri kontrol et", "VS Code'u akşama güncelle", "saat 9'da sesi kıs".

Komutun kendisi normal yönlendirmeyle anlaşılır; burada yalnız zaman kısmı ayrılır. Kayıtlar tools.timers.Scheduler'da
"task" türüyle durur (kalıcı); zamanı gelince main komutu çalıştırır.
"""
from __future__ import annotations

import datetime as dt
import calendar
import re
from dataclasses import dataclass

from textutil import fold

_DAYS = ["pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar"]
_PART = {"sabah": 9, "öğle": 13, "öğlen": 13, "akşam": 20, "gece": 23}
_WEEKLY_HOUR = 10                                    # "her cuma …" saat söylenmediyse
_REPEAT = re.compile(rf"\bher (gün|sabah|akşam|gece|hafta içi|{'|'.join(_DAYS)})\w*")
_ONCE = re.compile(r"\b(?:(bu|yarın) )?(sabah|öğlen|öğle|akşam|gece)(?:ı|a|e|ye|leyin|in)?\b|\byarın\b")
_CLOCK = re.compile(r"\bsaat \d{1,2}(?:[ .]\d{2})?(?: buçuk)?(?:'?(?:de|da|te|ta))?\b")
_FILLER = re.compile(r"\b(bırak\w*|ertele\w*|ama (kurma|yükleme|güncelleme)|sadece rapor (ver|et)|"
                     r"kontrol etsin|olsun|lütfen)\b")


@dataclass
class Task:
    command: str            # zamanı gelince çalıştırılacak söz
    at: float               # ilk çalışma (epoch)
    repeat: str = ""        # "" | "daily" | "weekdays" | "weekly"
    spoken_when: str = ""   # "her cuma saat 10.00'da"


def parse(text: str, now: dt.datetime | None = None) -> Task | None:
    """Zaman + komut ise Task, değilse None. Komut kısmı gerçek bir komut değilse (sohbet) None."""
    from commands import route
    now = now or dt.datetime.now()
    t = re.sub(r"^(hey )?mira\b\s*", "", fold(text)).strip(" .!?")
    if after := _after(t, now):                      # "bir saat sonra bilgisayarı kapat"
        return after
    rep, once, clock = _REPEAT.search(t), _ONCE.search(t), _CLOCK.search(t)
    if not (rep or once or clock):
        return None
    if route(text).name in ("timer_set", "alarm_set", "reminder_set", "timers_list", "timers_cancel"):
        return None                                  # "saat 9'da hatırlat" hatırlatıcıdır
    command = t
    for m in (rep, once, clock):
        if m:
            command = command.replace(m.group(0), " ")
    command = " ".join(_FILLER.sub(" ", command).split())
    if not command or route(command).name in ("chat", "empty", "research", "unsupported", "stop", "withdraw"):
        return None
    hour, minute = None, 0
    if clock:
        from tools.timers import parse_clock
        base = now.replace(hour=0, minute=0) if rep else now     # tekrarlayanda "saat 9" sabah 9'dur
        c = parse_clock(clock.group(0) + (" " + once.group(0) if once else ""), base)
        if c:
            hour, minute = c.hour, c.minute
    word = (rep.group(1) if rep else once.group(2) if once and once.group(2) else "")
    if hour is None:
        hour = _PART.get(word, _WEEKLY_HOUR if rep else 20 if not once else 9)
    if rep:
        kind = word
        repeat = "daily" if kind in ("gün", *_PART) else "weekdays" if kind == "hafta içi" else "weekly"
        first = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if repeat == "weekly":
            first += dt.timedelta(days=(_DAYS.index(kind) - now.weekday()) % 7)
        while first <= now or (repeat == "weekdays" and first.weekday() > 4):
            first += dt.timedelta(days=7 if repeat == "weekly" else 1)
        label = {"daily": "her gün", "weekdays": "hafta içi her gün", "weekly": f"her {kind}"}[repeat]
        return Task(command, first.timestamp(), repeat, f"{label} saat {first:%H.%M}")
    first = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if (once and once.group(1) == "yarın") or (once and once.group(0) == "yarın"):
        first += dt.timedelta(days=1)
    while first <= now:
        first += dt.timedelta(days=1)
    from tools.timers import say_clock
    return Task(command, first.timestamp(), "", say_clock(first, now))


_AFTER = re.compile(r"\b(yarım saat|bir buçuk saat|(\d+|bir|iki|üç|dört|beş|on|on beş|yirmi|otuz|kırk|kırk beş|elli)"
                    r"(?: buçuk)? (saniye|dakika|saat))(?: ve (\d+) dakika)? (?:sonra|içinde)\b")


def _after(t: str, now: dt.datetime) -> Task | None:
    m = _AFTER.search(t)
    if not m:
        return None
    from commands import route
    from tools.timers import words_to_digits
    command = " ".join(_FILLER.sub(" ", t.replace(m.group(0), " ")).split())
    if not command or route(command).name in ("chat", "empty", "research", "unsupported", "stop", "withdraw",
                                              "timer_set", "alarm_set", "reminder_set", "timers_list", "timers_cancel"):
        return None
    if m.group(1) == "yarım saat":
        secs = 1800
    elif m.group(1) == "bir buçuk saat":
        secs = 5400
    else:
        n = int(words_to_digits(m.group(2)).replace(" ", "") or 0)
        unit = {"saniye": 1, "dakika": 60, "saat": 3600}[m.group(3)]
        secs = n * unit + (unit // 2 if " buçuk " in m.group(1) + " " else 0) + int(m.group(4) or 0) * 60
    if secs <= 0:
        return None
    first = now + dt.timedelta(seconds=secs)
    span = m.group(0).rsplit(" ", 1)[0]
    return Task(command, first.timestamp(), "", f"{span} sonra, saat {first:%H.%M}")


def next_time(at: float, repeat: str, now: float) -> float | None:
    """Tekrarlayan görevin bir sonraki anı (kaçırılanları atlar)."""
    if not repeat:
        return None
    d = dt.datetime.fromtimestamp(at)
    if repeat == "month_end":
        current = dt.datetime.fromtimestamp(now)
        return month_end(d.replace(year=current.year, month=current.month, day=1), current).timestamp()
    step = dt.timedelta(days=7 if repeat == "weekly" else 1)
    while d.timestamp() <= now or (repeat == "weekdays" and d.weekday() > 4):
        d += step
    return d.timestamp()


def month_end(clock: dt.datetime, after: dt.datetime) -> dt.datetime:
    """Ayın son pazartesi–cuma günü, aynı yerel saatte."""
    first = clock.replace(day=1)
    while True:
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        while last.weekday() >= 5:
            last -= dt.timedelta(days=1)
        if last > after:
            return last
        first = (first + dt.timedelta(days=32)).replace(day=1)
