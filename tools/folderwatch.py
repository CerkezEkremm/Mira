"""Klasör izleme: "İndirilenler'e yeni PDF gelince haber ver". Kalıcıdır (data/klasor_izleme.json); Mira açılınca
yeniden başlar. Yalnız bildirir, dosyaya dokunmaz. Her 5 saniyede klasörün üst düzeyine bakar (alt klasörler yok)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

import config
from tools import Result

PATH = config.resolve("data/klasor_izleme.json")
_TEMP = (".crdownload", ".part", ".tmp", ".download", ".partial")       # inen dosya bitmeden haber verme
_LABEL = {"Downloads": "İndirilenler", "Desktop": "Masaüstü", "Documents": "Belgeler"}


def _load() -> list[dict]:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save(items: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def _folder(key: str) -> Path:
    from tools.apps import _known_folder
    return _known_folder(key)


class Watcher:
    def __init__(self, notify: Callable[[str], None], every: float = 5.0, *,
                 skills: Callable[[], list[dict]] | None = None,
                 on_skill: Callable[[str, dict, set[str]], None] | None = None):
        self.notify, self.every = notify, every
        self.skills, self.on_skill = skills, on_skill
        self._seen: dict[str, set[str]] = {}
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="klasor-izleme").start()

    def _files(self, w: dict) -> set[str]:
        from tools.files import KINDS
        exts = {"." + e for e in KINDS.get(w["kind"], ())}
        try:
            return {p.name for p in _folder(w["folder"]).iterdir()
                    if p.is_file() and not p.name.lower().endswith(_TEMP) and (not exts or p.suffix.lower() in exts)}
        except OSError:
            return set()

    def _loop(self) -> None:
        while not self._stop.wait(self.every):
            self.poll()

    def poll(self) -> None:
        watches = _load()
        try:
            watches.extend(self.skills() if self.skills else [])
        except (OSError, ValueError):
            pass
        current = {}
        for w in watches:
            skill = w.get("skill")
            kind = w["type"] if skill else w["kind"]
            key = f"{skill or ''}|{w['folder']}|{kind}"
            now = self._files({"folder": w["folder"], "kind": kind})
            current[key] = now
            new = now - self._seen.get(key, now)   # ilk bakış: var olanları haber verme
            if not new:
                continue
            if skill and self.on_skill:
                self.on_skill(skill, {k: v for k, v in w.items() if k != "skill"}, new)
            else:
                where = _LABEL.get(w["folder"], w["folder"])
                names = ", ".join(sorted(new)[:3]) + (f" ve {len(new) - 3} dosya daha" if len(new) > 3 else "")
                self.notify(f"{where} klasörüne yeni dosya geldi: {names}.")
        self._seen = current


def add(folder: str, kind: str = "") -> Result:
    items = _load()
    if any(w["folder"] == folder and w["kind"] == kind for w in items):
        return Result(True, "Bu klasörü zaten izliyorum.")
    items.append({"folder": folder, "kind": kind, "since": time.strftime("%Y-%m-%d %H:%M")})
    _save(items)
    what = f"yeni {kind} dosyası" if kind else "yeni bir dosya"
    return Result(True, f"Tamam, {_LABEL.get(folder, folder)} klasörüne {what} gelince haber vereceğim.")


def remove(folder: str = "") -> Result:
    items = _load()
    keep = [w for w in items if folder and w["folder"] != folder]
    _save(keep)
    n = len(items) - len(keep)
    return Result(n > 0, f"{n} klasör izlemesini bıraktım." if n else "İzlediğim bir klasör yok.")


def status() -> Result:
    items = _load()
    if not items:
        return Result(True, "İzlediğim bir klasör yok.")
    parts = [f"{_LABEL.get(w['folder'], w['folder'])}{' (' + w['kind'] + ')' if w['kind'] else ''}" for w in items]
    return Result(True, "İzlediğim klasörler: " + ", ".join(parts) + ".")
