"""Disk: ne doldurdu, nereden yer açılır (yalnız ölçer ve plan çıkarır; hiçbir şey silmez)."""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path

from tools import Result

GB = 1024 ** 3


def _home() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home())))


def _local() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(_home() / "AppData" / "Local")))


def size(path: Path, deadline: float, older_days: float = 0, exts: tuple[str, ...] = ()) -> tuple[int, bool]:
    """Klasör boyutu (bayt), süre bitti mi. older_days: yalnız o kadar gündür değişmemiş dosyalar."""
    total, stack, cutoff = 0, [path], time.time() - older_days * 86400
    while stack:
        if time.monotonic() > deadline:
            return total, True
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    stack.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    if exts and not e.name.lower().endswith(exts):
                        continue
                    st = e.stat(follow_symlinks=False)
                    if not older_days or st.st_mtime < cutoff:
                        total += st.st_size
            except OSError:
                pass
    return total, False


def _gb(n: int) -> str:
    v = n / GB
    return f"{v:.1f}".replace(".", ",") + " GB" if v < 10 else f"{v:.0f} GB"


def _amount(n: int) -> str:
    return _gb(n) if n >= GB else f"{n / 1024 ** 2:.2f} MB ({n} bayt)"


def installers():
    from tools.files import Query, _scan

    cutoff = time.time() - 30 * 86400
    rows = []
    for path in _scan(Query(folder="Downloads"), None, float("inf")):
        if path.suffix.lower() not in (".exe", ".msi", ".zip"):
            continue
        try:
            st = path.stat()
            if st.st_mtime < cutoff:
                rows.append((path, st.st_size))
        except OSError:
            continue
    return sorted(rows, key=lambda row: (-row[1], str(row[0])))


def installer_report(rows) -> Result:
    if not rows:
        return Result(True, "İndirilenler'de eski yükleyici adayı bulamadım.")
    total = sum(n for _, n in rows)
    return Result(True, f"İndirilenler'de 30 günden eski {len(rows)} yükleyici adayı var, toplam {_amount(total)}.",
                  "\n".join(f"{_amount(n)}  {path}" for path, n in rows))


def _drives():
    drives = {}
    for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{d}:\\"
        try:
            drives[root] = shutil.disk_usage(root)
        except OSError:
            continue
    return drives


