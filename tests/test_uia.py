"""Ekran denetimleri: söz → niyet, düğme adı eşleme, riskli düğmeye basmama."""
import pytest

from commands import route
from tools import uia

ITEMS = [("düğme", "Kaydet"), ("düğme", "Kaydetme"), ("menü", "Ayarlar"), ("düğme", "Sil"), ("düğme", "Gönder"),
         ("düğme", "Yeni sekme"), ("metin kutusu", "Ara")]


@pytest.mark.parametrize("text,name", [("Kaydet düğmesine bas", "screen_press"), ("ayarlara tıkla", "screen_press"),
                                       ("bu pencerede hangi düğmeler var", "screen_controls"),
                                       ("imlecin altındaki ne", "screen_point"), ("bu hata ne", "screen_ask"),
                                       ("çift tıkla", "chat")])
def test_routes(text, name):
    assert route(text).name == name


@pytest.mark.parametrize("said,want", [("kaydet", ["Kaydet"]), ("ayarlara", ["Ayarlar"]), ("yeni sekmeye", ["Yeni sekme"]),
                                       ("ara", []), ("x", [])])
def test_match(said, want):
    assert uia._match(said, ITEMS) == want


@pytest.mark.parametrize("label", ["Sil", "Gönder", "Satın al", "Siparişi onayla", "Ödeme yap", "Hesaptan çıkış yap"])
def test_risky_buttons_are_left_to_user(monkeypatch, label):
    monkeypatch.setattr(uia, "target_window", lambda: 1)
    monkeypatch.setattr(uia, "window_controls", lambda h, limit=80: [("düğme", label)])
    monkeypatch.setattr(uia, "window_title", lambda h: "Deneme")
    r = uia.press(label)
    assert not r.ok and "sizin" in r.say
