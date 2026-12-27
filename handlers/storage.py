from __future__ import annotations

import time

from commands import Intent
from .reply import Reply


def disk_cleanup(session, it: Intent, progress: str) -> Reply:
    from tools import disk, fileops

    if it.name == "disk_plan":
        session._say(progress)
    rows = disk.installers()
    res = (disk.plan(it.args.get("gb", 0), old_installers=rows) if it.name == "disk_plan"
           else disk.installer_report(rows))
    if not rows:
        return Reply(it.name, session._say(res.say), ok=res.ok, detail=res.detail)
    try:
        plan = fileops.plan("trash", "bunları", [path for path, _ in rows])
        sizes = dict(rows)
        cutoff = time.time_ns() - 30 * 86400 * 10**9
        if any(stamp[0] != sizes[path] or stamp[1] >= cutoff for path, _, stamp in plan.items):
            raise ValueError("Yükleyici listesi tarama sırasında değişti. Taramayı tekrar çalıştırın.")
    except (ValueError, OSError) as exc:
        return Reply(it.name, session._say(res.say), detail=f"{res.detail}\nÇöp kutusu planı hazırlanamadı: {exc}")
    session._confirm = ("file_trash", time.monotonic() + 30, lambda: fileops.execute(plan))
    return Reply(it.name, session._say(res.say + " Listelenen yükleyici adaylarını çöp kutusuna atayım mı?"),
                 detail=res.detail, follow_up=True)


def files(session, it: Intent, run) -> Reply:
    from pathlib import Path

    from tools import files
    a = it.args
    if it.name in ("file_undo", "file_dupes"):
        res = run(it)
        return Reply(it.name, session._say(res.say), ok=res.ok, detail=res.detail)
    if it.name in ("file_copy", "file_move", "file_rename", "file_trash"):
        from tools import fileops

        source = a["source"]
        recent = session.history.file_targets(multiple=fileops.multiple_reference(source))
        try:
            plan = fileops.plan(it.name.removeprefix("file_"), recent=[Path(p) for p in recent], **a)
        except ValueError as e:
            return Reply(it.name, session._say(str(e)), ok=False)
        except OSError as e:
            return Reply(it.name, session._say("Dosya planı hazırlanamadı."), ok=False, detail=str(e))
        if plan.confirm:
            session._confirm = (it.name, time.monotonic() + 30, lambda: fileops.execute(plan))
            return Reply(it.name, session._say(plan.say), follow_up=True, detail=plan.detail)
        res = fileops.execute(plan)
        return Reply(it.name, session._say(res.say), ok=res.ok, detail=res.detail)
    if it.name == "file_find":
        q = files.Query(a.get("words", ""), a.get("kind", ""), a.get("days"), a.get("content", False),
                        a.get("folder", ""), a.get("newest", False))
        found = files.search(q, top=1 if q.newest else 5)
        a["paths"] = [str(p) for p in found]          # "aç", "ikincisini aç", "konumunu göster" için
        if a.get("open") and found:
            res = files.open_file(found[0])
            return Reply(it.name, session._say(res.say), ok=res.ok)
        res = files.describe(found)
        return Reply(it.name, session._say(res.say), ok=res.ok, follow_up=res.ok, detail=res.detail)
    if it.name == "file_list":
        paths = [Path(p) for p in a["paths"]]
        if len(paths) == 1:
            return Reply(it.name, session._say("Yalnız bu dosyayı buldum. Açayım mı?"), follow_up=True)
        names = "; ".join(f"{i}. {p.stem.replace('_', ' ')}, {files.where(p)}" for i, p in enumerate(paths, 1))
        return Reply(it.name, session._say(names + ". Hangisini açayım?"), follow_up=True)
    p = Path(a["path"])
    res = files.open_file(p) if it.name == "file_open" else files.reveal(p)
    return Reply(it.name, session._say(res.say), ok=res.ok)
