"""Oyun modu: oyun tanıma (gerçek pencere/süreç yok)."""
import pytest

from tools.gamewatch import is_game


@pytest.mark.parametrize("exe,game", [
    (r"C:\Program Files (x86)\Steam\steamapps\common\Warframe\Warframe.x64.exe", True),
    (r"C:\Program Files\Epic Games\Fortnite\FortniteClient-Win64-Shipping.exe", True),
    (r"C:\Riot Games\VALORANT\live\VALORANT.exe", True),
    (r"C:\Program Files (x86)\Steam\steam.exe", False),
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", False),
    (r"D:\Oyunlar\Minecraft\minecraft.exe", False),
])
def test_is_game(exe, game):
    assert is_game(exe) == game


def test_extra_list():
    assert is_game(r"D:\Oyunlar\Minecraft\minecraft.exe", ("D:\\Oyunlar",))
