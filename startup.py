"""Açılış kontrolü: bileşenler gerçekten sınanır; hepsi geçmeden "hazır" denmez."""
from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from itertools import cycle
from typing import Iterator

from textutil import choose_address


@dataclass
class Check:
    name: str          # sesli söylenecek ad: "mikrofon", "ses tanıma"…
    ok: bool
    detail: str = ""


def _hello(hour: int | None = None) -> str:
    h = dt.datetime.now().hour if hour is None else hour
    return "Günaydın" if 5 <= h < 12 else "İyi öğlenler" if 12 <= h < 17 else "İyi akşamlar" if 17 <= h < 23 else "İyi geceler"


def welcome(address: str, hour: int | None = None) -> str:
    return f"{_hello(hour)} {address}." if address else f"{_hello(hour)}."


def voice_welcomes(address: str, alternate_address: str = "") -> Iterator[str]:
    """Uyanınca söylenen kısa cevap: her seferinde farklı, art arda aynısı gelmez."""
    phrases = [
        "Evet?", "Buyurun, {address}.", "Dinliyorum.", "Evet, {address}?",
        "Buradayım.", "Sizi dinliyorum.", "Buyurun?", "Nasıl yardımcı olayım?",
        "Hazırım.", "Ne yapalım?",
    ]
    random.shuffle(phrases)
    for phrase in cycle(phrases):
        chosen = choose_address(address, alternate_address)
        yield phrase.format(address=chosen) if chosen else phrase.replace(", {address}", "")


def more_questions(address: str, alternate_address: str = "") -> Iterator[str]:
    """Görev bittikten sonra: kısa, her seferinde biraz farklı."""
    phrases = ["Başka bir isteğiniz var mı?", "Başka bir şey ister misiniz {address}?", "Başka?",
               "Başka yapabileceğim bir şey var mı?"]
    random.shuffle(phrases)
    for phrase in cycle(phrases):
        yield phrase.format(address=choose_address(address, alternate_address))
