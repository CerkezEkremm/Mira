import os
import subprocess
from datetime import datetime, timezone

import pytest

from commands import Intent, route, run
from tools import Result, events


@pytest.mark.parametrize(("text", "intent"), [
    ("Az önce ne oldu?", Intent("what_happened")),
    ("Neden kapandı?", Intent("what_happened", {"about": ""})),
    ("Bilgisayar neden dondu?", Intent("what_happened", {"about": "bilgisayar"})),
    ("Oyun neden kapandı?", Intent("what_happened", {"about": "oyun"})),
    ("Mikrofon neden sustu?", Intent("what_happened", {"about": "mikrofon"})),
    ("Son 30 dakikada ne oldu?", Intent("what_happened", {"minutes": 30})),
    ("Son otuz dakikada ne oldu?", Intent("what_happened", {"minutes": 30})),
    ("Bilgisayar neden yavaş?", Intent("diag_slow")),
])
def test_route(text, intent):
    assert route(text) == intent


def test_run(monkeypatch):
    monkeypatch.setattr(events, "explain", lambda **kwargs: Result(True, str(kwargs)))
    assert run(route("Chrome neden kapandı?")).say == "{'about': 'chrome'}"


def test_explain_xml_and_mira_log(monkeypatch, tmp_path):
    class Clock(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 11, 0, 4)

    def xml(provider, event_id, stamp, data="", level=2):
        utc = stamp.astimezone(timezone.utc).isoformat()
        return f'''<Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event">
          <System><Provider Name="{provider}"/><EventID>{event_id}</EventID>
          <Level>{level}</Level><TimeCreated SystemTime="{utc}"/></System>
          <EventData>{data}</EventData><RenderingInfo><Message/></RenderingInfo>
          </Event>'''

    def query(args, **kwargs):
        assert args[:2] == ["wevtutil", "qe"]
        assert "<= 600000" in args[3]
        assert kwargs["check"] and kwargs["timeout"]
        if args[2] == "System":
            payload = xml("Display", 4101, datetime(2026, 12, 10, 23, 58), level=3)
            payload += xml("disk", 7, datetime(2026, 12, 10, 23, 53))
            return subprocess.CompletedProcess(args, 0, payload.encode("utf-16"))
        payload = xml("Application Error", 1000, datetime(2026, 12, 11, 0, 1),
                      '<Data Name="AppName">chrome.exe</Data>')
        payload += xml("Windows Error Reporting", 1001, datetime(2026, 12, 11, 0, 2),
                       '<Data Name="EventName">AppHangB1</Data><Data Name="P1">test.exe</Data>', level=4)
        return subprocess.CompletedProcess(args, 0, payload.encode("utf-8"))

    log = tmp_path / "mira.log"
    log.write_text("[23:59:00] ✓ mikrofon: Mikrofon Dizisi\n"
                   "[00:00:00] Uyandırma: ret — eşleşme yok\n"
                   "[00:00:30] ✗ mikrofon: bağlantı hatası\n", encoding="utf-8")
    os.utime(log, (Clock.now().timestamp(), Clock.now().timestamp()))
    monkeypatch.setattr(events, "datetime", Clock)
    monkeypatch.setattr(events.config, "resolve", lambda _: log)
    monkeypatch.setattr(events.subprocess, "run", query)

    result = events.explain(about="chrome")
    assert result.ok and result.say.startswith("chrome.exe çöktü")
    rows = result.detail.splitlines()
    assert "Display 4101" in rows[0] and "sürücüyü kurtardı" in rows[0]
    assert "✓ mikrofon" in rows[1]
    assert "Uyandırma: ret" in rows[2]
    assert "Windows Error Reporting 1001" in rows[-1] and "test.exe" in rows[-1]
    assert "disk 7" not in result.detail
    assert events.explain(about="mikrofon").say.startswith("Mira günlüğüne bir mikrofon hatası")


def test_empty_and_unreadable(monkeypatch, tmp_path):
    log = tmp_path / "mira.log"
    log.touch()
    monkeypatch.setattr(events.config, "resolve", lambda _: log)
    monkeypatch.setattr(events.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, b""))
    assert events.explain().say == "Son 10 dakikada kayda geçen bir hata yok."

    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(events.subprocess, "run", fail)
    result = events.explain()
    assert not result.ok
    assert "Okuyabildiğim" in result.say
    assert "System" in result.detail and "Application" in result.detail
