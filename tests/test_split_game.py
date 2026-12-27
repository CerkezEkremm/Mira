"""Oyuna geçiş cümleleri ve birleşik cümlelerde fiil ödünç alma."""
import pytest

from commands import route, split_commands


@pytest.mark.parametrize("text", ["Oyunu geçireceğim. Her şeyi kapat.", "Oyuna geçeceğim, her şeyi kapat",
                                  "oyuna gireceğim", "Oyunu geçireceğim."])
def test_game_prep(text):
    assert route(text).name == "game_prep" and split_commands(text) == []


def test_own_statement_does_not_borrow_verb():
    assert "Yarın erken kalkacağım kapat" not in split_commands("Yarın erken kalkacağım, Chrome'u kapat")


def test_borrowing_still_works():
    assert split_commands("Chrome ve Spotify'ı aç") == ["Chrome aç", "Spotify'ı aç"]
