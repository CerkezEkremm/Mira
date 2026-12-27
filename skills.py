"""Doğal dilden doğrulanmış, kalıcı Mira becerileri."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import stat
from pathlib import Path

import routines
import schedule
from textutil import find_number, fold, tr_lower
from tools import fileops, files


_REPEAT = rf"her (?:hafta içi|gün|sabah|akşam|gece|{'|'.join(schedule._DAYS)})"
_SUFFIX = r"['’]?(?:da|de|ta|te)"
_CLOCK = rf"(?:saat \d{{1,2}}(?:[:.]\d{{2}})?(?:{_SUFFIX})?|(?:saat )?[\w:.]+{_SUFFIX})"
_WHEN = re.compile(rf"^({_REPEAT}(?: {_CLOCK})?)\s+(.+)$")
_WATCH = re.compile(r"^(.+?) klasörüne yeni (\w+) gelince\s+(.+)$")
_SOURCE = re.compile(r"^(.+?)\s+(yeni )?(\w+) (dosyaları|faturaları)$")
_UNSAFE = re.compile(r"\b(?:sil\w*|çöpe|kaldır\w*|gönder\w*|yolla\w*|öde\w*|ödeme\w*|havale|satın)\b")
_READ = {"updates_check", "win_updates", "disk_overview", "hardware_report", "net_status",
         "audio_devices", "startup_list", "gpu_driver", "bios_info"}
_UPDATE = "güncellemeleri kontrol et"
MONTH_END = "ayın son iş günü"


class Store(routines.Store):
    def __init__(self, history_path: Path | None):
        super().__init__(history_path)
        if self.path is not None:
            self.path = self.path.with_name("beceriler.json")

    def replace(self, key: str, before: dict | None, after: dict) -> str:
        def change(items):
            if items.get(key) != before:
                raise ValueError("Beceri değişti. Komutu tekrar söyleyin.")
            items[key] = after
            return after["name"]

        return self.update(change)

    def timers(self) -> list[dict]:
        return [{"kind": "skill", "label": entry["name"], "key": key, "at": entry["trigger"]["at"],
                 "trigger": entry["trigger"]}
                for key, entry in self.read().items()
                if entry["trigger"]["kind"] == "time" and entry["trigger"].get("at") is not None]   # bir kerelik: bitti

    def watches(self) -> list[dict]:
        return [{**entry["trigger"], "skill": key}
                for key, entry in self.read().items() if entry["trigger"]["kind"] == "folder"]


def _parts(recipe: str) -> tuple[str, str]:
    # Küçük harfe çevirirken klasör yazımını ve ters eğik çizgileri koru.
    for pattern in (_WATCH, _WHEN):
        m = pattern.fullmatch(tr_lower(recipe))
        if m:
            return recipe[:m.start(m.lastindex)].strip(), recipe[m.start(m.lastindex):]
    return "", recipe


def implicit(recipe: str) -> bool:
    when, command = _parts(recipe)
    if not when:
        return False
    if fold(command) == _UPDATE:
        return True
    if not re.fullmatch(r"[\w'’ ]+ (?:faturaları|dosyaları) [\w'’\\-]+ (?:taşı|kopyala)", tr_lower(command)):
        return False
    try:
        _, spec = validate_step(command)
    except ValueError:
        return False
    return spec is not None


def _trigger(when: str, now: dt.datetime) -> dict:
    if m := re.fullmatch(r"(.+?) klasörüne yeni (\w+) gelince", tr_lower(when)):
        folder = files.folder_key(m[1])
        kind = m[2]
        if folder and kind in files.KINDS:
            return {"kind": "folder", "folder": folder, "type": kind,
                    "label": f"{fileops._PLACE[folder]} klasörüne yeni {kind.upper()} gelince"}
    if re.fullmatch(r"her [\w :'’.-]+", tr_lower(when)):
        prefix = when
        if m := re.fullmatch(rf"({_REPEAT}) (?:saat )?({_CLOCK})", tr_lower(when)):
            clock = re.sub(rf"{_SUFFIX}$", "", m[2].removeprefix("saat "))
            hour, _, minute = clock.replace(".", ":").partition(":")
            number = find_number(hour)
            if number is None or number > 23 or (minute and (not minute.isdecimal() or int(minute) > 59)):
                raise ValueError("Beceri saatini anlayamadım.")
            prefix = f"{m[1]} saat {number}.{int(minute or 0):02d}"
        task = schedule.parse(f"{prefix} {_UPDATE}", now)
        if task and task.repeat and task.command == _UPDATE:
            return {"kind": "time", "at": task.at, "repeat": task.repeat, "label": task.spoken_when}
    raise ValueError("Beceri için bir zaman veya izlenecek klasör söyleyin.")


def _destination(text: str) -> tuple[str, tuple[str, ...]]:
    root, *parts = text.split("\\")
    folder = files.folder_key(root)
    if parts:
        parts[-1] = re.sub(r"['’](?:y?[ae])$", "", parts[-1], flags=re.I)
    if not folder or any(not re.fullmatch(r"[\w][\w .-]*", part) or part.endswith((" ", "."))
                         or Path(part).is_reserved() for part in parts):
        raise ValueError("Hedefi Belgeler gibi bilinen bir klasörle belirtin.")
    return folder, tuple(parts)


def validate_step(command: str):
    from commands import route

    if not isinstance(command, str) or not 1 <= len(command) <= 350 or "?" in command or "\n" in command:
        raise ValueError("Beceri adımını anlayamadım.")
    if _UNSAFE.search(fold(command)) or routines.private(command):
        raise ValueError("Bu işlem beceriye kaydedilemez.")
    it = route(command)
    if it.name in _READ:
        return it, None
    if it.name in ("file_move", "file_copy"):
        source = _SOURCE.fullmatch(tr_lower(it.args["source"]))
        if source and (folder := files.folder_key(source[1])) and source[3] in files.KINDS:
            dest, parts = _destination(it.args["folder"])
            return it, (folder, source[3], source[4] == "faturaları", bool(source[2]), dest, parts)
    raise ValueError("Bu adım için desteklenen bir Mira komutu söyleyin.")


def create(recipe: str, name: str, chat, now: dt.datetime) -> dict:
    if _UNSAFE.search(fold(recipe)) or routines.private(recipe):
        raise ValueError("Silme, gönderme, ödeme ve özel bilgiler beceriye kaydedilemez.")
    when, body = _parts(recipe)
    trigger = _trigger(when, now)
    steps = re.split(r"\s*,?\s+sonra\s+|,\s*", body)
    try:
        checked = [validate_step(step) for step in steps]
    except ValueError:
        if chat is None:
            raise
        fields = ("ad", "adımlar")
        prompt = ("Tarifi Mira komutlarına dönüştür. Adımlar alanına her satırda tek Türkçe emir yaz. "
                  "Yalnız kullanıcının istediği işlemleri kullan. Dosya adımında örnek biçim: "
                  "İndirilenler'deki yeni PDF dosyaları Belgeler'e taşı. "
                  "Bir klasör veya işlem ekleme. Zamanı adımlara yazma.")
        try:
            out = json.loads(" ".join(chat.stream(body, prompt, num_predict=320, response_fields=fields)))
            steps = out["adımlar"].splitlines()
            candidate = out["ad"]
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
            raise ValueError("Tarifi Mira komutlarına çeviremedim.") from exc
        checked = [validate_step(step) for step in steps]
        if not name and isinstance(candidate, str):
            name = candidate
    if not 1 <= len(steps) <= 10:
        raise ValueError("Bir ile on arasında beceri adımı söyleyin.")
    scopes = set()
    for _, spec in checked:
        if spec:
            folder, kind, _, _, dest, _ = spec
            if folder == dest:
                raise ValueError("Kaynak ve hedef için farklı ana klasörler kullanın.")
            if trigger["kind"] == "folder" and (folder, kind) != (trigger["folder"], trigger["type"]):
                raise ValueError("Dosya adımı izlenen klasör ve dosya türüyle eşleşmeli.")
            if {folder, dest} & scopes:
                raise ValueError("Dosya adımlarında farklı kaynak ve hedef klasörler kullanın.")
            scopes.update((folder, dest))
    if not name:
        name = ("Faturalar" if any(spec and spec[2] for _, spec in checked)
                else "Güncellemeler" if len(steps) == 1 and checked[0][0].name == "updates_check"
                else "Dosyalar" if scopes else "Rapor")
    if not re.fullmatch(r"[\w][\w -]{0,39}", name) or routines.private(name):
        raise ValueError("Beceri için kısa bir ad söyleyin.")
    return {"name": name, "steps": steps, "trigger": trigger,
            "since": (now - dt.timedelta(days=7)).timestamp()}


def describe(entry: dict) -> str:
    trigger = entry["trigger"]
    detail = [entry["name"], trigger["label"]]
    for index, command in enumerate(entry["steps"], 1):
        _, spec = validate_step(command)
        detail.append(f"{index}. {command}")
        if spec:
            folder, _, invoices, recent, dest, parts = spec
            target = "\\".join((fileops._PLACE[dest], *parts))
            detail.append(f"   {fileops._PLACE[folder]} → {target}")
            if invoices or recent:
                detail.append("   " + " · ".join(filter(None, ("Adında fatura geçenler" if invoices else "",
                                                                "Yeni dosyalar" if recent else ""))))
    return "\n".join(detail)


def _local_folder(key: str, parts: tuple[str, ...] = ()) -> Path:
    from tools.apps import _known_folder

    root = _known_folder(key).resolve(strict=True)
    if root.drive.startswith("\\\\"):
        raise ValueError("Beceri için yerel bir klasör kullanın.")
    if os.name == "nt":
        from ctypes import windll

        if windll.kernel32.GetDriveTypeW(str(root.anchor)) == 4:  # DRIVE_REMOTE
            raise ValueError("Beceri için yerel bir klasör kullanın.")
    folder = root
    for part in parts:
        folder /= part
        if _linked(folder):
            raise ValueError("Bağlantılı hedef klasörü kullanamam.")
    if not folder.is_dir():
        raise ValueError("Beceri klasörü bulunamadı.")
    return folder


def _linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 1024)


def actions(entry: dict, arrived: set[str] | None = None) -> list:
    actions = []
    for command in entry["steps"]:
        intent, spec = validate_step(command)
        if spec is None:
            actions.append((command, intent, None))
            continue
        folder, kind, invoices, recent, dest, parts = spec
        directory = _local_folder(dest, parts)
        extensions = {"." + ext for ext in files.KINDS[kind]}
        selected = []
        for p in sorted(_local_folder(folder).iterdir()):
            if p.suffix.lower() not in extensions or (invoices and "fatura" not in fold(p.stem)):
                continue
            if arrived is not None and p.name not in arrived:
                continue
            if _linked(p) or not p.is_file():
                continue
            info = p.stat()
            if arrived is None and recent and max(info.st_mtime, info.st_ctime) < entry["since"]:
                continue
            selected.append(p)
        plan = fileops.plan_paths(intent.name[5:], selected, directory, origin=folder, destination=dest,
                                 file_kind=kind) if selected else None
        actions.append((command, intent, plan))
    return actions
