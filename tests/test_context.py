"""Bağlam: "onu kapat", "Excel değil Word", "bir daha", işlem geçmişi (gerçek uygulama açılmaz)."""
import time

import pytest

import assistant as asst
from commands import Intent
from context import Done, History, _harmonize, correction, rewrite
from tools import Result


def test_pronoun_uses_last_target():
    h = History()
    h.add(Done(time.time(), "chrome'u aç", "app_open", {"name": "chrome"}))
    it, q = rewrite("onu kapat", Intent("app_close", {"name": "onu"}), h)
    assert q is None and it == Intent("app_close", {"name": "chrome"})
    it, q = rewrite("bunu küçült", Intent("window", {"action": "minimize", "name": "bunu"}), h)
    assert it.args["name"] == "chrome"


def test_pronoun_without_history_asks():
    it, q = rewrite("onu kapat", Intent("app_close", {"name": "onu"}), History())
    assert q and "Hangisini" in q


def test_again_and_reopen():
    h = History()
    h.add(Done(time.time(), "spotify'ı kapat", "app_close", {"name": "spotify"}))
    assert rewrite("tekrar aç", Intent("chat"), h)[0] == Intent("app_open", {"name": "spotify"})
    assert rewrite("bir daha yap", Intent("chat"), h)[0] == Intent("app_close", {"name": "spotify"})


def test_history_question_and_summary():
    h = History()
    assert rewrite("en son ne yaptın", Intent("chat"), h)[0].name == "history"
    assert "henüz" in h.summary()
    h.add(Done(time.time(), "chrome'u aç", "app_open", {"name": "chrome"}))
    h.add(Done(time.time(), "nasılsın", "chat"))                      # sohbet geçmişe girmez
    assert len(h.items) == 1 and "chrome açtım" in h.summary()


@pytest.mark.parametrize("word,suffix,out", [("dokuz buçuk", "da", "ta"), ("word", "u", "u"), ("word", "ü", "u"),
                                             ("on", "da", "da"), ("excel", "i", "i")])
def test_harmonize(word, suffix, out):
    assert _harmonize(word, suffix) == out


def test_correction_rewrites_previous_text():
    h = History()
    h.add(Done(time.time(), "Excel'i aç", "app_open", {"name": "excel"}))
    d, new = correction("Excel değil Word", h)
    assert d.intent == "app_open" and new == "wordu aç"
    h.add(Done(time.time(), "saat dokuzda alarm kur", "alarm_set", {}))
    assert correction("dokuz değil dokuz buçuk", h)[1] == "saat dokuz buçukta alarm kur"
    assert correction("bu değil şu", History()) is None


class FakeTimers:
    def __init__(self):
        self.items = []

    def add(self, kind, at, label=""):
        item = {"id": len(self.items) + 1, "kind": kind, "at": at, "label": label}
        self.items.append(item)
        return item

    def remove(self, item_id):
        self.items = [i for i in self.items if i["id"] != item_id]
        return True


def make():
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    return a, said


def test_alarm_correction_replaces_alarm():
    a, said = make()
    a.handle("Saat dokuzda alarm kur")
    a.handle("dokuz değil dokuz buçuk")
    assert len(a.timers.items) == 1
    assert time.strftime("%M", time.localtime(a.timers.items[0]["at"])) == "30"


def test_app_correction_closes_wrong_and_opens_right(monkeypatch):
    calls = []
    from tools import apps
    monkeypatch.setattr(apps, "open_app", lambda n: (calls.append(("aç", n)), Result(True, f"{n} açıldı."))[1])
    monkeypatch.setattr(apps, "close_app", lambda n: (calls.append(("kapat", n)), Result(True, "kapandı"))[1])
    a, said = make()
    a.handle("Excel'i aç")
    r = a.handle("Excel değil Word")
    assert calls[1][0] == "kapat" and calls[1][1].startswith("excel") and calls[2][0] == "aç" and "word" in calls[2][1]
    assert r.ok and said[-2] == "Öncekini kapattım."
    a.handle("onu kapat")
    assert calls[-1][0] == "kapat" and "word" in calls[-1][1]


def test_file_followups(tmp_path):
    a, b = tmp_path / "rapor_1.docx", tmp_path / "rapor_2.docx"
    h = History()
    h.add(Done(time.time(), "rapor dosyasını bul", "file_find", {"paths": [str(a), str(b)]}))
    assert rewrite("evet", Intent("chat"), h)[0] == Intent("file_open", {"path": str(a)})
    assert rewrite("ikincisini aç", Intent("chat"), h)[0] == Intent("file_open", {"path": str(b)})
    assert rewrite("konumunu göster", Intent("chat"), h)[0] == Intent("file_reveal", {"path": str(a)})
    assert rewrite("diğerlerini söyle", Intent("chat"), h)[0].name == "file_list"
    assert rewrite("hava nasıl", Intent("weather"), h)[0].name == "weather"


def test_file_search_scan_fallback(tmp_path, monkeypatch):
    from tools import apps, files
    (tmp_path / "Mira_Raporu.docx").write_text("x")
    (tmp_path / "foto.png").write_text("x")
    monkeypatch.setattr(apps, "_known_folder", lambda sub: tmp_path)
    assert files._scan(files.Query("raporunu"), 5) == [tmp_path / "Mira_Raporu.docx"]
    assert files._scan(files.Query(kind="resim"), 5) == [tmp_path / "foto.png"]
    r = files.describe([tmp_path / "Mira_Raporu.docx"])
    assert r.ok and "Mira Raporu" in r.say and "bugün" in r.say


def test_ordinal_picks_named_app():
    import time as _t
    from commands import Intent, route
    from context import Done, History, rewrite
    h = History(None)
    h.add(Done(_t.time(), "chrome'u aç", "app_open", {"name": "chromeu"}, True))
    h.add(Done(_t.time(), "word'ü aç", "app_open", {"name": "wordü"}, True))
    it, q = rewrite("İkincisini kapat", route("İkincisini kapat"), h)
    assert q is None and it.name == "app_close" and it.args["name"] == "wordü"
    it, q = rewrite("ilkini büyüt", route("ilkini büyüt"), h)
    assert q is None and "chrome" in str(it.args)
    it, q = rewrite("üçüncüsünü kapat", route("üçüncüsünü kapat"), h)
    assert q


def test_previous_song_route():
    from commands import route
    assert route("Az önceki şarkıyı tekrar aç").name == "music_previous"
    assert route("önceki şarkıyı çal").name == "media_prev"          # çalardaki önceki parça düğmesi
