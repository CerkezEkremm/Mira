"""Türkçe metin yardımcıları: küçük harf, eşleme anahtarı, sayı ↔ yazı."""
from __future__ import annotations

import random
import re

_UP = str.maketrans({"I": "ı", "İ": "i"})
_BIR = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_ON = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
_VAL = {w: i for i, w in enumerate(_BIR) if w} | {w: 10 * i for i, w in enumerate(_ON) if w}


def tr_lower(s: str) -> str:
    return s.translate(_UP).lower()


def choose_address(primary: str, alternate: str = "") -> str:
    return alternate if alternate and random.randrange(3) == 0 else primary


def fold(s: str) -> str:
    """Eşleme anahtarı: küçük harf, kesme/noktalama yok, tek boşluk. "Not Defteri'ni" → "not defterini"."""
    s = tr_lower(s)
    s = re.sub(r"['’`]", "", s)
    s = re.sub(r"[^\w\s%]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def sayi_yazi(n: int) -> list[str]:
    """0–999999 arası sayıyı Türkçe kelimelere çevirir."""
    if n == 0:
        return ["sıfır"]
    out: list[str] = []
    bin_, n = divmod(n, 1000)
    if bin_:
        if bin_ > 1:
            out += sayi_yazi(bin_)
        out.append("bin")
    yuz, n = divmod(n, 100)
    if yuz:
        if yuz > 1:
            out.append(_BIR[yuz])
        out.append("yüz")
    on, bir = divmod(n, 10)
    if on:
        out.append(_ON[on])
    if bir:
        out.append(_BIR[bir])
    return out


# sayı kelimesinden sonra gelebilecek ekler ("otuza", "beşe", "yetmişte", "kırktan")
_SUFFIX = {"", "a", "e", "ya", "ye", "ı", "i", "u", "ü", "yı", "yi", "yu", "yü", "da", "de", "ta", "te",
           "dan", "den", "tan", "ten", "ar", "er", "şar", "şer"}
_WORDS = sorted(_VAL | {"yüz": 100, "bin": 1000}, key=len, reverse=True)


def _num_word(w: str) -> int | None:
    if w == "yüzde":                      # "yüzde otuz": yüzde işareti, sayı değil
        return None
    for k in _WORDS:
        if w.startswith(k) and w[len(k):] in _SUFFIX:
            return {**_VAL, "yüz": 100, "bin": 1000}[k]
    return None


def find_number(s: str) -> int | None:
    """Metindeki ilk sayıyı bul: "45", "%45", "kırk beş", "yüz" → int. "biraz", "yüzde" sayı sayılmaz."""
    m = re.search(r"\d+", s)
    if m:
        return int(m.group())
    total, cur, seen = 0, 0, False
    for w in fold(s).split():
        v = _num_word(w)
        if v == 100:
            cur = (cur or 1) * 100
        elif v == 1000:
            total, cur = total + (cur or 1) * 1000, 0
        elif v is not None:
            cur += v
        elif seen:
            break
        seen = seen or v is not None
    return total + cur if seen else None
