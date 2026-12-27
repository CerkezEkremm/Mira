"""Planlı dosya işlemleri ve geri alma günlüğü."""
from __future__ import annotations

import json
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from uuid import uuid4

import config
from textutil import fold
from tools import Result, files

_LOCK = Lock()
_VERB = {"copy": "kopyalandı", "move": "taşındı", "rename": "yeniden adlandırıldı",
         "trash": "Geri Dönüşüm Kutusu'na atıldı"}
_FUTURE = {"copy": "kopyalanacak", "move": "taşınacak", "rename": "yeniden adlandırılacak"}
_PLACE = {"Desktop": "Masaüstü", "Downloads": "İndirilenler", "Documents": "Belgeler",
          "Pictures": "Resimler", "Videos": "Videolar", "Music": "Müzik"}


def _journal() -> Path:
    return config.resolve("data/dosya_islemleri.jsonl")


def _write(log, row: dict) -> None:
    log.write(json.dumps(row, ensure_ascii=False) + "\n")
    log.flush()
    os.fsync(log.fileno())


def _stamp(path: Path) -> tuple[int, ...]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Normal bir dosya değil: {path}")
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino


def _digest(path: Path, deadline: float = float("inf")) -> str:
    from hashlib import file_digest, sha256

    with path.open("rb") as stream:
        if deadline == float("inf"):
            return file_digest(stream, "sha256").hexdigest()
        digest = sha256()
        while time.monotonic() < deadline:
            chunk = stream.read(1024 ** 2)
            if not chunk:
                return digest.hexdigest()
            digest.update(chunk)
        raise TimeoutError("İçerik karşılaştırması süre sınırına ulaştı.")


def _fingerprint(path: Path) -> list:
    stamp = _stamp(path)
    digest = _digest(path)
    if _stamp(path) != stamp:
        raise ValueError(f"Dosya okunurken değişti: {path}")
    return [*stamp, digest]


def multiple_reference(source: str) -> bool:
    return bool(re.fullmatch(r"(?:bu|şu|o|bulduğun) dosyalar(?:ı)?|bunları|onları|hepsini", fold(source)))


def _sources(source: str, recent: list[Path]) -> tuple[list[Path], str, str]:
    t = fold(source)
    if re.fullmatch(r"(?:bu|şu|o) dosya(?:yı|nın)?|bunu|şunu|onu|dosyayı|dosyanın", t):
        return recent[:1], "", ""
    if multiple_reference(source):
        return recent, "", ""
    folder, rest = "", source.strip()
    for prefix in re.finditer(r"\S+(?:\s+|$)", source):
        if (key := files.folder_key(source[:prefix.end()])):
            folder, rest = key, source[prefix.end():].strip()
            break
        if prefix.end() >= len(source) or fold(source[:prefix.end()]) != "masa":
            break
    t = fold(rest)
    kind = next((k for k in sorted(files.KINDS, key=len, reverse=True)
                 if re.fullmatch(rf"{k}(?:ler|lar)?(?:ı|i|u|ü|yı|yi|yu|yü)?(?: dosyalar?[ıi]?)?",
                                 re.sub(r"^(tüm|bütün) ", "", t))), "")
    bulk = bool(kind and re.search(r"(?:ler|lar)(?:[ıi])?(?: |$)", t))
    bulk = bulk or bool(folder and re.fullmatch(r"(?:(?:tüm|bütün) )?dosyaları", t))
    if bulk:
        return files._scan(files.Query(kind=kind, folder=folder), None, float("inf")), folder, kind

    name = re.sub(r"\s+(?:dosyasını|dosyası|dosyanın)$", "", rest, flags=re.I).strip()
    name = re.sub(r"['’](?:y?[ıiuü]|n[ıiuü]n)$", "", name, flags=re.I).strip("\"'“”")
    named = Path(name)
    if named.is_absolute() and not folder:
        return ([named] if named.is_file() else []), "", ""
    if not name:
        return [], folder, kind
    candidates = files._scan(files.Query(kind=kind, folder=folder), None, float("inf"))
    if not kind:
        exact = [p for p in candidates if p.name.casefold() == name.casefold()]
        candidates = exact or ([p for p in candidates if fold(p.stem) == fold(name)] if not named.suffix else [])
    if len(candidates) > 1:
        raise ValueError("Birden fazla eşleşme var. Dosyanın tam adını ve konumunu söyler misiniz?")
    return candidates, folder, kind


