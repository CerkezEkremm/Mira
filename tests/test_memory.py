"""Kalıcı hafıza: hatırla / ne biliyorsun / unut; sohbete tarih ve bilgiler eklenir."""
import datetime as dt

import pytest

from assistant import Assistant
from commands import route
from memory import Memory


@pytest.fixture
def bot(tmp_path):
    return Assistant(None, lambda s: " ".join(s), memory=Memory(tmp_path / "h.json"))


def test_remember_recall_forget(bot, tmp_path):
    bot.handle("şunu hatırla: annemin doğum günü 3 Mart")
    bot.handle("benim adım Ekrem")
    saved = Memory(tmp_path / "h.json")
    assert saved.facts == ["annemin doğum günü 3 Mart"] and saved.profile == {"name": "Ekrem"}
    said = bot.handle("hakkımda ne biliyorsun").spoken
    assert "3 Mart" in said and "Ekrem" in said
    assert bot.handle("doğum günü bilgisini unut").ok
    assert bot.memory.facts == []


@pytest.mark.parametrize("text", ["adım ne", "ben kimim", "beni tanıyor musun"])
def test_who_am_i_is_recall(text):
    assert route(text).name == "recall"


def test_reminder_is_not_memory():
    assert route("beni 5 dakika sonra hatırlat").name == "reminder_set"


def test_context_has_date_and_facts(tmp_path):
    m = Memory(tmp_path / "h.json")
    m.add("kahveyi şekersiz içer")
    c = m.context(dt.datetime(2026, 12, 10, 20, 5))
    assert "10 Aralık 2026 Perşembe" in c and "akşam" in c and "şekersiz" in c


def test_profile_in_context_and_shared_file(tmp_path):
    a, b = Memory(tmp_path / "h.json"), Memory(tmp_path / "h.json")
    a.set_profile({"name": "Ekrem", "relation": "Mira'nın geliştiricisi.", "bilinmeyen": "x"})
    c = b.context()                                      # diğer nesne dosyadan yeniden okur
    assert "adı Ekrem" in c and "geliştiricisi" in c and ".." not in c and "bilinmeyen" not in c
    b.add("kahveyi şekersiz içerim")
    assert a.snapshot()["facts"] == ["kahveyi şekersiz içerim"]
    a.remove("kahveyi şekersiz içerim")
    assert b.snapshot()["facts"] == [] and b.profile["name"] == "Ekrem"


def test_old_list_format(tmp_path):
    p = tmp_path / "h.json"
    p.write_text('["eski bilgi"]', encoding="utf-8")
    assert Memory(p).facts == ["eski bilgi"]


def test_chat_gets_context(tmp_path):
    seen = {}

    class FakeChat:
        def stream(self, text, extra=""):
            seen["extra"] = extra
            yield "Tamam."

    m = Memory(tmp_path / "h.json")
    m.set_profile({"name": "Ekrem"})
    Assistant(FakeChat(), lambda s: " ".join(s), memory=m).handle("nasılsın")
    assert "Ekrem" in seen["extra"]
