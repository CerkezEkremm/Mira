from types import SimpleNamespace
import subprocess
import sys

import pytest

import config
import main
from assistant import Assistant
from commands import route
from context import History
from startup import Check
from tools import Result, hardware


def test_nvidia_and_wmi_hybrid(monkeypatch):
    def run(args, timeout):
        assert args[0] == "nvidia-smi" and timeout == 3
        return "NVIDIA GeForce RTX, 6144\n"

    def cim(name, *fields):
        assert name == "Win32_VideoController"
        return [
            dict(Name="NVIDIA GeForce RTX", PNPDeviceID="PCI\\VEN_10DE", AdapterRAM=2**32 - 1),
            dict(Name="Intel Graphics", PNPDeviceID="PCI\\VEN_8086", AdapterRAM=2**30),
            dict(Name="AMD Radeon", PNPDeviceID="PCI\\VEN_1002", AdapterRAM=2**32 - 1),
            dict(Name="Remote Display", PNPDeviceID="ROOT\\DISPLAY", AdapterRAM=None),
        ]

    monkeypatch.setattr(hardware.winmaint, "_run", run)
    monkeypatch.setattr(hardware.winmaint, "_cim", cim)
    assert hardware.graphics() == [
        hardware.GPU("NVIDIA", "NVIDIA GeForce RTX", 6 * hardware.GB, True),
        hardware.GPU("Intel", "Intel Graphics", hardware.GB),
        hardware.GPU("AMD", "AMD Radeon", None),
    ]


def test_no_gpu_and_failed_probe_are_distinct(monkeypatch):
    def unavailable(*args):
        raise subprocess.TimeoutExpired("probe", 3)

    monkeypatch.setattr(hardware.winmaint, "_run", unavailable)
    monkeypatch.setattr(hardware.winmaint, "_cim", lambda *args: [])
    assert hardware.graphics() == []
    monkeypatch.setattr(hardware.winmaint, "_cim", unavailable)
    assert hardware.graphics() is None


def test_audio_enumerates_without_opening_streams(monkeypatch):
    class AudioError(Exception):
        pass

    def query(device, kind):
        if kind == "input":
            assert device == "USB Mikrofon"
            return {"name": device}
        assert device is None
        raise AudioError

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(query_devices=query, PortAudioError=AudioError))
    mic, speakers = hardware._audio_devices("USB Mikrofon")
    assert mic.ok and mic.detail == "USB Mikrofon"
    assert not speakers.ok
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    assert all(not check.ok for check in hardware._audio_devices(None))


