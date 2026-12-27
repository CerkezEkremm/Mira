"""Uzun arka plan işleri: sıra, ilerleme, beklet/devam, durdur, yeniden başlatmada kaldığı yerden sürme.
Yalnız geçici klasörde gerçek kopyalama ve küçük bir sentetik video dönüştürme yapılır."""
import threading
import time
from pathlib import Path

import av
import numpy as np
import pytest

import assistant as asst
import commands
from tools import tasks
from tools.tasks import Queue
from test_update_flow import FakeTimers


def wait(cond, s=10):
    end = time.time() + s
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def make_video(path: Path, frames: int = 60) -> Path:
    with av.open(str(path), "w") as o:
        v = o.add_stream("mpeg4", rate=30)
        v.width, v.height, v.pix_fmt = 160, 120, "yuv420p"
        for i in range(frames):
            img = np.full((120, 160, 3), i * 3 % 255, np.uint8)
            for p in v.encode(av.VideoFrame.from_ndarray(img, format="rgb24")):
                o.mux(p)
        for p in v.encode():
            o.mux(p)
    return path


@pytest.fixture
def q(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "backup_root", lambda: tmp_path / "yedek")
    notes, recorded = [], []
    queue = Queue(tmp_path / "isler.json", notes.append, record=lambda w, n: recorded.append(w))
    queue.notes, queue.recorded = notes, recorded
    return queue


def tree(root: Path, n: int = 5) -> Path:
    for k in range(n):
        p = root / ("alt" if k % 2 else "") / f"dosya{k}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x" * (1000 + k))
    return root


def test_routes():
    r = commands.route
    assert r("Bu klasörü yedekle") == commands.Intent("task_backup", {"folder": ""})
    assert r("üç videoyu dönüştür").args == {"folder": "", "n": 3}
    assert r("indirilenlerdeki videoları mp4e dönüştür").args == {"folder": "indirilenler", "n": None}
    assert r("oyuna giriyorum, ağır işleri beklet") == commands.Intent("tasks_pause", {"game": True})
    assert r("işlere devam et").name == "tasks_resume"
    assert r("her şeyi durdur").name == "tasks_stop"
    assert r("yedekleme ne kadar kaldı").name == "jobs_status"
    assert r("İşler bitince bana haber ver").name == "report_ack"
    assert commands.split_commands("Bu klasörü yedekle, sonra üç videoyu dönüştür. İşler bitince bana haber ver.") \
        == ["Bu klasörü yedekle", "üç videoyu dönüştür", "İşler bitince bana haber ver"]


def test_backup_then_convert_in_order(q, tmp_path):
    src = tree(tmp_path / "Proje")
    vid = make_video(tmp_path / "klip.mkv")
    q.add_backup(src)
    q.add_convert([vid])
    assert wait(lambda: not q.pending())
    assert (tmp_path / "yedek" / "Proje" / "alt" / "dosya1.txt").read_text() == "x" * 1001
    out = tmp_path / "klip (Mira).mp4"
    with av.open(str(out)) as c:
        assert c.streams.video[0].codec_context.name == "h264" and c.streams.video[0].frames == 60
    assert vid.exists()                                          # asıl video duruyor
    assert "yedeği bitti; 5 dosya" in q.notes[0] and q.notes[1].endswith("Bütün işler bitti.")
    assert len(q.recorded) == 2


def test_resume_after_restart_skips_finished(q, tmp_path, monkeypatch):
    v1, v2 = make_video(tmp_path / "a.mkv", 30), make_video(tmp_path / "b.mkv", 30)
    (tmp_path / "a (Mira).mp4").write_bytes(b"onceden bitti")
    j = {"id": 1, "kind": "convert", "label": "2 video dönüştürme", "status": "çalışıyor", "done": 1, "total": 2,
         "unit": "video", "note": "", "at": time.time(), "started": 0.0,
         "args": {"files": [str(v1), str(v2)], "done_files": [str(v1)]}}
    import json
    (tmp_path / "isler.json").write_text(json.dumps([j]), encoding="utf-8")
    done = []
    monkeypatch.setattr(tasks, "convert", lambda s, o, **k: (done.append(s.name), o.write_bytes(b"yeni")))
    q2 = Queue(tmp_path / "isler.json", lambda s: None)
    assert q2.items[0]["status"] == "bekliyor" and q2.start()
    assert wait(lambda: not q2.pending())
    assert done == ["b.mkv"]                                     # biten video yeniden işlenmedi


