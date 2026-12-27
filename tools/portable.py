"""Flaş kurulumunun ve Mira'ya ait başlangıç/veri öğelerinin planları."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import config
import routines
from tools import Result, backup, fileops, hardware, startup_apps

_CODE = ("audio", "tools", "ui", "assets", "scripts")
_PERSONAL = ("hafiza.json", "ayarlar.json", "settings.json", "settings.toml",
             "rutinler.json", "beceriler.json", "zamanlayicilar.json")
_SECRET = re.compile(r"parola|şifre|password|credential|api[_ -]?key|secret|access[_ -]?token|"
                     r"browser[_ -]?profile|konuşma[_ -]?izi", re.I)


@dataclass(frozen=True)
class CopyItem:
    relative: Path
    size: int
    mtime: int
    content: bytes | None = None


@dataclass(frozen=True)
class InstallPlan:
    source: Path
    target: Path
    files: tuple[CopyItem, ...]
    missing: tuple[str, ...]
    notes: tuple[str, ...]

    @property
    def size(self) -> int:
        return sum(item.size for item in self.files)

    def report(self) -> str:
        groups: dict[str, int] = {}
        for item in self.files:
            parts = item.relative.parts
            group = "/".join(parts[:2]) if parts[0] in {"models", "data"} else parts[0]
            groups[group] = groups.get(group, 0) + item.size
        return "\n".join([
            f"Kaynak: {self.source}", f"Hedef: {self.target}",
            f"Toplam: {self.size} bayt ({hardware._gb(self.size)})",
            *[f"{name} — {size} bayt" for name, size in groups.items()],
            "Eksik önkoşullar: " + (", ".join(self.missing) or "Yok."),
            *self.notes,
        ])


def _webview2() -> bool:
    import winreg

    key = r"Software\Microsoft\EdgeUpdate\Clients"
    for root, _ in startup_apps._roots(winreg):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as clients:
                    for index in range(winreg.QueryInfoKey(clients)[0]):
                        name = winreg.EnumKey(clients, index)
                        values = {n: v for n, v, _ in startup_apps._values(root, key + "\\" + name, view)}
                        if "webview2" in str(values.get("name", "")).casefold() and values.get("pv") not in (
                            None, "", "0.0.0.0"
                        ):
                            return True
            except FileNotFoundError:
                continue
    return False


def _missing(cards, venv: Path) -> list[str]:
    missing = []
    local = os.environ.get("LOCALAPPDATA")
    try:
        ollama = shutil.which("ollama") or (local and (Path(local) / "Programs/Ollama/ollama.exe").is_file())
    except OSError:
        ollama = False
    if not ollama:
        missing.append("Ollama")
    try:
        webview = _webview2()
    except OSError:
        webview = False
    if not webview:
        missing.append("WebView2")
    if cards is None or (any(card.vendor == "NVIDIA" for card in cards)
                         and not any(card.cuda for card in cards)):
        missing.append("NVIDIA sürücüsü doğrulanamadı")
    if not backup._regular(venv / "Scripts", directory=True) or not backup._regular(venv / "Scripts/python.exe"):
        missing.append("Kaynakta Python ortamı")
    return missing


def _settings(source: Path, personal: bool, models: list[str], bitig: str | None, cuda: bool) -> bytes:
    cfg = config.without_machine_values(config.load(source))
    sections = {"audio", "ui", "docs", "llm", "wake", "tts", "stt", "clap", "vad"}
    for section in sorted(sections):
        if not isinstance(cfg.setdefault(section, {}), dict):
            raise ValueError(f"Geçersiz ayar bölümü: {section}")
    cfg["machine_profile"] = {"fresh": True}
    cfg["audio"]["device"] = ""
    cfg["ui"].update(game_mode=True, game_extra=[])
    cfg["vad"]["threshold"] = 0.5
    cfg["docs"]["folders"] = ["."]
    cfg["llm"]["url"] = "http://127.0.0.1:11434"
    cfg["wake"]["model_path"] = "models/vosk-model-small-tr-0.3"
    cfg["tts"].update(enpe_path="models/enpe/onnx_studio", pocket_path="models/pocket-tr")
    cfg["stt"].update(model_path=f"models/{bitig or 'bitig-large-v1.0-ct2'}",
                      device="cuda" if cuda else "cpu", compute_type="int8_float16" if cuda else "int8")
    if not personal:
        cfg["ui"].update(address="patron", alternate_address="efendim", ask_more=True, follow_up_s=20,
                         duck_media=True, fullscreen_orb="gizle", hotkey="ctrl+alt+j")
        cfg["tts"].update(engine="pocket", pocket_voice="female_1", enpe_voice="kadin_4",
                          pocket_emotion="", voice="Tolga")
        cfg["wake"]["enabled"] = True
        cfg["clap"]["enabled"] = True
    engine = cfg["tts"].get("engine", "pocket")
    engine_dir = {"pocket": "pocket-tr", "enpe": "enpe"}.get(engine)
    if not personal and engine_dir and engine_dir not in models:
        cfg["tts"]["engine"] = "windows"
    lines = []
    for section, options in cfg.items():
        if section not in sections and section != "machine_profile":
            continue
        lines.append(f"[{section}]")
        for key, value in options.items():
            if (_SECRET.search(key) or _SECRET.search(str(value)) or
                (isinstance(value, str) and routines.private(value))):
                continue
            if isinstance(value, (str, int, float, bool, list)):
                lines.append(f"{json.dumps(key)} = {json.dumps(value, ensure_ascii=False)}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def plan_install(source: str | Path, target: str | Path, *, include_personal: bool = False) -> InstallPlan:
    if os.path.lexists(target):
        raise ValueError("Hedef zaten var. Yeni bir klasör adı seçin.")
    source, target = Path(source).resolve(), Path(target).resolve()
    staging = target.with_name(target.name + ".mira-kopya")
    if not source.is_dir() or source == target or source in target.parents or target in source.parents:
        raise ValueError("Kaynak ve hedef ayrı klasörler olmalı.")
    if staging == source or staging in source.parents or source in staging.parents:
        raise ValueError("Geçici hedef kaynakla çakışıyor.")
    cards = hardware.graphics()
    vram = max((card.vram or 0 for card in cards or [] if card.cuda), default=0)
    cuda = vram >= 6 * hardware.GB
    models, bitig = hardware.model_dirs(source, cuda, hardware.psutil.virtual_memory().total)
    missing = _missing(cards, source / ".venv")
    notes = ["Ollama modelleri kendi deposundadır.",
             "Python ortamı aynı Windows mimarisini ve Python 3.11 tabanını gerektirir."]
    if not bitig:
        notes.append("Uygun Bitig modeli bulunamadı. Vosk dosyaları varsa uyandırma modeli taşınır.")
    if not include_personal:
        notes.append("Kişisel veri taşınmayacak.")
    paths = [p for p in source.iterdir() if backup._regular(p) and
             (p.suffix == ".py" or p.name in {"requirements.txt", "LICENSES.md", "README.md"})]
    model_paths = [source / "models" / name for name in models]
    for directory in (*(source / name for name in (*_CODE, ".venv")), *model_paths):
        paths.extend(backup._walk(directory))
    files = []

    def add(path, content=None):
        info = path.stat()
        files.append(CopyItem(path.relative_to(source), info.st_size if content is None else len(content),
                              info.st_mtime_ns, content))

    for path in sorted(paths):
        relative = path.relative_to(source)
        if "__pycache__" in relative.parts or any(
            part.casefold() in {"webview", "user data", "login data", "cookies", ".env"} or
            (relative.parts[0] != ".venv" and _SECRET.search(part)) or
            part.endswith((".log", ".jsonl")) for part in relative.parts
        ):
            continue
        if relative.as_posix() == ".venv/pyvenv.cfg":
            if sys.platform == "win32" and sys.version_info[:2] == (3, 11):
                base = Path(sys._base_executable)
                content = f"home = {base.parent}\ninclude-system-site-packages = false\nversion = 3.11\n"
                add(path, content.encode("utf-8"))
                notes.append(f"Python tabanı: {base.parent}")
                continue
            missing.append("Hedefte Python 3.11")
        add(path)
    settings = source / "configs/settings.toml"
    if backup._regular(settings.parent, directory=True) and backup._regular(settings):
        try:
            add(settings, _settings(settings, include_personal, models, bitig, cuda))
        except (TypeError, ValueError):
            missing.append("Geçerli configs/settings.toml")
    else:
        missing.append("configs/settings.toml")
    if include_personal and backup._regular(source / "data", directory=True):
        for name in _PERSONAL:
            path = source / "data" / name
            if backup._regular(path):
                content = path.read_bytes()
                # Serbest metin alanlarında tanınan sır işaretleri varsa dosyanın tamamını dışarıda tut.
                try:
                    parsed = json.loads(content) if path.suffix == ".json" else config.load(path)
                except ValueError:
                    notes.append(f"Geçersiz veri dışarıda: data/{name}")
                    continue
                normalized = json.dumps(parsed, ensure_ascii=False)
                if _SECRET.search(normalized) or routines.private(normalized):
                    notes.append(f"Hassas içerik nedeniyle dışarıda: data/{name}")
                else:
                    add(path, content)
    return InstallPlan(source, target, tuple(files), tuple(missing), tuple(notes))


def _signature(plan: InstallPlan) -> str:
    rows = [(item.relative.as_posix(), item.size, item.mtime,
             hashlib.sha256(item.content).hexdigest() if item.content is not None else None)
            for item in plan.files]
    return hashlib.sha256(json.dumps([str(plan.source), rows]).encode()).hexdigest()


@contextmanager
def _copy_lock(target: Path):
    import win32event

    key = hashlib.sha256(str(target).casefold().encode("utf-8")).hexdigest()
    with win32event.CreateMutex(None, False, "Local\\MiraKopya-" + key) as lock:
        state = win32event.WaitForSingleObject(lock, 0)
        if state not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
            raise OSError("Bu hedefe başka bir kopyalama sürüyor.")
        try:
            yield
        finally:
            win32event.ReleaseMutex(lock)


def _copy_item(plan: InstallPlan, staging: Path, item: CopyItem) -> None:
    if item.relative.anchor or ".." in item.relative.parts or not item.relative.parts:
        raise ValueError("Planda geçersiz bir dosya yolu var.")
    source = plan.source / item.relative
    dest = staging / item.relative
    for parent in reversed(item.relative.parents):
        if parent == Path("."):
            continue
        if not backup._regular(plan.source / parent, directory=True):
            raise ValueError("Kaynak klasörü değişti.")
        directory = staging / parent
        directory.mkdir(exist_ok=True)
        if not backup._regular(directory, directory=True):
            raise ValueError("Geçici hedef güvenli bir klasör değil.")
    if not backup._regular(source) or source.stat().st_mtime_ns != item.mtime:
        raise ValueError(f"Kaynak değişti: {item.relative}")
    if item.content is None and source.stat().st_size != item.size:
        raise ValueError(f"Kaynak boyutu değişti: {item.relative}")
    if os.path.lexists(dest) and not backup._regular(dest):
        raise ValueError(f"Geçici dosya geçersiz: {item.relative}")
    expected = hashlib.sha256(item.content).hexdigest() if item.content is not None else fileops._digest(source)
    if dest.is_file() and dest.stat().st_size == item.size and fileops._digest(dest) == expected:
        return
    partial = staging / ".mira-parca"
    if os.path.lexists(partial):
        if not backup._regular(partial):
            raise ValueError("Yarım kopya geçersiz.")
        partial.unlink()
    if item.content is None:
        shutil.copyfile(source, partial)
    else:
        partial.write_bytes(item.content)
    if partial.stat().st_size != item.size or fileops._digest(partial) != expected:
        raise ValueError(f"Kopya doğrulanamadı: {item.relative}")
    partial.replace(dest)


def apply_install(plan: InstallPlan, *, confirmed: bool = False) -> Result:
    if confirmed is not True:
        return Result(False, "Kopyalamak için onay gerekiyor.")
    target = plan.target
    staging = target.with_name(target.name + ".mira-kopya")
    if not plan.files:
        return Result(False, "Kopyalanacak Mira dosyası bulunamadı.")
    try:
        with _copy_lock(target):
            if os.path.lexists(target) or target.parent.resolve() != target.parent:
                raise ValueError("Hedef zaten var.")
            staging.mkdir(parents=True, exist_ok=True)
            if not backup._regular(staging, directory=True):
                raise ValueError("Geçici hedef güvenli bir klasör değil.")
            manifest = staging / ".mira-plan"
            signature = _signature(plan)
            if not os.path.lexists(manifest) and not any(staging.iterdir()):
                with manifest.open("x", encoding="ascii") as stream:
                    stream.write(signature)
            if not backup._regular(manifest) or manifest.read_text(encoding="ascii") != signature:
                raise ValueError("Geçici klasör başka bir plana ait.")
            for item in plan.files:
                _copy_item(plan, staging, item)
            expected = {item.relative for item in plan.files} | {Path(manifest.name)}
            for folder, dirs, files in os.walk(staging, onerror=backup._walk_error):
                parent = Path(folder)
                if any(not backup._regular(parent / name, directory=True) for name in dirs) or any(
                    (parent / name).relative_to(staging) not in expected for name in files
                ):
                    raise ValueError("Geçici klasörde plana ait olmayan öğeler var.")
            if os.path.lexists(target):
                raise ValueError("Hedef zaten var.")
            staging.rename(target)
    except (OSError, ValueError, ImportError) as exc:
        return Result(False, "Kopyalama tamamlanamadı.", str(exc))
    return Result(True, "Mira dosyalarını kopyaladım.", str(target))


@dataclass(frozen=True)
class StartupValue:
    hive: int
    key: str
    view: int
    name: str
    value: str | bytes


@dataclass(frozen=True)
class RemovalPlan:
    root: Path
    shortcut: Path | None
    startup: tuple[StartupValue, ...]
    folders: tuple[Path, ...]

    def report(self) -> str:
        return "\n".join([
            f"Açılış kısayolu: {self.shortcut or 'Bulunamadı.'}",
            "Başlangıç kayıtları: " + (", ".join(f"{row.key} / {row.name}" for row in self.startup)
                                      or "Bulunamadı."),
            *[f"{name}: {self.root / name}" if self.root / name in self.folders else f"{name}: Bulunamadı."
              for name in ("models", "data")],
            "Önce data klasörünü yedekleyin.",
        ])


def _shortcut(root: Path) -> Path | None:
    import pythoncom
    import win32com.client
    import winreg

    entries = startup_apps._folder(winreg.HKEY_CURRENT_USER, "HKCU", winreg.KEY_WOW64_64KEY)
    link = next((Path(path) for name, path, _ in entries if name.casefold() == "mira.lnk"), None)
    if link is None or not backup._regular(link):
        return None
    pythoncom.CoInitialize()
    try:
        shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(link))
        if (Path(shortcut.TargetPath).resolve() == root / ".venv/Scripts/pythonw.exe"
            and Path(shortcut.WorkingDirectory).resolve() == root
            and shortcut.Arguments == "main.py --autostart"):
            return link
    except pythoncom.com_error as exc:
        raise OSError("Açılış kısayolu okunamadı.") from exc
    finally:
        pythoncom.CoUninitialize()
    return None


def _startup_values(root: Path, shortcut: Path | None) -> tuple[StartupValue, ...]:
    import winreg

    records = set()
    view = winreg.KEY_WOW64_64KEY
    base = str(root).casefold().replace("/", "\\")
    executable = r'(?:\.venv\\Scripts\\pythonw?\.exe|main\.py)'
    pattern = re.compile(r'(?:^|[\s"])' + re.escape(base) + r'\\' + executable + r'(?=$|[\s"])', re.I)
    for hive, label in startup_apps._roots(winreg):
        for registry, kind in startup_apps._RUN_KEYS:
            approved = startup_apps._APPROVED + "\\" + kind
            entries = startup_apps._values(hive, registry, view)
            names = {name.casefold() for name, value, _ in entries if isinstance(value, str)
                     and pattern.search(os.path.expandvars(value).replace("/", "\\"))}
            records.update(StartupValue(hive, registry, view, name, value)
                           for name, value, _ in entries if name.casefold() in names)
            records.update(StartupValue(hive, approved, view, name, value)
                           for name, value, _ in startup_apps._values(hive, approved, view)
                           if name.casefold() in names and isinstance(value, bytes))
        if shortcut is not None and label == "HKCU":
            key = startup_apps._APPROVED + r"\StartupFolder"
            records.update(StartupValue(hive, key, view, name, value)
                           for name, value, _ in startup_apps._values(hive, key, view)
                           if name.casefold() == shortcut.name.casefold() and isinstance(value, bytes))
    return tuple(sorted(records, key=lambda row: (row.hive, row.key, row.name)))


def plan_removal(root: Path | None = None) -> RemovalPlan:
    root = (root or config.ROOT).resolve()
    if not backup._regular(root / "main.py") or not backup._regular(root / "assistant.py"):
        raise ValueError("Mira klasörü doğrulanamadı.")
    shortcut = _shortcut(root)
    folders = tuple(root / name for name in ("data", "models") if os.path.lexists(root / name))
    if any(not backup._regular(folder, directory=True) for folder in folders):
        raise ValueError("Mira veri klasörü güvenli bir klasör değil.")
    return RemovalPlan(root, shortcut, _startup_values(root, shortcut), folders)


def _delete_startup(row: StartupValue) -> None:
    import winreg

    with winreg.OpenKey(row.hive, row.key, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE | row.view) as key:
        if winreg.QueryValueEx(key, row.name)[0] != row.value:
            raise ValueError("Başlangıç kaydı değişti.")
        winreg.DeleteValue(key, row.name)


def apply_removal(plan: RemovalPlan, *, confirmed: bool = False) -> Result:
    if confirmed is not True:
        return Result(False, "Kaldırmak için onay gerekiyor.")
    try:
        if plan != plan_removal(plan.root):
            raise ValueError("Kaldırma planı değişti. Yeni plan isteyin.")
        for folder in plan.folders:
            fileops._trash(folder)
        for value in plan.startup:
            _delete_startup(value)
        if plan.shortcut is not None:
            fileops._trash(plan.shortcut)
    except (OSError, ValueError, ImportError) as exc:
        return Result(False, "Kaldırma tamamlanamadı. Kalan öğeler için yeni plan isteyin.", str(exc))
    return Result(True, "Plandaki Mira öğelerini kaldırdım.")


def _removal_signature(plan: RemovalPlan) -> str:
    return hashlib.sha256(repr(plan).encode("utf-8")).hexdigest()


def remove_after_exit(plan: RemovalPlan, *, confirmed: bool = False) -> Result:
    """Mira'nın açık günlük ve model dosyaları kapanınca onaylanan planı uygula."""
    if confirmed is not True:
        return Result(False, "Kaldırmak için onay gerekiyor.")
    try:
        subprocess.Popen([sys.executable, "-m", "tools.portable", str(os.getpid()), _removal_signature(plan)],
                         cwd=plan.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as exc:
        return Result(False, "Kaldırmayı başlatamadım.", str(exc))
    return Result(True, "Mira kapanınca kaldırma başlayacak.")


def _after_exit(pid: int, signature: str) -> Result:
    import pywintypes
    import win32api
    import win32con
    import win32event

    try:
        try:
            process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
        except pywintypes.error as exc:
            if exc.winerror != 87:  # Süreç kapanmış ve kimliği artık geçerli olmayabilir.
                raise
        else:
            with process:
                if win32event.WaitForSingleObject(process, 60_000) != win32event.WAIT_OBJECT_0:
                    return Result(False, "Mira kapanmadığı için kaldırma başlamadı.")
        plan = plan_removal()
        if _removal_signature(plan) != signature:
            return Result(False, "Kaldırma planı değişti. Yeni plan isteyin.")
        return apply_removal(plan, confirmed=True)
    except (OSError, ValueError, ImportError, pywintypes.error) as exc:
        return Result(False, "Kaldırma tamamlanamadı.", str(exc))


if __name__ == "__main__" and len(sys.argv) == 3:
    import ctypes

    result = _after_exit(int(sys.argv[1]), sys.argv[2])
    ctypes.windll.user32.MessageBoxW(None, result.say, "Mira", 0x40 if result.ok else 0x30)
