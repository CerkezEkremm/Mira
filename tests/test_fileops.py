from pathlib import Path
from time import time

import pytest

import config
from assistant import Assistant
from commands import route
from context import Done
from tools import apps, fileops


@pytest.fixture
def folders(tmp_path, monkeypatch):
    paths = {key: tmp_path / key for key in apps.FOLDERS.values()}
    for path in paths.values():
        path.mkdir()
    monkeypatch.setattr(apps, "_known_folder", paths.__getitem__)
    monkeypatch.setattr(config, "resolve", lambda path: tmp_path / path)
    return paths


def test_bulk_confirmation_collision_and_undo(folders):
    source, dest = folders["Downloads"], folders["Documents"]
    (source / "Rapor.pdf").write_bytes(b"rapor")
    (source / "Ek.pdf").write_bytes(b"ek")
    (dest / "Rapor.pdf").write_bytes(b"eski")
    a = Assistant(None, " ".join)
    command = "İndirilenlerdeki PDF'leri Belgeler'e taşı"
    reply = a.handle(command)
    assert reply.follow_up and "2 PDF" in reply.spoken and "Rapor (2).pdf" in reply.spoken
    assert a.handle("hayır").intent == "file_move"
    assert len(list(source.iterdir())) == 2
    assert a.handle(command).follow_up
    assert a.handle("evet").ok
    assert not list(source.iterdir())
    assert (dest / "Rapor.pdf").read_bytes() == b"eski"
    assert (dest / "Rapor (2).pdf").read_bytes() == b"rapor"
    assert a.handle("taşımayı geri al").ok
    assert (source / "Rapor.pdf").read_bytes() == b"rapor"
    assert not (dest / "Rapor (2).pdf").exists()
    assert not a.handle("dosya işlemini geri al").ok


def test_context_uses_opened_file_and_preserves_name(folders):
    first = folders["Downloads"] / "İlk.pdf"
    second = folders["Downloads"] / "İkinci.pdf"
    for path in (first, second):
        path.write_bytes(b"pdf")
    a = Assistant(None, " ".join)
    a.history.add(Done(time(), "", "file_find", {"paths": [str(first), str(second)]}))
    a.history.add(Done(time(), "", "file_open", {"path": str(second)}))
    assert a.handle("Bu dosyayı Masaüstüne kopyala").ok
    assert (folders["Desktop"] / second.name).exists()
    assert a.handle('Adını "Yıllık Rapor" yap').ok
    renamed = second.with_name("Yıllık Rapor.pdf")
    assert renamed.exists() and not second.exists() and first.exists()
    renamed.write_text("değişti", encoding="utf-8")
    assert "değişmiş" in a.handle("dosya işlemini geri al").spoken


def test_trash_exact_name_and_always_confirmation(folders, monkeypatch):
    original = folders["Downloads"] / "Rapor 1.pdf"
    recycled = folders["Pictures"] / "recycled.pdf"
    original.write_bytes(b"pdf")
    monkeypatch.setattr(fileops, "_trash", lambda path: path.rename(recycled))
    monkeypatch.setattr(fileops, "_restore", lambda old, new: new.rename(old))
    a = Assistant(None, " ".join)
    command = 'İndirilenlerdeki "Rapor 1.pdf" sil'
    reply = a.handle(command)
    assert reply.follow_up and "1 dosya" in reply.spoken and original.name in reply.spoken
    assert original.exists()
    assert a.handle("evet").ok and recycled.exists()
    assert a.handle("dosya işlemini geri al").ok and original.exists()
    assert route("Rapor 1.pdf kalıcı olarak sil").name == "dangerous"


def test_pending_plan_rejects_changed_file(folders):
    source = folders["Downloads"]
    for name in ("a.pdf", "b.pdf"):
        (source / name).write_bytes(b"pdf")
    a = Assistant(None, " ".join)
    assert a.handle("İndirilenlerdeki PDFleri Belgeler'e taşı").follow_up
    (source / "a.pdf").write_bytes(b"yeni pdf")
    assert not a.handle("evet").ok
    assert not list(folders["Documents"].iterdir())


def test_dupes_checks_hash_without_removing_files(folders):
    paths = [folders["Downloads"] / "a.txt", folders["Documents"] / "b.txt", folders["Documents"] / "c.txt"]
    for path, data in zip(paths, (b"12", b"12", b"34")):
        path.write_bytes(data)
    reply = Assistant(None, " ".join).handle("Kopya dosyaları bul")
    assert reply.ok and "1 özdeş" in reply.spoken
    assert list(map(Path, reply.detail.splitlines())) == paths[:2]
    assert all(path.exists() for path in paths)
