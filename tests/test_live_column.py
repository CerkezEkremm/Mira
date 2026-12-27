"""Sağ canlı sütun: şarkı ilerlemesi, sistem bilgisi, öneriler gerçek komut."""
import datetime as dt
from types import SimpleNamespace

from commands import route
from tools import media
from ui import panels


def _tl(pos, end, start=0, updated=None):
    td = lambda s: dt.timedelta(seconds=s)
    return SimpleNamespace(position=td(pos), end_time=td(end), start_time=td(start), last_updated_time=updated)


def test_timeline_adds_elapsed_only_while_playing():
    upd = dt.datetime.fromtimestamp(1000, dt.timezone.utc)
    assert media.timeline(_tl(60, 200, updated=upd), True, now=1005) == (65.0, 200.0)
    assert media.timeline(_tl(60, 200, updated=upd), False, now=1005) == (60.0, 200.0)
    assert media.timeline(_tl(190, 200, updated=upd), True, now=1100) == (200.0, 200.0)


def test_timeline_unknown_duration_hides_bar():
    assert media.timeline(_tl(10, 0), True) == (None, None)
    assert media.timeline(SimpleNamespace(), True) == (None, None)


def test_timeline_accepts_tick_counts():
    tl = SimpleNamespace(position=30 * 10**7, end_time=120 * 10**7, start_time=0, last_updated_time=None)
    assert media.timeline(tl, True) == (30.0, 120.0)


def test_suggestions_route_to_their_intent():
    assert [(cmd, route(cmd).name) for _l, cmd, intent in panels.SUGGEST if route(cmd).name != intent] == []


def test_live_reads_gpu_rarely(monkeypatch):
    import psutil
    from tools import sysmon, volume
    calls = []
    monkeypatch.setattr(sysmon, "gpu", lambda: calls.append(1) or {"vram_used": 3.1, "vram_total": 8.0})
    monkeypatch.setattr(media, "now_playing", lambda: media.NowPlaying("Şarkı", "Sanatçı", "app", True, 12.0, 200.0))
    monkeypatch.setattr(volume, "get", lambda: 30)
    monkeypatch.setattr(psutil, "cpu_percent", lambda *_a, **_k: 18.0)
    t = [0.0]
    live = panels.Live(clock=lambda: t[0])
    d = live()
    assert d["now"] == {"title": "Şarkı", "artist": "Sanatçı", "playing": True, "pos": 12.0, "dur": 200.0}
    assert d["gpu"] == {"used": 3.1, "total": 8.0} and d["cpu"] == 18.0 and d["volume"] == 30 and d["mem"]["total"] > 0
    t[0] = 5.0
    live()
    t[0] = 16.0
    live()
    assert len(calls) == 2


def test_live_survives_missing_parts(monkeypatch):
    from tools import sysmon, volume
    monkeypatch.setattr(sysmon, "gpu", lambda: None)
    monkeypatch.setattr(media, "now_playing", lambda: (_ for _ in ()).throw(OSError("yok")))
    monkeypatch.setattr(volume, "get", lambda: (_ for _ in ()).throw(OSError("yok")))
    d = panels.Live()()
    assert d["now"] is None and d["gpu"] is None and d["volume"] is None


def test_window_live_skips_when_hidden():
    from ui.window import Api
    w = SimpleNamespace(visible=False, live_source=lambda: {"cpu": 1})
    assert Api(w).live() == {}
    w.visible = True
    assert Api(w).live() == {"cpu": 1}
    w.live_source = lambda: 1 / 0
    assert "error" in Api(w).live()
