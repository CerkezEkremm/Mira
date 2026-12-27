"""Uygulama açma/kapatma. Açınca pencere ya da süreç belirene kadar beklenip doğrulanır.

Bilinen uygulamalar elle eşlenir; diğerleri Başlat menüsü kısayollarından ada göre bulunur.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import psutil

import config
from tools import Result
from tools import windows as win
from textutil import fold

# ad → (başlatma komutu, doğrulama: süreç adı ya da pencere başlığında geçen metin)
KNOWN: dict[str, tuple[str, str]] = {
    "chrome": ("chrome", "chrome.exe"),
    "not defteri": ("notepad", "notepad.exe"),
    "hesap makinesi": ("calc", "calculatorapp.exe"),
    "dosya gezgini": ("explorer", "title:Dosya Gezgini"),
    "görev yöneticisi": ("taskmgr", "taskmgr.exe"),
    "ayarlar": ("ms-settings:", "systemsettings.exe"),
    "komut istemi": ("cmd", "title:cmd.exe"),
    "paint": ("mspaint", "mspaint.exe"),
    "denetim masası": ("control", "title:Denetim Masası"),
}
_HOME = Path(os.environ["USERPROFILE"])
# klasörler: ad → yol (OneDrive yönlendirmesi varsa Windows'un bildirdiği yol kullanılır)
FOLDERS = {"indirilenler": "Downloads", "belgeler": "Documents", "masaüstü": "Desktop", "resimler": "Pictures",
           "müzik": "Music", "videolar": "Videos"}
ALIASES = {
    "krom": "chrome", "google chrome": "chrome", "tarayıcı": "chrome", "internet tarayıcısı": "chrome", "notepad": "not defteri", "hesap": "hesap makinesi",
    "gezgin": "dosya gezgini", "dosyalar": "dosya gezgini", "görev": "görev yöneticisi",
    "terminal": "komut istemi", "cmd": "komut istemi",
    "etki": "edge", "ec": "edge", "eç": "edge",      # Whisper "Edge'i" → "etkiyi" (2026-12-11 gerçek test)
    "cloud": "claude", "klod": "claude", "clod": "claude",  # Whisper "Claude" → "Cloud" (2026-12-20)
}
_START = [Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs",
          Path(os.environ["PROGRAMDATA"]) / r"Microsoft\Windows\Start Menu\Programs"]
_shortcuts: dict[str, Path] | None = None


def shortcuts() -> dict[str, Path]:
    """Başlat menüsü: katlanmış ad → .lnk (ilk çağrıda bir kez taranır)."""
    global _shortcuts
    if _shortcuts is None:
        _shortcuts = {}
        for d in _START:
            for p in d.rglob("*.lnk"):
                if "uninstall" not in p.stem.lower() and "kaldır" not in p.stem.lower():
                    _shortcuts.setdefault(fold(p.stem), p)
    return _shortcuts


_store: dict[str, tuple[str, str]] | None = None


def store_apps() -> dict[str, tuple[str, str]]:
    """Microsoft Store uygulamaları (Netflix, WhatsApp…): .lnk'leri yok, shell:AppsFolder'dan okunur.
    katlanmış ad → (görünen ad, AppID). Yalnız okuma; ilk çağrıda bir kez (~0,3 sn)."""
    global _store
    if _store is None:
        _store = {}
        try:
            import win32com.client
            for item in win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder").Items():
                if "!" in (item.Path or ""):
                    _store.setdefault(fold(item.Name), (item.Name, item.Path))
        except Exception:
            pass
    return _store


def _running(check: str) -> set[int]:
    if check.startswith("title:"):
        t = check[6:].lower()
        return {h for h, _, title in win.windows() if t in title.lower()}
    return {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == check}


def _app_presence(check: str) -> tuple[set[int], set[int]]:
    if check.startswith("title:"):                    # yalnız başlıkla tanınan: pencere başlığında ad geçer
        title = check[6:].lower()
        return set(), {hwnd for hwnd, _, t in win.windows() if title and title in t.lower()}
    pids = _running(check)
    return pids, {hwnd for hwnd, pid, _ in win.windows() if pid in pids}


def _wait_for(predicate, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while True:
        if predicate():
            return True
        remaining = end - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.15, remaining))


def _variants(name: str) -> list[str]:
    """Belirtme eki adayları: "not defterini" → [not defterini, not defterin, not defteri], "spotifyı" → […, spotify]."""
    key = fold(name)
    out = [key]
    for n in (1, 2):
        if len(key) - n >= 3:
            out.append(key[:-n])
    return out


def resolve(name: str) -> tuple[str, str | None, str | None]:
    """(görünen ad, komut ya da .lnk yolu, doğrulama). Bulunamazsa komut None."""
    cands = [fold(ALIASES.get(v, v)) for v in _variants(name)]
    configured = config.load().get("apps", {})
    paths = {fold(label): (label, Path(value)) for label, value in configured.items() if isinstance(value, str)}
    for key in cands:
        if key in paths:
            label, path = paths[key]
            if path.is_absolute() and path.suffix.lower() == ".exe" and path.is_file():
                return label, str(path), path.name.lower()
        for k, (cmd, check) in KNOWN.items():
            if fold(k) == key:
                return k, cmd, check
    sc = shortcuts()
    for key in cands:
        hit = sc.get(key) or next((p for n, p in sc.items() if n.startswith(key + " ") or key in n.split()), None)
        if hit:
            return hit.stem, str(hit), None
    store = store_apps()
    for key in cands:
        hit = store.get(key) or next((v for n, v in store.items() if n.startswith(key + " ") or key in n.split()), None)
        if hit:
            return hit[0], f"shell:AppsFolder\\{hit[1]}", f"title:{hit[0]}"
    near = _closest(cands, list(KNOWN) + list(sc))
    if near:                                      # Whisper adı biraz yanlış duydu: tek ve çok yakın aday
        if near in KNOWN:
            return near, *KNOWN[near]
        return sc[near].stem, str(sc[near]), None
    return _bare(name), None, None


def _bare(name: str) -> str:
    """Bulunamayan adın yalın hali (ek atılmış): 'Spotify'ı' → 'spotify'."""
    import re
    return re.sub(r"['’]\w{1,4}$", "", fold(name)).strip() or fold(name)


