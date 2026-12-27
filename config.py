"""settings.toml okuyucu."""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import tempfile
import tomllib
from pathlib import Path
from threading import RLock

ROOT = Path(__file__).resolve().parent
_WRITE_LOCK = RLock()

MACHINE_KEYS = {
    ("audio", "device"): "Mikrofon",
    ("audio", "output_device"): "Hoparlör",
    ("stt", "level"): "Mikrofon seviyesi",
    ("vad", "threshold"): "Konuşma algılama eşiği",
    ("stt", "device"): "Ses tanıma aygıtı",
    ("stt", "compute_type"): "Ses tanıma hesaplama türü",
    ("stt", "model_path"): "Ses tanıma modeli",
    ("ui", "game_mode"): "Oyun modu",
    ("ui", "game_extra"): "Ek oyunlar",
    ("ui", "game_monitor"): "Oyun monitörü",
    ("ui", "game_resolution"): "Oyun çözünürlüğü",
}
MACHINE_TABLES = {"apps": "Uygulama yolları", "game": "Oyun tercihleri"}


def machine_id() -> str:
    name = re.sub(r"[^\w-]", "_", socket.gethostname()) or "bilgisayar"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            guid = winreg.QueryValueEx(key, "MachineGuid")[0]
        if isinstance(guid, str) and guid.strip():
            return f"{name}-{hashlib.sha256(guid.strip().lower().encode()).hexdigest()[:8]}"
    except (ImportError, OSError):
        pass
    return name


def _settings_path() -> Path:
    return ROOT / "configs" / "settings.toml"


def _profile_path() -> Path:
    return _settings_path().parent / "makineler" / f"{machine_id()}.toml"


def machine_values(settings: dict) -> dict:
    selected = {section: settings[section] for section in MACHINE_TABLES if section in settings}
    for section, key in MACHINE_KEYS:
        if key in settings.get(section, {}):
            selected.setdefault(section, {})[key] = settings[section][key]
    return selected


def without_machine_values(settings: dict) -> dict:
    return {section: {key: value for key, value in options.items() if (section, key) not in MACHINE_KEYS}
            if isinstance(options, dict) else options
            for section, options in settings.items() if section not in MACHINE_TABLES}


