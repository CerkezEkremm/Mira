"""Wi-Fi, fiziksel Ethernet ve yerel IP adreslerinin durumu."""
from __future__ import annotations

import ipaddress
import json
import socket
import subprocess

import psutil

from textutil import fold
from tools import Result

_ETHERNET_PS = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$names = @(Get-NetAdapter -Physical | Where-Object {
    $_.MediaConnectState -eq 1 -and $_.InterfaceOperationalStatus -eq 1 -and
    ($_.NdisPhysicalMedium -eq 14 -or ($_.NdisPhysicalMedium -eq 0 -and $_.NdisMedium -eq 0))
} | ForEach-Object { $_.Name })
ConvertTo-Json -InputObject $names -Compress
"""


def _run(*args: str) -> bytes:
    result = subprocess.run(args, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise OSError(_decode(result.stderr or result.stdout).strip() or f"{args[0]} çıkış kodu {result.returncode}")
    return result.stdout


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("oem", errors="replace")


def _read_wifi(text: str) -> list[tuple[str, str, int | None]]:
    interfaces = []
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key, value = fold(key).replace("ı", "i"), value.strip()
        if key in ("name", "ad", "adi", "isim"):
            interfaces.append({"name": value})
        elif not interfaces:
            continue
        elif key in ("state", "durum"):
            interfaces[-1]["state"] = fold(value)
        elif key == "ssid":
            interfaces[-1][key] = value
        elif key in ("signal", "sinyal"):
            interfaces[-1]["signal"] = value.strip(" %")
    networks = []
    for interface in interfaces:
        if interface.get("state") in ("connected", "bağlı", "bağlandı"):
            signal = interface.get("signal", "")
            networks.append((interface["name"], interface.get("ssid") or "adı okunamadı",
                             int(signal) if signal.isdecimal() and int(signal) <= 100 else None))
    if not any("state" in interface for interface in interfaces):
        normalized = fold(text)
        if not any(message in normalized for message in (
                "there is no wireless interface", "kablosuz arabirim yok", "kablosuz arabirim bulunmuyor",
                "wlan autoconfig service wlansvc is not running", "otomatik yapılandırma hizmeti wlansvc çalışmıyor")):
            raise ValueError(text.strip())
    return networks


def _ips(addresses: list) -> list[str]:
    ips = []
    for addr in addresses:
        if addr.family in (socket.AF_INET, socket.AF_INET6):
            ip = ipaddress.ip_address(addr.address.split("%", 1)[0])
            if not (ip.is_loopback or ip.is_unspecified):
                ips.append(addr.address)
    return ips


def status() -> Result:
    lines, summary, interfaces = [], [], []
    ok = True
    try:
        wifi = _read_wifi(_decode(_run("netsh", "wlan", "show", "interfaces")))
        for name, ssid, signal in wifi:
            level = f"sinyal yüzde {signal}" if signal is not None else "sinyal okunamadı"
            summary.append(f"Wi-Fi {ssid}, {level}")
            interfaces.append(name)
        if not wifi:
            summary.append("Wi-Fi bağlı değil")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        ok = False
        summary.append("Wi-Fi durumu okunamadı")
        lines.append(str(exc))

    try:
        ethernet = json.loads(_run("powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                   _ETHERNET_PS).decode("utf-8-sig"))
        summary.append("kablolu bağlantı var" if ethernet else "kablolu bağlantı yok")
        interfaces.extend(ethernet)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        ok = False
        summary.append("kablolu bağlantı durumu okunamadı")
        lines.append(str(exc))

    addresses = psutil.net_if_addrs()
    for name in dict.fromkeys(interfaces):
        ips = _ips(addresses.get(name, []))
        lines.append(f"{name}: IP {', '.join(ips)}" if ips else f"{name}: IP yok")
    if not ok:
        for name, state in psutil.net_if_stats().items():
            if state.isup and name not in interfaces:
                ips = _ips(addresses.get(name, []))
                if ips:
                    lines.append(f"{name}: yerel IP {', '.join(ips)}")
    say = ", ".join(summary) + "."
    return Result(ok, say, "\n".join([say, *lines]))
