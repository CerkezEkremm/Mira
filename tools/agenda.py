"""Mira'nın yerel takvimi: "yarın saat 3'te diş randevum var", "bu hafta neyim var", "cumaki toplantıyı sil".

Kayıtlar data/takvim.json'da; saatli etkinliğe 15 dakika önce hatırlatma kurulur. İnternet ve hesap gerekmez.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
from pathlib import Path

import config

DAYS = ["pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar"]
MONTHS = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"]
REMIND_BEFORE = 15 * 60
_POSSESSIVE = {"randevum": "randevu", "randevumu": "randevu", "toplantım": "toplantı", "toplantımı": "toplantı",
               "dersim": "ders", "dersimi": "ders", "maçım": "maç", "sınavım": "sınav", "görüşmem": "görüşme",
               "doktorum": "doktor", "işim": "iş", "uçağım": "uçak", "yemeğim": "yemek", "provam": "prova"}


def parse_day(t: str, today: dt.date | None = None) -> dt.date | None:
    """'bugün', 'yarın', 'öbür gün', 'cuma', 'haftaya salı', '25 aralık' → tarih; yoksa None. t fold() edilmiş."""
    today = today or dt.date.today()
    if re.search(r"\b(öbür gün|ertesi gün|yarından sonra)", t):
        return today + dt.timedelta(days=2)
    if re.search(r"\byarın", t):
        return today + dt.timedelta(days=1)
    if re.search(r"\bbugün", t):
        return today
    if m := re.search(rf"\b(\d{{1,2}}) ({'|'.join(MONTHS)})\w*", t):
        day, month = int(m[1]), MONTHS.index(m[2]) + 1
        try:
            d = dt.date(today.year, month, day)
        except ValueError:
            return None
        return d if d >= today else d.replace(year=today.year + 1)
    if m := re.search(rf"\b(haftaya |gelecek |önümüzdeki )?({'|'.join(sorted(DAYS, key=len, reverse=True))})", t):
        if m[1]:
            return today + dt.timedelta(days=7 - today.weekday() + DAYS.index(m[2]))
        return today + dt.timedelta(days=(DAYS.index(m[2]) - today.weekday()) % 7)
    return None


def parse_range(t: str, today: dt.date | None = None) -> tuple[dt.date, dt.date, str]:
    """Liste sorusu için aralık: (ilk gün, son gün, okunuş)."""
    today = today or dt.date.today()
    if re.search(r"\b(haftaya|gelecek hafta|önümüzdeki hafta)\b(?! \w*(pazar|salı|çarşamba|perşembe|cuma))", t):
        start = today + dt.timedelta(days=7 - today.weekday())
        return start, start + dt.timedelta(days=6), "gelecek hafta"
    if re.search(r"\bbu hafta", t):
        return today, today + dt.timedelta(days=6 - today.weekday()), "bu hafta"
    if re.search(r"\bbu ay", t):
        nxt = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        return today, nxt - dt.timedelta(days=1), "bu ay"
    d = parse_day(t, today)
    if d:
        return d, d, say_day(d, today)
    if re.search(r"\b(yaklaşan|sıradaki|önümüzdeki|gelecek)", t) or re.search(r"takvim", t):
        return today, today + dt.timedelta(days=30), "önümüzdeki 30 gün"
    return today, today, "bugün"


def say_day(d: dt.date, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    n = (d - today).days
    if n == 0:
        return "bugün"
    if n == 1:
        return "yarın"
    if 1 < n < 7:
        return DAYS[d.weekday()]
    return f"{d.day} {MONTHS[d.month - 1]}"


def title_of(t: str) -> str:
    """Sözden etkinlik adı: "yarın saat 3te diş randevum var" → "diş randevu"."""
    from commands import _TIME_WORDS

    t = re.sub(rf"\b({'|'.join(DAYS)}|bugün|yarın)(ki)? günü\b", r"\1", t)
    s = re.sub(r"\b(takvim\w*|ajanda\w*|ekle\w*|yaz\w*|kaydet\w*|not et\w*|var|olacak|mira|lütfen|"
               r"haftaya|gelecek|önümüzdeki|öbür|ertesi|yarından sonra|"
               + "|".join(DAYS) + r"|\d{1,2} (?:" + "|".join(MONTHS) + r")\w*)\b", " ", t)
    s = _TIME_WORDS.sub(" ", s)
    s = re.sub(r"\b\d{1,2}(?: \d{2})?(?:de|da|te|ta|e|a)?\b", " ", s)
    words = [_POSSESSIVE.get(w, w) for w in s.split()]
    while words and words[0] in ("bir", "da", "de", "ve", "için", "a", "e"):
        words.pop(0)
    while words and words[-1] in ("bir", "da", "de", "ve", "için"):
        words.pop()
    return " ".join(words)


class Agenda:
    def __init__(self, path: Path | None = None):
        self.path = path or config.resolve("data/takvim.json")
        self._lock = threading.Lock()
        try:
            self.items: list[dict] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")

    def add(self, title: str, day: dt.date, at: dt.time | None = None, remind_id: int | None = None) -> dict:
        start = dt.datetime.combine(day, at or dt.time(0, 0))
        with self._lock:
            item = {"id": max([0] + [i["id"] for i in self.items]) + 1, "title": title,
                    "start": start.isoformat(timespec="minutes"), "all_day": at is None}
            if remind_id is not None:
                item["remind_id"] = remind_id
            self.items.append(item)
            self.items.sort(key=lambda i: i["start"])
            self._save()
        return item

    def remove(self, item_id: int) -> dict | None:
        with self._lock:
            hit = next((i for i in self.items if i["id"] == item_id), None)
            if hit:
                self.items = [i for i in self.items if i["id"] != item_id]
                self._save()
            return hit

    def between(self, first: dt.date, last: dt.date) -> list[dict]:
        with self._lock:
            return [dict(i) for i in self.items if first <= dt.datetime.fromisoformat(i["start"]).date() <= last]

    def find(self, t: str, day: dt.date | None = None) -> list[dict]:
        """Silinecek etkinlik: adındaki sözcüklerden biri ve (söylendiyse) günü tutanlar; yalnız bugünden sonrası."""
        from textutil import fold

        words = {w[:4] for w in title_of(t).split() if len(w) > 2}
        today = dt.date.today()
        out = []
        for i in self.between(today, dt.date.max):
            start = dt.datetime.fromisoformat(i["start"]).date()
            if day and start != day:
                continue
            if not words or words & {w[:4] for w in fold(i["title"]).split()}:
                out.append(i)
        return out


def say_item(i: dict, today: dt.date | None = None, with_day: bool = True) -> str:
    from tools.timers import say_clock

    start = dt.datetime.fromisoformat(i["start"])
    day = say_day(start.date(), today) if with_day else ""
    clock = "" if i["all_day"] else say_clock(start, dt.datetime.combine(start.date(), dt.time(0, 0)))
    return " ".join(p for p in (day, clock, i["title"]) if p)