@dataclass
class Plan:
    kind: str
    items: list[tuple[Path, Path | None, tuple[int, ...]]]
    say: str
    detail: str
    collisions: list[str]

    @property
    def confirm(self) -> bool:
        return self.kind == "trash" or len(self.items) > 1


def _available(target: Path, reserved: set[Path]) -> Path:
    candidate = target
    n = 2
    while candidate in reserved or os.path.lexists(candidate):
        candidate = target.with_stem(f"{target.stem} ({n})")
        n += 1
    return candidate


def plan(kind: str, source: str, recent: list[Path], folder: str = "", name: str = "") -> Plan:
    from tools.apps import _known_folder

    paths, origin, file_kind = _sources(source, recent)
    if not paths:
        raise ValueError("İşlem için dosya bulamadım.")
    destination = ""
    if kind in ("copy", "move"):
        destination = files.folder_key(folder)
        if not destination:
            raise ValueError("Hedef klasörü tanıyamadım.")
    directory = _known_folder(destination).resolve(strict=True) if destination else None
    return plan_paths(kind, paths, directory, name, origin, destination, file_kind)


def plan_paths(kind: str, paths: list[Path], directory: Path | None, name: str = "",
               origin: str = "", destination: str = "", file_kind: str = "") -> Plan:
    """Önceden seçilmiş dosyalar için aynı çakışma ve geri alma kurallarını kullan."""
    paths = list(dict.fromkeys(p.absolute() for p in paths))
    if not paths:
        raise ValueError("İşlem için dosya bulamadım.")
    if kind in ("copy", "move") and (directory is None or not directory.is_dir()):
        raise ValueError("Hedef klasör bulunamadı.")
    if kind == "rename":
        if len(paths) != 1:
            raise ValueError("Yeniden adlandırmak için bir dosya seçin.")
        if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((" ", ".")) or Path(name).is_reserved():
            raise ValueError("Bu ad Windows dosya adı olarak kullanılamaz.")
    items, reserved, collisions = [], set(), []
    for p in paths:
        stamp = _stamp(p)
        target = None
        if kind != "trash":
            wanted = (p.with_name(name if Path(name).suffix else name + p.suffix)
                      if kind == "rename" else directory / p.name)
            if wanted == p and kind != "copy":
                if kind == "rename" and wanted.name != p.name:   # yalnız büyük/küçük harf değişiyor
                    target = wanted
                else:
                    continue
            else:
                target = _available(wanted, reserved)
            reserved.add(target)
            if target != wanted:
                collisions.append(target.name)
        items.append((p, target, stamp))
    if not items:
        raise ValueError("Dosyalar zaten belirtilen ad ve konumda.")
    detail = "\n".join(f"{old} → {new or 'Geri Dönüşüm Kutusu'}" for old, new, _ in items)
    count = len(items)
    if kind == "trash":
        say = f"{count} dosya Geri Dönüşüm Kutusu'na atılacak. " + ", ".join(p.name for p, _, _ in items) + "."
    else:
        size = sum(stamp[0] for _, _, stamp in items)
        amount = f"{size / 1_000_000:.3g} MB".replace(".", ",") if size >= 1_000_000 else f"{size} bayt"
        locations = " ".join(filter(None, (_PLACE[origin] + " klasöründen" if origin else "",
                                           _PLACE[destination] + " klasörüne" if destination else "")))
        label = file_kind.upper() if file_kind else "dosya"
        say = f"{count} {label}, toplam {amount}, {locations} {_FUTURE[kind]}.".replace("  ", " ")
    if collisions:
        say += " Çakışma için yeni adlar: " + ", ".join(collisions) + "."
    return Plan(kind, items, say + " Onaylıyor musunuz?", detail, collisions)