def test_startup_checks_detect_missing_packages_and_empty_files(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(hardware, "_installed", lambda name: name not in {"silero_vad", "faster_whisper"})
    directory = tmp_path / "models" / "bitig"
    directory.mkdir(parents=True)
    (directory / "model.bin").touch()
    (directory / "config.json").write_text("{}", encoding="utf-8")
    cfg = {"stt": {"model_path": "models/bitig"}, "wake": {"enabled": True}, "tts": {"engine": "enpe"}}
    checks = {check.name: check for check in hardware.startup_checks(cfg, None, False)}
    assert not checks["Bitig"].ok
    assert "faster_whisper" in checks["Bitig"].detail and "model.bin" in checks["Bitig"].detail
    assert not checks["Vosk"].ok and "mfcc.conf" in checks["Vosk"].detail
    assert not checks["Konuşma algılama"].ok and "silero_vad" in checks["Konuşma algılama"].detail
    assert "encoder.onnx" in checks["Enpe ses motoru"].detail
    assert [check.name for check in hardware.startup_checks(cfg, None, True)] == ["Enpe ses motoru"]


@pytest.mark.parametrize("vram, stt", [(6, "NVIDIA GPU, int8_float16"), (5, "işlemci, int8")])
def test_report_recommends_installed_models(monkeypatch, vram, stt):
    monkeypatch.setattr(hardware, "graphics", lambda: [hardware.GPU("NVIDIA", "RTX", vram * hardware.GB, True)])
    monkeypatch.setattr(hardware.psutil, "virtual_memory", lambda: SimpleNamespace(total=16 * hardware.GB))
    monkeypatch.setattr(hardware.psutil, "cpu_count", lambda logical=True: 8 if logical else 4)
    monkeypatch.setattr(hardware.shutil, "disk_usage", lambda path: SimpleNamespace(free=20 * hardware.GB))
    monkeypatch.setattr(hardware, "_audio_devices", lambda *_: (Check("Mikrofon", True), Check("Hoparlör", True)))
    monkeypatch.setattr(hardware, "_voice_inputs", lambda cfg: tuple(Check(name, True) for name in ("B", "V", "S")))
    monkeypatch.setattr(hardware, "_tts_check", lambda cfg, engine: Check(f"{engine} ses motoru", engine == "windows",
                                                                         "Ses modeli eksik."))
    monkeypatch.setattr(hardware, "_internet", lambda: False)
    monkeypatch.setattr(hardware, "_control_center", lambda: (hardware.DOWN, "Game Garaj kurulu değil."))
    monkeypatch.setattr(hardware, "_ollama", lambda url: {"küçük:latest": 2 * hardware.GB, "büyük": 8 * hardware.GB})
    cfg = {"tts": {"engine": "pocket"}, "llm": {"enabled": True, "model": "eksik"},
           "wake": {"enabled": True}, "ui": {"game_mode": True}}
    result = hardware.report(cfg, runtime={"ses tanıma": Check("ses tanıma", False, "CUDA yüklenemedi.")})
    assert result.ok and "sınırlı" in result.say
    assert stt in result.detail and "20,0 GB" in result.detail
    assert "Sohbet: küçük:latest" in result.detail
    assert "Yerel sohbet — çalışmıyor." in result.detail
    assert "Ses tanıma — çalışmıyor. CUDA yüklenemedi." in result.detail
    assert "Vosk komut dilbilgisi — çalışmıyor." in result.detail
    assert "Sesli yanıt — sınırlı." in result.detail and "Windows sesi yedek" in result.detail


def test_ollama_queries_tags_only(monkeypatch):
    def get(url, *, timeout):
        assert url == "http://127.0.0.1:11434/api/tags" and timeout == 2
        return SimpleNamespace(raise_for_status=lambda: None,
                               json=lambda: {"models": [{"name": "yerel", "size": 200}]})

    monkeypatch.setattr(hardware.requests, "get", get)
    assert hardware._ollama("http://127.0.0.1:11434/") == {"yerel": 200}


@pytest.mark.parametrize("status, body, online", [
    (200, b"Microsoft Connect Test", True),
    (200, b"Wi-Fi sign in", False),
    (302, b"Microsoft Connect Test", False),
])
def test_internet_distinguishes_captive_portal(monkeypatch, status, body, online):
    from contextlib import nullcontext

    def get(url, *, timeout, allow_redirects, stream):
        assert url.endswith("/connecttest.txt") and timeout == 2 and not allow_redirects and stream
        return nullcontext(SimpleNamespace(status_code=status, iter_content=lambda **kwargs: iter([body])))

    monkeypatch.setattr(hardware.requests, "get", get)
    assert hardware._internet() is online


def test_missing_startup_check_reaches_log_and_window_before_loading(monkeypatch):
    logged, shown = [], []

    class StartLoading(Exception):
        pass

    def load(*args, **kwargs):
        raise StartLoading

    cfg = {"audio": {}, "ui": {"address": "", "duck_media": False}}
    monkeypatch.setattr(config, "initialize_machine", lambda: cfg)
    monkeypatch.setattr(main.psutil, "Process", lambda: None)
    monkeypatch.setattr(main, "log", logged.append)
    monkeypatch.setattr(main, "Loading", load)
    monkeypatch.setattr(hardware, "startup_checks", lambda *args: [
        Check("Bitig", False, "model.bin eksik."),
        Check("Vosk", True),
    ])
    desktop = SimpleNamespace(window=SimpleNamespace(welcome=lambda text: None), show=lambda state: None,
                              said=lambda role, text, ok: shown.append((role, text, ok)))
    with pytest.raises(StartLoading):
        main.run(SimpleNamespace(tts_engine=None, text=False, no_llm=False), desktop)
    assert any("Bitig: model.bin eksik." in line for line in logged)
    assert shown == [("mira", "Bitig çalışmıyor: model.bin eksik.", False)]


def test_report_entry_points(monkeypatch, tmp_path, capsys):
    def report(**kwargs):
        return Result(True, "Kısa özet.", "Pencere ayrıntıları.")

    monkeypatch.setattr(hardware, "report", report)
    assert route("Hey Mira, bu bilgisayarda neler çalışıyor?").name == "hardware_report"
    assert route("Özellik raporu iyi bir fikir.").name == "chat"
    assert route("Özellik raporu istemiyorum.").name == "chat"
    bot = Assistant(None, " ".join, history=History(tmp_path / "history.jsonl"))
    reply = bot.handle("Özellik raporu")
    assert reply.spoken == "Kısa özet." and main.report_detail(reply) == "Pencere ayrıntıları."

    def forbidden(*args, **kwargs):
        pytest.fail("Rapor modu Mira'yı başlatmamalı.")

    monkeypatch.setattr(main, "CONSOLE", False)
    monkeypatch.setattr(main, "run", forbidden)
    monkeypatch.setattr(main, "to_logfile", forbidden)
    monkeypatch.setattr(sys, "argv", ["main.py", "--check-hardware", "--tray"])
    assert main.main() == 0
    assert capsys.readouterr().out.strip() == "Pencere ayrıntıları."
