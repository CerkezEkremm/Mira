"""Windows ve sürücü bakımı için salt okunur durum sorguları."""
from collections import Counter
from dataclasses import asdict
from pathlib import Path
import json
import re
import subprocess
import sys

from textutil import fold
from tools import Result


def _run(args, timeout, **kwargs):
    try:
        return subprocess.run(args, capture_output=True, check=True, timeout=timeout, encoding="utf-8",
                              errors="replace", creationflags=subprocess.CREATE_NO_WINDOW, **kwargs).stdout
    except subprocess.CalledProcessError as exc:
        raise OSError(exc.stderr.strip() or f"{args[0]} çıkış kodu: {exc.returncode}") from exc


def windows_updates():
    # COM araması takılırsa ayrı süreç süre sonunda kapatılabilir.
    timeout = 60
    try:
        output = _run([sys.executable, "-B", "-X", "utf8", "-m", "tools.winmaint"], timeout,
                      cwd=Path(__file__).resolve().parents[1])
        return Result(**json.loads(output))
    except subprocess.TimeoutExpired:
        return Result(False, f"Windows güncelleme sorgusu {timeout} saniyede tamamlanmadı. Daha sonra tekrar deneyin.")
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        return Result(False, "Windows güncelleme durumu okunamadı.", str(exc))


_SECURITY = "0fa1201d-4330-4fa8-8ae9-b877473b6441"
_HISTORY_RESULTS = {0: "başlamadı", 1: "sürüyor", 2: "başarılı",
                    3: "hatalarla tamamlandı", 4: "başarısız", 5: "iptal edildi"}


def _update_labels(update):
    categories = {str(category.CategoryID).lower() for category in update.Categories}
    labels = []
    if _SECURITY in categories:
        labels.append("güvenlik güncellemesi")
    if update.Type == 2:
        labels.append("isteğe bağlı sürücü" if update.BrowseOnly else "sürücü güncellemesi")
    if re.search(r"\b(?:preview|ön\s*izleme)\b", fold(update.Title)):
        labels.append("önizleme güncellemesi")
    return labels or ["isteğe bağlı güncelleme" if update.BrowseOnly else "diğer güncelleme"]


def _install_history(searcher):
    rows = []
    total = searcher.GetTotalHistoryCount()
    for start in range(0, total, 20):
        for entry in searcher.QueryHistory(start, min(20, total - start)):
            if entry.Operation == 1:
                outcome = _HISTORY_RESULTS.get(entry.ResultCode, "sonuç bilinmiyor")
                rows.append(f"{entry.Date:%Y-%m-%d} | {outcome} | {entry.Title}")
                if len(rows) == 3:
                    return rows
    return rows


def _windows_update_report():
    from win32com.client import Dispatch

    searcher = Dispatch("Microsoft.Update.Session").CreateUpdateSearcher()
    pending = searcher.Search("IsInstalled=0 and IsHidden=0")
    complete = pending.ResultCode == 2
    counts = Counter()
    detail = ["Bekleyen Windows güncellemeleri"]
    for update in pending.Updates:
        labels = _update_labels(update)
        counts[labels[0]] += 1
        detail.append(f"- {update.Title} ({', '.join(labels)})")
    if complete and not counts:
        detail.append("Yok.")
    if not complete:
        detail.append(f"Arama eksik veya başarısız (sonuç kodu {pending.ResultCode}).")
    try:
        reboot = ("yeniden başlatma gerekiyor" if Dispatch("Microsoft.Update.SystemInfo").RebootRequired
                  else "yeniden başlatma gerekmiyor")
    except Exception as exc:
        reboot = "yeniden başlatma durumu okunamadı"
        detail.append(str(exc))
    detail.append(reboot.capitalize() + ".")
    detail.append("Son kurulum sonuçları")
    try:
        detail.extend(_install_history(searcher) or ["Kurulum kaydı bulunamadı."])
    except Exception as exc:
        detail.append(f"Kurulum geçmişi okunamadı: {exc}")
    summary = " ve ".join(f"{count} {label}" for label, count in counts.items())
    if not complete:
        say = f"Windows güncelleme araması tamamlanamadı. {reboot.capitalize()}."
    else:
        say = f"{summary} bekliyor; {reboot}." if summary else f"Bekleyen Windows güncellemesi yok; {reboot}."
    return Result(complete, say, "\n".join(detail))