def _closest(cands: list[str], names: list[str], cutoff: float = 0.8) -> str | None:
    """Ses benzerliği yüksek tek ad (difflib oranı ≥ 0,8 ve ikinciden belirgin önde); kısa adlarda kullanılmaz."""
    import difflib
    best = []
    for key in cands:
        if len(key) < 6:
            continue
        for n in names:
            r = difflib.SequenceMatcher(None, key, _sound(n)).ratio()
            r = max(r, difflib.SequenceMatcher(None, _sound(key), _sound(n)).ratio())
            best.append((r, n))
    best.sort(reverse=True)
    if not best or best[0][0] < cutoff:
        return None
    second = next((r for r, n in best if n != best[0][1]), 0)
    return best[0][1] if best[0][0] - second >= 0.06 else None


def _sound(s: str) -> str:
    """Türkçe kulağa göre yazım: 'visual studio code' ≈ 'vijual stüdyo kod'."""
    s = fold(s)
    for a, b in (("code", "kod"), ("kodu", "kod"), ("ç", "c"), ("ş", "s"), ("ğ", ""), ("ı", "i"), ("ö", "o"),
                 ("ü", "u"), ("w", "v"), ("q", "k"), ("x", "ks"), ("isual", "izyu"), ("io", "yo"), ("ie", "iye")):
        s = s.replace(a, b)
    return s


def executable(cmd: str) -> Path | None:
    """Başlatma komutunun hedefini, uygulamayı açmadan doğrula."""
    import winreg

    path = Path(cmd)
    if path.suffix.lower() == ".lnk":
        import pythoncom
        from win32com.client import Dispatch

        pythoncom.CoInitialize()
        try:
            path = Path(os.path.expandvars(Dispatch("WScript.Shell").CreateShortcut(cmd).TargetPath))
        except pythoncom.com_error:
            return None
        finally:
            pythoncom.CoUninitialize()
    if path.is_absolute():
        return path if path.is_file() else None
    exe = path.name if path.suffix else path.name + ".exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe) as key:
                target = Path(os.path.expandvars(winreg.QueryValueEx(key, "")[0]).strip('"'))
                if target.is_file():
                    return target
        except OSError:
            continue
    hit = shutil.which(exe)
    return Path(hit) if hit else None


