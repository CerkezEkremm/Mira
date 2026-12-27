"""Sonuç doğrulaması. Windows yazma çağrılarının tümü taklit edilir."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from commands import Intent, run
from tools import apps, device, media, startup_apps, volume, windows


@pytest.fixture
def clock(monkeypatch):
    now = 0.0

    def sleep(seconds):
        nonlocal now
        now += seconds

    fake = SimpleNamespace(monotonic=lambda: now, sleep=sleep)
    for module in (apps, device, media, windows):
        monkeypatch.setattr(module, "time", fake)

    async def async_sleep(seconds):
        sleep(seconds)

    monkeypatch.setattr(media.asyncio, "sleep", async_sleep)
    return fake


@pytest.mark.parametrize("outcome", ["process", "window", "unrelated", "error"])
def test_open_checks_target(monkeypatch, clock, outcome):
    def running(check):
        assert check == "notepad.exe"
        if outcome == "window" or (outcome in ("process", "error") and clock.monotonic() >= 0.3):
            return {10}
        return set()

    monkeypatch.setattr(apps, "_running", running)
    new_pid = 10 if outcome == "window" else 99
    monkeypatch.setattr(windows, "windows", lambda: [(12, new_pid, "Yeni")] if clock.monotonic() >= 0.3 else [])
    monkeypatch.setattr(apps.subprocess, "Popen", lambda *a, **kw: SimpleNamespace(
        poll=lambda: 1 if outcome == "error" and clock.monotonic() >= 0.3 else None))
    result = run(Intent("app_open", {"name": "not defteri"}))
    assert result.ok == (outcome in ("process", "window"))
    assert result.say.endswith("açıldı.") == result.ok


@pytest.mark.parametrize("entry", ["shortcut", "file_type"])
@pytest.mark.parametrize("verified", [True, False])
def test_open_checks_resolved_executable(monkeypatch, clock, entry, verified):
    from pathlib import Path

    exe = r"C:\Apps\Viewer.exe"
    monkeypatch.setattr(apps, "resolve", lambda _: ("Viewer", r"C:\Apps\Viewer.lnk", None))
    monkeypatch.setattr(apps, "executable", lambda _: Path(exe))
    monkeypatch.setattr(apps, "_assoc", lambda _, query: exe if query == 2 else "Viewer")
    monkeypatch.setattr(apps.os, "startfile", MagicMock())
    monkeypatch.setattr(apps.subprocess, "Popen", MagicMock(return_value=SimpleNamespace(poll=lambda: None)))
    monkeypatch.setattr(windows, "windows", lambda: [])

    def running(check):
        assert check == "viewer.exe"
        return {10} if verified and clock.monotonic() >= 0.3 else set()

    monkeypatch.setattr(apps, "_running", running)
    intent = Intent("app_open", {"name": "viewer"}) if entry == "shortcut" else Intent("app_for_type", {"kind": "pdf"})
    result = run(intent)
    assert result.ok == verified
    assert (result.say == "Viewer açıldı.") == verified


@pytest.mark.parametrize("outcome", ["closed", "background", "live_window", "post_failed"])
def test_close_checks_window_and_process(monkeypatch, clock, outcome):
    monkeypatch.setattr(apps, "_running", lambda _: {10} if clock.monotonic() < 0.3 or outcome == "background" else set())
    monkeypatch.setattr(windows, "windows", lambda: [(12, 10, "Not Defteri")] if clock.monotonic() == 0 else [])
    monkeypatch.setattr(windows, "is_open", lambda _: (outcome != "post_failed" and clock.monotonic() < 0.3)
                        or outcome == "live_window")
    monkeypatch.setattr(windows, "close", lambda _: outcome != "post_failed")
    result = run(Intent("app_close", {"name": "not defteri"}))
    # tepside süren uygulama (Spotify, Discord): pencere kapandı, başarı ama "arka planda" diye dürüstçe söylenir
    assert result.ok == (outcome in ("closed", "background"))
    assert result.say.endswith("kapatıldı.") == (outcome == "closed")
    assert ("arka planda çalışmaya devam ediyor" in result.say) == (outcome == "background")


@pytest.mark.parametrize("outcome", ["ok", "unchanged", "muted", "write_error", "read_error"])
def test_volume_level_checks_same_endpoint(monkeypatch, outcome):
    endpoint = MagicMock()
    endpoint.GetMasterVolumeLevelScalar.return_value = 0.3 if outcome == "unchanged" else 0.65
    endpoint.GetMute.return_value = outcome == "muted"
    if outcome == "write_error":
        endpoint.SetMasterVolumeLevelScalar.side_effect = OSError("ses yazılamadı")
    if outcome == "read_error":
        endpoint.GetMasterVolumeLevelScalar.side_effect = OSError("ses okunamadı")
    get_endpoint = MagicMock(return_value=endpoint)
    monkeypatch.setattr(volume, "_ep", get_endpoint)
    result = run(Intent("volume_set", {"pct": 65}))
    get_endpoint.assert_called_once()
    assert result.ok == (outcome == "ok")
    assert (result.say == "Ses yüzde 65.") == result.ok


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("verified", [True, False])
def test_mute_reads_back(monkeypatch, on, verified):
    endpoint = MagicMock()
    endpoint.GetMute.return_value = on if verified else not on
    endpoint.GetMasterVolumeLevelScalar.return_value = 0.4
    monkeypatch.setattr(volume, "_ep", lambda: endpoint)
    result = run(Intent("mute" if on else "unmute"))
    endpoint.SetMute.assert_called_once_with(int(on), None)
    assert result.ok == verified


@pytest.mark.parametrize("verified", [True, False])
def test_media_volume_checks_all_active_sessions(monkeypatch, verified):
    first, second = MagicMock(), MagicMock()
    first.GetMasterVolume.return_value = 0.65
    second.GetMasterVolume.return_value = 0.65 if verified else 0.3
    process = SimpleNamespace(name=lambda: "Müzik.exe")
    sessions = [SimpleNamespace(State=1, SimpleAudioVolume=control, Process=process) for control in (first, second)]
    monkeypatch.setattr(volume, "_media_sessions", lambda: sessions)
    result = run(Intent("media_volume", {"pct": 65}))
    for control in (first, second):
        control.SetMasterVolume.assert_called_once_with(0.65, None)
        control.GetMasterVolume.assert_called_once()
    assert result.ok == verified


@pytest.mark.parametrize("outcome", ["ok", "no_return", "wrong", "other_monitor", "return_error", "read_error"])
def test_brightness_checks_wmi_return_and_monitor(monkeypatch, clock, outcome):
    method = MagicMock(InstanceName="hedef")
    method.ExecMethod_.return_value = (None if outcome == "no_return"
                                       else SimpleNamespace(ReturnValue=int(outcome == "return_error")))
    wmi = MagicMock()
    monitors = [SimpleNamespace(InstanceName="diğer", CurrentBrightness=65)]
    if outcome != "other_monitor":
        monitors.append(SimpleNamespace(InstanceName="hedef", CurrentBrightness=40 if outcome == "wrong" else 65))

    def query(statement):
        if "Methods" in statement:
            return [method]
        if outcome == "read_error":
            raise OSError("WMI okunamadı")
        return monitors

    wmi.ExecQuery.side_effect = query
    monkeypatch.setattr(device, "_wmi", lambda: wmi)
    result = run(Intent("brightness_set", {"pct": 65}))
    assert result.ok == (outcome in ("ok", "no_return"))
    assert (result.say == "Parlaklık yüzde 65.") == result.ok


@pytest.mark.parametrize(("action", "flag", "code"), [("minimize", "IsIconic", 6), ("maximize", "IsZoomed", 3)])
@pytest.mark.parametrize("outcome", ["ok", "unchanged", "gone"])
def test_window_reads_back(monkeypatch, clock, action, flag, code, outcome):
    user32 = MagicMock()
    user32.IsWindow.return_value = outcome != "gone"
    getattr(user32, flag).return_value = outcome != "unchanged"
    monkeypatch.setattr(windows, "_u32", user32)
    monkeypatch.setattr(windows, "find", lambda _: [(42, "Not Defteri")])
    result = run(Intent("window", {"action": action, "name": "not defteri"}))
    user32.ShowWindow.assert_called_once_with(42, code)
    assert result.ok == (outcome == "ok")
    assert ("doğrulayamadım" in result.say) != result.ok


@pytest.mark.parametrize("playing", [True, False])
@pytest.mark.parametrize("outcome", ["ok", "stopped", "rejected", "read_error"])
def test_media_verifies_requested_session(monkeypatch, clock, playing, outcome):
    target = media._Status.PLAYING if playing else media._Status.PAUSED
    initial = media._Status.PAUSED if playing else media._Status.PLAYING
    asked = False

    def playback():
        if asked and outcome == "read_error":
            raise OSError("medya durumu okunamadı")
        status = target if asked and clock.monotonic() >= 0.2 and outcome == "ok" else initial
        if asked and outcome == "stopped":
            status = media._Status.STOPPED
        return SimpleNamespace(playback_status=status)

    async def request():
        nonlocal asked
        asked = True
        return outcome != "rejected"

    session = SimpleNamespace(get_playback_info=playback)
    setattr(session, "try_play_async" if playing else "try_pause_async", request)
    other = SimpleNamespace(get_playback_info=lambda: SimpleNamespace(playback_status=target))
    manager = MagicMock()
    manager.get_current_session.side_effect = [session, other]

    async def manager_request():
        return manager

    monkeypatch.setattr(media, "_Mgr", SimpleNamespace(request_async=manager_request))
    result = run(Intent("media_resume" if playing else "media_pause"))
    assert asked
    manager.get_current_session.assert_called_once()
    assert result.ok == (outcome == "ok")


@pytest.mark.parametrize("kind", ["Run", "StartupFolder"])
@pytest.mark.parametrize("outcome", ["ok", "unchanged", "read_error", "write_error"])
def test_startup_disable_verifies_registry_after_confirmation(monkeypatch, tmp_path, kind, outcome):
    import winreg

    from test_changes import make

    path = startup_apps._APPROVED + "\\" + kind
    entry = startup_apps.Entry("Örnek", "ornek.exe", kind, True, (winreg.HKEY_CURRENT_USER, path, 0, "Örnek"))
    monkeypatch.setattr(startup_apps, "_inventory", lambda **_: ([entry], []))
    key = MagicMock()
    create = MagicMock(return_value=key)
    open_key = MagicMock(return_value=key)
    write = MagicMock(side_effect=OSError("yazma hatası") if outcome == "write_error" else None)

    def read(_key, name):
        assert name == entry.name
        if outcome == "read_error":
            raise PermissionError("okuma hatası")
        if outcome == "unchanged":
            return b"\x02" + bytes(11), winreg.REG_BINARY
        return write.call_args.args[-1], winreg.REG_BINARY

    monkeypatch.setattr(winreg, "CreateKeyEx", create)
    monkeypatch.setattr(winreg, "OpenKey", open_key)
    monkeypatch.setattr(winreg, "SetValueEx", write)
    monkeypatch.setattr(winreg, "QueryValueEx", read)
    assistant, _, _ = make(monkeypatch, tmp_path)
    assert "evet" in assistant.handle("Örnek açılıştan kaldır").spoken
    write.assert_not_called()
    result = assistant.handle("evet")
    write.assert_called_once()
    assert write.call_args.args[-1][0] == 3
    assert result.ok == (outcome == "ok")
    assert ("devre dışı bırakıldı" in result.spoken) == result.ok
    if result.ok:
        assert "sonraki oturum" in result.spoken and "Çalışan süreçler açık kalır" in result.spoken
