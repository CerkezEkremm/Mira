"""Kabul testi: "Güncellemeleri kontrol et. Chrome'u şimdi güncelle, VS Code'u akşama bırak. Oyunları ve ekran kartı
sürücüsünü dahil etme. Bitince hangi sürüme geçtiğini söyle." (WinGet taklit edilir, gerçek kurulum yok)."""
import threading
import time

import assistant as asst
from tools import Result, updates
from tools.jobs import Jobs

CHROME = {"name": "Google Chrome", "id": "Google.Chrome", "version": "158", "available": "159", "source": "winget",
          "pinned": False}
WARFRAME = {"name": "Warframe", "id": "DigitalExtremes.Warframe", "version": "1", "available": "2",
            "source": "winget", "pinned": False}


class FakeTimers:
    def __init__(self):
        self.items = []

    def add(self, kind, at, label="", repeat=""):
        item = {"id": len(self.items) + 1, "kind": kind, "at": at, "label": label, "repeat": repeat}
        self.items.append(item)
        return item

    def remove(self, item_id):
        self.items = [i for i in self.items if i["id"] != item_id]


def make(monkeypatch, tmp_path, running=()):
    done, upgraded = threading.Event(), []
    monkeypatch.setattr(updates, "check", lambda: Result(True, "2 uygulamanın güncellemesi var."))
    monkeypatch.setattr(updates, "plan", lambda name: (Result(True, ""), CHROME if "chrome" in name else WARFRAME))
    monkeypatch.setattr(updates, "running", lambda item: list(running))

    def upgrade(item):
        upgraded.append(item["id"])
        return Result(True, f"{item['name']} {item['version']} sürümünden {item['available']} sürümüne güncellendi.")
    monkeypatch.setattr(updates, "upgrade", upgrade)
    said, notes = [], []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    a.jobs = Jobs(tmp_path / "isler.json")
    a.notify = lambda s: (notes.append(s), done.set())
    return a, said, notes, upgraded, done


def test_acceptance_sentence(monkeypatch, tmp_path):
    a, said, notes, upgraded, done = make(monkeypatch, tmp_path)
    r = a.handle("Güncellemeleri kontrol et. Chrome'u şimdi güncelle, VS Code'u akşama bırak. Oyunları ve ekran "
                 "kartı sürücüsünü dahil etme. Bitince hangi sürüme geçtiğini söyle.")
    assert r.ok
    assert done.wait(2) and upgraded == ["Google.Chrome"]
    assert notes == ["Google Chrome 158 sürümünden 159 sürümüne güncellendi."]
    task = a.timers.items[0]
    assert task["kind"] == "task" and "güncelle" in task["label"] and "vs code" in task["label"]
    assert time.localtime(task["at"]).tm_hour == 20
    assert a.excluded == {"oyun", "sürücü"}
    assert any("dokunmuyorum" in s for s in said) and any("sürüme geçtiğini söyleyeceğim" in s for s in said)
    assert "bitti" in a.jobs.items[0]["status"]


def test_excluded_group_is_not_updated(monkeypatch, tmp_path):
    a, said, notes, upgraded, done = make(monkeypatch, tmp_path)
    a.handle("Oyunlara dokunma")
    r = a.handle("Warframe'i güncelle")
    assert not r.ok and upgraded == [] and "güncellemiyorum" in said[-1]


def test_open_app_asks_now_or_later(monkeypatch, tmp_path):
    a, said, notes, upgraded, done = make(monkeypatch, tmp_path, running=["chrome"])
    r = a.handle("Chrome'u güncelle")
    assert r.follow_up and "Şimdi mi" in said[-1] and upgraded == []
    a.handle("akşama bırak")
    assert a.timers.items and a.timers.items[0]["kind"] == "task" and upgraded == []
    a.handle("Chrome'u güncelle")
    a.handle("şimdi")
    assert done.wait(2) and upgraded == ["Google.Chrome"]


def test_jobs_survive_restart(tmp_path):
    j = Jobs(tmp_path / "isler.json")
    j.add("Google.Chrome", "Google Chrome", "158", "159")
    j.set("Google.Chrome", "kuruluyor")
    j2 = Jobs(tmp_path / "isler.json")                    # Mira yarıda kapandı
    assert j2.items[0]["status"] == "yarıda kaldı" and "yarıda kaldı" in j2.say() or "kapandığında" in j2.say()


def test_multi_command_waits_for_answer_then_continues(monkeypatch, tmp_path):
    a, said, notes, upgraded, done = make(monkeypatch, tmp_path, running=["chrome"])
    r = a.handle("Chrome'u güncelle ve güncellemeleri kontrol et")
    assert r.follow_up and "Şimdi mi" in said[0] and "sırada: güncellemeleri kontrol et" in said[-1]
    r = a.handle("şimdi")
    assert done.wait(2) and upgraded == ["Google.Chrome"]
    assert any("2 uygulamanın güncellemesi var" in s for s in said[-2:])