def _categories() -> list[tuple[str, Path, str]]:
    """(ad, yol, tür) — tür: oyun | kişisel | yükleyici | önbellek | model | sistem."""
    from tools.apps import _known_folder
    home, local = _home(), _local()
    pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    return [
        ("Steam oyunları", pf86 / "Steam" / "steamapps" / "common", "oyun"),
        ("Epic oyunları", pf / "Epic Games", "oyun"),
        ("EA oyunları", pf / "EA Games", "oyun"),
        ("Videolar", _known_folder("Videos"), "kişisel"),
        ("Resimler", _known_folder("Pictures"), "kişisel"),
        ("Belgeler", _known_folder("Documents"), "kişisel"),
        ("Masaüstü", _known_folder("Desktop"), "kişisel"),
        ("İndirilenler", _known_folder("Downloads"), "kişisel"),
        ("Geçici dosyalar", local / "Temp", "önbellek"),
        ("Chrome önbelleği", local / "Google" / "Chrome" / "User Data" / "Default" / "Cache", "önbellek"),
        ("Edge önbelleği", local / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache", "önbellek"),
        ("pip önbelleği", local / "pip" / "cache", "önbellek"),
        ("NVIDIA önbelleği", local / "NVIDIA" / "DXCache", "önbellek"),
        ("Hugging Face modelleri", home / ".cache" / "huggingface", "model"),
        ("Ollama modelleri", home / ".ollama" / "models", "model"),
    ]


def overview(budget_s: float = 25.0) -> Result:
    """"Diski ne doldurdu?": diskler + en büyük bilinen klasörler, türüne göre."""
    drives = [f"{root[0]}: {_gb(u.free)} boş / {_gb(u.total)}" for root, u in _drives().items()]
    deadline = time.monotonic() + budget_s
    rows, cut = [], False
    for name, path, kind in _categories():
        if path.is_dir():
            n, late = size(path, deadline)
            cut |= late
            if n > GB // 2:
                rows.append((n, name, kind))
    rows.sort(reverse=True)
    if not rows:
        return Result(True, f"Bilinen klasörlerde büyük bir şey yok. {drives[0] if drives else ''}".strip())
    top = ", ".join(f"{name} {_gb(n)}" for n, name, _ in rows[:3])
    detail = "\n".join(drives + [f"{_gb(n):>8}  {name} ({kind})" for n, name, kind in rows])
    say = f"{drives[0].split(' /')[0].replace(':', ' diskinde')}. En çok yer tutanlar: {top}." if drives else \
        f"En çok yer tutanlar: {top}."
    if cut:
        say += " Taramayı süre sınırında kestim, gerçek boyutlar biraz daha büyük olabilir."
    return Result(True, say, detail)


def plan(goal_gb: float = 0, budget_s: float = 25.0, old_installers=None) -> Result:
    """"20 GB yer aç": adaylar, kazanılacak alan, geri alınabilir mi. Silmez; kararı kullanıcı verir."""
    from tools import fileops
    local = _local()
    deadline = time.monotonic() + budget_s
    candidates = [
        ("Geçici dosyalar (7 günden eski)", lambda: size(local / "Temp", deadline, older_days=7),
         "geri alınamaz ama güvenli"),
        ("Tarayıcı önbellekleri", lambda: (sum(size(p, deadline)[0] for p in (
            local / "Google" / "Chrome" / "User Data" / "Default" / "Cache",
            local / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache") if p.is_dir()), False),
         "tarayıcı kendisi yeniden oluşturur"),
        ("pip önbelleği", lambda: size(local / "pip" / "cache", deadline), "gerekirse yeniden indirilir"),
        ("NVIDIA gölgelendirici önbelleği", lambda: size(local / "NVIDIA" / "DXCache", deadline),
         "oyunların ilk açılışı biraz yavaşlar"),
        ("Geri dönüşüm kutusu", lambda: size(Path("C:/$Recycle.Bin"), deadline), "kalıcı silinir, geri alınamaz"),
    ]
    rows = []
    for name, measure, note in candidates:
        try:
            n, _ = measure()
        except OSError:
            continue
        if n > 200 * 1024 ** 2:
            rows.append((n, name, note))
    old = installers() if old_installers is None else old_installers
    report = installer_report(old)
    dupes = fileops.dupes(deadline)
    rows.sort(reverse=True)
    total = sum(n for n, _, _ in rows) + sum(n for _, n in old)
    detail = "\n".join([*(f"{_gb(n):>8}  {name} — {note}" for n, name, note in rows),
                        report.say, report.detail, dupes.say, dupes.detail])
    if dupes.detail:
        detail += "\nBir kopyayı çöp kutusuna göndermek için dosyanın tam yolunu söyleyin."
    say = f"Temizlik adayları yaklaşık {_amount(total)} tutuyor. {report.say} {dupes.say}"
    if goal_gb and total < goal_gb * GB:
        say += f" {goal_gb:.0f} GB'a yetmez; kalanı için oyun ya da video klasörlerine bakmak gerekir."
    say += " Henüz hiçbir şeyi silmedim; ayrıntılar yazılı listede."
    return Result(True, say, detail)


def _read(path):
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _games(drives):
    import json

    from tools.apps import _HOME
    import winreg

    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    steam = Path(os.environ.get("ProgramFiles(x86)", str(pf))) / "Steam"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        pass
    libraries = [steam, *(Path(d) / "Steam" for d in drives)]
    for root in list(libraries):
        libraries.extend(Path(p.replace("\\\\", "\\")) for p in re.findall(
            r'"path"\s+"([^"]+)"', _read(root / "steamapps" / "libraryfolders.vdf")))
    for library in dict.fromkeys(libraries):
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            fields = dict(re.findall(r'"(appid|name|installdir)"\s+"([^"]+)"', _read(manifest)))
            folder = fields.get("installdir")
            if folder and fields.get("appid") != "228980":
                yield "Steam", fields.get("name", folder), library / "steamapps" / "common" / folder

    pd = Path(os.environ.get("PROGRAMDATA", str(_HOME / "AppData")))
    for manifest in (pd / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests").glob("*.item"):
        try:
            row = json.loads(_read(manifest))
            if row.get("InstallLocation") and not row.get("bIsIncompleteInstall"):
                path = Path(row["InstallLocation"])
                yield "Epic", row.get("DisplayName") or path.name, path
        except (ValueError, AttributeError, TypeError):
            continue

    # EA özel kurulum yollarını Windows kaldırma kayıtlarında da yayımlayabilir.
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\EA Games", 0,
                                winreg.KEY_READ | view) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    title = winreg.EnumKey(key, i)
                    try:
                        with winreg.OpenKey(key, title) as game:
                            path = winreg.QueryValueEx(game, "Install Dir")[0]
                            if path:
                                yield "EA", title, Path(path)
                    except OSError:
                        continue
        except OSError:
            continue
    for launcher, folder in (("Steam", Path("Steam/steamapps/common")), ("Epic", Path("Epic Games")),
                             ("EA", Path("EA Games"))):
        roots = [pf / folder, *(Path(d) / folder for d in drives)]
        if launcher == "Steam":
            roots.extend(library / "steamapps" / "common" for library in libraries)
        for root in dict.fromkeys(roots):
            try:
                for path in root.iterdir():
                    if path.is_dir() and path.name != "Steamworks Shared":
                        yield launcher, path.name, path
            except OSError:
                continue


def game_move(name="") -> Result:
    from tools.apps import _variants
    from textutil import fold

    drives = _drives()
    space = [f"{root[0]} diskinde {_gb(u.free)} boş" for root, u in drives.items()]
    detail = "\n".join(space)
    games = {}
    for launcher, label, path in _games(drives):
        if path.is_dir():
            games.setdefault(path, (launcher, label))
    keys = {fold(variant) for variant in _variants(name)}
    matches = [(p, launcher, label) for p, (launcher, label) in games.items()
               if not name or keys.intersection((fold(label), fold(p.name)))]
    if len(matches) != 1:
        choices = "\n".join(f"{label} ({launcher}) — {p}" for p, launcher, label in matches)
        say = "Hangi oyunu taşımak istiyorsunuz?" if matches else "Oyun klasörü bulunamadı."
        return Result(False, say + (" " + ", ".join(space) + "." if space else ""), detail + "\n" + choices)
    path, launcher, label = matches[0]
    n, cut = size(path, time.monotonic() + 15)
    amount = ("en az " if cut else "") + _amount(n)
    steps = {
        "Steam": "1. Steam → Ayarlar → Depolama'da hedef diske kütüphane ekleyin.\n"
                 "2. Kaynak diski ve oyunu seçin.\n3. Taşı'ya basıp hedef kütüphaneyi seçin.",
        "Epic": "1. Epic Kütüphanesi'nde oyunun üç nokta menüsünü açın.\n"
                "2. Yönet bölümünde Taşı varsa hedefi seçin.\n"
                "3. Seçenek yoksa kayıtlarınızı kontrol edip Epic üzerinden hedef diske yeniden kurun.",
        "EA": "1. EA app Kütüphanesi'nde oyunun Yönet menüsünü açın.\n"
              "2. Taşı varsa hedefi seçin.\n"
              "3. Seçenek yoksa kayıtlarınızı kontrol edip EA app üzerinden hedef diske yeniden kurun.",
    }
    detail += f"\n{label} ({launcher}) — {path} — {amount}\n{steps[launcher]}"
    if not cut:
        targets = [root[0] for root, u in drives.items() if Path(root).drive != path.drive and u.free >= n]
        detail += "\nÖlçülen boyuta göre yeterli boş alana sahip diğer diskler: " + (", ".join(targets) or "yok")
    detail += "\nKurulum kaydının geçerli kalması için işlemi başlatıcıdan yapın."
    say = f"{label}, {launcher} kütüphanesinde {amount} tutuyor. " + ", ".join(space)
    return Result(True, say.rstrip(". ") + ". Taşıma adımlarını yazdım.", detail)
