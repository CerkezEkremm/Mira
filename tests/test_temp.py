"""Geçici ayarlar: süre/koşul bitince eski hale dönüş (gerçek ses/ayar yok)."""
import threading

import assistant as asst
import commands
import temp
from tools import Result, volume
from test_update_flow import FakeTimers


def make(monkeypatch):
    calls = []
    monkeypatch.setattr(volume, "media_get", lambda: 80)
    monkeypatch.setattr(volume, "get", lambda: 45)
    real = commands.run

    def fake_run(it):
        if it.name in ("media_volume", "volume_set", "mute", "dnd"):
            calls.append((it.name, it.args))
            return Result(True, "Tamam.")
        return real(it)
    monkeypatch.setattr(asst, "run", fake_run)
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    return a, said, calls


def test_parse():
    assert temp.parse("Müziği 20 dakikalığına kıs") == temp.Temp("müziği kıs", 1200)
    assert temp.parse("Yarım saatliğine sesi yüzde 20 yap").seconds == 1800
    t = temp.parse("Yayın bitene kadar bildirimleri sustur")
    assert t.command == "bildirimleri sustur" and t.until == "yayın" and "obs64" in t.procs
    assert temp.parse("Bu oyun açıkken sesi kapat").until == "oyun"
    assert temp.parse("10 dakika sonra haber ver") is None


def test_timed_volume_comes_back(monkeypatch):
    a, said, calls = make(monkeypatch)
    r = a.handle("Müziği 20 dakikalığına kıs")
    assert r.ok and calls == [("media_volume", {"delta": -20})]
    item = a.timers.items[0]
    assert item["label"] == "müziğin sesini yüzde 80 yap" and "20 dakika sonra" in said[-1]
    assert commands.route(item["label"]).args == {"pct": 80}


def test_until_stream_ends(monkeypatch):
    a, said, calls = make(monkeypatch)
    state = {"on": True}
    done = threading.Event()
    monkeypatch.setattr(temp, "running", lambda procs, pid=0: state["on"])
    monkeypatch.setattr(asst.time, "sleep", lambda s: (state.update(on=False)))
    a.run_cmd = lambda c: (calls.append(("geri", c)), done.set())
    r = a.handle("Yayın bitene kadar bildirimleri sustur")
    assert r.ok and "Yayın bitince" in said[-1]
    assert done.wait(2) and calls[-1] == ("geri", "rahatsız etme modunu kapat")


def test_no_game_open(monkeypatch):
    a, said, calls = make(monkeypatch)
    r = a.handle("Bu oyun açıkken sesi kapat")
    assert not r.ok and calls == [] and "oyun görmüyorum" in said[-1]


def test_only_today(monkeypatch):
    t = temp.parse("Sadece bugün sesi yüzde 30 yap")
    assert t.command == "sesi yüzde 30 yap" and 0 < t.seconds <= 86400
    a, said, calls = make(monkeypatch)
    a.handle("Bugün bana efendim de")
    assert a.address == "efendim" and "efendim" in said[-1]
    a.handle("Bugün başka isteğim var mı diye sorma")
    assert a.ask_more_today() is False
    import datetime as dt
    a.today["date"] = dt.date.today() - dt.timedelta(days=1)       # ertesi gün
    assert a.ask_more_today() is True and a._address == "patron"


def test_meeting_mode(monkeypatch):
    a, said, calls = make(monkeypatch)
    monkeypatch.setattr(temp, "running", lambda procs, pid=0: False)
    a.handle("Toplantı moduna geç")
    assert a.meeting and calls[-1] == ("dnd", {"on": True}) and not a.ask_more_today()
    a.handle("Toplantı bitti")
    assert not a.meeting and calls[-1] == ("dnd", {"on": False}) and a.ask_more_today()
