"""Ajan modu askıda (ui.agent = false): girilemez, kod sorulmaz; performans modları yine çalışır."""
from agent import Agent
from test_assistant import make


def _bot(enabled):
    a, said = make()
    a.agent, a.agent_enabled = Agent(), enabled
    return a, said


def test_agent_enter_refused_when_off():
    a, said = _bot(False)
    r = a.handle("ajan moduna geç")
    assert r.intent == "agent_enter" and not r.ok and not r.follow_up and r.agent is None
    assert not a.agent.awaiting_code and "kapalı" in said[-1]


def test_perf_command_works_when_off(monkeypatch):
    from tools import Result, control_center
    monkeypatch.setattr(control_center, "set_mode", lambda key: Result(True, "Ofis modu açık."))
    a, _said = _bot(False)
    assert a.handle("ofis moduna geç").ok


def test_agent_enter_still_asks_code_when_on():
    a, said = _bot(True)
    r = a.handle("ajan moduna geç")
    assert r.follow_up and a.agent.awaiting_code


def test_setting_is_off_by_default():
    import config
    assert config.load()["ui"]["agent"] is False and ("ui", "agent") in config.EDITABLE
