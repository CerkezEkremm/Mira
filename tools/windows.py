"""Üst düzey pencereleri listeleme/kapatma (ctypes, ek paket yok)."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

from tools import Result

_u32 = ctypes.windll.user32
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
WM_CLOSE = 0x0010


def windows() -> list[tuple[int, int, str]]:
    """Görünür, başlıklı pencereler: (hwnd, pid, başlık)."""
    out: list[tuple[int, int, str]] = []

    def cb(hwnd, _):
        if _u32.IsWindowVisible(hwnd):
            n = _u32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                _u32.GetWindowTextW(hwnd, buf, n + 1)
                pid = wintypes.DWORD()
                _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                out.append((hwnd, pid.value, buf.value))
        return True

    _u32.EnumWindows(_EnumProc(cb), 0)
    return out


def close(hwnd: int) -> bool:
    """Kibarca kapat (kaydedilmemiş belge varsa uygulama kendisi sorar)."""
    return bool(_u32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


def is_open(hwnd: int) -> bool:
    return bool(_u32.IsWindow(hwnd))


def close_all_targets() -> list[tuple[int, int, str]]:
    """Toplu işlem için bağımsız uygulama pencerelerinin anlık listesini al."""
    import win32con
    import win32gui

    protected_classes = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "MiraOrb", "MiraTray"}
    targets = []
    for hwnd, pid, title in windows():
        if pid == os.getpid() or title in {"Mira", "M.I.R.A.", "Program Manager", "Windows Giriş Deneyimi"}:
            continue
        try:
            if win32gui.GetClassName(hwnd) in protected_classes or win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                continue
            if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
                continue
        except win32gui.error:
            continue
        targets.append((hwnd, pid, title))
    return targets


def close_all(targets: list[tuple[int, int, str]]) -> Result:
    """Onay anından sonra açılan pencerelere dokunmadan normal kapatma isteği gönder."""
    current = {(hwnd, pid) for hwnd, pid, _ in close_all_targets()}
    selected = [(hwnd, pid) for hwnd, pid, _ in targets if (hwnd, pid) in current]
    if not selected:
        return Result(False, "Onay bekleyen pencereler artık açık değil.")
    sent = sum(close(hwnd) for hwnd, _ in selected)
    if sent:
        time.sleep(0.8)
    remaining = {(hwnd, pid) for hwnd, pid, _ in windows()}
    left = sum(window in remaining for window in selected)
    if not left:
        return Result(True, f"{len(selected)} pencere kapandı.")
    return Result(False, f"{len(selected) - left} pencere kapandı, {left} pencere hâlâ açık.",
                  f"{sent}/{len(selected)} kapatma isteği gönderildi.")


def minimize_all() -> None:
    """Win+D: masaüstünü göster."""
    VK_LWIN, VK_D, UP = 0x5B, 0x44, 0x0002
    for vk, fl in ((VK_LWIN, 0), (VK_D, 0), (VK_D, UP), (VK_LWIN, UP)):
        _u32.keybd_event(vk, 0, fl, 0)


# ---------- pencere yönetimi: küçült / büyüt / eski boyut / öne getir ----------
_SHELL = {"Program Manager", "Mira", "M.I.R.A.", "Windows Giriş Deneyimi", "Ayarlar"}
_ACTIONS = {"minimize": (6, "küçültüldü"), "maximize": (3, "büyütüldü"), "restore": (9, "eski boyutuna döndü"),
            "focus": (9, "öne getirildi")}


def _proc_name(pid: int) -> str:
    import psutil
    try:
        return psutil.Process(pid).name().removesuffix(".exe").lower()
    except psutil.Error:
        return ""


def find(name: str) -> list[tuple[int, str]]:
    """Ada göre pencereler (z sırasıyla): süreç adı ya da başlık eşleşir. "chromeu" → chrome."""
    from tools.apps import ALIASES, _variants
    from textutil import fold

    keys = [fold(ALIASES.get(v, v)) for v in _variants(name)]
    out = []
    for hwnd, pid, title in windows():
        proc, t = fold(_proc_name(pid)), fold(title)
        if any(k and (k in proc or proc.startswith(k) or k in t) for k in keys) and title not in _SHELL:
            out.append((hwnd, title))
    return out


def active() -> tuple[int, str] | None:
    """Mira dışındaki en öndeki pencere (Mira'ya konuşurken 'bu pencereyi küçült' ondan önceki pencereyi kastetir)."""
    for hwnd, _, title in windows():
        if title not in _SHELL and not _u32.IsIconic(hwnd):
            return hwnd, title
    return None


def _focus(hwnd: int) -> None:
    # Windows başka sürecin öne geçmesini engeller; Alt tuşuna basılmış gibi yapmak izin verir
    VK_MENU, UP = 0x12, 0x0002
    _u32.keybd_event(VK_MENU, 0, 0, 0)
    _u32.keybd_event(VK_MENU, 0, UP, 0)
    _u32.SetForegroundWindow(hwnd)


def act(action: str, name: str = ""):
    """action: minimize | maximize | restore | focus. name boşsa en öndeki pencere."""
    if name:
        hits = find(name)
        if not hits:
            return Result(False, f"Açık bir {name} penceresi bulamadım.")
        hwnd, title = hits[0]
    else:
        hit = active()
        if hit is None:
            return Result(False, "Öne alınacak bir pencere bulamadım.")
        hwnd, title = hit
    cmd, done = _ACTIONS[action]
    _u32.ShowWindow(hwnd, cmd)
    if action == "focus":
        _focus(hwnd)
    time.sleep(0.15)
    ok = is_open(hwnd) and {"minimize": lambda: _u32.IsIconic(hwnd), "maximize": lambda: _u32.IsZoomed(hwnd),
          "restore": lambda: not _u32.IsIconic(hwnd) and not _u32.IsZoomed(hwnd),
          "focus": lambda: _u32.GetForegroundWindow() == hwnd}[action]()
    short = title if len(title) <= 40 else title[:37] + "…"
    return Result(bool(ok), f"{short} {done}." if ok else "Pencere komutunun sonucunu doğrulayamadım.")


# ---------- yerleşim: ekranın yarısı, monitörler, kaybolan pencereler, çalışma düzeni ----------
def monitors() -> list[dict]:
    """Monitörler soldan sağa: {"work": (sol, üst, sağ, alt), "primary": bool}."""
    import win32api
    out = []
    for h, _, _ in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(h)
        out.append({"work": tuple(info["Work"]), "primary": bool(info["Flags"] & 1)})
    return sorted(out, key=lambda m: m["work"][0])


def _rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _monitor_of(hwnd: int, mons: list[dict]) -> int:
    x0, y0, x1, y1 = _rect(hwnd)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    for i, m in enumerate(mons):
        l, t, r, b = m["work"]
        if l <= cx < r and t <= cy < b:
            return i
    return next((i for i, m in enumerate(mons) if m["primary"]), 0)


def _move(hwnd: int, l: int, t: int, r: int, b: int) -> None:
    _u32.ShowWindow(hwnd, 9)                                  # büyütülmüşse önce normale al
    _u32.MoveWindow(hwnd, l, t, r - l, b - t, True)


def _target(name: str) -> tuple[int, str] | None:
    hits = find(name) if name else ([active()] if active() else [])
    return hits[0] if hits else None


def place(where: str, name: str = "", screen: str = "") -> Result:
    """where: left | right | monitor. screen (monitor için): sağ | sol | ana | diğer | 1, 2…"""
    hit = _target(name)
    if hit is None:
        return Result(False, f"Açık bir {name} penceresi bulamadım." if name else "Taşınacak bir pencere bulamadım.")
    hwnd, title = hit
    short = title if len(title) <= 40 else title[:37] + "…"
    mons = monitors()
    cur = _monitor_of(hwnd, mons)
    if where in ("left", "right"):
        l, t, r, b = mons[cur]["work"]
        mid = (l + r) // 2
        _move(hwnd, *((l, t, mid, b) if where == "left" else (mid, t, r, b)))
        return Result(True, f"{short} ekranın {'sol' if where == 'left' else 'sağ'} yarısında.")
    if len(mons) < 2:
        return Result(False, "Tek ekran bağlı; taşıyacak başka ekran yok.")
    idx = {"sol": 0, "sağ": len(mons) - 1, "ana": next(i for i, m in enumerate(mons) if m["primary"]),
           "diğer": (cur + 1) % len(mons)}.get(screen)
    if idx is None:
        idx = int(screen) - 1 if screen.isdigit() and 0 < int(screen) <= len(mons) else (cur + 1) % len(mons)
    if idx == cur:
        return Result(True, f"{short} zaten o ekranda.")
    zoomed = _u32.IsZoomed(hwnd)
    (sl, st, sr, sb), (dl, dt, dr, db) = mons[cur]["work"], mons[idx]["work"]
    x0, y0, x1, y1 = _rect(hwnd)
    w, h = min(x1 - x0, dr - dl), min(y1 - y0, db - dt)
    nx = dl + min(max(0, x0 - sl), dr - dl - w)               # aynı göreli konum, ekrana sığdır
    ny = dt + min(max(0, y0 - st), db - dt - h)
    _move(hwnd, nx, ny, nx + w, ny + h)
    if zoomed:
        _u32.ShowWindow(hwnd, 3)
    return Result(_monitor_of(hwnd, mons) == idx, f"{short} diğer ekrana taşındı.")


def rescue() -> Result:
    """Ekran dışında kalan pencereleri (monitör çıkarılınca) ana ekrana getir."""
    mons = monitors()
    primary = next(m for m in mons if m["primary"])["work"]
    moved = []
    for hwnd, _, title in windows():
        if title in _SHELL or _u32.IsIconic(hwnd):
            continue
        x0, y0, x1, y1 = _rect(hwnd)
        if x1 - x0 < 50 or y1 - y0 < 50:
            continue
        visible = any(x0 < r - 40 and x1 > l + 40 and y0 < b - 40 and y0 >= t - 20 for l, t, r, b in
                      (m["work"] for m in mons))
        if not visible:
            l, t, r, b = primary
            w, h = min(x1 - x0, r - l), min(y1 - y0, b - t)
            _move(hwnd, l + 40, t + 40, l + 40 + w, t + 40 + h)
            moved.append(title)
    if not moved:
        return Result(True, "Kaybolmuş pencere yok; hepsi ekranlarda.")
    return Result(True, f"{len(moved)} pencereyi ana ekrana getirdim.", "\n".join(moved))


def layout_save(name: str, path) -> Result:
    import json

    import psutil
    items = []
    for hwnd, pid, title in close_all_targets():
        if _u32.IsIconic(hwnd):
            continue
        try:
            exe = psutil.Process(pid).exe()
        except psutil.Error:
            continue
        items.append({"exe": exe, "title": title, "rect": _rect(hwnd), "max": bool(_u32.IsZoomed(hwnd))})
    if not items:
        return Result(False, "Kaydedilecek açık pencere yok.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[name] = items
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return Result(True, f"{len(items)} pencerenin yerini '{name}' düzeni olarak kaydettim.")


def layout_load(name: str, path, wait_s: float = 8.0) -> Result:
    """Kayıtlı düzeni kur: açık olmayan uygulamaları açar, pencereleri kaydedilen yere taşır."""
    import json

    import psutil
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    items = data.get(name)
    if not items:
        saved = ", ".join(data) or "hiç"
        return Result(False, f"'{name}' adında bir düzen yok. Kayıtlı düzenler: {saved}.")

    def by_exe() -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for hwnd, pid, _ in close_all_targets():
            try:
                out.setdefault(psutil.Process(pid).exe().lower(), []).append(hwnd)
            except psutil.Error:
                pass
        return out

    have = by_exe()
    for exe in {i["exe"] for i in items if i["exe"].lower() not in have and os.path.exists(i["exe"])}:
        os.startfile(exe)
    end = time.monotonic() + wait_s
    while time.monotonic() < end and any(i["exe"].lower() not in have for i in items):
        time.sleep(0.4)
        have = by_exe()
    placed, used = 0, set()
    for i in items:
        free = [h for h in have.get(i["exe"].lower(), []) if h not in used]
        if not free:
            continue
        hwnd = free[0]
        used.add(hwnd)
        _move(hwnd, *i["rect"])
        if i["max"]:
            _u32.ShowWindow(hwnd, 3)
        placed += 1
    missing = len(items) - placed
    return Result(placed > 0, f"'{name}' düzeni kuruldu." if not missing else
                  f"{placed} pencere yerleşti, {missing} tanesi açılamadı.")