def _copy(old: Path, new: Path) -> None:
    import win32file
    from pywintypes import error

    try:
        win32file.CopyFile(str(old), str(new), True)  # hedef varsa Windows işlemi reddeder
    except error as e:
        raise OSError(str(e)) from e


def _move(old: Path, new: Path) -> None:
    try:
        old.rename(new)  # Windows'ta var olan hedefi değiştirmez
    except OSError as e:
        if e.winerror != 17:  # farklı birim
            raise
        _copy(old, new)
        try:
            old.unlink()
        except OSError:
            new.unlink()
            raise


def _trash(path: Path) -> Path:
    import pythoncom
    from win32com.shell import shell, shellcon

    class Sink:
        _com_interfaces_ = [shell.IID_IFileOperationProgressSink]
        _public_methods_ = ["PreDeleteItem", "PostDeleteItem"]
        recycled = None

        def PreDeleteItem(self, flags, item):
            if not flags & shellcon.TSF_DELETE_RECYCLE_IF_POSSIBLE:
                from win32com.server.exception import COMException

                raise COMException(desc="Geri dönüşüm kutusu kullanılamıyor.", scode=-2147467260)

        def PostDeleteItem(self, flags, item, result, created):
            if result == 0 and created is not None:
                self.recycled = Path(created.GetDisplayName(shellcon.SIGDN_FILESYSPATH))

    pythoncom.CoInitialize()
    try:
        sink = Sink()
        callback = pythoncom.WrapObject(sink, shell.IID_IFileOperationProgressSink)
        job = pythoncom.CoCreateInstance(shell.CLSID_FileOperation, None, pythoncom.CLSCTX_INPROC_SERVER,
                                         shell.IID_IFileOperation)
        # FOFX_RECYCLEONDELETE, FOFX_EARLYFAILURE: kutu kullanılamazsa işlemi durdur.
        job.SetOperationFlags(0x00080000 | 0x00100000 | shellcon.FOF_ALLOWUNDO | shellcon.FOF_NOERRORUI |
                              shellcon.FOF_SILENT | shellcon.FOF_NOCONFIRMATION)
        pidl, _ = shell.SHParseDisplayName(str(path), 0)
        job.DeleteItem(shell.SHCreateItemFromIDList(pidl, shell.IID_IShellItem), callback)
        job.PerformOperations()
        if job.GetAnyOperationsAborted() or sink.recycled is None:
            raise OSError("Dosya Geri Dönüşüm Kutusu'na alınamadı.")
        return sink.recycled
    except pythoncom.com_error as e:
        raise OSError(str(e)) from e
    finally:
        pythoncom.CoUninitialize()


def execute(plan: Plan) -> Result:
    with _LOCK:
        completed = 0
        try:
            for old, new, stamp in plan.items:
                if _stamp(old) != stamp or (new is not None and new != old and os.path.lexists(new)):
                    raise ValueError(f"Plan hazırlandıktan sonra dosya ya da hedef değişti: {old}")
            path = _journal()
            path.parent.mkdir(parents=True, exist_ok=True)
            batch = uuid4().hex
            with path.open("a", encoding="utf-8") as log:
                for old, new, stamp in plan.items:
                    fingerprint = _fingerprint(old)
                    if tuple(fingerprint[:-1]) != stamp:
                        raise ValueError(f"Dosya plan hazırlandıktan sonra değişti: {old}")
                    if plan.kind == "trash":
                        new = _trash(old)
                    elif plan.kind == "copy":
                        _copy(old, new)
                    else:
                        _move(old, new)
                    completed += 1
                    _write(log, {"batch": batch, "kind": plan.kind, "old": str(old), "new": str(new),
                                 "fingerprint": [*_stamp(new), fingerprint[-1]]})
        except (OSError, ValueError) as e:
            return Result(False, f"Dosya işlemi tamamlanamadı. {completed} dosyada işlem yapıldı.", str(e))
    say = f"{completed} dosya {_VERB[plan.kind]}."
    if plan.collisions:
        say += " Çakışma nedeniyle kullanılan adlar: " + ", ".join(plan.collisions) + "."
    return Result(True, say, plan.detail)


