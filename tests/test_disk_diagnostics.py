import os
import shutil
import time
from datetime import datetime, timedelta

from assistant import Assistant
from commands import Intent, route
from tools import Result, apps, diagnose, disk, events, fileops, winmaint


def test_installers_recycle_only_after_confirmation(monkeypatch, tmp_path):
    monkeypatch.setattr(apps, "_known_folder", lambda _: tmp_path)
    old = tmp_path / "setup.ZIP"
    old.write_bytes(b"zip")
    stamp = time.time() - 31 * 86400
    os.utime(old, (stamp, stamp))
    (tmp_path / "new.exe").touch()
    performed = []

    def execute(plan):
        performed.extend(path for path, _, _ in plan.items)
        return Result(True, "Dosya çöp kutusuna atıldı.")

    monkeypatch.setattr(fileops, "execute", execute)
    bot = Assistant(None, " ".join)
    reply = bot.handle("Eski yükleyicileri listele")
    assert reply.follow_up and "3 bayt" in reply.detail
    assert not performed
    bot.handle("hayır")
    assert not performed
    bot.handle("eski yükleyiciler")
    bot.handle("evet")
    assert performed == [old] and old.exists()


def test_game_move_followup(monkeypatch, tmp_path):
    for name in ("Warframe", "Frostpunk"):
        path = tmp_path / name
        path.mkdir()
        (path / "data.bin").write_bytes(b"1234")
    monkeypatch.setattr(disk, "_games", lambda _: [
        ("Steam", "Warframe", tmp_path / "Warframe"), ("Epic", "Frostpunk", tmp_path / "Frostpunk")
    ])
    monkeypatch.setattr(disk, "_drives", lambda: {"Z:\\": shutil._ntuple_diskusage(10**12, 0, 10**12)})
    bot = Assistant(None, " ".join)
    assert bot.handle("Oyunu başka diske taşı").follow_up
    reply = bot.handle("Warframe")
    assert reply.ok and "4 bayt" in reply.detail and "Ayarlar" in reply.detail and "Z diskinde" in reply.spoken


def test_app_diagnosis_and_restart(monkeypatch, tmp_path):
    exe = tmp_path / "demo.exe"
    calls = []

    class Process:
        pid = 42
        info = {"name": exe.name, "exe": str(exe), "create_time": 1}

        def is_running(self):
            return True

        def terminate(self):
            calls.append("kapat")

    proc = Process()
    event = events.Event(datetime.now(), 2, "", "", "SideBySide demo.exe Microsoft.VC90.CRT missing")
    monkeypatch.setattr(apps, "resolve", lambda _: ("Demo", str(exe), exe.name))
    monkeypatch.setattr(apps, "executable", lambda _: exe)
    monkeypatch.setattr(apps.win, "windows", lambda: [])
    monkeypatch.setattr(events, "diagnostic_events", lambda *args: ([event], ""))
    monkeypatch.setattr(diagnose.psutil, "process_iter", lambda _: [proc])
    monkeypatch.setattr(diagnose.psutil, "wait_procs", lambda processes, timeout: (processes, []))

    def open_app(name):
        calls.append(name)
        return Result(True, "Demo açıldı.")

    monkeypatch.setattr(apps, "open_app", open_app)
    bot = Assistant(None, " ".join)
    reply = bot.handle("Demo açılmıyor")
    assert "Visual C++" in reply.spoken and "penceresiz PID: 42" in reply.detail
    assert bot.handle("yeniden başlat").follow_up and not calls
    bot.handle("evet")
    assert calls == ["kapat", "Demo"]


def test_after_sleep_queries_five_minute_window(monkeypatch):
    wake = datetime.now() - timedelta(hours=1)
    rows = [events.Event(wake, 4, "", "", "107"),
            events.Event(wake + timedelta(minutes=2), 2, "", "", "Netwtw Wi-Fi hatası", "Netwtw")]

    def query(channel, start, end, condition, limit=None):
        assert channel == "System"
        if limit:
            assert "EventID=107" in condition and "EventID=1" in condition
            return rows[:1], ""
        assert start == wake and end == wake + timedelta(minutes=5)
        return rows[1:], ""

    monkeypatch.setattr(winmaint, "device_problem", lambda _: Result(True, "Wi-Fi aygıtı hazır.", "OK, kod 0"))
    monkeypatch.setattr(events, "diagnostic_events", query)
    intent = route("Uykudan sonra Wi-Fi gitti")
    assert intent == Intent("after_sleep", {"name": "wi fi"})
    result = diagnose.after_sleep(intent.args["name"])
    assert "Netwtw" in result.detail and "kod 0" in result.detail


def test_wake_report_audio_without_candidate_and_transcript_without_answer(tmp_path):
    now = datetime.now()
    log = tmp_path / "mira.log"
    lines = ["Mikrofon veri: 20 blok, ses seviyesi tepe 0.0300."]
    log.write_text("".join(f"[{now:%H:%M:%S}] {line}\n" for line in lines), encoding="utf-8")
    assert "çağrı sözü adayı oluşmadı" in diagnose.wake_report(log, tmp_path).say
    lines += ["Uyandım (Hey Mira). Dinliyorum...", "Siz: Selam"]
    log.write_text("".join(f"[{now:%H:%M:%S}] {line}\n" for line in lines), encoding="utf-8")
    assert "komut yazıya döküldü ama cevap kaydedilmedi" in diagnose.wake_report(log, tmp_path).say
