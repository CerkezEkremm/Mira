"""Cihaz ayarları: parlaklık, Wi-Fi / Bluetooth / uçak modu, kilit, gece ışığı, rahatsız etme, ekran görüntüsü.

Hepsi yönetici izni gerektirmez:
- parlaklık: WMI (root\\wmi WmiMonitorBrightness), süreç içinde, ~50 ms
- radyolar: Windows.Devices.Radios (WinRT) PowerShell üzerinden, ~1 sn
- gece ışığı / rahatsız etme: Windows bunlara API vermez; Ayarlar sayfası açılır, düğmeye UI Automation ile
  basılır, sonuç yeniden okunup doğrulanır, pencere kapatılır (~3 sn)
"""
from __future__ import annotations

import ctypes
import datetime as dt
import subprocess
import time
import winreg
from pathlib import Path

from tools import Result

_NO_WINDOW = subprocess.CREATE_NO_WINDOW


# ---------- parlaklık ----------
def _wmi():
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    return win32com.client.GetObject("winmgmts:root\\wmi")


def brightness(instance: str | None = None) -> int | None:
    try:
        for b in _wmi().ExecQuery("SELECT CurrentBrightness, InstanceName FROM WmiMonitorBrightness WHERE Active = TRUE"):
            if instance is None or b.InstanceName == instance:
                return int(b.CurrentBrightness)
    except Exception:
        return None
    return None


