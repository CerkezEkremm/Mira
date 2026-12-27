"""Türkçe metin normalizasyonu ve WER (harici bağımlılık yok)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from textutil import sayi_yazi, tr_lower  # noqa: E402,F401

def normalize(s: str) -> list[str]:
    s = tr_lower(s)
    s = re.sub(r"%\s*(\d+)", r"yüzde \1", s)
    s = re.sub(r"(\d)\s*x\s*(\d)", r"\1 çarpı \2", s)   # 125x4 → 125 çarpı 4
    s = re.sub(r"\bgb\b", "gigabayt", s)
    s = re.sub(r"['’`\-]", "", s)               # Defteri'ni → defterini, wi-fi → wifi
    s = re.sub(r"[^\w\s]", " ", s)

    def num(m: re.Match) -> str:
        w = sayi_yazi(int(m.group(1)))
        w[-1] += m.group(2)                     # 50ye → elliye
        return " ".join(w)

    s = re.sub(r"(\d+)([^\W\d_]*)", num, s)
    return s.split()


def edit_distance(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]
