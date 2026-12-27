"""Game Garaj Kontrol Merkezi: performans modunu oku ve değiştir.

Uygulamanın kendi ekranı Windows UI Automation ile kullanılır (insan tıklaması gibi, fare oynamaz);
böylece yalnız üreticinin izin verdiği ayarlar yapılabilir. Her değişiklikten sonra mod yeniden okunup doğrulanır.
"""
from __future__ import annotations

import subprocess
import time

from tools import Result

APP_ID = r"shell:AppsFolder\CCU.WinUI_wrbgcf7aesyd8!App"
PROCESS = "CCUWinUI.exe"
TITLE = "Oyun Merkezi"

# mod adı → (düğme kimliği, söylenecek ad)
MODES = {
    "ofis": ("OfficeModeButton", "Ofis modu"),
    "dengeli": ("GamingModeButton", "Dengeli mod"),
    "turbo": ("TurboSilentSubModeButton", "Turbo sessiz mod"),
    "turbo_oc": ("TurboOverClockSubModeButton", "Turbo hız aşırtma modu"),
    "ozel": ("CustomModeButton", "Özel mod"),
}
TURBO_MAIN = "TurboModeButton"          # Turbo kapalıyken görünür; açılınca yerini alt modlar alır
OC_TOGGLE = "TurboSubModeOcToggle"
NOT_FOUND = "Kontrol Merkezi'ne ulaşamadım."
_installed: bool | None = None


def installed() -> bool:
    global _installed
    if _installed is None:
        from tools import apps
        _installed = any(APP_ID.endswith(path) for _, path in apps.store_apps().values())
    return _installed


def _window(launch: bool = True, wait_s: float = 25.0):
    """Kontrol Merkezi'nin ana penceresi (gerekirse açar; açılış ekranının bitmesini bekler)."""
    import psutil
    from pywinauto import Desktop

    def find():
        pids = [p.pid for p in psutil.process_iter(["name"]) if p.info["name"] == PROCESS]
        for pid in pids:
            w = Desktop(backend="uia").window(process=pid, title=TITLE)
            if w.exists(timeout=0.2) and w.child_window(auto_id=MODES["ofis"][0]).exists(timeout=0.2):
                return w
        return None

    w = find()
    if w is None and launch:
        subprocess.Popen(["explorer.exe", APP_ID])
        end = time.time() + wait_s
        while w is None and time.time() < end:
            time.sleep(0.5)
            w = find()
    return w


def current(launch: bool = True) -> str | None:
    """Seçili mod anahtarı (MODES), bilinmiyorsa None."""
    w = _window(launch)
    if w is None:
        return None
    for key, (aid, _) in MODES.items():
        c = w.child_window(auto_id=aid)
        if c.exists(timeout=0.3) and c.wrapper_object().is_selected():
            return key
    return None


def status() -> Result:
    key = current()
    if key is None:
        return Result(False, NOT_FOUND)
    return Result(True, f"Şu an {MODES[key][1]} açık.")


def set_mode(key: str) -> Result:
    if key not in MODES:
        return Result(False, "Bu modu bilmiyorum.")
    w = _window()
    if w is None:
        return Result(False, NOT_FOUND)
    aid, name = MODES[key]
    now = current(launch=False)
    if now == key:
        return Result(True, f"{name} zaten açık.")
    try:
        if key.startswith("turbo") and not (now or "").startswith("turbo"):
            w.child_window(auto_id=TURBO_MAIN).wrapper_object().select()
            w.child_window(auto_id=aid).wait("exists", timeout=5)
            if current(launch=False) == key:
                return Result(True, f"{name} açıldı.")
        w.child_window(auto_id=aid).wrapper_object().select()
    except Exception as e:
        return Result(False, f"{name} seçilemedi.", f"{type(e).__name__}: {e}")
    for _ in range(20):                          # servis birkaç yüz ms içinde uygular
        time.sleep(0.25)
        if current(launch=False) == key:
            return Result(True, f"{name} açıldı.")
    return Result(False, f"{name} seçildi ama doğrulayamadım.")


def set_oc(on: bool) -> Result:
    w = _window()
    if w is None:
        return Result(False, NOT_FOUND)
    c = w.child_window(auto_id=OC_TOGGLE)
    if not c.exists(timeout=1):
        return Result(False, "Hız aşırtma düğmesi yalnız Turbo modunda var.")
    e = c.wrapper_object()
    if bool(e.get_toggle_state()) == on:
        return Result(True, f"Hız aşırtma zaten {'açık' if on else 'kapalı'}.")
    e.toggle()
    time.sleep(0.5)
    ok = bool(e.get_toggle_state()) == on
    return Result(ok, f"Hız aşırtma {'açıldı' if on else 'kapatıldı'}." if ok else "Hız aşırtmayı değiştiremedim.")
