"""Yedekleme: yalnız geçici dizinler, Git ve Belgeler yolu taklit edilir."""
import re
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import pytest

from commands import route, run
from tools import backup


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "mira"
    documents = tmp_path / "Belgeler"
    files = {
        "main.py": "print('Mira')",
        "configs/settings.toml": "name = 'Mira'",
        "data/hafiza.json": "[]",
        "data/islemler.jsonl": "{}\n",
        "data/duzenler.json": "{}",
        "data/zamanlayicilar.json": "[]",
        "data/uyandirma/test.wav": "ses",
        "data/mira.log.1": "günlük",
        "configs/.env": "şifre",
        "configs/TOKEN.txt": "anahtar",
        "configs/secret/user.txt": "anahtar",
        "data/auth.json": "şifre",
        "data/credentials.json": "şifre",
        "models/ses/nested/model.bin": "12345",
        ".venv/pyvenv.cfg": "sanal ortam",
        "izlenmeyen.py": "# arşive girmez",
    }
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def git(command, **kwargs):
        assert command == ["git", "ls-files", "-z", "--cached"]
        assert kwargs["cwd"] == root
        return b"main.py\0configs/settings.toml\0configs/.env\0models/ses/nested/model.bin\0.venv/pyvenv.cfg\0"

    monkeypatch.setattr(backup.config, "ROOT", root)
    monkeypatch.setattr(backup.apps, "_known_folder", {"Documents": documents}.__getitem__)
    monkeypatch.setattr(backup.subprocess, "check_output", git)
    return root, documents / "Mira Yedekleri"


def test_backup_and_restore(project):
    root, folder = project
    made = run(route("Mira'yı yedekle"))
    assert made.ok and "Şifre" in made.say
    archive = Path(made.detail.splitlines()[0])
    assert archive.parent == folder
    assert re.fullmatch(r"mira-\d{8}-\d{4}\.zip", archive.name)
    with ZipFile(archive) as saved:
        assert set(saved.namelist()) == {
            "main.py", "configs/settings.toml", "data/hafiza.json", "data/islemler.jsonl",
            "data/duzenler.json", "data/zamanlayicilar.json", "MANIFEST.txt",
        }
        manifest = saved.read("MANIFEST.txt").decode()
        assert "Dosya sayısı: 6" in manifest and "ses\t5" in manifest
    assert run(route("yedek sağlam mı")).ok
    assert archive.name in run(route("yedekler nerede")).detail
    assert run(route("son yedek ne zaman")).detail == str(archive)

    settings = root / "configs/settings.toml"
    settings.write_text("changed", encoding="utf-8")
    assert not backup.verify(archive).ok
    (root / "data/hafiza.json").unlink()
    plan = run(route("yedeği geri yükle"))
    assert plan.ok and "ayrı bir klasöre çıkarabilirim" in plan.say
    assert "Değişmiş: configs/settings.toml" in plan.detail and "Eksik: data/hafiza.json" in plan.detail
    assert settings.read_text(encoding="utf-8") == "changed"
    assert not (root / "data/hafiza.json").exists()

    result = run(route("ayrı klasöre çıkar"))
    assert result.ok
    side = Path(result.detail)
    assert side.parent == folder and side.name.startswith("geri-")
    assert (side / "configs/settings.toml").read_text(encoding="utf-8") == "name = 'Mira'"
    assert settings.read_text(encoding="utf-8") == "changed"
    again = backup.extract_to_side(archive)
    assert again.ok and again.detail != result.detail


def test_invalid_zip(project):
    _, folder = project
    folder.mkdir(parents=True)
    archive = folder / "invalid.zip"
    with ZipFile(archive, "w") as saved:
        saved.writestr("MANIFEST.txt", "Dosya sayısı: 2\n")
        saved.writestr("main.py", "x")
    assert not backup.verify(archive).ok
    with ZipFile(archive, "w") as saved:
        saved.writestr("MANIFEST.txt", "Dosya sayısı: 1\n")
        saved.writestr("../escape.txt", "x")
    assert not backup.extract_to_side(archive).ok
    assert list(folder.iterdir()) == [archive]


def test_yesterday_and_same_minute(project, monkeypatch):
    _, folder = project

    class Clock(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 11, 12, 30)

    monkeypatch.setattr(backup, "datetime", Clock)
    first = backup.backup()
    second = backup.backup()
    assert first.ok and second.ok
    assert (folder / "mira-20261211-1230.zip").is_file()
    assert backup.latest().detail == str(folder / "mira-20261211-1230-1.zip")
    assert not run(route("dünkü sürümü geri getir")).ok
    yesterday = folder / "mira-20261210-1230.zip"
    (folder / "mira-20261211-1230.zip").rename(yesterday)
    assert run(route("dünkü sürümü geri getir")).detail == str(yesterday)
    assert run(route("dünkü yedeği ayrı klasöre çıkar")).ok


@pytest.mark.parametrize(("phrase", "intent"), [
    ("Mirayı yedekle", "backup_make"), ("Mira yı yedekle", "backup_make"),
    ("Hey Mira, yedekle", "backup_make"), ("yedek al", "backup_make"),
    ("projeyi yedekle", "backup_make"), ("yedeği kontrol et", "backup_verify"),
    ("dünkü sürümü geri getir", "backup_restore"),
])
def test_route(phrase, intent):
    assert route(phrase).name == intent


def test_browser_profile_and_samples_are_never_backed_up():
    from tools.backup import _allowed
    assert not _allowed("data/webview/EBWebView/Default/Cookies")
    assert not _allowed("data/ses_ornekleri/a.wav")
    assert _allowed("data/hafiza.json")
