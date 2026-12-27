"""Mira'nın taşınabilir ZIP yedeği ve ayrı klasöre çıkarma."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import zlib
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import config
from tools import Result, apps

_MANIFEST = "MANIFEST.txt"
_SECRET = re.compile(r"\.env$|.*(?:secret|token)|auth|credentials", re.I)
_ARCHIVE = re.compile(r"mira-(\d{8}-\d{4})(?:-(\d+))?\.zip")
_ERRORS = (OSError, ValueError, BadZipFile, RuntimeError, EOFError, zlib.error)


def _folder() -> Path:
    return apps._known_folder("Documents") / "Mira Yedekleri"


def _regular(path: Path, directory: bool = False) -> bool:
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    # Bağlantılar ve Windows junction'ları proje dışına çıkabilir.
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)


def _local_file(name: str) -> Path | None:
    path = config.ROOT
    parts = name.split("/")
    for part in parts[:-1]:
        path /= part
        if not _regular(path, directory=True):
            return None
    path /= parts[-1]
    return path if _regular(path) else None


def _allowed(name: str) -> bool:
    parts = name.lower().split("/")
    return (parts[0] not in {"models", ".venv", ".git", _MANIFEST.lower()}
            and not any(_SECRET.match(part) or part in {"__pycache__", "logs", ".pytest_cache"} for part in parts)
            and parts[:2] not in (["data", "uyandirma"], ["data", "webview"], ["data", "ses_ornekleri"])
            # webview: pencerenin tarayıcı profili (çerezler, oturumlar) — hassas ve açıkken kilitli
            and not (parts[0] == "data" and re.search(r"\.log(?:\.|$)", parts[-1])))


def _walk(base: Path, *, filtered: bool = False):
    if not _regular(base, directory=True):
        return
    for folder, dirs, files in os.walk(base, onerror=_walk_error):
        parent = Path(folder)
        dirs[:] = [d for d in dirs if _regular(parent / d, directory=True)
                   and (not filtered or _allowed((parent / d).relative_to(config.ROOT).as_posix()))]
        for name in files:
            path = parent / name
            if _regular(path):
                yield path


def _walk_error(error: OSError) -> None:
    raise error


def _sources() -> dict[str, Path]:
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached"], cwd=config.ROOT, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).decode("utf-8").split("\0")
    names = set(filter(None, tracked))
    for folder in ("configs", "data"):
        names.update(p.relative_to(config.ROOT).as_posix() for p in _walk(config.ROOT / folder, filtered=True))
    return {name: path for name in sorted(names)
            if _allowed(name) and (path := _local_file(name)) is not None}


def _manifest(count: int) -> str:
    models = config.ROOT / "models"
    lines = [f"Dosya sayısı: {count}", "", "Yeniden indirilecek model klasörleri (bayt):"]
    if _regular(models, directory=True):
        for folder in sorted(models.iterdir()):
            if _regular(folder, directory=True):
                lines.append(f"{folder.name}\t{sum(p.stat().st_size for p in _walk(folder))}")
    if len(lines) == 3:
        lines.append("Yerel model klasörü bulunamadı.")
    lines.extend(("", "Şifre veya anahtar içerebilecek adlar: .env, *secret*, *token*, auth*, credentials*.",
                  "Bu adlar, sanal ortam, uyandırma ve ses örnekleri, pencere tarayıcı profili (çerezler) ve günlükler arşiv "
                  "dışındadır."))
    return "\n".join(lines) + "\n"


def _numbered(path: Path, number: int) -> Path:
    return path.with_name(f"{path.stem}-{number}{path.suffix}") if number else path


def backup(dest: str | Path | None = None) -> Result:
    """Hedef klasöre veya açıkça verilen ZIP yoluna yazar."""
    try:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        target = Path(dest) if dest is not None else _folder()
        explicit = target.suffix.lower() == ".zip" and not target.is_dir()
        if not explicit:
            target /= f"mira-{stamp}.zip"
        target = target.resolve()
        sources = {name: path for name, path in _sources().items() if path != target}
        target.parent.mkdir(parents=True, exist_ok=True)
        # Arşiv tamamlanınca yayınla. Eşzamanlı yedekler birbirinin üzerine yazmaz.
        with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            staging = Path(temp.name)
        try:
            with ZipFile(staging, "w", ZIP_DEFLATED) as archive:
                for name, path in sources.items():
                    archive.write(path, name)
                archive.writestr(_MANIFEST, _manifest(len(sources)))
            number = 0
            while True:
                path = _numbered(target, number)
                try:
                    if os.name == "nt":
                        staging.rename(path)
                    else:
                        os.link(staging, path)
                    break
                except FileExistsError:
                    if explicit:
                        raise
                    number += 1
        finally:
            staging.unlink(missing_ok=True)
    except (*_ERRORS, subprocess.SubprocessError) as error:
        return Result(False, "Yedeği oluşturamadım.", str(error))
    return Result(True, "Yedeği aldım. Şifre veya anahtar içerebilecek adları dışarıda bıraktım.",
                  f"{path}\n{len(sources)} dosya. Dışarıda: .env, *secret*, *token*, auth*, credentials*.")


def _members(archive: ZipFile) -> list[str]:
    names = archive.namelist()
    seen = set()
    for name in names:
        parts = name.split("/")
        if (re.search(r'[<>:"\\|?*\x00-\x1f]', name)
                or any(not part or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
                       for part in parts)
                or name.casefold() in seen):
            raise ValueError(f"Geçersiz arşiv yolu: {name!r}")
        seen.add(name.casefold())
    for name in names:
        parts = name.casefold().split("/")
        if any("/".join(parts[:i]) in seen for i in range(1, len(parts))):
            raise ValueError(f"Çakışan arşiv yolu: {name!r}")
    if _MANIFEST not in names:
        raise ValueError("MANIFEST.txt bulunamadı.")
    names.remove(_MANIFEST)
    manifest = archive.read(_MANIFEST).decode("utf-8")
    count = re.match(r"Dosya sayısı: (\d+)\n", manifest)
    if not count or int(count[1]) != len(names):
        raise ValueError("Dosya sayısı manifestle eşleşmiyor.")
    return names


def _digest(stream) -> bytes:
    return hashlib.file_digest(stream, "sha256").digest()


def verify(zip_path: str | Path) -> Result:
    try:
        with ZipFile(zip_path) as archive:
            if (bad := archive.testzip()) is not None:
                raise BadZipFile(f"Bozuk dosya: {bad}")
            names = _members(archive)
            sample = "Arşivde örnek çıkarılabilecek dosya yok."
            if names:
                name, source = next(((name, path) for name in names if (path := _local_file(name)) is not None),
                                    (names[0], None))
                with TemporaryDirectory() as folder:
                    extracted = archive.extract(name, folder)
                    if source is not None:
                        with open(extracted, "rb") as actual, source.open("rb") as expected:
                            if _digest(actual) != _digest(expected):
                                raise ValueError(f"Örnek dosya kaynakla eşleşmiyor: {name}")
                sample = (f"Kaynakla eşleşen örnek: {name}" if source is not None
                          else f"Çıkarılan örnek: {name}. Karşılaştırılabilecek yerel kaynak bulunamadı.")
    except _ERRORS as error:
        return Result(False, "Yedeği doğrulayamadım.", str(error))
    return Result(True, "Yedeği doğruladım.", f"{zip_path}\n{len(names)} dosya. {sample}")


def _backups() -> list[tuple[datetime, int, Path]]:
    found = []
    for path in _folder().glob("mira-*.zip"):
        match = _ARCHIVE.fullmatch(path.name)
        if match and _regular(path):
            try:
                date = datetime.strptime(match[1], "%Y%m%d-%H%M")
            except ValueError:
                continue
            found.append((date, int(match[2] or 0), path))
    return sorted(found, reverse=True)


def _select(*, yesterday: bool = False) -> tuple[datetime, Path] | None:
    day = datetime.now().date() - timedelta(days=1)
    return next(((date, path) for date, _, path in _backups() if not yesterday or date.date() == day), None)


def latest() -> Result:
    try:
        item = _select()
    except OSError as error:
        return Result(False, "Son yedeği bulamadım.", str(error))
    if item is None:
        return Result(False, "Henüz yedek yok.")
    date, path = item
    return Result(True, f"Son yedek {date:%d.%m.%Y} saat {date:%H:%M}.", str(path))


def list_backups() -> Result:
    try:
        found = _backups()
        folder = _folder()
    except OSError as error:
        return Result(False, "Yedekleri listeleyemedim.", str(error))
    if not found:
        return Result(False, "Henüz yedek yok.", str(folder))
    lines = [f"{date:%d.%m.%Y %H:%M}  {path.name}" for date, _, path in found]
    return Result(True, f"Mira Yedekleri klasöründe {len(found)} yedek var.", "\n".join([str(folder), *lines]))


def restore_plan(zip_path: str | Path) -> Result:
    try:
        with ZipFile(zip_path) as archive:
            differences = []
            for name in _members(archive):
                source = _local_file(name)
                if source is None:
                    differences.append(f"Eksik: {name}")
                    continue
                with archive.open(name) as saved, source.open("rb") as current:
                    if _digest(saved) != _digest(current):
                        differences.append(f"Değişmiş: {name}")
    except _ERRORS as error:
        return Result(False, "Yedek planını hazırlayamadım.", str(error))
    return Result(True, f"{len(differences)} farklı dosya var. Yedeği ayrı bir klasöre çıkarabilirim.",
                  "\n".join([str(zip_path), *differences]))


def extract_to_side(zip_path: str | Path) -> Result:
    try:
        with ZipFile(zip_path) as archive:
            names = _members(archive)
            base = _folder() / f"geri-{datetime.now():%Y%m%d-%H%M}"
            base.parent.mkdir(parents=True, exist_ok=True)
            number = 0
            while True:
                target = _numbered(base, number)
                try:
                    target.mkdir()
                    break
                except FileExistsError:
                    number += 1
            try:
                for name in [*names, _MANIFEST]:
                    path = target.joinpath(*name.split("/"))
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(name) as source, path.open("xb") as dest:
                        shutil.copyfileobj(source, dest)
            except _ERRORS:
                shutil.rmtree(target)
                raise
    except _ERRORS as error:
        return Result(False, "Yedeği ayrı klasöre çıkaramadım.", str(error))
    return Result(True, "Yedeği ayrı bir klasöre çıkardım.", str(target))


def use_latest(action, *, yesterday: bool = False) -> Result:
    try:
        item = _select(yesterday=yesterday)
    except OSError as error:
        return Result(False, "Yedeği bulamadım.", str(error))
    if item is None:
        return Result(False, "Düne ait yedek bulunamadı." if yesterday else "Henüz yedek yok.")
    return action(item[1])
