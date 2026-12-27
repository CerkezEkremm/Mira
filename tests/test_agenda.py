"""Yerel takvim: söz → niyet, gün/saat, ekleme, listeleme, silme."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from commands import route
from handlers import agenda as h
from tools import agenda as ag
from textutil import fold

NOW = dt.datetime(2026, 12, 20, 19, 0)          # pazar akşamı
TODAY = NOW.date()


@pytest.mark.parametrize("text,name", [
    ("Yarın saat 3'te diş randevum var", "agenda_add"),
    ("takvime ekle cuma 10'da toplantı", "agenda_add"),
    ("25 aralıkta annemin doğum günü var", "agenda_add"),
    ("bu hafta neyim var", "agenda_list"),
    ("yarın neyim var", "agenda_list"),
    ("takvimimde ne var", "agenda_list"),
    ("toplantım ne zaman", "agenda_list"),
    ("yarınki diş randevusunu iptal et", "agenda_remove"),
    ("takvimden cumaki toplantıyı sil", "agenda_remove"),
    ("yarın 3te toplantımı hatırlat", "reminder_set"),
    ("toplantı moduna geç", "meeting_mode"),
    ("bugün ne var", "briefing"),
    ("toplantım var mı", "agenda_list"),
])
def test_agenda_routes(text, name):
    it = route(text)
    if name == "meeting_mode":
        assert not it.name.startswith("agenda")
    else:
        assert it.name == name, it


@pytest.mark.parametrize("text,days", [("yarın", 1), ("öbür gün", 2), ("cuma", 5), ("haftaya salı", 2),
                                       ("pazar", 0), ("25 aralık", 5), ("3 ocak", 14)])
def test_parse_day(text, days):
    assert ag.parse_day(text, TODAY) == TODAY + dt.timedelta(days=days)


@pytest.mark.parametrize("text,day,clock", [
    ("yarın saat 3te diş randevum var", 1, dt.time(15, 0)),
    ("cuma saat 8de toplantı", 5, dt.time(8, 0)),
    ("yarın akşam 8de yemek var", 1, dt.time(20, 0)),
    ("25 aralık doğum günü", 5, None),
    ("saat 21de maç var", 0, dt.time(21, 0)),
])
def test_when(text, day, clock):
    assert h.when(fold(text), NOW) == (TODAY + dt.timedelta(days=day), clock)


def test_title():
    assert ag.title_of(fold("Yarın saat 3'te diş randevum var")) == "diş randevu"
    assert ag.title_of(fold("takvime ekle cuma 10'da proje toplantısı")) == "proje toplantısı"


def _session(tmp_path):
    timers = Mock()
    timers.add.return_value = {"id": 7}
    return SimpleNamespace(_say=str, timers=timers, agenda=ag.Agenda(tmp_path / "takvim.json"))


def test_add_list_remove(tmp_path, monkeypatch):
    monkeypatch.setattr(h.time, "time", lambda: NOW.timestamp())
    s = _session(tmp_path)
    r = h.handle(s, "agenda_add", {"text": fold("yarın saat 3te diş randevum var")}, NOW)
    assert r.ok and "yarın saat 15.00 diş randevu" in r.spoken and "hatırlatacağım" in r.spoken
    at = s.timers.add.call_args[0][1]
    assert dt.datetime.fromtimestamp(at) == dt.datetime(2026, 12, 21, 14, 45)
    h.handle(s, "agenda_add", {"text": fold("25 aralıkta annemin doğum günü var")}, NOW)
    r = h.handle(s, "agenda_list", {"text": fold("bu ay neler var")}, NOW)
    assert "diş randevu" in r.spoken and "annemin doğum" in r.spoken
    assert "bir şey yok" in h.handle(s, "agenda_list", {"text": "öbür gün neyim var"}, NOW).spoken
    r = h.handle(s, "agenda_remove", {"text": fold("yarınki diş randevusunu iptal et")}, NOW)
    assert r.ok and "sildim" in r.spoken
    s.timers.remove.assert_called_once_with(7)
    assert len(ag.Agenda(tmp_path / "takvim.json").items) == 1


def test_past_and_missing_day(tmp_path):
    s = _session(tmp_path)
    assert not h.handle(s, "agenda_add", {"text": "bugün sabah 10da toplantı var"}, NOW).ok
    assert not h.handle(s, "agenda_add", {"text": "takvime toplantı ekle"}, NOW).ok
    assert s.agenda.items == []


def test_assistant_keeps_event_out_of_scheduled_tasks(tmp_path):
    import assistant as asst
    from tools.timers import Scheduler

    a = asst.Assistant(None, lambda s: " ".join(s), "patron", log=lambda *_: None,
                       timers=Scheduler(lambda i: None, tmp_path / "z.json"))
    a.agenda = ag.Agenda(tmp_path / "takvim.json")
    r = a.handle("Haftaya salı akşam 8'de konser var")
    assert r.intent == "agenda_add" and "saat 20.00 konser" in r.spoken
    assert [i["kind"] for i in a.timers.pending()] == ["reminder"]
    a.timers._stop = True