def _restore(old: Path, recycled: Path) -> None:
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        folder = Dispatch("Shell.Application").NameSpace(10)
        item = next((item for item in folder.Items() if Path(item.Path) == recycled), None)
        if item is None:
            raise OSError("Dosya Geri Dönüşüm Kutusu'nda bulunamadı.")
        item.InvokeVerb("undelete")
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if old.is_file() and not recycled.exists():
                return
            time.sleep(0.05)
        raise OSError("Geri Dönüşüm Kutusu'ndan geri yükleme doğrulanamadı.")
    except pythoncom.com_error as e:
        raise OSError(str(e)) from e
    finally:
        pythoncom.CoUninitialize()


def undo(kind: str = "") -> Result:
    with _LOCK:
        path = _journal()
        if not path.exists():
            return Result(False, "Geri alınacak dosya işlemi yok.")
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        undone = {(row["batch"], row["new"]) for row in rows if row.get("undone")}
        active = [r for r in rows if not r.get("undone") and (r["batch"], r["new"]) not in undone
                  and (not kind or r["kind"] == kind)]
        if not active:
            return Result(False, "Geri alınacak dosya işlemi yok.")
        batch = [r for r in reversed(active) if r["batch"] == active[-1]["batch"]]
        for row in batch:
            old, new = Path(row["old"]), Path(row["new"])
            try:
                unchanged = _fingerprint(new) == row["fingerprint"]
            except (OSError, ValueError):
                unchanged = False
            if not unchanged:
                return Result(False, f"Hedef değişmiş ya da kayıp. {new.name} geri alınamadı.", str(new))
            if row["kind"] != "copy" and old != new and os.path.lexists(old):
                return Result(False, f"Eski konumda {old.name} zaten var.", str(old))
        completed = 0
        try:
            with path.open("a", encoding="utf-8") as log:
                for row in batch:
                    old, new = Path(row["old"]), Path(row["new"])
                    if row["kind"] == "copy":
                        _trash(new)
                    elif row["kind"] == "trash":
                        _restore(old, new)
                    else:
                        _move(new, old)
                    completed += 1
                    _write(log, {"batch": row["batch"], "new": row["new"], "undone": True})
        except (OSError, ValueError) as e:
            return Result(False, f"Geri alma tamamlanamadı. {completed} dosyada işlem geri alındı.", str(e))
    return Result(True, f"{completed} dosyada işlem geri alındı.",
                  "\n".join(f"{r['new']} → {r['old']}" for r in batch))


def dupes(deadline: float = float("inf")) -> Result:
    sizes: dict[int, list[Path]] = {}
    for folder in ("Downloads", "Documents"):
        for p in files._scan(files.Query(folder=folder), None, deadline - time.monotonic()):
            try:
                sizes.setdefault(_stamp(p)[0], []).append(p)
            except (OSError, ValueError):
                continue
    groups = []
    spare = 0
    for size, paths in sizes.items():
        if time.monotonic() >= deadline:
            break
        unique = list(dict.fromkeys(paths))
        if len(unique) < 2:
            continue
        hashes: dict[str, list[Path]] = {}
        for p in unique:
            if time.monotonic() >= deadline:
                break
            try:
                stamp = _stamp(p)
                digest = _digest(p, deadline)
                if stamp[0] == size and stamp == _stamp(p):
                    hashes.setdefault(digest, []).append(p)
            except (OSError, ValueError):
                continue
        for group in hashes.values():
            if len(group) > 1:
                groups.append(group)
                spare += size * (len(group) - 1)
    detail = "\n\n".join("\n".join(map(str, group)) for group in groups)
    if groups and deadline != float("inf"):
        detail += f"\nHer grupta bir kopya kalırsa diğerleri {spare} bayt tutuyor."
    say = f"{len(groups)} özdeş dosya grubu buldum." if groups else "Özdeş dosya bulamadım."
    if time.monotonic() >= deadline:
        say += " Özdeş dosya taraması süre sınırında durdu."
    return Result(True, say, detail)