def _read(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def load(path: Path | None = None) -> dict:
    if path is not None:
        return _read(Path(path))
    settings = _read(_settings_path())
    try:
        profile = _read(_profile_path())
    except FileNotFoundError:
        return settings
    if profile.get("machine_profile", {}).get("fresh"):
        settings = without_machine_values(settings)
    for section, options in machine_values(profile).items():
        settings.setdefault(section, {}).update(options)
    return settings


def initialize_machine() -> dict:
    """Normal açılışta bir kez yerel profil oluştur ve etkin ayarları yükle."""
    with _WRITE_LOCK:
        _ensure_profile(_profile_path())
        return load()


def _ensure_profile(path: Path) -> None:
    if path.exists():
        return
    settings = _read(_settings_path())
    fresh = (settings.get("machine_profile", {}).get("fresh") or
             any(path.parent.glob("*.toml")))
    profile = machine_values(settings)
    if fresh:
        from tools import hardware

        profile = {"machine_profile": {"fresh": True}, "audio": {"device": "", "output_device": ""},
                   "ui": {"game_mode": True}, "vad": {"threshold": 0.5},
                   "stt": hardware.recommend(ROOT)}
    content = "".join(f"[{section}]\n" + "".join(f"{json.dumps(key, ensure_ascii=False)} = {_toml(value)}\n"
                      for key, value in options.items()) + "\n" for section, options in profile.items())
    path.parent.mkdir(exist_ok=True)
    _write(path, content, create=True)


def resolve(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else ROOT / q


# ---------- arayüzden ayar değiştirme: yorumları koruyarak tek satırı yeniden yazar ----------
EDITABLE = {  # (bölüm, anahtar): tür — arayüz yalnız bunları değiştirebilir
    ("ui", "address"): str, ("ui", "alternate_address"): str, ("ui", "ask_more"): bool, ("ui", "confirm"): bool, ("ui", "agent"): bool, ("ui", "splash"): bool, ("ui", "follow_up_s"): int,
    ("ui", "duck_media"): bool, ("ui", "game_mode"): bool, ("ui", "hotkey"): str,
    ("tts", "engine"): str, ("tts", "enpe_voice"): str, ("tts", "voice"): str, ("tts", "pocket_voice"): str,
    ("ui", "fullscreen_orb"): str, ("wake", "enabled"): bool, ("clap", "enabled"): bool,
}


VOICE_OPTIONS = {
    "pocket:female_1": "Pocket · Enerjik (female_1)",
    "pocket:female_2": "Pocket · Sıcak (female_2)",
    "pocket:female_3": "Pocket · Kendinden emin (female_3)",
    **{f"enpe:kadin_{n}": f"Enpe · Female {n} (kadin_{n})" for n in range(1, 5)},
    "windows": "Windows · Tolga",
}

VOICE_KEYS = {"pocket": ("pocket_voice", "female_1"), "enpe": ("enpe_voice", "kadin_4")}


def voice_choice(tts: dict, engine: str | None = None) -> str:
    engine = engine or tts.get("engine", "windows")
    if engine in VOICE_KEYS:
        key, default = VOICE_KEYS[engine]
        return f"{engine}:{tts.get(key, default)}"
    return engine


def voice_values(choice: str) -> dict[str, str]:
    if choice not in VOICE_OPTIONS:
        raise ValueError("Geçersiz ses seçimi.")
    engine, _, voice = choice.partition(":")
    values = {"tts.engine": engine}
    if engine in VOICE_KEYS:
        values[f"tts.{VOICE_KEYS[engine][0]}"] = voice
    if engine == "windows":
        values["tts.voice"] = "Tolga"
    return values


def _toml(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")
    if isinstance(value, list):
        return "[" + ", ".join(map(_toml, value)) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_toml(key)} = {_toml(item)}" for key, item in value.items()) + "}"
    return value.isoformat()


def _write(path: Path, content: str, *, create: bool = False) -> None:
    tomllib.loads(content)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        temporary.write_text(content, encoding="utf-8")
        if create and os.name == "nt":
            try:
                temporary.rename(path)
            except FileExistsError:
                pass
        else:
            temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def save_calibration(level: float, threshold: float, path: Path | None = None) -> list[str]:
    return _save_values({"stt.level": level, "vad.threshold": threshold},
                        {("stt", "level"): float, ("vad", "threshold"): float}, path)


def save_values(values: dict[str, object], path: Path | None = None) -> list[str]:
    return _save_values(values, EDITABLE, path)


def _save_values(values, editable, path):
    personal, machine = {}, {}
    for dotted, value in values.items():
        section, key = dotted.split(".", 1)
        kind = editable.get((section, key))
        if kind is None:
            raise ValueError(f"değiştirilemez ayar: {dotted}")
        value = kind(value) if kind is not bool else bool(value)
        if kind is int and not 0 <= value <= 600:
            raise ValueError(f"aralık dışı: {dotted}")
        if kind is float and not 0 <= value <= 1:
            raise ValueError(f"aralık dışı: {dotted}")
        group = machine if path is None and (section, key) in MACHINE_KEYS else personal
        group[dotted] = value
    with _WRITE_LOCK:
        pending = []
        if personal:
            target = Path(path) if path is not None else _settings_path()
            pending.append((target, *_edited(target, personal, allow_sections=False)))
        if machine:
            target = _profile_path()
            _ensure_profile(target)
            pending.append((target, *_edited(target, machine, allow_sections=True)))
        changed = set()
        for target, content, keys in pending:
            if keys:
                _write(target, content)
                changed.update(keys)
    return [key for key in values if key in changed]


def _edited(path: Path, values: dict, *, allow_sections: bool) -> tuple[str, list[str]]:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    changed = []
    for dotted, value in values.items():
        section, key = dotted.split(".", 1)
        current = ""
        insert_at = None
        for i, line in enumerate(lines):
            m = re.match(r"\s*\[([^\]]+)\]", line)
            if m:
                current = m.group(1).strip()
                if current == section:
                    insert_at = i + 1
                continue
            name = re.escape(key)
            m = re.match(rf"(\s*(?:{name}|\"{name}\"|'{name}')\s*=\s*)(\"(?:[^\"\\\\]|\\\\.)*\"|[^#\s]+)(\s*(?:#.*)?)$",
                         line.rstrip("\r\n"))
            if current == section and m:
                new = m.group(1) + _toml(value) + m.group(3) + line[len(line.rstrip("\r\n")):]
                if new != line:
                    lines[i] = new
                    changed.append(dotted)
                break
        else:
            if insert_at is None:
                if not allow_sections:
                    raise ValueError(f"ayar bölümü bulunamadı: {section}")
                if lines and not lines[-1].endswith("\n"):
                    lines[-1] += "\n"
                lines.append(f"\n[{section}]\n")
                insert_at = len(lines)
            if not lines[insert_at - 1].endswith("\n"):
                lines[insert_at - 1] += "\n"
            lines.insert(insert_at, f"{key} = {_toml(value)}\n")
            changed.append(dotted)
    updated = "".join(lines)
    if changed:
        tomllib.loads(updated)
    return updated, changed
