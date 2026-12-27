"""Beceri girişleri ve tetikleyiciler, geçici klasörler ve sahte araçlarla sınanır."""
import datetime as dt
import json
import time
from types import SimpleNamespace

import pytest

from assistant import Assistant
from commands import route
from context import History
from main import report_detail
from tools import Result, apps, fileops, folderwatch, updates
from tools.timers import Scheduler


RECIPE = r"her cuma İndirilenler'deki yeni PDF faturaları Belgeler\Faturalar'a taşı"


@pytest.fixture
def rig(tmp_path, monkeypatch):
    downloads, documents = tmp_path / "Downloads", tmp_path / "Documents"
    downloads.mkdir()
    (documents / "Faturalar").mkdir(parents=True)
    monkeypatch.setattr(apps, "_known_folder", {"Downloads": downloads, "Documents": documents}.__getitem__)
    calls = []
    monkeypatch.setattr(fileops, "execute", lambda plan: calls.append(plan) or Result(True, "Dosyalar taşındı."))
    monkeypatch.setattr(updates, "check", lambda: calls.append("updates") or Result(True, "Güncel."))
    history = History(tmp_path / "islemler.jsonl")
    return Assistant(None, " ".join, history=history), downloads, documents, calls


def test_recipe_confirm_reload_and_dry_run(rig):
    bot, downloads, documents, calls = rig
    invoice = downloads / "Aralık fatura.pdf"
    invoice.touch()
    (downloads / "Kılavuz.pdf").touch()
    (downloads / "fatura.txt").touch()
    (documents / "Faturalar" / invoice.name).touch()

    preview = bot.handle(RECIPE)
    assert preview.follow_up and "cuma" in preview.spoken and "taşı" in preview.spoken
    assert r"Belgeler\Faturalar" in report_detail(preview)
    assert bot.skills.read() == {}
    assert bot.handle("hayır").intent == "skill"
    assert bot.skills.read() == {}
    assert bot.handle(RECIPE).follow_up
    assert bot.handle("evet").ok
    reopened = Assistant(None, " ".join, history=bot.history)
    result = reopened.handle("faturalar becerisini dene")
    assert result.ok and "1 dosya" in result.spoken
    assert str(invoice) in report_detail(result)
    assert str(documents / "Faturalar" / "Aralık fatura (2).pdf") in result.detail
    assert "Kılavuz" not in result.detail and "fatura.txt" not in result.detail
    assert invoice.exists() and calls == []


def test_edit_changes_only_trigger(rig):
    bot, _, _, _ = rig
    bot.handle(RECIPE)
    bot.handle("evet")
    before = bot.skills.read()["faturalar"]
    assert bot.handle("cuma yerine ayın son iş günü yap").follow_up
    assert bot.skills.read()["faturalar"] == before
    assert bot.handle("onaylıyorum").ok
    after = bot.skills.read()["faturalar"]
    assert {**after, "trigger": before["trigger"]} == before
    date = dt.datetime.fromtimestamp(after["trigger"]["at"])
    assert date.weekday() < 5
    next_weekday = date + dt.timedelta(days=1)
    while next_weekday.weekday() > 4:
        next_weekday += dt.timedelta(days=1)
    assert next_weekday.month != date.month
    assert date.hour == dt.datetime.fromtimestamp(before["trigger"]["at"]).hour


def test_named_recipe_keeps_minutes_and_order(rig):
    bot, _, _, calls = rig
    reply = bot.handle("beceri oluştur: Bakım: her cuma saat 09:30 güncellemeleri kontrol et, "
                       "sonra güncellemeleri kontrol et")
    assert reply.follow_up, reply.spoken
    assert bot.handle("evet").ok
    entry = bot.skills.read()["bakım"]
    at = dt.datetime.fromtimestamp(entry["trigger"]["at"])
    assert (at.weekday(), at.hour, at.minute) == (4, 9, 30)
    assert entry["steps"] == ["güncellemeleri kontrol et"] * 2
    assert bot.handle("bakım becerisini çalıştır").ok
    assert calls == ["updates", "updates"]


def test_file_change_after_preview_invalidates_confirmation(rig):
    bot, downloads, _, calls = rig
    (downloads / "fatura.pdf").touch()
    assert bot.handle(RECIPE).follow_up
    assert bot.handle("evet").ok
    assert bot.handle("faturalar becerisini çalıştır").follow_up
    (downloads / "yeni fatura.pdf").touch()
    result = bot.handle("evet")
    assert not result.ok and "değişti" in result.spoken and calls == []


