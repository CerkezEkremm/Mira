from __future__ import annotations

import re
import time

import schedule
from commands import Intent
from tools import Result
from .reply import Reply


def update(session, it: Intent) -> Reply:
    from tools import updates
    if it.name == "update_exclude":
        session.excluded |= set(it.args["groups"]) or {it.args["what"]}
        what = " ve ".join({"oyun": "oyunlara", "sürücü": "sürücülere"}.get(g, g) for g in it.args["groups"]) \
            or it.args["what"]
        return Reply(it.name, session._say(f"Tamam, {what} dokunmuyorum."))
    if it.name == "report_ack":
        if session.tasks is not None and session.tasks.pending():
            return Reply(it.name, session._say("Tamam, işler bitince haber vereceğim."))
        return Reply(it.name, session._say("Tamam, bitince hangi sürüme geçtiğini söyleyeceğim."))
    if it.name == "jobs_status":
        long = session.tasks.status() if session.tasks is not None else ""
        if session.faults is not None and session.faults.status():
            long = f"{long} {session.faults.status()}".strip()
        upd = session.jobs.say() if session.jobs else ""
        if long and upd.startswith("Arka planda süren"):
            upd = ""
        return Reply(it.name, session._say(" ".join(x for x in (long, upd) if x) or "Arka planda bir iş yok."))
    if it.name == "update_all":
        res = updates._list("upgrade", "--include-unknown")
        if isinstance(res, updates.Result):
            return Reply(it.name, session._say(res.say), ok=False)
        items = [i for i in res[0] if not i["pinned"] and not updates._unknown(i["version"])
                 and not any(updates.in_group(i, g) for g in session.excluded)]
        if not items:
            return Reply(it.name, session._say("Güncellenecek uygun bir uygulama yok."))
        names = ", ".join(i["name"] for i in items[:4]) + (" ve diğerleri" if len(items) > 4 else "")
        session._confirm = ("update_all", time.monotonic() + 30, lambda: session._start_updates(items))
        return Reply(it.name, session._say(f"{len(items)} uygulamayı güncelleyeceğim: {names}. Onaylamak için "
                                        f"evet deyin."), follow_up=True)
    res, item = updates.plan(it.args["name"])
    if item is None:
        return Reply(it.name, session._say(res.say), ok=res.ok, follow_up=not res.ok and "Hangisini" in res.say)
    group = next((g for g in session.excluded if updates.in_group(item, g)), None)
    if group:
        return Reply(it.name, session._say(f"{item['name']} dokunmamamı istediğiniz gruptan; güncellemiyorum."),
                     ok=False)
    procs = updates.running(item)
    if procs:
        session._choice = {"until": time.monotonic() + 30, "now": lambda: session._start_updates([item]),
                        "later": lambda: session._schedule(f"{it.args['name']} güncelle",
                                                        schedule.parse(f"akşam {item['name']} güncelle"))}
        return Reply(it.name, session._say(f"{item['name']} şu an açık; güncelleme onu kapatabilir. Şimdi mi "
                                        f"güncelleyeyim, yoksa akşama mı bırakayım?"), follow_up=True)
    return Reply(it.name, session._say(session._start_updates([item]).say))


