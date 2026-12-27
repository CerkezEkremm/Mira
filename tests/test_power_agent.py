"""Onaylı güç işlemleri ve ajan modu parola akışı (Windows'a dokunmadan)."""
import pytest

import tools.power as power
import tools.windows as windows
from agent import Agent
from assistant import Assistant
from commands import route


@pytest.fixture
def bot(monkeypatch):
    calls = []
    monkeypatch.setattr(power, "do", lambda a: calls.append(a) or power.Result(True, "Tamam."))
    monkeypatch.setattr(power, "cancel", lambda: calls.append("cancel") or power.Result(True, "İptal."))
    b = Assistant(None, lambda s: " ".join(s), agent=Agent())
    b.calls = calls
    return b


@pytest.mark.parametrize("text,action", [("bilgisayarı kapat", "shutdown"), ("pc yi kapat", "shutdown"),
                                         ("bilgisayarı yeniden başlat", "restart"), ("oturumu kapat", "logoff"),
                                         ("bilgisayarı uyku moduna al", "sleep")])
def test_power_routes(text, action):
    assert route(text).args == {"action": action}


def test_power_needs_yes(bot):
    assert "kapatayım mı" in bot.handle("bilgisayarı kapat").spoken
    assert bot.handle("evet").ok and bot.calls == ["shutdown"]


@pytest.mark.parametrize("answer", ["saat kaç", "tamam ama kapatma", "evet ama vazgeçtim"])
def test_power_anything_else_cancels(bot, answer):
    bot.handle("bilgisayarı kapat")
    assert "vazgeçtim" in bot.handle(answer).spoken
    assert bot.calls == []


def test_cancel_after_shutdown(bot):
    bot.handle("bilgisayarı kapat")
    bot.handle("evet")
    bot.handle("iptal")
    assert bot.calls == ["shutdown", "cancel"]


@pytest.mark.parametrize("text", [
    "Her şeyi kapat.",
    "Uygulamaları kapat.",
    "Açık olan uygulamaları kapat.",
    "Mira, tüm programları kapatır mısın?",
])
def test_bulk_close_routes(text):
    assert route(text).name == "app_close_all"


def test_bulk_close_requires_confirmation(bot, monkeypatch):
    targets = [(10, 100, "Deneme")]
    monkeypatch.setattr(windows, "close_all_targets", lambda: targets)
    monkeypatch.setattr(windows, "close_all", lambda items: bot.calls.append(items) or power.Result(True, "Kapandı."))
    assert bot.handle("uygulamaları kapat").follow_up and not bot.calls
    assert "vazgeçtim" in bot.handle("evet ama kapatma").spoken and not bot.calls
    assert bot.handle("uygulamaları kapat").follow_up
    assert bot.handle("evet").ok and bot.calls == [targets]


def test_bulk_close_skips_new_windows_and_reports_remaining(monkeypatch):
    approved = [(10, 100, "Kayıt uyarısı"), (20, 200, "Kapanan"), (30, 300, "Önceden kapandı")]
    new_window = (40, 400, "Yeni pencere")
    closed = []
    monkeypatch.setattr(windows, "close_all_targets", lambda: [*approved[:2], new_window])
    monkeypatch.setattr(windows, "close", lambda hwnd: closed.append(hwnd) or True)
    monkeypatch.setattr(windows.time, "sleep", lambda _: None)
    monkeypatch.setattr(windows, "windows", lambda: [approved[0], new_window])
    result = windows.close_all(approved)
    assert closed == [10, 20]
    assert not result.ok and result.say == "1 pencere kapandı, 1 pencere hâlâ açık."


def test_agent_code_flow(bot):
    assert "Kodu" in bot.handle("ajan moduna geç").spoken
    r = bot.handle("kod 4")
    assert r.agent is True and bot.agent.active
    assert bot.handle("normal moda dön").agent is False and not bot.agent.active


def test_agent_wrong_code(bot):
    bot.handle("ajan moduna geç")
    r = bot.handle("kod 7")
    assert not r.ok and r.agent is None and not bot.agent.active


def test_perf_works_without_agent_mode(bot, monkeypatch):
    from tools import Result, control_center
    monkeypatch.setattr(control_center, "set_mode", lambda key: Result(True, f"{key} açıldı."))
    for said, key in (("turbo moda geç", "turbo"), ("ofis moduna geç", "ofis"), ("dengeli moda geç", "dengeli"),
                      ("özel moda geç", "ozel"), ("custom moda geç", "ozel")):
        r = bot.handle(said)
        assert r.ok and key in r.spoken and not bot.agent.active