def _cim(class_name, *fields):
    try:
        import wmi

        connection = wmi.WMI()
        return [{field: getattr(row, field) for field in fields}
                for row in getattr(connection, class_name)(fields)]
    except Exception:
        # WMI paketi yoksa veya sağlayıcıya erişemezse Windows'un CIM komutunu kullan.
        names = ",".join(fields)
        script = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                  f"Get-CimInstance -ClassName {class_name} -Property {names} | "
                  f"Select-Object {names} | ConvertTo-Json -Compress")
        output = _run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], 10)
        rows = json.loads(output.strip() or "null")
        return [rows] if isinstance(rows, dict) else rows or []


def _date(value):
    if not value:
        return "bilinmiyor"
    value = str(value)
    if re.match(r"^\d{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
    # Windows PowerShell, CIM tarihlerini Unix milisaniyesi olarak döndürebilir.
    stamp = re.fullmatch(r"/Date\((-?\d+)(?:[+-]\d{4})?\)/", value)
    if stamp:
        from datetime import datetime, timezone

        return datetime.fromtimestamp(int(stamp[1]) / 1000, timezone.utc).date().isoformat()
    return value[:10]


def _nvidia(query):
    try:
        return _run(["nvidia-smi", query, "--format=csv,noheader"], 4).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def gpu_driver():
    try:
        cards = _cim("Win32_VideoController", "Name", "DriverVersion", "DriverDate")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return Result(False, "Ekran kartı bilgisi okunamadı.", str(exc))
    if not cards:
        return Result(False, "Ekran kartı bulunamadı.")
    detail = [f"{row['Name']}: sürücü {row['DriverVersion'] or 'bilinmiyor'}, tarih {_date(row['DriverDate'])}"
              for row in cards]
    say = ", ".join(f"{row['Name']} sürümü {row['DriverVersion'] or 'bilinmiyor'}" for row in cards) + "."
    if any("nvidia" in (row["Name"] or "").lower() for row in cards):
        versions = _nvidia("--query-gpu=driver_version")
        if versions:
            version = ", ".join(dict.fromkeys(versions.splitlines()))
            detail.append(f"NVIDIA sürücü sürümü (nvidia-smi): {version}")
            say = f"NVIDIA sürücü sürümü {version}." if len(cards) == 1 else f"{say} NVIDIA sürümü {version}."
        apps = _nvidia("--query-compute-apps=pid,process_name")
        if apps is not None:
            processes = [line for line in apps.splitlines() if re.match(r"^\d+\s*,", line)]
            if processes:
                detail.append("NVIDIA GPU hesaplama süreçleri (PID, ad):\n" + "\n".join(processes))
            elif not apps:
                detail.append("NVIDIA GPU hesaplama süreci görünmüyor. Grafik kullanan oyunlar bu sorguda görünmeyebilir.")
        say += " Güncellemeyi NVIDIA uygulamasından kontrol edebilirsiniz."
    return Result(True, say, "\n".join(detail))


_DEVICE_CODES = {
    0: ("sorun yok", ""),
    10: ("aygıt başlatılamadı", "Aygıt bağlantısını ve üretici desteğini kontrol edin."),
    22: ("aygıt devre dışı", "Aygıt Yöneticisi'nde etkinleştirme seçeneğini kontrol edin."),
    28: ("sürücü kurulu değil", "Modelin sürücüsünü üreticinin destek sayfasında kontrol edin."),
    43: ("aygıt sorun bildirdi, Windows aygıtı durdurdu", "Bağlantıyı ve üretici desteğini kontrol edin."),
}


def device_terms(name):
    key = fold(name).replace("ı", "i")
    return {
        "ses": ("audio", "ses", "realtek", "snd", "hdaudio"),
        "mikrofon": ("microphone", "mikrofon", "audio"),
        "wifi": ("wi fi", "wifi", "wlan", "wireless", "kablosuz", "netwtw"),
        "wi fi": ("wi fi", "wifi", "wlan", "wireless", "kablosuz", "netwtw"),
        "bluetooth": ("bluetooth", "bth"),
    }.get(key, (key,) if key else ())


def device_problem(name):
    terms = device_terms(name)
    if not terms:
        return Result(False, "Bir aygıt adı söyleyin.")
    try:
        devices = _cim("Win32_PnPEntity", "Name", "Status", "ConfigManagerErrorCode")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return Result(False, "Aygıt durumu okunamadı.", str(exc))
    matches = [row for row in devices if any(term in fold(row["Name"] or "").replace("ı", "i")
                                            for term in terms)]
    if not matches:
        return Result(False, f"{name} adına uyan aygıt bulunamadı.")
    detail, issues = [], []
    for row in matches:
        code, status = row["ConfigManagerErrorCode"], row["Status"] or "bilinmiyor"
        label, advice = _DEVICE_CODES.get(code, ("aygıt durumu belirsiz" if code is None else "aygıt hata bildirdi",
                                                "Aygıt Yöneticisi'nde aygıt özelliklerini kontrol edin."))
        if code == 0 and status.upper() != "OK":
            label, advice = "durum doğrulanamadı", "Aygıt Yöneticisi'nde aygıt özelliklerini kontrol edin."
        if advice:
            issues.append(f"{row['Name']}: {label}. {advice}")
        detail.append(f"{row['Name']}: {status}, kod {code if code is not None else 'bilinmiyor'} ({label}). {advice}".rstrip())
    say = issues[0] if len(issues) == 1 else f"{len(issues)} aygıt için Aygıt Yöneticisi'ni kontrol edin."
    if not issues:
        say = f"{len(matches)} aygıtta Windows sorun bildirmiyor."
    return Result(True, say, "\n".join(detail))


def bios():
    try:
        firmware = _cim("Win32_BIOS", "Manufacturer", "SMBIOSBIOSVersion", "ReleaseDate")
        systems = _cim("Win32_ComputerSystem", "Manufacturer", "Model")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return Result(False, "BIOS bilgisi okunamadı.", str(exc))
    if not firmware:
        return Result(False, "BIOS bilgisi bulunamadı.")
    system = systems[0] if systems else {}
    info = firmware[0]
    manufacturer = system.get("Manufacturer") or "bilinmiyor"
    model = system.get("Model") or "bilinmiyor"
    version = info["SMBIOSBIOSVersion"] or "bilinmiyor"
    advice = "Üreticinin destek sayfasında bu model için yayımlanan BIOS sürümüyle karşılaştırın."
    detail = (f"Bilgisayar: {manufacturer} {model}\nBIOS üreticisi: {info['Manufacturer'] or 'bilinmiyor'}"
              f"\nBIOS sürümü: {version}\nBIOS tarihi: {_date(info['ReleaseDate'])}\n{advice}")
    date = _date(info["ReleaseDate"])
    dated = f", tarihi {date}" if date and date != "bilinmiyor" else ""
    return Result(True, f"{manufacturer} {model}: BIOS sürümü {version}{dated}. {advice}", detail)


def night_plan():
    """"Windows güncellemelerini gece kur": Windows kurulumu etkin saatler dışında kendisi yapar; Mira kurmaz
    (yönetici izni ister). Etkin saatleri söyler ve ayar sayfasını açar."""
    import os
    import winreg
    hours = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\WindowsUpdate\UX\Settings") as k:
            for name in ("ActiveHoursStart", "ActiveHoursEnd"):
                try:
                    hours[name] = int(winreg.QueryValueEx(k, name)[0])
                except OSError:
                    pass
    except OSError:
        pass
    if len(hours) == 2:
        when = (f"Etkin saatleriniz {hours['ActiveHoursStart']:02d}.00 ile {hours['ActiveHoursEnd']:02d}.00 arası; "
                f"Windows güncellemeleri bunun dışında, yani gece kurar.")
    else:
        when = "Etkin saatler Windows'ta otomatik ayarlanıyor; güncellemeler bilgisayarı kullanmadığınız saatlerde kurulur."
    try:
        os.startfile("ms-settings:windowsupdate-activehours")
    except OSError:
        pass
    return Result(True, f"{when} Gece kurulsun diye bilgisayarı uyku yerine açık bırakmanız yeterli. "
                        "Etkin saat ayarını açtım; değiştirmek isterseniz oradan seçebilirsiniz.")


if __name__ == "__main__":
    try:
        report = _windows_update_report()
    except Exception as exc:
        report = Result(False, "Windows güncelleme durumu okunamadı.", f"{type(exc).__name__}: {exc}")
    print(json.dumps(asdict(report)))