def _known_folder(sub: str) -> Path:
    """Windows'un gerçek klasör yolu (Masaüstü/Belgeler OneDrive'a taşınmış olabilir)."""
    import winreg
    names = {"Downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "Documents": "Personal", "Desktop": "Desktop",
             "Pictures": "My Pictures", "Music": "My Music", "Videos": "My Video"}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, names[sub])[0]))
    except OSError:
        return _HOME / sub


def open_recycle_bin() -> Result:
    try:
        os.startfile("shell:RecycleBinFolder")
    except OSError as e:
        return Result(False, "Geri Dönüşüm Kutusu açılamadı.", str(e))
    return Result(True, "Geri Dönüşüm Kutusu açıldı.")


def open_folder(name: str) -> Result:
    key = fold(name)
    sub = next((v for k, v in FOLDERS.items() if key.startswith(k)), None)
    if sub is None:
        return Result(False, f"{name} klasörünü bilmiyorum.")
    path = _known_folder(sub)
    if not path.is_dir():
        return Result(False, f"{path} bulunamadı.")
    before = {h for h, _, _ in win.windows()}
    os.startfile(path)
    end = time.monotonic() + 3
    while time.monotonic() < end:
        time.sleep(0.15)
        if {h for h, _, _ in win.windows()} - before:
            return Result(True, f"{path.name} klasörü açıldı.")
    return Result(False, f"{path.name} klasörü açılmış görünmüyor.")


