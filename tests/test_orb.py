"""Yüzen küre: beklerken görünür ama seyrek çizilir; ana pencere öndeyken gizlenir (Windows penceresi taklit)."""
import time

import desktop as dk
from ui import orb as ob


class FakeOrb(ob.FloatingOrb):
    def __init__(self):
        self.size, self.state, self.level, self._flow, self._light = 98, "idle", 0.0, 0.0, False
        self._m = list(ob.MOTION["idle"])
        self._t0 = self._last = time.perf_counter()
        self._drawn, self._visible, self.hide_fullscreen, self._full, self._full_check = 0.0, True, False, False, 0
        self._theme_check = time.perf_counter()
        self.draws = 0

    def _render(self, t):
        self.draws += 1

    def _blit(self, img):
        pass


def test_idle_is_visible_but_drawn_at_low_rate(monkeypatch):
    o = FakeOrb()
    assert ob.MOTION["idle"][3] > 0                             # bekleme görünür: tıklanıp ulaşılabilir
    end = time.perf_counter() + 0.5
    while time.perf_counter() < end:
        o.tick()
        time.sleep(1 / 40)
    assert 2 <= o.draws <= 6                                    # ~8 kare/sn, 40 değil
    o.state = "listening"
    o.draws = 0
    end = time.perf_counter() + 0.25
    while time.perf_counter() < end:
        o.tick()
        time.sleep(1 / 40)
    assert o.draws >= 7                                         # dinlerken akıcı


def test_orb_hidden_only_when_main_window_in_front(monkeypatch):
    d = dk.Desktop.__new__(dk.Desktop)
    d._parked = False
    o = FakeOrb()
    for front, state, want in ((True, "listening", "hidden"), (False, "listening", "listening"),
                               (False, "idle", "idle"), (True, "idle", "hidden")):
        d._state = state
        monkeypatch.setattr(d, "_window_in_front", lambda f=front: f)
        d._sync_orb(o)
        assert o.state == want


def test_withdraw_hides_resting_orb_until_next_call(monkeypatch):
    """"Çekilebilirsin" → ekranda soluk nokta kalmaz; "Hey Mira" ile yeniden belirir."""
    d = dk.Desktop()
    o = FakeOrb()
    monkeypatch.setattr(d, "_window_in_front", lambda: False)
    d.voice_ready = True
    d._state = "idle"
    d._sync_orb(o)
    assert o.state == "hidden"                                  # açılışta, hiç çağrılmadan nokta görünmez
    d.show("listening")
    d._state = "listening"
    d._sync_orb(o)
    assert o.state == "listening"
    d.park()
    d._state = "idle"
    d._sync_orb(o)
    assert o.state == "hidden"
    d.show("listening")
    d._state = "listening"
    d._sync_orb(o)
    assert o.state == "listening"
    d.show("idle")
    d._state = "idle"
    d._sync_orb(o)
    assert o.state == "hidden"                                  # çekilmeden biten konuşmada da iz kalmaz


def test_silent_call_leaves_no_dot(monkeypatch):
    """"Hey Mira" deyip hiçbir şey söylemeyince küre ortada nokta olarak kalmaz; sonraki çağrıda yine belirir."""
    d = dk.Desktop()
    o = FakeOrb()
    monkeypatch.setattr(d, "_window_in_front", lambda: False)
    d.voice_ready = True
    for state, want in (("listening", "listening"), ("idle", "hidden"), ("listening", "listening"),
                        ("processing", "processing"), ("speaking", "speaking"), ("idle", "hidden")):
        d.show(state)
        d._state = state
        d._sync_orb(o)
        assert o.state == want, state
