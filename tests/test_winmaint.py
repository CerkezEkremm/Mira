from datetime import datetime
from types import SimpleNamespace as Row
import subprocess
import sys

from commands import route, run
from tools import winmaint


def test_windows_update_report(monkeypatch):
    def update(title, kind=1, optional=False, categories=()):
        return Row(Title=title, Type=kind, BrowseOnly=optional, Categories=categories)

    security = [Row(CategoryID=winmaint._SECURITY.upper())]
    updates = [update("KB1", categories=security), update("KB2", categories=security),
               update("Bluetooth Driver", 2, True), update("Toplu Güncelleme Ön İzleme", optional=True)]
    history = [Row(Title=f"Kayıt {i}", Operation=2 if i == 0 else 1, ResultCode=2 if i > 1 else 4,
                   Date=datetime(2026, 1, 2)) for i in range(5)]

    def search(query):
        assert query == "IsInstalled=0 and IsHidden=0"
        return Row(ResultCode=2, Updates=updates)

    searcher = Row(Search=search, GetTotalHistoryCount=lambda: len(history),
                   QueryHistory=lambda start, count: history[start:start + count])
    objects = {"Microsoft.Update.Session": Row(CreateUpdateSearcher=lambda: searcher),
               "Microsoft.Update.SystemInfo": Row(RebootRequired=False)}
    client = Row(Dispatch=objects.__getitem__)
    monkeypatch.setitem(sys.modules, "win32com", Row(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)

    result = winmaint._windows_update_report()
    assert result.ok
    assert result.say == ("2 güvenlik güncellemesi ve 1 isteğe bağlı sürücü ve 1 önizleme güncellemesi bekliyor; "
                          "yeniden başlatma gerekmiyor.")
    assert "2026-01-02 | başarısız | Kayıt 1" in result.detail
    assert "Kayıt 3" in result.detail
    assert "Kayıt 0" not in result.detail and "Kayıt 4" not in result.detail


def test_windows_update_timeout(monkeypatch):
    def timeout(args, seconds, **kwargs):
        assert args[-2:] == ["-m", "tools.winmaint"] and seconds == 60
        raise subprocess.TimeoutExpired(args, seconds)

    monkeypatch.setattr(winmaint, "_run", timeout)
    result = run(route("Windows güncel mi?"))
    assert not result.ok and "60 saniyede tamamlanmadı" in result.say


def test_gpu_driver_cim_fallback_and_nvidia(monkeypatch):
    monkeypatch.setitem(sys.modules, "wmi", None)

    def command(args, **kwargs):
        assert kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW
        if args[0] == "powershell.exe":
            assert kwargs["timeout"] == 10
            assert "Get-CimInstance -ClassName Win32_VideoController" in args[-1]
            return Row(stdout='{"Name":"NVIDIA GPU","DriverVersion":"32.0","DriverDate":"/Date(0)/"}')
        assert kwargs["timeout"] == 4
        assert args[0] == "nvidia-smi"
        return Row(stdout={"--query-gpu=driver_version": "555.12", "--query-compute-apps=pid,process_name":
                           "123, render.exe"}[args[1]])

    monkeypatch.setattr(winmaint.subprocess, "run", command)
    result = run(route("Ekran kartı sürücüm güncel mi?"))
    assert result.ok and "555.12" in result.say
    assert "32.0" in result.detail and "1970-01-01" in result.detail and "render.exe" in result.detail


def test_device_problem(monkeypatch):
    rows = [{"Name": "Intel Bluetooth", "Status": "Error", "ConfigManagerErrorCode": 43},
            {"Name": "Bluetooth Mouse", "Status": "OK", "ConfigManagerErrorCode": 0},
            {"Name": "GPU", "Status": "Error", "ConfigManagerErrorCode": 28}]
    monkeypatch.setattr(winmaint, "_cim", lambda *args: rows)
    result = run(route("Bluetooth sürücüsünü düzelt"))
    assert result.ok and "Windows aygıtı durdurdu" in result.say
    assert "Error, kod 43" in result.detail and "OK, kod 0" in result.detail
    assert "GPU" not in result.detail
    assert not winmaint.device_problem("yazıcı").ok


def test_bios(monkeypatch):
    rows = {"Win32_BIOS": [{"Manufacturer": "AMI", "SMBIOSBIOSVersion": "1.2",
                           "ReleaseDate": "20250301000000.000000+000"}],
            "Win32_ComputerSystem": [{"Manufacturer": "Üretici", "Model": "Model 7"}]}
    monkeypatch.setattr(winmaint, "_cim", lambda name, *fields: rows[name])
    result = run(route("BIOS sürümü ne?"))
    assert result.ok and "1.2" in result.say and "destek sayfasında" in result.say
    assert all(value in result.detail for value in ("Üretici Model 7", "AMI", "2025-03-01"))
