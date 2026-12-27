"""Onay kapalı (ui.confirm = false): komut sormadan yapılır, soru cümlesi söylenmez. Onay açıkken yeni onay sözleri."""
import pytest

import tools.power as power
import tools.windows as windows
from tools import Result, gameprep
from test_gameprep import NAMES, PROCS, TARGETS


def _bot(confirm):
    from test_assistant import make
    a, said = make()
    a.confirm = confirm
    return a, said


def test_game_prep_runs_without_question(monkeypatch):
    plan = gameprep.plan(TARGETS, NAMES.get, PROCS)
    ran = []
    monkeypatch.setattr(gameprep, "plan", lambda: plan)
    monkeypatch.setattr(gameprep, "run", lambda p: ran.append(p) or Result(True, "Kapandı."))
    a, said = _bot(False)
    r = a.handle("oyuna geçeceğim")
    assert ran == [plan] and r.quit and not r.follow_up
    spoken = " ".join(said)
    assert "Oyun için şunları kapatacağım" in spoken and "İyi oyunlar" in spoken
    assert "?" not in spoken and "önce kaydet" not in spoken
    assert a._confirm is None


def test_power_runs_without_question_and_can_cancel(monkeypatch):
    calls = []
    monkeypatch.setattr(power, "do", lambda x: calls.append(x) or Result(True, "Bir dakika içinde kapanacak."))
    monkeypatch.setattr(power, "cancel", lambda: calls.append("cancel") or Result(True, "İptal."))
    a, said = _bot(False)
    r = a.handle("bilgisayarı kapat")
    assert calls == ["shutdown"] and r.ok and "kapatayım mı" not in " ".join(said)
    a.handle("iptal")                                   # gecikme içinde iptal hâlâ çalışır
    assert calls == ["shutdown", "cancel"]


def test_close_all_in_multi_command(monkeypatch):
    targets = [(10, 100, "Deneme")]
    closed = []
    monkeypatch.setattr(windows, "close_all_targets", lambda: targets)
    monkeypatch.setattr(windows, "close_all", lambda items: closed.append(items) or Result(True, "Kapandı."))
    a, said = _bot(False)
    a.handle("her şeyi kapat")
    assert closed == [targets] and "evet deyin" not in " ".join(said)


def test_confirm_on_still_asks(monkeypatch):
    ran = []
    monkeypatch.setattr(gameprep, "plan", lambda: gameprep.Plan())
    monkeypatch.setattr(gameprep, "run", lambda p: ran.append(p) or Result(True, "Kapandı."))
    a, said = _bot(True)
    assert a.handle("oyuna geçeceğim").follow_up and not ran and "Onaylıyor musun" in said[-1]


@pytest.mark.parametrize("answer", ["Onaylı.", "onayla", "Tamam.", "olur", "evet", "Evet, onaylıyorum.", "devam et"])
def test_more_yes_words(monkeypatch, answer):
    ran = []
    monkeypatch.setattr(gameprep, "plan", lambda: gameprep.Plan())
    monkeypatch.setattr(gameprep, "run", lambda p: ran.append(p) or Result(True, "Kapandı."))
    a, _ = _bot(True)
    a.handle("oyuna geçeceğim")
    assert a.handle(answer).quit and len(ran) == 1


@pytest.mark.parametrize("answer", ["hayır", "tamam ama kapatma", "onaylamıyorum", "bekle"])
def test_no_words_cancel(monkeypatch, answer):
    ran = []
    monkeypatch.setattr(gameprep, "plan", lambda: gameprep.Plan())
    monkeypatch.setattr(gameprep, "run", lambda p: ran.append(p))
    a, _ = _bot(True)
    a.handle("oyuna geçeceğim")
    assert not a.handle(answer).quit and not ran
