"""Alarm, zamanlayıcı ve hatırlatıcı: Türkçe zaman ifadesi çözümü + kalıcı zamanlayıcı (data/zamanlayicilar.json).

Zamanı gelen kayıt `on_due(item)` ile bildirilir (main: ses + pencere). Kapanıp açılınca kayıtlar geri yüklenir;
kapalıyken zamanı geçmiş olanlar açılışta "kaçırdınız" diye bildirilir.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

import config

_ONES = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
_TENS = {"on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50, "altmış": 60}
_UNIT = {"saniye": 1, "sn": 1, "dakika": 60, "dk": 60, "saat": 3600, "gün": 86400}


def words_to_digits(t: str) -> str:
    """'yirmi beş dakika' → '25 dakika', 'on' → '10' (yalnız sayı sözcükleri)."""
    def num(m):
        tens, ones = m.group(1), m.group(2)
        return str((_TENS.get(tens, 0) if tens else 0) + (_ONES.get(ones, 0) if ones else 0))
    tens = "|".join(_TENS)
    ones = "|".join(_ONES)
    suffix = r"(?=(?:de|da|te|ta|ye|ya|e|a)?\b)"            # "yedide", "üçte", "ona" de sayılır
    return re.sub(rf"\b(?:({tens})(?: ({ones}))?|({ones})){suffix}",
                  lambda m: num(m) if m.group(1) else str(_ONES[m.group(3)]), t)


def parse_duration(t: str) -> int | None:
    """'5 dakika', '1 saat 20 dakika', 'yarım saat', '2 buçuk saat', '90 saniye' → saniye; yoksa None."""
    t = re.sub(r"\byarım saat", "30 dakika", words_to_digits(t))
    total, found = 0, False
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)( buçuk)? ?(saniye|sn|dakika|dk|saat|gün)", t):
        n = float(m.group(1).replace(",", ".")) + (0.5 if m.group(2) else 0)
        total += int(n * _UNIT[m.group(3)])
        found = True
    return total if found and total > 0 else None


def parse_clock(t: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """'saat 7de', '7 30da', 'sabah 7', 'akşam 8 buçukta', 'yarın 9da', 'öğlen' → gelecekteki an; yoksa None.

    Metin fold() edilmiş olmalı ("7'de" → "7de", "7:30" → "7 30").
    """
    now = now or dt.datetime.now()
    t = words_to_digits(t)
    suffix = r"(?:de|da|te|ta|ye|ya|e|a)?\b"              # "18.30'a", "yediye", "7'de"
    m = re.search(r"\b(?:saat|yarın|bugün|(sabah|öğle(?:den sonra)?|öğlen|akşam|gece)) "
                  rf"(\d{{1,2}})(?:[ .](\d{{2}}))?( buçuk)?{suffix}", t)
    if not m:
        m2 = re.search(rf"\b(\d{{1,2}})[ .](\d{{2}}){suffix}", t)
        if not m2:
            if m3 := re.search(rf"\b(\d{{1,2}}) buçuk{suffix}", t):
                h, mi, part = int(m3.group(1)), 30, ""
            elif re.search(r"\böğlen\b", t):
                h, mi, part = 12, 0, ""
            else:
                return None
        else:
            h, mi, part = int(m2.group(1)), int(m2.group(2)), ""
    else:
        part, h, mi = m.group(1) or "", int(m.group(2)), int(m.group(3) or 0)
        if m.group(4):
            mi = 30
        if not part:
            pm = re.search(r"\b(sabah|öğleden sonra|akşam|gece)\b", t)
            part = pm.group(1) if pm else ""
    if h > 23 or mi > 59:
        return None
    if part in ("akşam", "öğleden sonra") and h < 12:
        h += 12
    elif part == "gece" and 6 <= h < 12:
        h += 12
    elif part.startswith("öğle") and h < 6:
        h += 12
    tomorrow = bool(re.search(r"\byarın\b", t))
    hours = [h]
    if not part and 0 < h < 12:
        hours = [h + 12] if h <= 6 else [h, h + 12]        # "saat 3" öğleden sonradır; "saat 8" sabah ya da akşam
    days = [1] if tomorrow else [0, 1]
    at = next(c for d in days for hh in hours
              if (c := (now + dt.timedelta(days=d)).replace(hour=hh, minute=mi, second=0, microsecond=0)) > now)
    return at


def say_duration(s: int) -> str:
    h, rem = divmod(int(round(s)), 3600)
    m, sec = divmod(rem, 60)
    parts = ([f"{h} saat"] if h else []) + ([f"{m} dakika"] if m else []) + ([f"{sec} saniye"] if sec and not h else [])
    return " ".join(parts) or "birkaç saniye"


def say_clock(at: dt.datetime, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    day = "" if at.date() == now.date() else "yarın " if at.date() == (now + dt.timedelta(days=1)).date() \
        else f"{at.day}.{at.month} "
    return f"{day}saat {at:%H.%M}"


class Scheduler:
    def __init__(self, on_due: Callable[[dict], None], path: Path | None = None):
        self.on_due = on_due
        self.path = path or config.resolve("data/zamanlayicilar.json")
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self.skill_source: Callable[[], list[dict]] | None = None
        try:
            self.items: list[dict] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []
        self._stop = False
        threading.Thread(target=self._loop, name="zamanlayıcı", daemon=True).start()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")

    def add(self, kind: str, at: float, label: str = "", repeat: str = "") -> dict:
        """kind: timer | alarm | reminder | task (label = çalıştırılacak komut); at: epoch saniye.
        repeat: "" | daily | weekdays | weekly (schedule.next_time)."""
        item = {"kind": kind, "at": at, "label": label}
        if repeat:
            item["repeat"] = repeat
        with self._lock:                            # aynı milisaniyede eklenen iki kayıt aynı kimliği almasın
            item["id"] = max([int(time.time() * 1000)] + [i["id"] + 1 for i in self.items])
            self.items.append(item)
            self.items.sort(key=lambda i: i["at"])
            self._save()
        self._wake.set()
        return item

    def cancel(self, kind: str | None = None) -> int:
        """kind None: hepsi. Silinen sayısı."""
        with self._lock:
            keep = [i for i in self.items if kind and i["kind"] != kind]
            n = len(self.items) - len(keep)
            self.items = keep
            self._save()
        return n

    def remove(self, item_id: int) -> bool:
        """Tek bir kaydı sil (düzeltme: "dokuz değil dokuz buçuk")."""
        with self._lock:
            n = len(self.items)
            self.items = [i for i in self.items if i["id"] != item_id]
            self._save()
            return len(self.items) < n

    def pending(self, kind: str | None = None) -> list[dict]:
        with self._lock:
            return [dict(i) for i in self.items if not kind or i["kind"] == kind]

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop:
            with self._lock:
                now = time.time()
                due = [i for i in self.items if i["at"] <= now]
                if due:
                    from schedule import next_time
                    self.items = [i for i in self.items if i["at"] > now]
                    for i in due:                              # tekrarlayan: bir sonraki ana kur
                        nxt_at = next_time(i["at"], i.get("repeat", ""), now)
                        if nxt_at:
                            self.items.append({**i, "at": nxt_at})
                    self.items.sort(key=lambda i: i["at"])
                    self._save()
                nxt = self.items[0]["at"] - now if self.items else 3600
            if self.skill_source:
                try:
                    skill_items = self.skill_source()
                    due.extend(i for i in skill_items if i["at"] <= now)
                    nxt = min((nxt, *(i["at"] - now for i in skill_items if i["at"] > now)))
                except (OSError, ValueError, TypeError, KeyError):     # bozuk beceri kaydı alarmları durdurmasın
                    pass
            for item in due:
                try:
                    self.on_due(item)
                except Exception:
                    pass
            self._wake.wait(min(max(nxt, 0.05), 30))       # bir sonraki ana kadar uyu (en çok 30 sn)
            self._wake.clear()

    def stop(self) -> None:
        self._stop = True
        self._wake.set()