def test_pause_for_game_and_resume(q, tmp_path, monkeypatch):
    gate_seen = threading.Event()
    real_gate = q._gate

    def slow(src, out, gate, progress):
        for _ in range(50):
            gate()
            gate_seen.set()
            time.sleep(0.01)
        out.write_bytes(b"ok")
    monkeypatch.setattr(tasks, "convert", slow)
    q.add_convert([make_video(tmp_path / "c.mkv", 10)])
    assert gate_seen.wait(2)
    say = q.pause("oyun")
    assert "o anki karede bekliyor" in say
    done_before = q.items[0]["status"]
    time.sleep(0.3)
    assert q.pending() and done_before == "çalışıyor"
    assert "durum" not in q.status() and "(bekletiliyor)" in q.status()
    assert q.resume("kullanıcı") == ""                           # oyun için bekletildi: yalnız oyun bitince
    assert q.resume("oyun").startswith("Bekleyen 1 işe devam")
    assert wait(lambda: not q.pending())
    assert real_gate is not None


def test_stop_all_says_what_happens(q, tmp_path, monkeypatch):
    started = threading.Event()

    def slow(src, out, gate, progress):
        started.set()
        while True:
            gate()
            time.sleep(0.01)
    monkeypatch.setattr(tasks, "convert", slow)
    q.add_convert([make_video(tmp_path / "d.mkv", 10)])
    q.add_backup(tree(tmp_path / "Yedeklenecek", 2))
    assert started.wait(2)
    say = q.stop_all()
    assert "hemen durdu" in say and "sıradaki 1 iş iptal edildi" in say
    assert wait(lambda: not q.pending())
    assert [j["status"] for j in q.items] == ["durduruldu", "durduruldu"]
    assert not (tmp_path / "yedek" / "Yedeklenecek").exists()


def test_stopped_conversion_leaves_no_half_file(tmp_path):
    vid = make_video(tmp_path / "e.mkv", 90)
    calls = {"n": 0}

    def gate():
        calls["n"] += 1
        if calls["n"] == 2:
            raise tasks.Stopped
    with pytest.raises(tasks.Stopped):
        tasks.convert(vid, tmp_path / "e (Mira).mp4", gate=gate, codec="libx264")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["e.mkv"]


def test_assistant_flow(q, tmp_path, monkeypatch):
    from tools import apps
    vids = tmp_path / "Videolar"
    vids.mkdir()
    for k in range(4):
        make_video(vids / f"v{k}.mkv", 10)
        time.sleep(0.02)
    monkeypatch.setattr(apps, "_known_folder", lambda key: vids if key == "Videos" else tmp_path / key)
    monkeypatch.setattr(tasks, "explorer_folder", lambda: tree(tmp_path / "Acik", 3))
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    a.tasks = q
    a.handle("Bu klasörü yedekle, sonra üç videoyu dönüştür. İşler bitince bana haber ver.")
    assert any("Acik klasörünü" in s for s in said)
    assert any(s.startswith("3 videoyu MP4'e dönüştürüyorum: v3.mkv, v2.mkv, v1.mkv") for s in said)
    assert said[-1] in ("Tamam, işler bitince haber vereceğim.", "Tamam, bitince hangi sürüme geçtiğini söyleyeceğim.")
    assert wait(lambda: not q.pending(), 20)
    assert (vids / "v3 (Mira).mp4").exists() and not (vids / "v0 (Mira).mp4").exists()
    r = a.handle("arka planda ne yapıyorsun")
    assert "dönüştürülmesi bitti" in r.spoken