def package(session, it: Intent) -> Reply:
    """Kur / kaldır / onar: önce paketi ve kapsamı söyler, "evet" ile arka planda yapar. Sürümü koru: hemen."""
    from tools import updates
    name = it.args["name"]
    if not name:                                  # "bu sürümü koru": son konuşulan uygulama
        last = session.history.last("app_update", "app_install", "app_repair", "apps_installed", ok=None)
        name = (last.args.get("name") if last else "") or ""
        if not name:
            return Reply(it.name, session._say("Hangi uygulamanın sürümünü koruyayım?"), ok=False, follow_up=True)
    res, item = (updates.install_plan if it.name == "app_install" else updates.installed_item)(name)
    if item is None:
        return Reply(it.name, session._say(res.say), ok=res.ok, detail=res.detail,
                     follow_up="Hangisini" in res.say)
    if it.name == "app_pin":
        r = updates.pin(item, it.args["on"])
        return Reply(it.name, session._say(r.say), ok=r.ok, detail=r.detail)
    group = next((g for g in session.excluded if updates.in_group(item, g)), None)
    if group and it.name != "app_install":
        return Reply(it.name, session._say(f"{item['name']} dokunmamamı istediğiniz gruptan; bir şey yapmıyorum."),
                     ok=False)
    ver = "" if updates._unknown(item.get("version", "")) else f" {item['version']}"
    what = {"app_install": (f"{item['name']}{ver} uygulamasını resmî WinGet kaynağından kuracağım", "kuruyorum",
                            updates.install),
            "app_uninstall": (f"{item['name']}{ver} uygulamasını bilgisayardan kaldıracağım; ayarları ve "
                              f"verileri uygulamaya göre silinebilir", "kaldırıyorum", updates.uninstall),
            "app_repair": (f"{item['name']} uygulamasını onaracağım; kurulum dosyaları yeniden yazılır",
                           "onarıyorum", updates.repair)}[it.name]
    procs = updates.running(item) if it.name != "app_install" else []
    if procs:
        what = (what[0] + ". Uygulama şu an açık, işlem sırasında kapanabilir", *what[1:])
    session._confirm = (it.name, time.monotonic() + 30,
                     lambda: session._start_updates([item], run=what[2], verb=what[1]))
    return Reply(it.name, session._say(f"{what[0]}. Onaylamak için evet deyin."), follow_up=True)


def start_updates(session, items: list, run=None, verb: str = "güncelliyorum") -> "Result":
    """Paketleri sırayla arka planda güncelle; her biri bitince söyle. Durum jobs'ta kalır (kesintiye dayanır)."""
    import threading

    from tools import updates
    from tools import Result as R
    jobs = session.jobs
    if jobs:
        for i in items:
            jobs.add(i["id"], i["name"], i["version"], i.get("available", ""))

    session._halt_updates = False

    def work():
        for i in items:
            if session._halt_updates:                 # "her şeyi durdur": sıradakiler başlamaz
                if jobs:
                    jobs.set(i["id"], "olmadı", f"{i['name']} durduruldu; başlamadan iptal edildi.")
                continue
            if jobs:
                jobs.set(i["id"], "kuruluyor")
            res = (run or updates.upgrade)(i)
            if jobs:
                jobs.set(i["id"], "bitti" if res.ok else "olmadı", res.say)
            if res.ok and session.changes is not None:
                undo, note = {"kuruyorum": (f"{i['name']} uygulamasını kaldır", ""),
                              "kaldırıyorum": ("", "Geri almak için yeniden kurulması gerekir."),
                              "onarıyorum": ("", "Onarım geri alınmaz.")}.get(
                    verb, ("", "Eski sürüme Mira ile dönülemez."))
                session.changes.add(res.say, undo, note)
            (session.notify or (lambda s: session._say(s)))(res.say)

    threading.Thread(target=work, daemon=True, name="güncelleme").start()
    first = items[0]
    to = f" {first['available']} sürümüne" if first.get("available") and not updates._unknown(first["available"]) else ""
    if run is not None:
        to = ""
    what = f"{first['name']} uygulamasını{to}" if len(items) == 1 else f"{len(items)} uygulamayı"
    return R(True, f"{what} {verb}; bitince haber vereceğim. Yönetici izni çıkarsa ekrandaki onayı "
                   f"sizin vermeniz gerekiyor.")

# ---------- seçimler, onaylar, ertelemeler ----------
def chosen(session, text: str) -> Reply | None:
    from textutil import fold
    c, session._choice = session._choice, None
    t = fold(text)
    if time.monotonic() > c["until"]:
        return None
    if re.search(r"\b(şimdi|hemen|evet|güncelle|olur)\b", t):
        res = c["now"]()
        return Reply("app_update", session._say(res.say), ok=res.ok)
    if re.search(r"\b(akşam|sonra|bekle|bırak|bitince|yarın)\w*", t):
        return c["later"]()
    if re.search(r"\b(vazgeç|hayır|iptal|boş ver)\b", t):
        return Reply("app_update", session._say("Peki, güncellemiyorum."))
    return None
