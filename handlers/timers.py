from __future__ import annotations

import datetime as dt
import time
from .reply import Reply


_QUESTIONS = {("timer_set", "when"): "Kaç dakikalık kurayım?", ("alarm_set", "when"): "Saat kaça kurayım?",
              ("reminder_set", "text"): "Neyi hatırlatayım?", ("reminder_set", "when"): "Ne zaman hatırlatayım?"}


def timer(session, name: str, args: dict) -> Reply:
    from tools.timers import say_clock, say_duration
    if session.timers is None:
        return Reply(name, session._say("Zamanlayıcı bu oturumda kapalı."), ok=False)
    if name == "timers_list":
        items = session.timers.pending(args.get("kind"))
        if not items:
            return Reply(name, session._say("Kurulu bir alarm ya da zamanlayıcı yok."))
        now = time.time()
        parts = []
        for i in items[:4]:
            left = say_duration(i["at"] - now)
            parts.append({"timer": f"zamanlayıcıda {left} kaldı",
                          "alarm": f"{say_clock(dt.datetime.fromtimestamp(i['at']))} alarm var",
                          "reminder": f"{left} sonra hatırlatma: {i['label']}",
                          "task": f"{'tekrarlı, ' if i.get('repeat') else ''}"
                                  f"{say_clock(dt.datetime.fromtimestamp(i['at']))} {i['label']}"}[i["kind"]])
        return Reply(name, session._say(("; ".join(parts)).capitalize() + "."))
    if name == "timers_cancel":
        n = session.timers.cancel(args.get("kind"))
        return Reply(name, session._say(f"{n} tanesini iptal ettim." if n > 1 else "İptal ettim." if n else
                                     "İptal edilecek bir şey yok."), ok=bool(n))
    # kurma: eksik bilgi varsa sor
    missing = ("text" if name == "reminder_set" and not args.get("text") else
               "when" if not (args.get("seconds") or args.get("at")) else None)
    if missing:
        session._ask = {"intent": name, "args": args, "slot": missing, "until": time.monotonic() + 30, "tries": 0}
        return Reply(name, session._say(_QUESTIONS[(name, missing)]), follow_up=True)
    at = time.time() + args["seconds"] if args.get("seconds") else args["at"]
    kind = {"timer_set": "timer", "alarm_set": "alarm", "reminder_set": "reminder"}[name]
    item = session.timers.add(kind, at, args.get("text", ""))
    session._undo = {"kind": "timer", "id": item["id"]}
    when = (f"{say_duration(args['seconds'])} sonra" if args.get("seconds")
            else say_clock(dt.datetime.fromtimestamp(at)) + "'de")
    say = {"timer": f"Tamam, {when} haber vereceğim.",
           "alarm": f"Alarm kuruldu: {say_clock(dt.datetime.fromtimestamp(at))}.",
           "reminder": f"Tamam, {when} hatırlatacağım: {args.get('text', '')}."}[kind]
    return Reply(name, session._say(say))


def stopwatch(session, action: str, now: float | None = None) -> Reply:
    now = time.monotonic() if now is None else now
    started = getattr(session, "_watch_t0", None)

    def span(s: float) -> str:
        s = int(s)
        h, m, sec = s // 3600, s % 3600 // 60, s % 60
        parts = [f"{h} saat"] * bool(h) + [f"{m} dakika"] * bool(m) + [f"{sec} saniye"] * bool(sec or not (h or m))
        return " ".join(parts)
    if action == "start":
        if started is not None:
            return Reply("stopwatch", session._say(f"Kronometre zaten çalışıyor: {span(now - started)}."))
        session._watch_t0 = now
        return Reply("stopwatch", session._say("Kronometre başladı."))
    if started is None:
        return Reply("stopwatch", session._say("Çalışan bir kronometre yok."), ok=False)
    if action == "stop":
        session._watch_t0 = None
        return Reply("stopwatch", session._say(f"Kronometreyi durdurdum: {span(now - started)}."))
    return Reply("stopwatch", session._say(f"{span(now - started).capitalize()} oldu."))
