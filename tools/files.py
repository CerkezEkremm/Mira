"""Dosya bulma, açma, konumunu gösterme. Yalnız okur; taşıma/silme yok.

Önce Windows Arama dizini (hızlı, içerik araması da yapar), olmazsa kullanıcı klasörlerinde sınırlı tarama.
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from textutil import fold
from tools import Result

KINDS = {   # söylenen tür → uzantılar
    "pdf": ("pdf",), "word": ("docx", "doc", "rtf", "odt"), "belge": ("docx", "doc", "pdf", "txt", "rtf", "odt"),
    "excel": ("xlsx", "xls", "csv", "ods"), "tablo": ("xlsx", "xls", "csv", "ods"), "sunum": ("pptx", "ppt", "odp"),
    "powerpoint": ("pptx", "ppt"), "fotoğraf": ("jpg", "jpeg", "png", "heic", "webp"),
    "resim": ("jpg", "jpeg", "png", "heic", "webp", "gif", "bmp"), "ekran görüntü": ("png", "jpg"),
    "video": ("mp4", "mkv", "mov", "avi", "webm"), "müzik": ("mp3", "flac", "wav", "m4a", "ogg"),
    "şarkı": ("mp3", "flac", "m4a"), "zip": ("zip", "rar", "7z"), "arşiv": ("zip", "rar", "7z"),
    "yükleyici": ("exe", "msi"), "metin": ("txt", "md"),
}
_SKIP_DIRS = {"appdata", "node_modules", ".git", ".venv", "__pycache__", "$recycle.bin", "windows"}


@dataclass
class Query:
    words: str = ""             # ad ya da içerikte aranacak söz
    kind: str = ""              # KINDS anahtarı
    days: float | None = None   # son kaç gün (bugün=1, dün=2…)
    content: bool = False       # sözü dosyanın içinde ara
    folder: str = ""            # "Downloads" gibi; boş = tüm kullanıcı klasörleri
    newest: bool = False        # "en son …": tarihe göre en yeni
    suffixes: frozenset[str] = frozenset()


def home() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home())))


def stems(words: str) -> list[str]:
    """"mira raporunu" → ["mira", "rapor"]: eki at (kabaca), dosya adında parça olarak aranır."""
    return [w[: max(4, len(w) - 3)] if len(w) > 5 else w for w in fold(words).split()]


def search(q: Query, top: int = 5) -> list[Path]:
    try:
        found = _index(q, top)
    except Exception:           # dizin kapalı / erişilemiyor
        found = None
    return found if found is not None else _scan(q, top)


def _index(q: Query, top: int) -> list[Path]:
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    from tools.apps import _known_folder
    scope = (_known_folder(q.folder) if q.folder else home()).as_posix()
    where = [f"SCOPE='file:{scope}'", "System.FileAttributes <> ALL BITWISE 2"]  # gizli değil
    exts = q.suffixes or {"." + e for e in KINDS.get(q.kind, ())}
    if exts:
        where.append("(" + " OR ".join(f"System.FileExtension = '{e}'" for e in sorted(exts)) + ")")
    else:
        where.append("System.Kind <> 'folder'")
    for w in stems(q.words):
        w = w.replace("'", "''")
        where.append(f"CONTAINS(*, '\"{w}*\"')" if q.content else f"System.FileName LIKE '%{w}%'")
    if q.days:
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=q.days)
        where.append(f"System.DateModified >= '{since:%Y-%m-%d %H:%M:%S}'")
    sql = (f"SELECT TOP {top} System.ItemUrl FROM SystemIndex WHERE {' AND '.join(where)} "
           f"ORDER BY System.DateModified DESC")
    conn = win32com.client.Dispatch("ADODB.Connection")
    conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
    try:
        rs, _ = conn.Execute(sql)
        out = []
        while not rs.EOF:
            url = rs.Fields.Item(0).Value or ""
            if url.lower().startswith("file:"):
                p = Path(url[5:].lstrip("/").replace("/", "\\"))
                if p.exists() and not any(part.lower() in _SKIP_DIRS for part in p.parts):
                    out.append(p)
            rs.MoveNext()
        return out
    finally:
        conn.Close()


def _scan(q: Query, top: int | None, budget_s: float = 2.0) -> list[Path]:
    """Dizin yoksa: kullanıcı klasörlerini en çok budget_s saniye tara (içerik araması yok)."""
    from tools.apps import _known_folder
    roots = [_known_folder(q.folder)] if q.folder else [_known_folder(k) for k in
                                                        ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")]
    exts = q.suffixes or {"." + e for e in KINDS.get(q.kind, ())}
    words = stems(q.words)
    since = time.time() - q.days * 86400 if q.days else 0
    end = time.monotonic() + budget_s
    hits: list[tuple[float, Path]] = []
    stack = [r for r in dict.fromkeys(roots) if r.is_dir()]
    while stack and time.monotonic() < end:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if e.name.startswith(".") or e.name.lower() in _SKIP_DIRS:
                continue
            if e.is_dir(follow_symlinks=False):
                stack.append(Path(e.path))
                continue
            if exts and Path(e.name).suffix.lower() not in exts:
                continue
            if words and not all(w in fold(e.name) for w in words):
                continue
            try:
                if not e.is_file(follow_symlinks=False):
                    continue
                m = e.stat().st_mtime
            except OSError:
                continue
            if m >= since:
                hits.append((m, Path(e.path)))
    return [p for _, p in sorted(hits, reverse=True)[:top]]


_PLACES = {"Desktop": "masaüstünde", "Downloads": "indirilenlerde", "Documents": "belgelerde",
           "Pictures": "resimlerde", "Videos": "videolarda", "Music": "müzikte"}


def folder_key(name: str) -> str:
    from tools.apps import FOLDERS

    name = fold(name).replace("masa üstü", "masaüstü")
    endings = ("", "a", "e", "ya", "ye", "na", "ne", "da", "de", "ta", "te",
               "daki", "deki", "taki", "teki", "ndan", "dan", "den", "im", "ime", "imdeki", "me", "mdeki")
    return next((key for label, key in FOLDERS.items() if name == fold(key) or
                 name.startswith(label) and name[len(label):] in endings), "")


def where(p: Path) -> str:
    """Dosyanın yerini kısaca söyle: "masaüstünde", "OneDrive'da", "Proje klasöründe"."""
    from tools.apps import _known_folder
    for key, say in _PLACES.items():
        try:
            p.relative_to(_known_folder(key))
            return say
        except ValueError:
            pass
    if "onedrive" in str(p).lower():
        return "OneDrive'da"
    return f"{p.parent.name} klasöründe"


def when(p: Path, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    d = (now.date() - dt.datetime.fromtimestamp(p.stat().st_mtime).date()).days
    return "bugün" if d <= 0 else "dün" if d == 1 else f"{d} gün önce" if d < 30 else \
        f"{d // 30} ay önce" if d < 365 else f"{d // 365} yıl önce"


def describe(found: list[Path]) -> Result:
    if not found:
        return Result(False, "Böyle bir dosya bulamadım.")
    p = found[0]
    name = p.stem.replace("_", " ")
    first = f"{name}, {where(p)}, {when(p)} değiştirilmiş."
    say = (f"Buldum: {first} Açayım mı?" if len(found) == 1 else
           f"{len(found)} dosya buldum. En yenisi: {first} Açayım mı, yoksa diğerlerini mi söyleyeyim?")
    return Result(True, say, "\n".join(str(f) for f in found))


def open_file(p: Path) -> Result:
    if not p.exists():
        return Result(False, "Dosya artık orada değil.")
    os.startfile(p)
    return Result(True, f"{p.stem.replace('_', ' ')} açılıyor.")


def reveal(p: Path) -> Result:
    if not p.exists():
        return Result(False, "Dosya artık orada değil.")
    subprocess.Popen(["explorer", "/select,", str(p)])
    return Result(True, "Konumunu gösteriyorum.")
