"""Komut gruplarını mikrofon ve gerçek Windows işlemleri olmadan sına."""
from types import SimpleNamespace
from unittest.mock import Mock

from assistant import Reply
from commands import Intent
from handlers import packages, storage, system, timers
from tools import Result


def test_system_defers_close_until_confirmation(monkeypatch):
    from tools import windows

    close = Mock()
    monkeypatch.setattr(windows, "close_all_targets", lambda: [42])
    monkeypatch.setattr(windows, "close_all", close)
    session = SimpleNamespace(_say=str)
    reply = system.handle(session, Intent("app_close_all"), "patron", Mock())
    assert isinstance(reply, Reply) and reply.follow_up
    close.assert_not_called()
    session._confirm[2]()
    close.assert_called_once_with([42])


def test_system_leaves_file_commands_to_storage():
    session = SimpleNamespace(_say=str)
    run = Mock(return_value=Result(True, "Geri alındı."))
    intent = Intent("file_undo")
    assert system.handle(session, intent, "patron", run) is None
    run.assert_not_called()
    assert storage.files(session, intent, run).spoken == "Geri alındı."
    run.assert_called_once_with(intent)


def test_expired_update_choice_does_not_start_work():
    start = Mock()
    session = SimpleNamespace(_choice={"until": -1, "now": start})
    assert packages.chosen(session, "hemen") is None
    assert session._choice is None
    start.assert_not_called()


def test_timer_question_preserves_session():
    session = SimpleNamespace(_say=str, timers=Mock())
    reply = timers.timer(session, "timer_set", {})
    assert reply.follow_up and session._ask["slot"] == "when"
    session.timers.add.assert_not_called()
