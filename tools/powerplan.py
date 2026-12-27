"""Kontrol Merkezi olmayan bilgisayarlar için performans modu: Windows güç planları (powercfg)."""
from __future__ import annotations

import re
import subprocess

from tools import Result
from textutil import fold

BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
HIGH = "8c5dfac2-66e7-4413-a5e8-fd8a28d8f1d1"
ULTIMATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"
NAMES = {"ofis": "Ofis modu", "dengeli": "Dengeli mod", "turbo": "Turbo mod"}
_TURBO_WORDS = ("nihai", "ultimate", "yuksek performans", "yüksek performans", "high performance")
_SAVER_WORDS = ("guc tasarrufu", "güç tasarrufu", "power saver")


def _powercfg(*args: str) -> str:
    r = subprocess.run(["powercfg", *args], capture_output=True, text=True, encoding="utf-8", errors="ignore",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10)
    return r.stdout


def plans() -> list[tuple[str, str, bool]]:
    """(guid, ad, etkin mi)"""
    return [(g.lower(), n, star == "*") for g, n, star in
            re.findall(r"([0-9a-fA-F-]{36})\s+\(([^)]*)\)\s*(\*?)", _powercfg("/list"))]


def _pick(key: str, available: list[tuple[str, str, bool]]) -> tuple[str, str] | None:
    for guid, name, _ in available:
        n = fold(name)
        if key == "dengeli" and guid == BALANCED:
            return guid, name
        if key == "turbo" and (guid in (ULTIMATE, HIGH) or any(w in n for w in _TURBO_WORDS)):
            return guid, name
        if key == "ofis" and (guid == SAVER or any(w in n for w in _SAVER_WORDS)):
            return guid, name
    return None


def current() -> str | None:
    active = next(((g, n) for g, n, on in plans() if on), None)
    if not active:
        return None
    for key in ("turbo", "ofis", "dengeli"):
        if _pick(key, [(active[0], active[1], True)]):
            return key
    return None


def status() -> Result:
    active = next((n for _, n, on in plans() if on), None)
    if active is None:
        return Result(False, "Güç planını okuyamadım.")
    key = current()
    return Result(True, f"Şu an {NAMES[key] if key else active + ' güç planı'} açık.")


def set_mode(key: str) -> Result:
    if key not in NAMES:
        return Result(False, "Bu bilgisayarda yalnız Ofis, Dengeli ve Turbo mod var.")
    available = plans()
    hit = _pick(key, available)
    if hit is None:
        return Result(False, f"Bu bilgisayarda {NAMES[key]} için bir güç planı yok.")
    if any(g == hit[0] and on for g, _, on in available):
        return Result(True, f"{NAMES[key]} zaten açık.")
    _powercfg("/setactive", hit[0])
    if any(g == hit[0] and on for g, _, on in plans()):
        return Result(True, f"{NAMES[key]} açıldı ({hit[1]} güç planı).")
    return Result(False, f"{NAMES[key]} açılamadı.")
