"""Kurulu oyunlar: EA uygulaması, Epic Games ve Steam kütüphaneleri ile masaüstü kısayolları. Yalnız okur."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from tools import Result
from textutil import fold

_HELPERS = ("anticheat", "cleanup", "touchup", "crash", "unins", "setup", "redist", "launcher")
LAUNCHERS = {"ea": "eadesktop.exe", "epic": "epicgameslauncher.exe", "steam": "steam.exe"}
STORE_NAMES = {"ea": "EA", "epic": "Epic Games", "steam": "Steam", "masaüstü": "masaüstü"}


@dataclass
class Game:
    name: str
    url: str
    store: str
    exe: str | None = None


def _reg_subkeys(root, path: str):
    import winreg
    try:
        with winreg.OpenKey(root, path) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                sub = winreg.EnumKey(k, i)
                with winreg.OpenKey(k, sub) as s:
                    vals = {}
                    for j in range(winreg.QueryInfoKey(s)[1]):
                        n, v, _ = winreg.EnumValue(s, j)
                        vals[n] = v
                    yield sub, vals
    except OSError:
        return


def _main_exe(folder: Path) -> str | None:
    try:
        exes = sorted(p.name.lower() for p in folder.glob("*.exe"))
    except OSError:
        return None
    exes = [e for e in exes if not any(h in e for h in _HELPERS)]
    return exes[0] if exes else None


def ea_games(data: Path | None = None) -> list[Game]:
    import winreg
    data = data or Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "EA Desktop" / "InstallData"
    out = []
    for name, vals in _reg_subkeys(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\EA Games"):
        offer = next((p.name.split("-", 1)[1] for p in (data / name).glob("base-*")), None) if (data / name).is_dir() else None
        if not offer:
            continue
        folder = Path(vals.get("Install Dir", ""))
        out.append(Game(name, f"origin2://game/launch?offerIds={offer}", "ea",
                        _main_exe(folder) if folder.is_dir() else None))
    return out


def epic_games(manifests: Path | None = None) -> list[Game]:
    manifests = manifests or Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    out = []
    for f in sorted(manifests.glob("*.item")) if manifests.is_dir() else []:
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
            ids = f"{m['CatalogNamespace']}%3A{m['CatalogItemId']}%3A{m['AppName']}"
        except (OSError, ValueError, KeyError):
            continue
        if m.get("bIsIncompleteInstall"):
            continue
        exe = Path(m.get("LaunchExecutable") or "").name.lower() or None
        out.append(Game(m.get("DisplayName") or m["AppName"],
                        f"com.epicgames.launcher://apps/{ids}?action=launch&silent=true", "epic", exe))
    return out


def _steam_root() -> Path | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except OSError:
        return None


def steam_games(root: Path | None = None) -> list[Game]:
    root = root or _steam_root()
    if not root:
        return []
    libs = [root]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    try:
        libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8"))]
    except OSError:
        pass
    out, seen = [], set()
    for lib in libs:
        for acf in (lib / "steamapps").glob("appmanifest_*.acf") if (lib / "steamapps").is_dir() else []:
            try:
                txt = acf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            app, name = re.search(r'"appid"\s+"(\d+)"', txt), re.search(r'"name"\s+"([^"]+)"', txt)
            if not (app and name) or app.group(1) in seen or "redistributable" in name.group(1).lower():
                continue
            seen.add(app.group(1))
            out.append(Game(name.group(1), f"steam://rungameid/{app.group(1)}", "steam"))
    return out


def _desktops() -> list[Path]:
    home = Path(os.environ["USERPROFILE"])
    return [home / "Desktop", home / "OneDrive" / "Desktop", home / "OneDrive" / "Masaüstü",
            Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"]


def desktop_shortcuts(dirs: list[Path] | None = None) -> list[Game]:
    out = []
    for d in dirs or _desktops():
        for p in d.glob("*") if d.is_dir() else []:
            if p.suffix.lower() in (".lnk", ".url") and fold(p.stem):
                out.append(Game(p.stem, str(p), "masaüstü"))
    return out


_cache: tuple[float, dict[str, Game]] | None = None


def installed(max_age: float = 300) -> dict[str, Game]:
    global _cache
    if _cache is None or time.monotonic() - _cache[0] > max_age:
        found: dict[str, Game] = {}
        for source in (ea_games, epic_games, steam_games, desktop_shortcuts):
            try:
                for g in source():
                    found.setdefault(fold(g.name), g)
            except Exception:
                pass
        _cache = (time.monotonic(), found)
    return _cache[1]


def find(name: str, games: dict[str, Game] | None = None) -> Game | None:
    games = installed() if games is None else games
    key = fold(name)
    cands = [key] + [key[:-n] for n in (1, 2) if len(key) - n >= 3]
    for k in cands:
        if k in games:
            return games[k]
    for k in cands:
        hits = [g for n, g in games.items() if n.startswith(k + " ") or (len(k) >= 4 and k in n.split())]
        if len(hits) == 1:
            return hits[0]
    return None


def _running(exe: str | None) -> set[int]:
    names = {exe} if exe else set()
    return {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in names}


def launch(g: Game, wait_s: float = 8.0) -> Result:
    before = _running(g.exe)
    try:
        os.startfile(g.url)
    except OSError as e:
        return Result(False, f"{g.name} başlatılamadı.", str(e))
    if g.store == "masaüstü":
        return Result(True, f"{g.name} kısayolunu açtım.")
    launcher = LAUNCHERS[g.store]
    end = time.monotonic() + wait_s
    while g.exe and time.monotonic() < end:
        if _running(g.exe) - before:
            return Result(True, f"{g.name} açıldı.")
        time.sleep(0.25)
    store = STORE_NAMES[g.store]
    if _running(launcher):
        return Result(True, f"{g.name} {store} üzerinden başlatıldı, oyun yükleniyor.")
    return Result(False, f"{g.name} için {store} uygulamasını açamadım.")
