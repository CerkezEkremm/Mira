from __future__ import annotations

import datetime as dt
import re
import time

from tools import agenda as ag
from .reply import Reply


def book(session) -> ag.Agenda:
    if getattr(session, "agenda", None) is None:
        session.agenda = ag.Agenda()
    return session.agenda


def when(t: str, now: dt.datetime | None = None) -> tuple[dt.date | None, dt.time | None]:
    """Gün ve saat: "cuma saat 8de" → cuma 08.00 (o günün sabahı), "yarın 3te" → yarın 15.00."""
    from tools.timers import parse_clock

    now = now or dt.datetime.now()
    day = ag.parse_day(t, now.date())
    if day is None:
        clock = parse_clock(t, now)
        return (clock.date(), clock.time()) if clock else (None, None)
    plain = re.sub(r"\b(yarın|bugün|öbür gün|ertesi gün)\b", "saat", t)
    if not re.search(r"\b(saat|sabah|öğle\w*|akşam|gece)\b", plain):     # "cuma 10da toplantı"
        plain = re.sub(r"\b(\d{1,2}(?: \d{2})?(?: buçuk)?(?:de|da|te|ta|e|a)?)\b(?! (?:" + "|".join(ag.MONTHS) + "))",
                       r"saat \1", plain, count=1)
    start = max(now, dt.datetime.combine(day, dt.time(0, 0))) - dt.timedelta(minutes=1)
    clock = parse_clock(plain, start)
    if clock and clock.date() != day:
        clock = parse_clock(plain, dt.datetime.combine(day, dt.time(0, 0)) - dt.timedelta(minutes=1))
    return day, clock.time() if clock else None


def handle(session, name: str, args: dict, now: dt.datetime | None = None) -> Reply:
    now = now or dt.datetime.now()
    t = args.get("text", "")
    book_ = book(session)
    if name == "agenda_list":
        first, last, label = ag.parse_range(t, now.date())
        items = book_.between(first, last)
        if label == "bugün" and not re.search(r"\bbugün", t) and ag.title_of(t):    # "toplantım var mı"
            items = book_.find(t)
            label = "önümüzdeki günlerde"
            if not items:
                return Reply(name, session._say("Takvimde öyle bir etkinlik görünmüyor."))
            return Reply(name, session._say(f"{label.capitalize()}: "
                                            + "; ".join(ag.say_item(i, now.date()) for i in items[:6]) + "."))
        if not items:
            return Reply(name, session._say(f"{label.capitalize()} takvimde bir şey yok."))
        many = first != last
        said = "; ".join(ag.say_item(i, now.date(), with_day=many) for i in items[:6])
        more = f" ve {len(items) - 6} etkinlik daha" if len(items) > 6 else ""
        return Reply(name, session._say(f"{label.capitalize()}: {said}{more}."))
    if name == "agenda_remove":
        day = ag.parse_day(t, now.date())
        hits = book_.find(t, day)
        if not hits:
            return Reply(name, session._say("Takvimde böyle bir etkinlik bulamadım."), ok=False)
        if len(hits) > 1:
            options = "; ".join(ag.say_item(i, now.date()) for i in hits[:3])
            return Reply(name, session._say(f"Birden fazla var: {options}. Hangisi olduğunu günüyle söyler misiniz?"),
                         ok=False)
        item = book_.remove(hits[0]["id"])
        if item.get("remind_id") and session.timers is not None:
            session.timers.remove(item["remind_id"])
        return Reply(name, session._say(f"Takvimden sildim: {ag.say_item(item, now.date())}."))
    day, clock = when(t, now)
    title = ag.title_of(t)
    if day is None:
        return Reply(name, session._say("Hangi gün? Örneğin 'cuma saat 10da toplantı ekle' diyebilirsiniz."), ok=False)
    if not title:
        return Reply(name, session._say("Ne ekleyeyim? Örneğin 'yarın saat 3te diş randevum var'."), ok=False)
    start = dt.datetime.combine(day, clock or dt.time(0, 0))
    if (clock and start <= now) or day < now.date():
        return Reply(name, session._say("Bu zaman geçmiş görünüyor; günü ya da saati tekrar söyler misiniz?"), ok=False)
    remind = None
    if clock and session.timers is not None and start.timestamp() - ag.REMIND_BEFORE > time.time():
        remind = session.timers.add("reminder", start.timestamp() - ag.REMIND_BEFORE,
                                    f"15 dakika sonra {title}")["id"]
    item = book_.add(title, day, clock, remind)
    tail = " On beş dakika önce hatırlatacağım." if remind else ""
    return Reply(name, session._say(f"Takvime ekledim: {ag.say_item(item, now.date())}.{tail}"))
