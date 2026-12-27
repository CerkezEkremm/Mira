from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

import config
import main
from assistant import Assistant
from commands import route
from tools import portable


@pytest.fixture
def flash(tmp_path, monkeypatch):
    source = tmp_path / "flash"
    entries = {
        "main.py": "print('mira')",
        "assistant.py": "",
        ".venv/Scripts/python.exe": "exe",
        "configs/settings.toml": (config.ROOT / "configs/settings.toml").read_text(encoding="utf-8"),
        "configs/makineler/KAYNAK.toml": '[audio]\ndevice = "Kaynak mikrofonu"\n',
        "models/bitig-large-v1.0-ct2/model.bin": "large",
        "models/bitig-large-v1.0-ct2/config.json": "{}",
        "models/bitig-turbo/model.bin": "turbo",
        "models/bitig-turbo/config.json": "{}",
        "models/vosk-model-small-tr-0.3/final.mdl": "vosk",
        "models/unknown/config.json": "{}",
        "data/hafiza.json": '{"facts":["Kedileri severim."]}',
        "data/rutinler.json": "{}",
        "data/beceriler.json": "{}",
        "data/settings.json": '{"password":"gizli"}',
        "data/zamanlayicilar.json": "[]",
        "data/webview/Cookies": "gizli",
        "data/konusma_izi.jsonl": "gizli",
        "data/parolalar.json": "{}",
    }
    for name, content in entries.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(portable.hardware, "graphics", lambda: [portable.hardware.GPU("NVIDIA", "GPU", None)])
    monkeypatch.setattr(portable.hardware.psutil, "virtual_memory", lambda: SimpleNamespace(total=8 * 2**30))
    monkeypatch.setattr(portable, "_webview2", lambda: False)
    monkeypatch.setattr(portable.shutil, "which", lambda _: None)
    monkeypatch.setattr(portable, "_copy_lock", lambda _: nullcontext())
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    return source, tmp_path / "Mira"


def test_install_plan_is_read_only_and_hardware_specific(flash):
    source, target = flash
    plan = portable.plan_install(source, target)
    names = {item.relative.as_posix() for item in plan.files}
    assert "models/bitig-turbo/model.bin" in names
    assert "models/vosk-model-small-tr-0.3/final.mdl" in names
    assert not any("large" in name or "unknown" in name or name.startswith("data/") for name in names)
    assert {".venv/Scripts/python.exe", "main.py", "configs/settings.toml"} <= names
    assert not any(name.startswith("configs/makineler/") for name in names)
    assert plan.missing == ("Ollama", "WebView2", "NVIDIA sürücüsü doğrulanamadı")
    assert plan.size == sum(item.size for item in plan.files)
    assert not portable.apply_install(plan).ok
    assert not target.exists()
    assert not target.with_suffix(".mira-kopya").exists()


def test_resume_and_private_file_filter(flash, monkeypatch):
    source, target = flash
    plan = portable.plan_install(source, target, include_personal=True)
    names = {item.relative.as_posix() for item in plan.files}
    assert {name for name in names if name.startswith("data/")} == {
        "data/hafiza.json", "data/rutinler.json", "data/beceriler.json", "data/zamanlayicilar.json",
    }
    copy = portable.shutil.copyfile
    interrupted = []

    def fail(source_file, partial):
        interrupted.append(source_file.name)
        if source_file.name == "main.py":
            partial.write_bytes(b"partial")
            raise OSError("Flaş çıkarıldı.")
        copy(source_file, partial)

    monkeypatch.setattr(portable.shutil, "copyfile", fail)
    assert not portable.apply_install(plan, confirmed=True).ok
    assert not target.exists()
    assert "assistant.py" in interrupted
    resumed = []

    def retry(source_file, partial):
        resumed.append(source_file.name)
        copy(source_file, partial)

    monkeypatch.setattr(portable.shutil, "copyfile", retry)
    assert portable.apply_install(portable.plan_install(source, target, include_personal=True), confirmed=True).ok
    assert "main.py" in resumed and "assistant.py" not in resumed
    assert not target.with_suffix(".mira-kopya").exists()
    assert (target / "main.py").read_bytes() == (source / "main.py").read_bytes()
    settings = config.load(target / "configs/settings.toml")
    assert settings["stt"]["device"] == "cpu"
    assert settings["stt"]["model_path"] == "models/bitig-turbo"
    assert settings["tts"]["engine"] == config.load(source / "configs/settings.toml")["tts"]["engine"]
    monkeypatch.setattr(config, "ROOT", target)
    monkeypatch.setattr(config, "machine_id", lambda: "HEDEF")
    assert config.initialize_machine()["stt"]["device"] == "cpu"
    assert sorted(p.name for p in (target / "configs/makineler").iterdir()) == ["HEDEF.toml"]
    assert not portable.apply_install(plan, confirmed=True).ok


