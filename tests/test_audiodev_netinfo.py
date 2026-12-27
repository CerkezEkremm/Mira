import socket
import subprocess
from types import SimpleNamespace

import pytest

import commands
from tools import audiodev as audio, netinfo


@pytest.fixture
def sound(monkeypatch):
    monkeypatch.setattr(audio.comtypes, "CoInitialize", lambda: None)
    monkeypatch.setattr(audio.comtypes, "CoUninitialize", lambda: None)
    defaults = {(flow, role): "speaker" if flow == 0 else "mic" for flow in (0, 1) for role in range(3)}
    endpoints = [
        [("speaker", "Hoparlör", 1), ("buds", "Galaxy Buds", 1), ("wired", "Headphones", 8)],
        [("mic", "Mikrofon Dizisi", 1), ("usb", "USB Mikrofon", 1)],
    ]
    devices = {id_: SimpleNamespace(id=id_, FriendlyName=name, state=SimpleNamespace(value=state))
               for group in endpoints for id_, name, state in group}
    monkeypatch.setattr(audio.AudioUtilities, "GetAllDevices",
                        lambda flow, mask=15: [devices[id_] for id_, _, state in endpoints[flow] if mask & state])
    monkeypatch.setattr(audio.AudioUtilities, "GetDeviceEnumerator", lambda: SimpleNamespace(
        GetDefaultAudioEndpoint=lambda flow, role: SimpleNamespace(GetId=lambda: defaults[flow, role])))
    monkeypatch.setattr(audio.AudioUtilities, "CreateDevice", lambda ep: devices[ep.GetId()])
    calls = []

    def change(endpoint_id, role):
        calls.append((endpoint_id, role))
        flow = 1 if endpoint_id == "usb" else 0
        defaults[flow, role] = endpoint_id
        return 0

    monkeypatch.setattr(audio.comtypes, "CoCreateInstance", lambda *args: SimpleNamespace(SetDefaultEndpoint=change))
    monkeypatch.setattr(audio, "_bluetooth_names", lambda: ["Galaxy Buds", "BT Klavye"])
    return endpoints, calls


def test_audio_devices_and_status(sound):
    result = audio.devices()
    assert result.ok
    assert "Hoparlör [etkin, varsayılan (sistem, multimedya, iletişim)]" in result.detail
    assert "Headphones [takılı değil]" in result.detail
    assert "Bluetooth: BT Klavye [bağlı" in result.detail
    assert "Bluetooth: Galaxy Buds" not in result.detail
    assert audio.status_say().say == "Varsayılan çıkış Hoparlör, mikrofon Mikrofon Dizisi."


def test_switch_and_read_back_all_roles(sound, monkeypatch):
    _, calls = sound
    assert audio.set_default("output", "kulaklık").ok
    assert calls == [("buds", 0), ("buds", 1), ("buds", 2)]
    assert audio.set_default("input", "usb mikrofon").ok
    assert calls[3:] == [("usb", 0), ("usb", 1), ("usb", 2)]
    assert audio.status_say().say == "Varsayılan çıkış Galaxy Buds, mikrofon USB Mikrofon."
    monkeypatch.setattr(audio, "_default_ids", lambda *args: ["speaker", "speaker", "buds"])
    assert not audio.set_default("output", "hoparlör").ok


def test_switch_asks_when_ambiguous(sound):
    endpoints, calls = sound
    # İkinci etkin kulaklık varken seçim yapılmaz.
    endpoints[0][2] = ("wired", "Headphones", 1)
    result = audio.set_default("output", "kulaklık")
    assert not result.ok and result.say.endswith("Hangisini seçeyim?")
    assert "Galaxy Buds" in result.detail and "Headphones" in result.detail
    assert not calls


@pytest.mark.parametrize("labels", [("Name", "State", "connected", "Signal"),
                                   ("Ad", "Durum", "bağlı", "Sinyal")])
def test_network_status(monkeypatch, labels):
    name, state, connected, signal = labels
    wlan = f"{name}: Wi-Fi\n{state}: {connected}\nBSSID: 01:02\nSSID: Ev: 5 GHz\n{signal}: 72%\n"

    def run(args, **kwargs):
        stdout = wlan.encode("utf-8") if args[0] == "netsh" else b'["Ethernet"]'
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    monkeypatch.setattr(netinfo.subprocess, "run", run)
    monkeypatch.setattr(netinfo.psutil, "net_if_addrs", lambda: {
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.4")],
        "Ethernet": [SimpleNamespace(family=socket.AF_INET6, address="fe80::1%3")],
    })
    result = netinfo.status()
    assert result.ok and "Wi-Fi Ev: 5 GHz, sinyal yüzde 72, kablolu bağlantı var" in result.say
    assert "Wi-Fi: IP 192.168.1.4" in result.detail and "Ethernet: IP fe80::1%3" in result.detail


def test_network_status_preserves_local_ip_on_access_error(monkeypatch):
    monkeypatch.setattr(netinfo.subprocess, "run", lambda args, **kwargs:
                        subprocess.CompletedProcess(args, 1, b"Access denied", b""))
    monkeypatch.setattr(netinfo.psutil, "net_if_stats", lambda: {"Wi-Fi": SimpleNamespace(isup=True)})
    monkeypatch.setattr(netinfo.psutil, "net_if_addrs", lambda: {
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.4")],
    })
    result = netinfo.status()
    assert not result.ok and "Access denied" in result.detail
    assert "Wi-Fi: yerel IP 192.168.1.4" in result.detail


@pytest.mark.parametrize(("phrase", "intent"), [
    ("hangi ses cihazları var", "audio_devices"), ("ses nereden çıkıyor", "audio_devices"),
    ("hangi mikrofon seçili", "audio_devices"), ("kulaklığa geç", "audio_switch"),
    ("hoparlöre geç", "audio_switch"), ("sesi kulaklığa ver", "audio_switch"),
    ("mikrofonu USB Mikrofon yap", "audio_switch"), ("hangi Wi-Fi'ye bağlıyım", "net_status"),
    ("çıkışı Galaxy Buds yap", "audio_switch"),
    ("Wi-Fi sinyali nasıl", "net_status"), ("ağ durumu", "net_status"),
    ("mikrofonu kapat", "unsupported"), ("sesi yüzde 40 yap", "volume_set"),
    ("Wi-Fi'yi kapat", "radio"),
])
def test_routes(phrase, intent):
    assert commands.route(phrase).name == intent
