"""Klasör izleme: yeni dosya bildirimi (geçici klasörde)."""
import threading

from commands import route
from tools import folderwatch


def test_routes():
    assert route("İndirilenlere yeni PDF gelince haber ver").args == {"folder": "Downloads", "kind": "pdf"}
    assert route("Masaüstünü izle").name == "watch_add"
    assert route("İndirilenleri izlemeyi bırak").args == {"folder": "Downloads"}
    assert route("Hangi klasörleri izliyorsun").name == "watch_status"
    assert route("Son indirdiğim dosyayı aç").name == "file_find"


def test_new_file_notifies(tmp_path, monkeypatch):
    monkeypatch.setattr(folderwatch, "PATH", tmp_path / "izle.json")
    monkeypatch.setattr(folderwatch, "_folder", lambda key: tmp_path)
    folderwatch.add("Downloads", "pdf")
    got, done = [], threading.Event()
    w = folderwatch.Watcher(lambda m: (got.append(m), done.set()), every=0.05)
    (tmp_path / "eski.pdf").write_text("x")
    import time
    time.sleep(0.2)                                   # ilk bakış: var olan dosya haber verilmez … ama bu sonradan geldi
    (tmp_path / "yarim.pdf.crdownload").write_text("x")
    (tmp_path / "not.txt").write_text("x")
    (tmp_path / "rapor.pdf").write_text("x")
    assert done.wait(2)
    w._stop.set()
    assert any("rapor.pdf" in m for m in got) and not any("crdownload" in m or "not.txt" in m for m in got)
