import hashlib
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import config
import main
from assistant import Assistant
from commands import route
from tools import apps, hardware


@pytest.fixture
def installation(tmp_path, monkeypatch):
    settings = tmp_path / "configs/settings.toml"
    settings.parent.mkdir()
    settings.write_text(
        '[audio]\ndevice = 2\noutput_device = "USB"\n[ui]\naddress = "patron" # hitap\n'
        'game_mode = false\ngame_extra = ["oyun.exe", "D:/Oyunlar"]\ngame_monitor = 2\n'
        'game_resolution = [1920, 1080]\n[tts]\nengine = "pocket"\npocket_voice = "female_2"\n'
        '[wake]\nenabled = true\n[stt]\nmodel_path = "models/eski"\n'
        'device = "cuda"\ncompute_type = "int8_float16"\nlevel = 0.35\n[vad]\nthreshold = 0.49\n'
        '[apps]\n"özel uygulama" = "D:/Uygulamalar/ornek.exe"\n', encoding="utf-8"
    )
    machine = SimpleNamespace(name="EV")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "machine_id", lambda: machine.name)
    return settings, machine


def test_identity_uses_read_only_registry_and_falls_back(monkeypatch):
    monkeypatch.setattr(config.socket, "gethostname", lambda: "EV-PC")
    registry = SimpleNamespace(HKEY_LOCAL_MACHINE=1, KEY_READ=2, KEY_WOW64_64KEY=4)

    def open_key(hive, path, reserved, access):
        assert (hive, path, reserved, access) == (1, r"SOFTWARE\Microsoft\Cryptography", 0, 6)
        return nullcontext("key")

    def read_key(key, name):
        assert (key, name) == ("key", "MachineGuid")
        return "abc-123", 1

    registry.OpenKey, registry.QueryValueEx = open_key, read_key
    monkeypatch.setitem(sys.modules, "winreg", registry)
    digest = hashlib.sha256(b"abc-123").hexdigest()[:8]
    assert config.machine_id() == f"EV-PC-{digest}"

    def denied(*_):
        raise PermissionError

    monkeypatch.setattr(registry, "OpenKey", denied)
    assert config.machine_id() == "EV-PC"


def test_first_legacy_launch_copies_values_and_load_overlays_only_machine_keys(installation, monkeypatch):
    settings, _ = installation
    baseline = config.load(settings)
    before = settings.read_bytes()

    def unexpected(*_):
        pytest.fail("Mevcut bilgisayarda donanım önerisi uygulanmamalı")

    monkeypatch.setattr(hardware, "recommend", unexpected)
    assert config.load() == baseline
    assert not (settings.parent / "makineler").exists()
    assert config.initialize_machine() == baseline
    profile = settings.parent / "makineler/EV.toml"
    assert config.load(profile) == config.machine_values(baseline)
    with profile.open("a", encoding="utf-8") as output:
        output.write('\n[tts]\npocket_voice = "female_1"\n')
    assert config.initialize_machine() == baseline
    assert settings.read_bytes() == before


def test_new_host_gets_recommendation_and_its_own_calibration(installation, monkeypatch):
    settings, machine = installation
    old = config.initialize_machine()
    old_file = settings.parent / "makineler/EV.toml"
    before = old_file.read_bytes()
    calls = []
    recommended = {"device": "cpu", "compute_type": "int8", "model_path": "models/bitig-turbo"}

    def recommend(root):
        calls.append(root)
        return recommended

    monkeypatch.setattr(hardware, "recommend", recommend)
    machine.name = "DIZUSTU"
    new = config.initialize_machine()
    assert {key: new["stt"][key] for key in recommended} == recommended
    assert new["audio"] == {"device": "", "output_device": ""}
    assert "level" not in new["stt"] and new["vad"]["threshold"] == 0.5
    assert "apps" not in new and "game_monitor" not in new["ui"]
    assert new["ui"]["address"] == old["ui"]["address"] and new["tts"] == old["tts"]
    assert config.save_calibration(0.25, 0.55) == ["stt.level", "vad.threshold"]
    assert config.initialize_machine()["vad"]["threshold"] == 0.55
    assert calls == [settings.parent.parent]
    machine.name = "EV"
    assert config.load() == old
    assert old_file.read_bytes() == before


def test_mixed_settings_save_keeps_the_two_files_separate(installation):
    settings, _ = installation
    values = {"ui.game_mode": True, "ui.address": "efendim", "tts.pocket_voice": "female_3"}
    assert config.save_values(values) == list(values)
    assert config.save_values(values) == []
    assert config.load()["ui"]["game_mode"] is True
    assert config.load(settings)["ui"]["game_mode"] is False
    assert 'address = "efendim" # hitap' in settings.read_text(encoding="utf-8")
    assert config.load(settings)["tts"]["pocket_voice"] == "female_3"
    with pytest.raises(ValueError):
        config.save_values({"ui.game_mode": False, "ui.follow_up_s": -1})
    assert config.load()["ui"]["game_mode"] is True


def test_machine_report_uses_effective_settings_without_creating_profile(installation):
    settings, _ = installation
    reply = Assistant(None, " ".join).handle("Hey Mira, bu bilgisayarın ayarları.")
    assert reply.intent == "machine_settings" and reply.ok
    detail = main.report_detail(reply)
    assert "Mikrofon: 2" in detail and "Hoparlör: USB" in detail and "0,49" in detail
    assert "Oyun monitörü: 2" in detail and "D:/Uygulamalar/ornek.exe" in detail
    assert "patron" not in detail and "female_2" not in detail
    assert not (settings.parent / "makineler").exists()
    assert route("Bu bilgisayarın ayarları neden değişti?").name == "chat"


def test_application_path_is_resolved_from_local_profile(installation, tmp_path):
    settings, _ = installation
    config.initialize_machine()
    executable = tmp_path / "editör.exe"
    executable.touch()
    profile = settings.parent / "makineler/EV.toml"
    content = profile.read_text(encoding="utf-8")
    profile.write_text(content.replace("[apps]\n", f'[apps]\n"editör" = "{executable.as_posix()}"\n'),
                       encoding="utf-8")
    assert apps.resolve("editör") == ("editör", str(executable), "editör.exe")