def test_cli_only_prints_plan(flash, monkeypatch, capsys):
    source, target = flash
    monkeypatch.setattr("sys.argv", ["main.py", "--portable-plan", str(target), "--portable-source", str(source)])
    assert main.main() == 0
    assert "Toplam:" in capsys.readouterr().out
    assert not target.exists()


def test_removal_plan_and_explicit_confirmation(flash, monkeypatch):
    source, _ = flash
    link = source.parent / "Mira.lnk"
    row = portable.StartupValue(1, "Run", 0, "Mira", "mira")
    monkeypatch.setattr(config, "ROOT", source)
    monkeypatch.setattr(portable, "_shortcut", lambda root: link)
    monkeypatch.setattr(portable, "_startup_values", lambda root, shortcut: (row,))
    events = []
    monkeypatch.setattr(portable.fileops, "_trash", lambda path: events.append(path))
    monkeypatch.setattr(portable, "_delete_startup", lambda value: events.append(value))
    bot = Assistant(None, " ".join)
    command = "Mira'yı bu bilgisayardan kaldır"
    assert route(command + "ırsam ne olur?").name == "chat"
    assert route(command + "?").name == "chat"
    reply = bot.handle(command)
    assert reply.intent == "mira_remove" and reply.follow_up
    assert "Mira.lnk" in reply.detail and "yedek" in reply.spoken
    assert not portable.apply_removal(portable.plan_removal()).ok
    bot.handle("hayır")
    assert not events
    bot.handle(command)
    assert bot.handle("onaylıyorum").quit
    assert events == [source / "data", source / "models", row, link]


def test_changed_removal_plan_is_rejected(flash, monkeypatch):
    source, _ = flash
    monkeypatch.setattr(portable, "_shortcut", lambda root: None)
    monkeypatch.setattr(portable, "_startup_values", lambda root, shortcut: ())
    plan = portable.plan_removal(source)
    monkeypatch.setattr(portable, "_shortcut", lambda root: Path("yeni.lnk"))
    monkeypatch.setattr(portable.fileops, "_trash", lambda path: pytest.fail("Plan değişti."))
    assert not portable.apply_removal(plan, confirmed=True).ok


def test_running_mira_defers_removal_until_exit(flash, monkeypatch):
    source, _ = flash
    monkeypatch.setattr(config, "ROOT", source)
    monkeypatch.setattr(portable, "_shortcut", lambda root: None)
    monkeypatch.setattr(portable, "_startup_values", lambda root, shortcut: ())
    events = []
    monkeypatch.setattr(portable.subprocess, "Popen", lambda command, **kw: events.append(command))
    monkeypatch.setattr(portable.fileops, "_trash", lambda path: events.append(path))
    bot = Assistant(None, " ".join)
    bot.remove_mira = portable.remove_after_exit
    assert bot.handle("Mira’yı bu bilgisayardan kaldır").follow_up
    assert events == []
    assert bot.handle("evet").quit
    command, = events
    assert command[:3] == [sys.executable, "-m", "tools.portable"]

    def wait(process, timeout):
        assert timeout == 60_000
        events.append("kapandı")
        return 0

    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(OpenProcess=lambda *args: nullcontext()))
    monkeypatch.setitem(sys.modules, "win32event", SimpleNamespace(WaitForSingleObject=wait, WAIT_OBJECT_0=0))
    assert portable._after_exit(int(command[-2]), command[-1]).ok
    assert events[1:] == ["kapandı", source / "data", source / "models"]
