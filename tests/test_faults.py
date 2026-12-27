"""Arıza teşhisi ve tekrarını yakalama (ölçümler ve olaylar taklit edilir; gerçek uygulama kapatılmaz)."""
import time
from datetime import datetime

import assistant as asst
from tools import Result, events, faults, sysmon
from tools.faults import FaultWatch
from test_update_flow import FakeTimers


class FakeChat:
    def __init__(self):
        self.unloaded = False

    def vram(self):
        return 0.0 if self.unloaded else 3.0

    def unload(self):
        self.unloaded = True


def bot():
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    return a, said


def test_freeze_check_unloads_and_offers_close(monkeypatch):
    chat = FakeChat()
    a, said = bot()
    a.chat = chat
    monkeypatch.setattr(faults, "foreground", lambda: ("ForzaHorizon6", True, 4242))
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    monkeypatch.setattr(sysmon, "gpu", lambda: {"vram_used": 3.1 if chat.unloaded else 7.6, "vram_total": 8.0,
                                                 "util": 99, "temp": 70})
    monkeypatch.setattr(events, "explain", lambda m, about="": Result(True, "ForzaHorizon6 yanıt vermeyi bıraktı "
                                                                           "(saat 18.40).", "ayrıntı"))
    killed = []
    import psutil
    monkeypatch.setattr(psutil, "Process", lambda pid: type("P", (), {"kill": lambda self: killed.append(pid)})())
    r = a.handle("Mira, oyun dondu. Bir bak, düzeltebileceğin bir şey varsa düzelt.")
    assert said[0] == "Bakıyorum."
    assert "Kesin gördüğüm: ForzaHorizon6 yanıt vermiyordu, ekran kartı belleği doluydu (7,6 / 8 GB)" in r.spoken
    assert "Sohbet modelim ekran kartında 3,0 GB tutuyordu, boşalttım; ekran kartı belleği 7,6 GB'tan 3,1 GB'a indi" \
        in r.spoken
    assert "kapatmamı isterseniz evet deyin" in r.spoken and r.follow_up and chat.unloaded
    assert killed == []                                          # onaysız kapatılmaz
    a.handle("evet")
    assert killed == [4242]


def test_freeze_check_honest_when_nothing_found(monkeypatch):
    a, said = bot()
    monkeypatch.setattr(faults, "foreground", lambda: ("explorer", False, 1))
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    monkeypatch.setattr(sysmon, "gpu", lambda: {"vram_used": 2.0, "vram_total": 8.0, "util": 5, "temp": 50})
    monkeypatch.setattr(faults.psutil, "cpu_percent", lambda *_: 10.0)
    monkeypatch.setattr(faults.psutil, "virtual_memory", lambda: type("M", (), {"percent": 40.0})())   # gerçek RAM'e bağlı kalmasın
    monkeypatch.setattr(events, "explain", lambda m, about="": Result(True, "Son 15 dakikada kayda geçen bir hata yok."))
    r = a.handle("bilgisayar dondu")
    assert "sebebini kesin göremedim" in r.spoken and "bir daha olursa sebebini göster" in r.spoken
    assert not r.follow_up


def sample(**kw):
    base = {"t": time.time(), "cpu": 30, "ram": 50, "disk_mb": 1.0, "vram": 4.0, "vram_total": 8.0, "gpu": 40,
            "gpu_temp": 60, "app": "Forza", "hung": False, "wifi": True}
    return base | kw


def watcher(tmp_path, **kw):
    notes = []
    w = FaultWatch(tmp_path / "izle.json", tmp_path / "raporlar", notes.append, **kw)
    return w, notes


def test_freeze_repeat_report(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "explain", lambda m, about="": Result(True, "", "18:40 | Forza yanıt vermeyi bıraktı."))
    w, notes = watcher(tmp_path)
    for k in range(5):
        w.ring.append(sample(vram=7.8, ram=93))
    fired = None
    for _ in range(3):
        fired = w.detect({"donma"}, sample(hung=True), 2) or fired
    assert fired == ("donma", "Forza yanıt vermeyi bıraktı")
    w._fire(*fired)
    assert "Donma tekrar etti" in notes[0] and "ekran kartı belleği doluydu (7,8 / 8 GB)" in notes[0]
    assert "bellek yüzde 93 doluydu" in notes[0]
    report = next((tmp_path / "raporlar").iterdir()).read_text(encoding="utf-8")
    assert "Forza yanıt vermeyi bıraktı" in report and "YANITSIZ" not in report.splitlines()[0]
    observed = next(x for x in report.splitlines() if x.startswith("GÖZLENEN"))
    guess = next(x for x in report.splitlines() if x.startswith("TAHMİNİ NEDEN (kesin değil)"))
    assert "ekran kartı belleği doluydu" in observed and "ekran kartı belleği yetmedi" in guess
    w._fire(*fired)
    assert len(notes) == 1                                       # 10 dk içinde aynı tür ikinci kez söylenmez


def test_mic_and_wifi_triggers(tmp_path):
    blocks = {"n": 100}
    w, _ = watcher(tmp_path, mic_blocks=lambda: blocks["n"])
    assert w.detect({"wifi"}, sample(wifi=True), 2) is None
    assert w.detect({"wifi"}, sample(wifi=False), 2) == ("wifi", "Wi-Fi bağlantısı koptu")
    hits = [w.detect({"mikrofon"}, sample(), 2) for _ in range(7)]
    assert hits[-1] is None and ("mikrofon", "mikrofondan ses gelmesi durdu") in hits


def test_hang_event_fires_once(tmp_path):
    e = events.Event(datetime.now(), 2, "uygulama", "Forza yanıt vermeyi bıraktı.", "", "application hang", 1002)
    w, _ = watcher(tmp_path, events_check=lambda m: ([e], []))
    assert w._new_hang_event() == ("donma", "Forza yanıt vermeyi bıraktı")
    assert w._new_hang_event() is None


def test_watch_command_uses_context_and_persists(tmp_path, monkeypatch):
    a, said = bot()
    w, _ = watcher(tmp_path)
    monkeypatch.setattr(w, "_start", lambda: None)
    a.faults = w
    r = a.handle("bir daha olursa bana sebebini göster")
    assert "Neyi izleyeyim" in r.spoken
    r = a.handle("wifi koparsa sebebini göster")
    assert r.spoken.startswith("Tamam, Wi-Fi kopması için 6 saat")
    monkeypatch.setattr(FaultWatch, "_start", lambda self: None)   # kayıtlı izleme gerçek ölçüm iş parçacığı açmasın
    assert "wifi" in FaultWatch(tmp_path / "izle.json", tmp_path / "r", lambda s: None).watches
    assert "Arıza izliyorum: Wi-Fi kopması" in a.handle("arka planda ne yapıyorsun").spoken
    assert a.handle("wifi izlemeyi bırak").spoken == "Arıza izlemeyi bıraktım: Wi-Fi kopması."
