"""Windows ses uç noktaları ve doğrulamalı varsayılan cihaz seçimi."""
from __future__ import annotations

import subprocess

import comtypes
from pycaw.constants import AudioDeviceState, ERole
from pycaw.pycaw import AudioUtilities

from textutil import fold
from tools import Result

_FLOWS = {"output": (0, "Çıkış"), "input": (1, "Giriş")}
_ROLES = (ERole.eConsole, ERole.eMultimedia, ERole.eCommunications)
_ROLE_NAMES = ("sistem", "multimedya", "iletişim")
_STATES = {1: "etkin", 2: "devre dışı", 4: "mevcut değil", 8: "takılı değil"}
_ALIASES = {
    "kulaklik": ("headphone", "kulaklik", "headset", "airpods", "buds"),
    "hoparlor": ("speaker", "hoparlor"),
}
_BLUETOOTH_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
$info = [Windows.Devices.Enumeration.DeviceInformation,Windows.Devices.Enumeration,ContentType=WindowsRuntime]
$collection = [Windows.Devices.Enumeration.DeviceInformationCollection,Windows.Devices.Enumeration,ContentType=WindowsRuntime]
$classic = [Windows.Devices.Bluetooth.BluetoothDevice,Windows.Devices.Bluetooth,ContentType=WindowsRuntime]
$le = [Windows.Devices.Bluetooth.BluetoothLEDevice,Windows.Devices.Bluetooth,ContentType=WindowsRuntime]
foreach ($type in @($classic, $le)) {
    $selector = $type::GetDeviceSelectorFromConnectionStatus(1)
    $task = $asTask.MakeGenericMethod($collection).Invoke($null, @($info::FindAllAsync($selector)))
    $task.GetAwaiter().GetResult() | ForEach-Object { $_.Name }
}
"""


def _key(name: str) -> str:
    return fold(name).translate(str.maketrans("çğıöşü", "cgiosu"))


def _default(enumerator, flow: int, role: ERole):
    try:
        return enumerator.GetDefaultAudioEndpoint(flow, role.value)
    except comtypes.COMError as exc:
        if exc.hresult & 0xffffffff != 0x80070490:  # Windows bu rol için uç nokta bulamadı
            raise
        return None


def _default_ids(enumerator, flow: int) -> list[str | None]:
    return [ep.GetId() if ep else None for ep in (_default(enumerator, flow, role) for role in _ROLES)]


def _summary(output: str, microphone: str) -> str:
    return f"Varsayılan çıkış {output or 'yok'}, mikrofon {microphone or 'yok'}."


def _bluetooth_names() -> list[str]:
    out = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _BLUETOOTH_PS],
        capture_output=True, check=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return list(dict.fromkeys(name.strip() for name in out.stdout.decode("utf-8-sig").splitlines() if name.strip()))


def devices() -> Result:
    comtypes.CoInitialize()
    try:
        enumerator = AudioUtilities.GetDeviceEnumerator()
        lines, defaults, names = [], [], []
        for flow, label in _FLOWS.values():
            ids = _default_ids(enumerator, flow)
            default_name = ""
            endpoints = AudioUtilities.GetAllDevices(flow)
            if not endpoints:
                lines.append(f"{label}: cihaz yok")
            for dev in endpoints:
                name = dev.FriendlyName or dev.id
                names.append(_key(name))
                roles = [role for role, endpoint_id in zip(_ROLE_NAMES, ids) if endpoint_id == dev.id]
                default = f", varsayılan ({', '.join(roles)})" if roles else ""
                lines.append(f"{label}: {name} [{_STATES.get(dev.state.value, 'durum bilinmiyor')}{default}]")
                if dev.id == ids[1]:
                    default_name = name
            defaults.append(default_name)
    finally:
        comtypes.CoUninitialize()

    try:
        for name in _bluetooth_names():
            if not any(_key(name) in endpoint for endpoint in names):
                lines.append(f"Bluetooth: {name} [bağlı, aynı adla ses uç noktası bulunamadı]")
    except subprocess.CalledProcessError as exc:
        reason = exc.stderr.decode("utf-8", errors="replace").splitlines()
        lines.append(f"Bluetooth bağlantıları okunamadı: {reason[0] if reason else f'çıkış kodu {exc.returncode}'}")
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        lines.append(f"Bluetooth bağlantıları okunamadı: {exc}")
    return Result(True, _summary(*defaults), "\n".join(lines))


def status_say() -> Result:
    comtypes.CoInitialize()
    try:
        enumerator = AudioUtilities.GetDeviceEnumerator()
        names = []
        for flow, _ in _FLOWS.values():
            endpoint = _default(enumerator, flow, ERole.eMultimedia)
            device = AudioUtilities.CreateDevice(endpoint) if endpoint else None
            names.append((device.FriendlyName or device.id) if device else "")
        return Result(any(names), _summary(*names))
    finally:
        comtypes.CoUninitialize()


def set_default(kind: str, name: str) -> Result:
    query = _key(name)
    if kind not in _FLOWS or not query:
        return Result(False, "Hangi ses cihazını seçeyim?")
    flow, label = _FLOWS[kind]
    comtypes.CoInitialize()
    try:
        endpoints = AudioUtilities.GetAllDevices(flow, AudioDeviceState.Active.value)
        candidates = [(dev.id, dev.FriendlyName or dev.id) for dev in endpoints]
        matches = [(id_, title) for id_, title in candidates if _key(title) == query]
        if not matches:
            aliases = _ALIASES.get(query, (query,))
            matches = [(id_, title) for id_, title in candidates if any(a in _key(title) for a in aliases)]
        if not matches:
            return Result(False, f"{name} ile eşleşen etkin cihaz bulamadım.",
                          ", ".join(title for _, title in candidates))
        if len(matches) > 1:
            choices = ", ".join(title for _, title in matches)
            return Result(False, f"{choices}. Hangisini seçeyim?", choices)

        endpoint_id, title = matches[0]
        AudioUtilities.SetDefaultDevice(endpoint_id, roles=_ROLES)
        ids = _default_ids(AudioUtilities.GetDeviceEnumerator(), flow)
        if any(current != endpoint_id for current in ids):
            return Result(False, "Varsayılan ses cihazı değişikliğini doğrulayamadım.",
                          f"İstenen: {endpoint_id}, okunan: {dict(zip(_ROLE_NAMES, ids))}")
        return Result(True, f"{label} cihazı {title} olarak seçildi.")
    finally:
        comtypes.CoUninitialize()