def test_time_dispatch_once_and_dry_run_skips_checks(rig, tmp_path):
    bot, _, _, calls = rig
    assert bot.handle("her sabah dokuzda güncellemeleri kontrol et").follow_up
    assert bot.handle("evet").ok
    assert bot.handle("güncellemeler becerisini dene").ok
    assert calls == []
    entry = bot.skills.read()["güncellemeler"]
    date = dt.datetime.fromtimestamp(entry["trigger"]["at"])
    assert (date.hour, date.minute) == (9, 0)
    trigger = {**entry["trigger"], "at": time.time() - 1}
    bot.skills.replace("güncellemeler", entry, {**entry, "trigger": trigger})
    from threading import Event
    fired = Event()

    def on_due(item):
        bot._skills("çalıştır", item["key"], event=item["trigger"])
        fired.set()

    scheduler = Scheduler(on_due, tmp_path / "timers.json")
    try:
        scheduler.skill_source = bot.skills.timers
        scheduler.wake()
        assert fired.wait(2)
        bot._skills("çalıştır", "güncellemeler", event=trigger)
        assert calls == ["updates"]
        assert bot.skills.timers()[0]["at"] > time.time()
    finally:
        scheduler.stop()


def test_folder_event_selects_arrivals_and_requires_bulk_confirmation(rig, monkeypatch):
    bot, downloads, _, calls = rig
    assert bot.handle("İndirilenler klasörüne yeni PDF gelince İndirilenler'deki PDF dosyaları Belgeler'e taşı").follow_up
    assert bot.handle("evet").ok
    (downloads / "eski.pdf").touch()
    monkeypatch.setattr(folderwatch, "_load", lambda: [])
    monkeypatch.setattr(folderwatch.threading.Thread, "start", lambda _: None)
    replies = []
    watcher = folderwatch.Watcher(replies.append, skills=bot.skills.watches,
                                 on_skill=lambda key, trigger, names: replies.append(
                                     bot._skills("çalıştır", key, event=trigger, arrived=names)))
    watcher.poll()
    for name in ("a.pdf", "b.pdf", "c.tmp"):
        (downloads / name).touch()
    watcher.poll()
    watcher.poll()
    assert len(replies) == 1 and replies[0].follow_up
    assert "eski.pdf" not in replies[0].detail and calls == []
    assert bot.handle("evet").ok
    assert [p.name for p, _, _ in calls[0].items] == ["a.pdf", "b.pdf"]


def test_model_output_is_validated_and_never_runs_before_confirmation(rig):
    bot, _, _, calls = rig
    seen = []

    def stream(_, __, **kwargs):
        seen.append(kwargs["response_fields"])
        yield json.dumps({"ad": "Bakım", "adımlar": stream.steps}, ensure_ascii=False)

    bot.chat = SimpleNamespace(stream=stream)
    recipe = "beceri oluştur: her sabah uygulamaların yeni sürümleri var mı bak"
    for command in ("belgeleri sil", "faturayı öde", "e-posta gönder", "Chrome aç",
                    r"İndirilenler'deki PDF dosyaları Belgeler\..\Sistem'e taşı"):
        stream.steps = command
        assert not bot.handle(recipe).ok
        assert bot.skills.read() == {} and calls == []
    stream.steps = "güncellemeleri kontrol et"
    assert bot.handle(recipe).follow_up
    assert bot.handle("evet").ok
    assert seen and all(fields == ("ad", "adımlar") for fields in seen)
    assert bot.handle("bakım becerisini çalıştır").ok and calls == ["updates"]


@pytest.mark.parametrize("text", [
    "Faturalar becerisini dene dedim", "Her cuma yeni PDF faturaları taşıyor musun?",
    "Cuma yerine ayın son iş günü yapabilir misin?",
])
def test_conversation_does_not_become_skill(text):
    assert route(text).name != "skill"


def test_one_time_skill_leaves_timer_list(tmp_path):
    """Bir kerelik beceri çalıştıktan sonra 'at' boş kalır: zamanlayıcıya gitmemeli (alarm döngüsünü durdurmasın)."""
    import skills
    store = skills.Store(tmp_path / "islemler.jsonl")
    store.update(lambda items: items.update({"a": {"name": "a", "trigger": {"kind": "time", "at": None, "repeat": ""}},
                                             "b": {"name": "b", "trigger": {"kind": "time", "at": 5.0,
                                                                             "repeat": "daily"}}}))
    assert [i["key"] for i in store.timers()] == ["b"]
