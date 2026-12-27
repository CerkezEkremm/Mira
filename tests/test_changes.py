"""Değişiklik defteri: ne değişti, saat, geri alınabilir mi; 'son değişikliği geri al' (gerçek ayar yok)."""
import threading
import time

import assistant as asst
import changes
import commands
from changes import Ledger
from tools import Result, updates, volume
from tools.jobs import Jobs
from test_update_flow import CHROME, FakeTimers


def make(monkeypatch, tmp_path):
    calls = []
    level = {"v": 45}
    monkeypatch.setattr(volume, "get", lambda: level["v"])

    def fake_run(it):
        if it.name in ("volume_set", "dnd", "airplane"):
            calls.append((it.name, dict(it.args)))
            if it.name == "volume_set":
                level["v"] = it.args.get("pct", level["v"])
                return Result(True, f"Sesi yüzde {it.args.get('pct')} yaptım.")
            return Result(True, "Tamam.")
        if it.name == "volume_get":
            return Result(True, "Ses yüzde 45.")
        return commands.run(it)
    monkeypatch.setattr(asst, "run", fake_run)
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    a.changes = Ledger(tmp_path / "degisiklikler.jsonl")
    return a, said, calls


def test_parse():
    assert changes.parse("Mira, son bir saatte bilgisayarda neler değiştirdin?") == {"seconds": 3600,
                                                                                   "label": "son bir saatte"}
    assert changes.parse("son 30 dakikada neyi değiştirdin")["seconds"] == 1800
    assert changes.parse("bugün neleri değiştirdin")["label"] == "bugün"
    assert changes.parse("değişiklik geçmişini göster")["seconds"] == 86400
    assert changes.parse("son değişikliği geri al") == {"undo": True}
    assert changes.parse("sesi aç") is None
    assert commands.route("son bir saatte neler değiştirdin").name == "changes"
    assert commands.route("son değişikliği geri al").name == "change_undo"
    assert commands.route("son dosya işlemini geri al").name == "file_undo"     # dosyaya özel geri alma aynı kalır


def test_setting_is_logged_with_undo(monkeypatch, tmp_path):
    a, said, calls = make(monkeypatch, tmp_path)
    a.handle("sesi yüzde 30 yap")
    a.handle("saat kaç")                                    # değişiklik değil: deftere girmez
    rows = a.changes.rows(3600)
    assert len(rows) == 1
    assert rows[0]["ne"] == "Sesi yüzde 30 yaptım" and rows[0]["geri"] == "sesi yüzde 45 yap"
    r = a.handle("son bir saatte neler değiştirdin")
    assert "1 değişiklik" in r.spoken and "Sesi yüzde 30 yaptım" in r.spoken
    assert "Geri alınabilir" in r.detail


def test_undo_last_change(monkeypatch, tmp_path):
    a, said, calls = make(monkeypatch, tmp_path)
    a.handle("sesi yüzde 30 yap")
    a.handle("son değişikliği geri al")
    assert calls[-1] == ("volume_set", {"pct": 45})
    assert any("geri alıyorum" in s for s in said)
    rows = a.changes.rows(3600)
    assert rows[0].get("geri_alindi") and rows[-1]["ne"] == "Sesi yüzde 45 yaptım"


def test_update_cannot_be_undone(monkeypatch, tmp_path):
    a, said, calls = make(monkeypatch, tmp_path)
    done = threading.Event()
    a.notify = lambda s: done.set()
    a.jobs = Jobs(tmp_path / "isler.json")
    monkeypatch.setattr(updates, "upgrade", lambda i: Result(True, "Google Chrome 158 sürümünden 159 sürümüne "
                                                                   "güncellendi."))
    a._start_updates([CHROME])
    assert done.wait(2)
    time.sleep(0.05)
    r = a.handle("son değişikliği geri al")
    assert not r.ok and "Eski sürüme Mira ile dönülemez" in r.spoken and "159" in r.spoken


def test_confirmed_startup_change_remembers_undo(monkeypatch, tmp_path):
    a, said, calls = make(monkeypatch, tmp_path)
    from tools import startup_apps
    entry = object()
    monkeypatch.setattr(startup_apps, "plan", lambda name, enable: (
        Result(True, "Riot Vanguard açılışta çalışmasın mı? Onaylamak için evet deyin."), entry))
    monkeypatch.setattr(startup_apps, "set_enabled", lambda e, en: Result(True, "Riot Vanguard açılışta çalışmayacak."))
    a.handle("riot vanguard açılıştan kaldır")
    assert a.changes.rows(60) == []                     # onay gelmeden yazılmaz
    a.handle("evet")
    row = a.changes.last()
    assert row["ne"] == "Riot Vanguard açılışta çalışmayacak" and row["geri"].endswith("açılışa geri ekle")


def test_empty_report(tmp_path):
    say, detail = Ledger(tmp_path / "yok.jsonl").report(3600, "son bir saatte")
    assert say == "Son bir saatte bilgisayarda bir şey değiştirmedim." and detail == ""
