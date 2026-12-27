"""Öğretilen komutlar ve geçmişten açılabilecek çalışma alanı öğeleri."""
from __future__ import annotations

import datetime as dt
from copy import deepcopy
import json
import os
import re
from pathlib import Path
from threading import Lock

from context import History, _SKIP
from textutil import fold


_LOCK = Lock()
_PRIVATE = re.compile(r"\b(?:parola|şifre|password|passcode|otp|pin|token)\w*\b|"
                      r"\b(?:kod\w*|code)\s+(?:\d+|sıfır|bir|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on)\b|"
                      r"\b(?:api|erişim|doğrulama|güvenlik) (?:anahtar|kod)\w*\b|^kod\b")
_FREE_TEXT = {"remember", "forget", "recall", "doc_create", "doc_summarize", "sheet_create", "email_draft",
              "reminder_set", "task_set", "music_suggest", "music_objection", "file_list", "change_undo",
              "file_undo", "power_cancel"}
_ORDINALS = ("birinci", "ikinci", "üçüncü", "dördüncü", "beşinci", "altıncı", "yedinci", "sekizinci",
             "dokuzuncu", "onuncu")
_OBJECT_ENDINGS = ("", "ı", "i", "u", "ü", "yı", "yi", "yu", "yü", "nı", "ni", "nu", "nü")


def private(text: str) -> bool:
    return bool(_PRIVATE.search(fold(text)))


def recent(history: History, count: int) -> list[dict]:
    steps = []
    for done in history.items:
        if not (done.ok and done.replayable and not done.replaced and done.text):
            continue
        if done.intent in _SKIP | _FREE_TEXT or private(done.text) or private(str(done.args)):
            continue
        args = dict(done.args)
        if done.intent == "file_find":
            paths = args.pop("paths", [])
            if args.get("open") and paths:
                steps.append({"intent": "file_open", "args": {"path": paths[0]}, "text": done.text})
                continue
        steps.append({"intent": done.intent, "args": args, "text": done.text})
    return steps[-count:]


def open_names(name: str) -> set[str]:
    return {fold(name) + ending for ending in _OBJECT_ENDINGS}


def ordinal(value: str, size: int) -> int:
    if value == "ilk":
        return 1
    if value in ("son", "sonuncu"):
        return size
    if value in _ORDINALS:
        return _ORDINALS.index(value) + 1
    return int(value) if re.fullmatch(r"[0-9]{1,2}", value) else 0


def step_list(steps: list[dict]) -> str:
    return "\n".join(f"{i}. {step['text'].rstrip('.!?')}" for i, step in enumerate(steps, 1))


class Store:
    def __init__(self, history_path: Path | None):
        self.path = history_path.with_name("rutinler.json") if history_path else None
        self.items: dict = {}

    def read(self) -> dict:
        if self.path is None:
            return deepcopy(self.items)
        try:
            items = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(items, dict):
            raise ValueError("Rutin kaydı geçersiz.")
        return items

    def update(self, change) -> str:
        with _LOCK:
            items = self.read()
            message = change(items)
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
            else:
                self.items = items
            return message


def workspace(history: History, today: dt.date) -> tuple[dt.date | None, list[dict]]:
    """Dünden başlayarak, açılan öğe bulunan en yakın günü seç."""
    by_day: dict[dt.date, dict[tuple, dict]] = {}
    for row in history.records():
        try:
            day = dt.date.fromisoformat(row["t"][:10])
        except (KeyError, TypeError, ValueError):
            continue
        if day >= today or not row.get("ok"):
            continue
        name, args = row.get("niyet"), row.get("args")
        if not isinstance(args, dict):
            continue
        if name == "file_find" and args.get("open") and args.get("paths"):
            name, args = "file_open", {"path": args["paths"][0]}
        if name in ("app_open", "folder_open"):
            target, slot = args.get("name"), "name"
            kind = "Uygulama" if name == "app_open" else "Klasör"
        elif name == "file_open":
            target, slot, kind = args.get("path"), "path", "Dosya"
        else:
            continue
        if not isinstance(target, str) or not target or private(target):
            continue
        label = Path(target).name if slot == "path" else target
        steps = by_day.setdefault(day, {})
        key = (name, target.casefold())
        steps.pop(key, None)
        steps[key] = {"intent": name, "args": {slot: target}, "text": f"{kind} olarak {label}"}
    day = max(by_day, default=None)
    return day, list(by_day[day].values()) if day else []
