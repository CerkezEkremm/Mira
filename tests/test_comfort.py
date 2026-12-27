"""Ses rahatlığı: "bir dakika" ile susma, kısayol ayrıştırma."""
import pytest

from commands import route
from tools.hotkey import parse


@pytest.mark.parametrize("text", ["Bir dakika.", "bir saniye", "dur bir dakika", "Bekle bir saniye", "Bir dakika dur"])
def test_hold_phrases_stop(text):
    assert route(text).name == "stop"


@pytest.mark.parametrize("text", ["Bir dakika sonra hatırlat", "bir dakikalık zamanlayıcı kur"])
def test_hold_words_inside_commands_do_not_stop(text):
    assert route(text).name != "stop"


def test_hotkey_parse():
    assert parse("ctrl+alt+m") == (0x2 | 0x1 | 0x4000, ord("M"))
    assert parse("win+shift+space")[1] == 0x20
    assert parse("ctrl+f9")[1] == 0x78
    with pytest.raises(ValueError):
        parse("hyper+m")
