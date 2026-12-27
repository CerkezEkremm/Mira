"""Rutinler ve çalışma alanı, Windows eylemleri taklit edilerek sınanır."""
import datetime as dt
import json
import time
from types import SimpleNamespace

import pytest

from assistant import Assistant
from commands import route
from context import Done, History
from main import report_detail
from tools import Result, apps, files, windows


@pytest.fixture
def rig(tmp_path, monkeypatch):
    path = tmp_path / "islemler.jsonl"
    calls = []

    def record(kind):
        def perform(target):
            calls.append((kind, str(target)))
            return Result(True, f"{target} açıldı.")
        return perform

    monkeypatch.setattr(apps, "open_app", record("app"))
    monkeypatch.setattr(apps, "open_folder", record("folder"))
    monkeypatch.setattr(files, "open_file", record("file"))
    monkeypatch.setattr(apps, "resolve", lambda name: (name, name if name in apps.KNOWN else None, None))
    monkeypatch.setattr(windows, "close_all_targets", lambda: [(1, 2, "Deneme")])
    monkeypatch.setattr(windows, "close_all", record("close"))
    return Assistant(None, " ".join, history=History(path)), calls, path


def test_teach_list_edit_reload_and_run(rig):
    bot, calls, path = rig
    bot.handle("Chrome aç")
    bot.history.add(Done(time.time(), "Nasılsın?", "chat"))
    bot.history.add(Done(time.time(), "parola örnek", "app_open", {"name": "parola örnek"}))
    bot.history.add(Done(time.time(), "kod dört", "agent_code"))
    bot.handle("Belgeler klasörünü aç")
    bot.handle("Paint aç")

    reply = bot.handle("son üç işi 'Geliştirme Modu' diye kaydet")
    assert reply.ok and "kaydet" in reply.spoken and not reply.follow_up
    assert report_detail(reply).splitlines() == ["1. Chrome aç", "2. Belgeler klasörünü aç", "3. Paint aç"]
    saved = path.with_name("rutinler.json").read_text(encoding="utf-8")
    assert all(word not in saved for word in ("Nasılsın", "parola", "kod dört"))

    reopened = Assistant(None, " ".join, history=History(path))
    assert "Geliştirme Modu" in report_detail(reopened.handle("Rutinlerimi göster"))
    assert reopened.handle("geliştirme modu rutininden ikinci adımı sil").ok
    calls.clear()
    assert reopened.handle("Mira geliştirme modunu aç").ok
    assert calls == [("app", "chrome"), ("app", "paint")]
    assert reopened.handle("geliştirme modu rutinini çalıştır").ok
    assert calls == [("app", "chrome"), ("app", "paint")] * 2


def test_name_prompt_collision_and_confirmed_delete(rig):
    bot, _, path = rig
    bot.handle("Chrome aç")
    reply = bot.handle("bunu rutin yap")
    assert reply.follow_up and "adı ne olsun" in reply.spoken and "Chrome aç" in report_detail(reply)
    assert not path.with_name("rutinler.json").exists()
    assert not bot.handle("Chrome").ok
    assert not bot.handle("sesi kıs").ok
    assert bot.handle("Sabah Hazırlığı").ok
    original = bot.routines.read()
    assert bot.handle("rutini sil").follow_up
    bot.handle("hayır")
    assert bot.routines.read() == original
    assert bot.handle("rutini sil").follow_up
    assert bot.handle("evet").ok
    assert bot.routines.read() == {}


@pytest.mark.parametrize("answer,approved", [("evet", True), ("hayır", False), ("evet ama dur", False)])
def test_routine_waits_for_confirmation_and_cancels_remaining(rig, answer, approved):
    bot, calls, _ = rig
    bot.handle("Chrome aç")
    assert bot.handle("uygulamaları kapat").follow_up
    bot.handle("evet")
    bot.handle("Paint aç")
    assert bot.handle("son üç işi hazırlık diye kaydet").ok

    calls.clear()
    reply = bot.handle("hazırlık rutinini çalıştır")
    assert reply.follow_up and "sıradaki" in reply.spoken and "Paint aç" in reply.spoken
    assert calls == [("app", "chrome")]
    bot.handle(answer)
    assert calls == ([("app", "chrome"), ("close", "[(1, 2, 'Deneme')]"), ("app", "paint")]
                     if approved else [("app", "chrome")])
    bot.handle("evet")
    assert len(calls) == (3 if approved else 1)


def test_expired_second_confirmation_does_not_run_last_step(rig):
    bot, calls, _ = rig
    for _ in range(2):
        bot.handle("uygulamaları kapat")
        bot.handle("evet")
    bot.handle("Paint aç")
    assert bot.handle("son üç işi hazırlık diye kaydet").ok

    calls.clear()
    assert bot.handle("hazırlık rutinini çalıştır").follow_up
    assert bot.handle("evet").follow_up
    assert [kind for kind, _ in calls] == ["close"]
    action, _, perform = bot._confirm
    bot._confirm = action, time.monotonic() - 1, perform
    assert "vazgeçtim" in bot.handle("evet").spoken
    assert [kind for kind, _ in calls] == ["close"]


@pytest.mark.parametrize("days", [1, 3])
def test_workspace_previews_latest_workday_and_pending_jobs(rig, tmp_path, days):
    bot, calls, path = rig
    today = dt.date.today()
    doc = tmp_path / "proje.pdf"

    def row(age, intent, args, *, ok=True):
        day = today - dt.timedelta(days=age)
        return json.dumps({"t": f"{day} 12:00:00", "niyet": intent, "args": args, "ok": ok})

    path.write_text("\n".join([
        row(0, "app_open", {"name": "bugünkü"}),
        row(days + 1, "app_open", {"name": "eski"}),
        row(days, "app_open", {"name": "chrome"}),
        "{yarım kayıt",
        row(days, "app_open", {"name": "chrome"}),
        row(days, "folder_open", {"name": "belgeler"}),
        row(days, "file_find", {"open": True, "paths": [str(doc)]}),
        row(days, "file_find", {"paths": [str(tmp_path / "arama.pdf")]}),
        row(days, "file_open", {"path": "hatalı.pdf"}, ok=False),
    ]) + "\n", encoding="utf-8")
    bot.tasks = SimpleNamespace(pending=lambda: [{"label": "Video dönüştürme"}])
    reply = bot.handle("dünkü çalışmama dön")
    assert not calls and reply.follow_up and "Açayım mı?" in reply.spoken
    assert ("Dün açılanlar" if days == 1 else "Son çalışma gününde") in reply.spoken
    detail = report_detail(reply)
    assert "Video dönüştürme" in detail and "proje.pdf" in detail
    assert all(word not in detail for word in ("bugünkü", "eski", "arama.pdf", "hatalı.pdf"))
    bot.handle("hayır")
    assert not calls
    bot.handle("dün kaldığım yere dönelim")
    reply = bot.handle("evet")
    assert reply.ok and "açıldı" in reply.spoken
    assert calls == [("app", "chrome"), ("folder", "belgeler"), ("file", str(doc))]


@pytest.mark.parametrize("text", ["Rutinlerimi göstermek istiyorum", "Dünkü çalışmama dönmek iyi olurdu",
                                  "Geliştirme modu rutinini çalıştırma"])
def test_conversation_does_not_become_routine_command(text):
    assert route(text).name == "chat"