def set_brightness(pct: int) -> Result:
    pct = max(0, min(100, int(pct)))
    try:
        methods = list(_wmi().ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods WHERE Active = TRUE"))
        if not methods:
            return Result(False, "Bu ekranın parlaklığını ayarlayamıyorum.")
        m = methods[0]                                         # doğrudan çağrı parametre sırasını karıştırıyor
        instance = m.InstanceName
        params = m.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
        params.Properties_.Item("Timeout").Value = 1
        params.Properties_.Item("Brightness").Value = pct
        out = m.ExecMethod_("WmiSetBrightness", params)
        code = getattr(out, "ReturnValue", 0)                  # bazı sürücüler sonuç döndürmüyor; okuyarak doğrula
        if code not in (0, None):
            return Result(False, "Windows parlaklık ayarını uygulayamadı.", f"WMI dönüş kodu: {code}")
    except Exception as e:
        return Result(False, "Parlaklığı değiştiremedim.", str(e))
    time.sleep(0.15)
    now = brightness(instance)
    if now is None or abs(now - pct) > 2:
        return Result(False, f"Parlaklık yüzde {pct} istendi ama doğrulayamadım.")
    return Result(True, f"Parlaklık yüzde {now}.")


def change_brightness(delta: int) -> Result:
    now = brightness()
    if now is None:
        return Result(False, "Parlaklığı okuyamadım.")
    return set_brightness(now + delta)


def brightness_status() -> Result:
    now = brightness()
    return Result(now is not None, f"Parlaklık yüzde {now}." if now is not None else "Parlaklığı okuyamadım.")


def set_windows_theme(light: bool) -> Result:
    """Geçerli kullanıcının Windows ve uygulama renk modunu birlikte değiştir."""
    import win32con
    import win32gui

    path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    names = ("SystemUsesLightTheme", "AppsUseLightTheme")
    value, label = int(light), "açık" if light else "koyu"
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            for name in names:
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            if any(winreg.QueryValueEx(key, name) != (value, winreg.REG_DWORD) for name in names):
                return Result(False, "Windows renk modunu doğrulayamadım.")
    except OSError as e:
        return Result(False, "Windows renk modunu değiştiremedim.", str(e))

    try:
        win32gui.SendMessageTimeout(win32con.HWND_BROADCAST, win32con.WM_SETTINGCHANGE, 0,
                                    "ImmersiveColorSet", win32con.SMTO_ABORTIFHUNG, 300)
    except win32gui.error as e:
        return Result(True, f"Windows {label} mod ayarına geçti. Bazı pencereler sonra yenilenebilir.", str(e))
    return Result(True, f"Windows {label} moda geçti.")


# ---------- Wi-Fi / Bluetooth / uçak modu ----------
_RADIO_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$kinds = '__KINDS__'.Split(',')
$state = '__STATE__'
foreach ($r in $radios) {
  if ($state -ne '' -and $kinds -contains "$($r.Kind)") {
    Await ($r.SetStateAsync([Windows.Devices.Radios.RadioState]::$state)) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
  }
  "$($r.Kind)=$($r.State)"
}
"""
RADIO_NAMES = {"WiFi": "Wi-Fi", "Bluetooth": "Bluetooth"}


def _radios(kinds: tuple[str, ...] = (), on: bool | None = None) -> dict[str, bool]:
    script = _RADIO_PS.replace("__KINDS__", ",".join(kinds)).replace("__STATE__", "" if on is None else
                                                                        ("On" if on else "Off"))
    out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, timeout=20, creationflags=_NO_WINDOW).stdout
    states = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.strip().split("=", 1)
            states[k] = v == "On"
    return states


def set_radio(kind: str, on: bool) -> Result:
    """kind: WiFi | Bluetooth"""
    name = RADIO_NAMES[kind]
    try:
        states = _radios((kind,), on)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Result(False, f"{name} ayarına ulaşamadım.", str(e))
    if kind not in states:
        return Result(False, f"Bu bilgisayarda {name} bulamadım.")
    if states[kind] != on:
        return Result(False, f"{name} {'açılamadı' if on else 'kapatılamadı'}.")
    return Result(True, f"{name} {'açık' if on else 'kapalı'}.")


def airplane(on: bool) -> Result:
    """Uçak modu: tüm radyolar kapalı (açınca Wi-Fi geri açılır; Bluetooth'a dokunulmaz)."""
    kinds = ("WiFi", "Bluetooth") if on else ("WiFi",)
    try:
        states = _radios(kinds, not on)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Result(False, "Kablosuz ayarlarına ulaşamadım.", str(e))
    if on and any(states.get(k) for k in kinds):
        return Result(False, "Uçak modu tam açılamadı.")
    if not on and not states.get("WiFi"):
        return Result(False, "Wi-Fi geri açılamadı.")
    return Result(True, "Uçak modu açık; Wi-Fi ve Bluetooth kapalı." if on else "Uçak modu kapalı, Wi-Fi açık.")


def radio_status() -> Result:
    try:
        s = _radios()
    except (OSError, subprocess.TimeoutExpired):
        return Result(False, "Kablosuz durumunu okuyamadım.")
    parts = [f"{RADIO_NAMES[k]} {'açık' if v else 'kapalı'}" for k, v in s.items() if k in RADIO_NAMES]
    return Result(True, ", ".join(parts) + "." if parts else "Kablosuz bağdaştırıcı bulamadım.")


# ---------- kilit ----------
def lock() -> Result:
    ok = bool(ctypes.windll.user32.LockWorkStation())
    return Result(ok, "Bilgisayarı kilitledim." if ok else "Kilitleyemedim.")


# ---------- Ayarlar sayfası düğmeleri (gece ışığı, rahatsız etme) ----------
def _settings_window(page: str, wait_s: float = 8.0):
    from pywinauto import Desktop

    subprocess.Popen(["explorer.exe", page], creationflags=_NO_WINDOW)
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        time.sleep(0.25)
        w = Desktop(backend="uia").window(title_re="Ayarlar|Settings", class_name="ApplicationFrameWindow")
        if w.exists(timeout=0):
            return w
    return None


def _find(win, auto_id: str, wait_s: float = 5.0):
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        c = win.child_window(auto_id=auto_id)
        if c.exists(timeout=0):
            return c.wrapper_object()
        time.sleep(0.2)
    return None


NIGHT_ON, NIGHT_OFF = "SystemSettings_Display_BlueLight_ManualToggleOn_Button", \
    "SystemSettings_Display_BlueLight_ManualToggleOff_Button"
DND = "SystemSettings_Notifications_QuietHours_MuteNotification_Enabled_ToggleSwitch"


def night_light(on: bool) -> Result:
    import pythoncom

    pythoncom.CoInitialize()
    win = _settings_window("ms-settings:nightlight")
    if win is None:
        return Result(False, "Ayarlar açılmadı.")
    try:
        want, other = (NIGHT_ON, NIGHT_OFF) if on else (NIGHT_OFF, NIGHT_ON)
        btn = _find(win, want, 4)
        if btn is None:
            ok = _find(win, other, 1) is not None                # zaten istenen durumda
            return Result(ok, f"Gece ışığı zaten {'açık' if on else 'kapalı'}." if ok else "Gece ışığı düğmesini bulamadım.")
        btn.invoke()
        ok = _find(win, other, 3) is not None                    # düğme karşıtına döndüyse değişmiştir
        return Result(ok, f"Gece ışığı {'açık' if on else 'kapalı'}." if ok else "Gece ışığını doğrulayamadım.")
    finally:
        win.close()


def do_not_disturb(on: bool) -> Result:
    import pythoncom

    pythoncom.CoInitialize()
    win = _settings_window("ms-settings:notifications")
    if win is None:
        return Result(False, "Ayarlar açılmadı.")
    try:
        sw = _find(win, DND)
        if sw is None:
            return Result(False, "Rahatsız etme düğmesini bulamadım.")
        if bool(sw.get_toggle_state()) != on:
            sw.toggle()
            time.sleep(0.3)
        ok = bool(sw.get_toggle_state()) == on
        return Result(ok, f"Rahatsız etme {'açık' if on else 'kapalı'}." if ok else "Rahatsız etmeyi doğrulayamadım.")
    finally:
        win.close()


# ---------- ekran görüntüsü ----------
def _pictures() -> Path:
    from tools.apps import _known_folder

    try:
        return _known_folder("Pictures")
    except Exception:
        return Path.home() / "Pictures"


def screenshot() -> Result:
    from PIL import ImageGrab

    folder = _pictures() / "Ekran Görüntüleri"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Mira {dt.datetime.now():%Y-%m-%d %H.%M.%S}.png"
    try:
        ImageGrab.grab(all_screens=True).save(path)
    except Exception as e:
        return Result(False, "Ekran görüntüsü alamadım.", str(e))
    return Result(path.exists(), "Ekran görüntüsünü Resimler'deki Ekran Görüntüleri klasörüne kaydettim.", str(path))