SITES = {
    "netflix": ("Netflix", "https://www.netflix.com/browse"), "youtube": ("YouTube", "https://www.youtube.com"),
    "instagram": ("Instagram", "https://www.instagram.com"), "twitter": ("X", "https://x.com"),
    "x": ("X", "https://x.com"), "facebook": ("Facebook", "https://www.facebook.com"),
    "gmail": ("Gmail", "https://mail.google.com"), "whatsapp web": ("WhatsApp Web", "https://web.whatsapp.com"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"), "github": ("GitHub", "https://github.com"),
    "twitch": ("Twitch", "https://www.twitch.tv"), "disney": ("Disney+", "https://www.disneyplus.com"),
    "disney plus": ("Disney+", "https://www.disneyplus.com"), "prime video": ("Prime Video", "https://www.primevideo.com"),
    "amazon prime": ("Prime Video", "https://www.primevideo.com"), "exxen": ("Exxen", "https://www.exxen.com"),
    "blutv": ("BluTV", "https://www.blutv.com"), "tabii": ("Tabii", "https://www.tabii.com"),
    "google drive": ("Google Drive", "https://drive.google.com"), "drive": ("Google Drive", "https://drive.google.com"),
    "google": ("Google", "https://www.google.com"), "haritalar": ("Google Haritalar", "https://maps.google.com"),
    "google haritalar": ("Google Haritalar", "https://maps.google.com"), "reddit": ("Reddit", "https://www.reddit.com"),
}


def site(name: str) -> tuple[str, str] | None:
    key = re.sub(r"(?:ı|i|u|ü|yı|yi|yu|yü|nı|ni|nu|nü|e|a|ye|ya)$", "", fold(name)) if fold(name) not in SITES \
        else fold(name)
    return SITES.get(fold(name)) or SITES.get(key)


def open_app(name: str, wait_s: float = 4.0) -> Result:
    label, cmd, check = resolve(name)
    if cmd is None:
        from tools import games
        if g := games.find(name):
            return games.launch(g)
        if s := site(name):                                    # "Netflix'i aç": uygulama yoksa site
            try:
                os.startfile(s[1])
            except OSError as e:
                return Result(False, f"{s[0]} açılamadı.", str(e))
            return Result(True, f"{s[0]} tarayıcıda açıldı.")
        return Result(False, f"{name} adında bir uygulama bulamadım.")
    launcher = None
    try:
        if not check:
            target = executable(cmd)
            check = target.name.lower() if target and target.suffix.lower() == ".exe" else f"title:{label}"
        procs_before, wins_before = _app_presence(check)
        if cmd.lower().endswith(".lnk") or ":" in cmd or Path(cmd).is_absolute():
            os.startfile(cmd)
        else:
            launcher = subprocess.Popen(["cmd", "/c", "start", "", cmd], creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as e:
        return Result(False, f"{label} açılamadı.", str(e))
    return _verify_open(label, check, launcher, procs_before, wins_before, wait_s)


def _verify_open(label: str, check: str, launcher, procs_before: set[int], wins_before: set[int],
                 wait_s: float) -> Result:
    def appeared():
        if launcher is not None and (code := launcher.poll()) not in (None, 0):
            raise OSError(f"Başlatma çıkış kodu: {code}")
        procs, wins = _app_presence(check)
        return bool(procs - procs_before or wins - wins_before)

    try:
        if _wait_for(appeared, wait_s):
            return Result(True, f"{label} açıldı.")
    except (OSError, psutil.Error) as e:
        return Result(False, f"{label} açılışı doğrulanamadı.", str(e))
    return Result(False, f"Açma komutunu verdim, {label} açılışını doğrulayamadım.")


def close_app(name: str, wait_s: float = 4.0) -> Result:
    label, cmd, check = resolve(name)
    if cmd is None:
        return Result(False, f"{name} adında bir uygulama bulamadım.")
    procname = check if check and check.endswith(".exe") else None
    if check is None:
        return Result(False, f"{label} için kapatma desteklenmiyor.")
    pids, hwnds = _app_presence(check)
    if not hwnds:
        say = f"{label} arka planda çalışıyor." if pids else f"{label} için açık pencere bulamadım."
        return Result(False, say)
    sent = [win.close(hwnd) for hwnd in hwnds]
    if not all(sent):
        return Result(False, f"{label} için kapatma isteği gönderilemedi.")

    def closed():
        return not any(win.is_open(hwnd) for hwnd in hwnds)

    try:
        if _wait_for(closed, wait_s):
            if not procname:
                return Result(True, f"{label} penceresi kapatıldı.")
            if _wait_for(lambda: not _running(procname), 1.0):
                return Result(True, f"{label} kapatıldı.")
            # Spotify, Discord, Steam: pencere kapanır, uygulama tepside sürer — yalan "kapandı" deme, bekletme de
            return Result(True, f"{label} penceresi kapandı; uygulama arka planda çalışmaya devam ediyor.")
    except (OSError, psutil.Error) as e:
        return Result(False, f"{label} kapanışı doğrulanamadı.", str(e))
    return Result(False, f"Kapatma komutunu verdim, {label} kapanışını doğrulayamadım.")


# ---------- dosya türünden açma: "PDF okuyucuyu aç", "resimleri açan programı aç" ----------
TYPE_EXT = {"pdf": ".pdf", "word": ".docx", "belge": ".docx", "excel": ".xlsx", "tablo": ".xlsx", "sunum": ".pptx",
            "resim": ".jpg", "fotoğraf": ".jpg", "foto": ".jpg", "video": ".mp4", "film": ".mp4", "müzik": ".mp3",
            "şarkı": ".mp3", "metin": ".txt", "zip": ".zip", "arşiv": ".zip", "rar": ".rar"}


def _assoc(ext: str, what: int) -> str:
    import ctypes
    from ctypes import wintypes
    size = wintypes.DWORD(1024)
    buf = ctypes.create_unicode_buffer(1024)
    hr = ctypes.windll.shlwapi.AssocQueryStringW(0, what, ext, None, buf, ctypes.byref(size))
    return buf.value if hr == 0 else ""


def open_for_type(kind: str) -> Result:
    """Türün varsayılan uygulamasını aç (Windows dosya ilişkilendirmesi)."""
    ext = TYPE_EXT.get(kind)
    if not ext:
        return Result(False, f"{kind} için hangi uygulamanın açılacağını bilmiyorum.")
    exe, name = _assoc(ext, 2), _assoc(ext, 4)          # ASSOCSTR_EXECUTABLE, ASSOCSTR_FRIENDLYAPPNAME
    if not exe:                                         # Store uygulaması: yol yok, adıyla aç
        return open_app(name) if name else Result(False, f"{ext} dosyalarını açan bir uygulama ayarlı değil.")
    if exe.lower().endswith("openwith.exe"):
        return Result(False, f"{ext} dosyaları için varsayılan uygulama seçilmemiş.")
    label = name or Path(exe).stem
    check = Path(exe).name.lower()
    try:
        procs_before, wins_before = _app_presence(check)
        launcher = subprocess.Popen([exe], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    except OSError as e:
        return Result(False, f"{label} açılamadı.", str(e))
    return _verify_open(label, check, launcher, procs_before, wins_before, 4.0)
