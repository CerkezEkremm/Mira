"""Başlangıç ve olay sorguları, yerel Windows ayarlarına dokunmadan."""
import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from assistant import Assistant
from commands import route, run
from tools import startup_apps, updates


def test_startup_confirm_and_reverse(monkeypatch):
    run_path = startup_apps._CV + r"\Run"
    approved = startup_apps._APPROVED + r"\Run"
    values = {(1, run_path): {"Örnek": (r"C:\ornek.exe", 1)}}
    writes = []

    def set_value(key, name, reserved, kind, value):
        assert key == (1, approved) and kind == 3
        writes.append(value)
        values.setdefault(key, {})[name] = value, kind

    registry = SimpleNamespace(
        HKEY_CURRENT_USER=1, HKEY_LOCAL_MACHINE=2, KEY_WOW64_64KEY=256, KEY_SET_VALUE=2, KEY_READ=4, REG_BINARY=3,
        CreateKeyEx=lambda root, path, *_: nullcontext((root, path)), SetValueEx=set_value,
        OpenKey=lambda root, path, *_: nullcontext((root, path)), QueryValueEx=lambda key, name: values[key][name],
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(startup_apps, "_values", lambda root, path, view: [
        (n, v, t) for n, (v, t) in values.get((root, path), {}).items()
    ])
    monkeypatch.setattr(startup_apps, "_folder", lambda *_: [])
    monkeypatch.setattr(startup_apps, "_tasks", lambda _: [])
    bot = Assistant(None, lambda s: " ".join(s))
    assert bot.handle("Örnek’i açılıştan kaldır").follow_up
    assert not writes
    bot.handle("hayır")
    assert not writes
    assert bot.handle("açılışta Örnek çalışmasın").follow_up
    assert bot.handle("evet").intent == "startup_disable"
    assert len(writes[0]) == 12 and writes[0][0] == 3
    assert "kapalı" in run(route("Açılışta ne çalışıyor?")).detail
    assert bot.handle("Örnek'i açılışa geri ekle").follow_up
    assert bot.handle("evet").intent == "startup_enable"
    assert writes[1] == bytes([2] + [0] * 11)
    assert values[1, run_path] == {"Örnek": (r"C:\ornek.exe", 1)}


def test_tasks_only_include_third_party_logon(monkeypatch):
    rows = ['header', r'PC,\Microsoft\BuiltIn,,,,,,Microsoft,cmd',
            r'PC,\Vendor\Example,,,,,,Vendor,"example.exe /tray"',
            r'PC,\Vendor\Timer,,,,,,Vendor,timer.exe']
    calls = []

    def query(args, **kwargs):
        calls.append(args)
        if "/csv" in args or "csv" in args:
            return "\n".join(rows)
        trigger = "<LogonTrigger/>" if args[-2].endswith("Example") else "<TimeTrigger/>"
        return f'<Task xmlns="urn:task"><Triggers>{trigger}</Triggers><Settings><Enabled>false</Enabled></Settings></Task>'

    monkeypatch.setattr(startup_apps, "_read_command", query)
    errors = []
    entries = list(startup_apps._tasks(errors))
    assert len(calls) == 3 and not errors
    assert [(e.name, e.command, e.enabled) for e in entries] == [("Example", "example.exe /tray", False)]
    monkeypatch.setattr(startup_apps, "_inventory", lambda: (entries, []))
    assert startup_apps.plan("Example", True)[1] is None


def test_boot_and_recent_changes(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    shortcut = tmp_path / "Örnek.lnk"
    shortcut.touch()
    entry = startup_apps.Entry(shortcut.name, str(shortcut), "HKCU Başlangıç klasörü", True, (1,), created=now)

    def event(event_id, data):
        return ET.fromstring(f'<Event xmlns="urn:event"><System><EventID>{event_id}</EventID>'
                             f'<TimeCreated SystemTime="{now.isoformat()}"/></System><EventData>{data}</EventData></Event>')

    records = {
        startup_apps._BOOT_LOG: [event(100, '<Data Name="BootTime">45200</Data>')],
        "Application": [event(11707, "<Data>Product: Örnek -- Installation completed successfully.</Data>"),
                        event(11724, '<Data Name="ProductName">Eski uygulama</Data>')],
        "System": [event(19, '<Data Name="updateTitle">KB123456</Data>')],
    }
    monkeypatch.setattr(startup_apps, "_events", lambda channel, *_: records[channel])
    monkeypatch.setattr(startup_apps, "_inventory", lambda: ([entry], []))
    monkeypatch.setattr(updates, "_uninstall_entries", lambda _: iter([
        {"name": "Örnek", "date": now.astimezone().date()},
    ]))
    assert "45.2 saniye" in run(route("Bilgisayar neden geç açılıyor?")).say
    assert route("Bilgisayar neden yavaş?").name == "diag_slow"
    result = run(route("Ayarlarda ne değişti?"))
    assert result.ok
    assert "1 kurulum, 1 kaldırma, 1 Windows güncellemesi, 1 başlangıç öğesi" in result.say
    assert "KB123456" in result.detail and "Eski uygulama" in result.detail
