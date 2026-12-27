"""Kur / kaldır / onar / sürümü koru: önce kapsam ve onay; WinGet taklit edilir (gerçek kurulum yok)."""
import threading

import assistant as asst
from commands import route
from tools import Result, updates
from tools.jobs import Jobs
from test_update_flow import FakeTimers

VLC = {"name": "VLC media player", "id": "VideoLAN.VLC", "version": "3.0.24", "source": "winget", "pinned": False}
SEARCH = """Name              Id                 Version    Match        Source
-----------------------------------------------------------------------
VLC media player  VideoLAN.VLC       3.0.24     Moniker: vlc winget
pympress          Cimbali.pympress   1.8.6      Tag: vlc     winget
"""


def make(monkeypatch, tmp_path):
    done, ran = threading.Event(), []
    for fn in ("install", "uninstall", "repair"):
        monkeypatch.setattr(updates, fn, lambda item, fn=fn: (ran.append((fn, item["id"])),
                                                              Result(True, f"{item['name']} tamam."))[1])
    monkeypatch.setattr(updates, "running", lambda item: [])
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    a.jobs = Jobs(tmp_path / "isler.json")
    a.notify = lambda s: done.set()
    return a, said, ran, done


def test_search_table_with_match_column():
    items, _ = updates._parse(SEARCH)
    assert items[0]["id"] == "VideoLAN.VLC" and items[0]["version"] == "3.0.24"


def test_install_plan_picks_exact(monkeypatch):
    monkeypatch.setattr(updates, "_list", lambda *a: ([], 0) if a[0] == "list" else updates._parse(SEARCH))
    res, item = updates.install_plan("vlcyi")
    assert item["id"] == "VideoLAN.VLC"


def test_install_plan_already_installed(monkeypatch):
    monkeypatch.setattr(updates, "_list", lambda *a: ([VLC], 0))
    res, item = updates.install_plan("vlc")
    assert item is None and "zaten kurulu" in res.say


def test_install_needs_yes(monkeypatch, tmp_path):
    a, said, ran, done = make(monkeypatch, tmp_path)
    monkeypatch.setattr(updates, "install_plan", lambda name: (Result(True, ""), VLC))
    r = a.handle("VLC kur")
    assert r.follow_up and "resmî WinGet" in said[-1] and "evet" in said[-1] and ran == []
    a.handle("hayır")
    assert ran == [] and "vazgeçtim" in said[-1]
    a.handle("VLC kur")
    a.handle("evet")
    assert done.wait(2) and ran == [("install", "VideoLAN.VLC")]


def test_uninstall_says_scope(monkeypatch, tmp_path):
    a, said, ran, done = make(monkeypatch, tmp_path)
    monkeypatch.setattr(updates, "installed_item", lambda name: (Result(True, ""), VLC))
    monkeypatch.setattr(updates, "running", lambda item: ["vlc"])
    a.handle("VLC uygulamasını kaldır")
    assert "kaldıracağım" in said[-1] and "şu an açık" in said[-1]
    a.handle("evet")
    assert done.wait(2) and ran == [("uninstall", "VideoLAN.VLC")]


def test_pin_uses_last_app(monkeypatch, tmp_path):
    a, said, ran, done = make(monkeypatch, tmp_path)
    pinned = []
    monkeypatch.setattr(updates, "installed_item", lambda name: (Result(True, ""), dict(VLC, name=name)))
    monkeypatch.setattr(updates, "pin", lambda item, on: (pinned.append((item["name"], on)), Result(True, "ok"))[1])
    monkeypatch.setattr(updates, "plan", lambda name: (Result(True, "vlc için bekleyen güncelleme yok."), None))
    a.handle("VLC'yi güncelle")
    a.handle("Bu sürümü koru")
    assert pinned == [("vlc", True)]


def test_routes():
    assert route("Güncellemeleri kur").name == "update_all"
    assert route("Alarm kur").name == "alarm_set"
    assert route("Teams'i onar").name == "app_repair"
