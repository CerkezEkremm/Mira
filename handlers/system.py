from __future__ import annotations

import time

from commands import Intent
from .reply import Reply


def handle(session, it: Intent, address: str, run) -> Reply | None:
    if it.name == "app_wont_open":
        from tools import diagnose

        targets = []
        res = diagnose.app_wont_open(it.args["name"], targets)
        session._restart_app = (time.monotonic() + 60, *targets[0]) if targets else None
        say = res.say + (" Bunun için ‘yeniden başlat’ diyebilirsiniz." if targets else "")
        return Reply(it.name, session._say(say), ok=res.ok, detail=res.detail, follow_up=bool(targets))
    if it.name == "app_restart":
        from tools import diagnose

        pending, session._restart_app = session._restart_app, None
        if not pending or time.monotonic() > pending[0]:
            return Reply(it.name, session._say("Önce açılmayan uygulamanın adını söyleyin."), ok=False)
        _, label, name, processes = pending
        session._confirm = (it.name, time.monotonic() + 30, lambda: diagnose.restart_app(label, name, processes))
        return Reply(it.name, session._say(f"{label} yeniden başlatılsın mı? Açık işleri kaydedip evet deyin."),
                     follow_up=True)
    if it.name == "game_move":
        res = run(it)
        if not res.ok and not it.args.get("name") and "Hangi oyunu" in res.say:
            session._ask = {"intent": it.name, "args": it.args, "slot": "name", "until": time.monotonic() + 30}
            return Reply(it.name, session._say(res.say), ok=False, detail=res.detail, follow_up=True)
        return Reply(it.name, session._say(res.say), ok=res.ok, detail=res.detail)
    if it.name == "power":
        from tools import power
        action = it.args["action"]
        session._confirm = (action, time.monotonic() + 20, lambda: power.do(action))
        return Reply("power", session._say(power.QUESTIONS[action]), follow_up=True)
    if it.name == "game_prep":
        from tools import gameprep
        prep = gameprep.plan()

        def go():
            res = gameprep.run(prep)
            return Reply("game_prep", session._say(f"{res.say} İyi oyunlar {address}, kendimi de kapatıyorum."), quit=True)
        session._confirm = ("game_prep", time.monotonic() + 30, go)
        return Reply(it.name, session._say(prep.say()), follow_up=True, detail="\n".join(
            [f"• {t}" for _h, _p, t in prep.windows] + (["• Ollama (sohbet modeli)"] if prep.ollama else [])
            + ["• Mira"]))
    if it.name == "app_close_all":
        from tools import windows

        targets = windows.close_all_targets()
        if not targets:
            return Reply(it.name, session._say("Kapatılabilecek açık uygulama penceresi bulamadım."), ok=False)
        session._confirm = (it.name, time.monotonic() + 20, lambda: windows.close_all(targets))
        return Reply(it.name, session._say(
            f"{len(targets)} uygulama penceresini kapatayım mı? Onaylamak için evet deyin."
        ), follow_up=True)
    if it.name == "power_cancel":
        return session._cancel_power()
    if it.name in ("startup_disable", "startup_enable"):
        from tools import startup_apps

        enable = it.name == "startup_enable"
        res, entry = startup_apps.plan(it.args["name"], enable)
        if entry is not None:
            session._confirm = (it.name, time.monotonic() + 20, lambda: startup_apps.set_enabled(entry, enable))
            session._confirm_undo = (f"{it.args['name']} açılıştan kaldır" if enable
                                  else f"{it.args['name']} açılışa geri ekle")
        return Reply(it.name, session._say(res.say), ok=res.ok, detail=res.detail, follow_up=entry is not None)
    return None
