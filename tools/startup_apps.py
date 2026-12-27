"""Windows başlangıç öğeleri ve son sistem değişiklikleri."""
import csv
import io
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath

from textutil import fold
from tools import Result


_CV = r"Software\Microsoft\Windows\CurrentVersion"
_RUN_KEYS = ((_CV + r"\Run", "Run"),
             (r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "Run32"))
_APPROVED = _CV + r"\Explorer\StartupApproved"
_BOOT_LOG = "Microsoft-Windows-Diagnostics-Performance/Operational"
_WEEK = 7 * 86400000
_QUERY_ERRORS = (OSError, subprocess.SubprocessError, ValueError, ET.ParseError)
_EVENT_ERRORS = (*_QUERY_ERRORS, KeyError, AttributeError)


@dataclass
class Entry:
    name: str
    command: str
    source: str
    enabled: bool | None
    approval: tuple | None = None
    value: bytes | None = None
    created: datetime | None = None


def _roots(w):
    return ((w.HKEY_CURRENT_USER, "HKCU"), (w.HKEY_LOCAL_MACHINE, "HKLM"))


def _values(root, path, view):
    import winreg as w

    try:
        with w.OpenKey(root, path, 0, w.KEY_READ | view) as key:
            return [w.EnumValue(key, i) for i in range(w.QueryInfoKey(key)[1])]
    except FileNotFoundError:
        return []


def _entries(root, kind, source, items, view):
    import winreg as w

    path = _APPROVED + "\\" + kind
    values = {name.casefold(): (value, typ) for name, value, typ in _values(root, path, view)}
    for name, command, created in items:
        approved = values.get(name.casefold())
        value = approved[0] if approved and approved[1] == w.REG_BINARY else None
        state = value[0] if value else None
        enabled = True if approved is None or state in (2, 6) else False if state in (3, 7) else None
        yield Entry(name, command, source, enabled, (root, path, view, name), value, created)


def _folder(root, label, view):
    personal = label == "HKCU"
    name = "Startup" if personal else "Common Startup"
    folders = _values(root, _CV + r"\Explorer\User Shell Folders", view)
    path = next((v for n, v, _ in folders if n.casefold() == name.casefold() and isinstance(v, str)), "")
    if not path:
        base = os.environ.get("APPDATA" if personal else "ProgramData")
        if not base:
            return []
        path = str(Path(base) / "Microsoft/Windows/Start Menu/Programs/Startup")
    folder = Path(os.path.expandvars(path))
    if not folder.is_dir():
        return []
    return [(p.name, str(p), datetime.fromtimestamp(p.stat().st_ctime, timezone.utc))
            for p in folder.iterdir() if p.is_file() and p.name.casefold() != "desktop.ini"]


def _read_command(args, *, binary=False):
    process = subprocess.run(args, capture_output=True, timeout=10,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    raw = process.stderr if process.returncode else process.stdout
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif b"\0" in raw:
        encoding = "utf-16-le"
    elif (binary and not process.returncode) or raw.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        encoding = "oem"
    output = raw.decode(encoding, errors="replace")
    if process.returncode:
        raise OSError(" ".join(output.split()) or f"{args[0]} çıkış kodu: {process.returncode}")
    return output


def _tasks(errors):
    output = _read_command(["schtasks", "/query", "/fo", "csv", "/v"])
    rows = csv.reader(io.StringIO(output))
    next(rows, None)
    for row in rows:
        # Ayrıntılı CSV sütun sırası dil değişse de aynı.
        if len(row) < 9 or not row[1].startswith("\\"):
            continue
        task = row[1]
        if task.casefold().startswith("\\microsoft\\") or row[7].casefold().startswith("microsoft"):
            continue
        try:
            xml = _read_command(["schtasks", "/query", "/tn", task, "/xml"], binary=True)
            definition = ET.fromstring(xml)
        except _QUERY_ERRORS as exc:
            errors.append(f"{task} görev tanımı okunamadı: {exc}")
            continue
        author = definition.findtext("./{*}RegistrationInfo/{*}Author", "").strip().casefold()
        if author.startswith("microsoft"):
            continue
        logons = definition.findall("./{*}Triggers/{*}LogonTrigger")
        if not logons:
            continue
        enabled = (definition.findtext("./{*}Settings/{*}Enabled") != "false"
                   and any(t.findtext("{*}Enabled") != "false" for t in logons))
        yield Entry(PureWindowsPath(task).name, row[8], f"Görev {task}", enabled)


def _inventory(*, tasks=True):
    import winreg as w

    entries, errors = [], []
    view = w.KEY_WOW64_64KEY
    for root, label in _roots(w):
        for run_path, kind in _RUN_KEYS:
            try:
                items = [(n, v, None) for n, v, _ in _values(root, run_path, view) if isinstance(v, str)]
                entries.extend(_entries(root, kind, f"{label} {kind}", items, view))
            except OSError as exc:
                errors.append(f"{label} {kind}: {exc}")
        try:
            entries.extend(_entries(root, "StartupFolder", f"{label} Başlangıç klasörü",
                                    _folder(root, label, view), view))
        except OSError as exc:
            errors.append(f"{label} Başlangıç klasörü: {exc}")
    if tasks:
        try:
            entries.extend(_tasks(errors))
        except _QUERY_ERRORS as exc:
            errors.append(f"Zamanlanmış görevler okunamadı: {exc}")
    return entries, errors


def _detail(entries):
    states = {True: "etkin", False: "kapalı", None: "durumu bilinmiyor"}
    return [f"{e.name} | {e.source} | {states[e.enabled]} | {e.command}" for e in entries]


def list_apps():
    entries, errors = _inventory()
    active = [e for e in entries if e.enabled]
    preview = ", ".join(list(dict.fromkeys(e.name for e in active))[:4])
    say = f"{len(entries)} başlangıç öğesi buldum. {len(active)} tanesi etkin."
    if preview:
        say += f" Etkin olanlardan bazıları: {preview}."
    if errors:
        say += " Bazı kaynakları okuyamadım."
    return Result(bool(entries) or not errors, say, "\n".join(_detail(entries) + errors))


def plan(name, enable):
    from tools.updates import _match

    entries, errors = _inventory()
    candidates = [{"name": PureWindowsPath(e.name).stem if e.name.lower().endswith(".lnk") else e.name,
                   "id": e.name, "entry": e} for e in entries]
    key = fold(re.sub(r"['’](?:y?[ıiuü]|n[ıiuü])$", "", name, flags=re.I))
    exact = [item for item in candidates if key in (fold(item["name"]), fold(item["id"]))]
    found = [item["entry"] for item in exact or _match(candidates, key)]
    if len(found) != 1:
        say = f"{name} için birden çok başlangıç öğesi buldum." if found else f"{name} başlangıçta bulunamadı."
        return Result(False, say, "\n".join(_detail(found) + errors)), None
    entry = found[0]
    detail = "\n".join(_detail(found))
    if entry.approval is None:
        return Result(False, f"{entry.name} bir zamanlanmış görev. Durumu ayrıntıda görülebilir.", detail), None
    if entry.enabled is None:
        return Result(False, f"{entry.name} için başlangıç durumu okunamadı.", detail), None
    if entry.enabled == enable:
        state = "etkin" if enable else "kapalı"
        return Result(True, f"{entry.name} başlangıçta zaten {state}. Çalışan süreçler bundan etkilenmez.", detail), None
    change = "etkinleştireyim mi" if enable else "devre dışı bırakayım mı"
    return Result(True, f"{entry.name} başlangıç öğesini {change}? Onaylamak için evet deyin.", detail), entry


def set_enabled(entry, enable):
    import winreg as w

    root, path, view, name = entry.approval
    try:
        # Onay sırasında başka bir işlem hedefi veya durumu değiştirmiş olabilir.
        current, _ = _inventory(tasks=False)
        if entry not in current:
            return Result(False, "Başlangıç öğesi değişti. İşlemi yeniden isteyin.")
        alternate = bool(entry.value and entry.value[0] in (6, 7))
        state = (6 if alternate else 2) + (not enable)
        stamp = 0 if enable else int(datetime.now(timezone.utc).timestamp() * 10_000_000) + 116444736000000000
        value = bytes((state, 0, 0, 0)) + stamp.to_bytes(8, "little")
        with w.CreateKeyEx(root, path, 0, w.KEY_SET_VALUE | view) as key:
            w.SetValueEx(key, name, 0, w.REG_BINARY, value)
    except OSError as exc:
        return Result(False, f"{entry.name} başlangıç ayarı değiştirilemedi.", str(exc))
    try:
        with w.OpenKey(root, path, 0, w.KEY_READ | view) as key:
            if w.QueryValueEx(key, name) != (value, w.REG_BINARY):
                return Result(False, "Başlangıç ayarını yazdım ama değişikliği doğrulayamadım.")
    except OSError as exc:
        return Result(False, "Başlangıç ayarını yazdım ama sonucu okuyamadım.", str(exc))
    state = "etkinleştirildi" if enable else "devre dışı bırakıldı"
    return Result(True, f"{entry.name} başlangıçta {state}. Bu ayar sonraki oturum açılışını etkiler. "
                  "Çalışan süreçler açık kalır.")


def _events(channel, query, limit=None):
    args = ["wevtutil", "qe", channel, f"/q:{query}", "/f:xml", "/rd:true", "/uni:true", "/e:Events"]
    if limit:
        args.append(f"/c:{limit}")
    raw = _read_command(args, binary=True)
    return ET.fromstring(raw).findall(".//{*}Event") if raw.strip() else []


def slow_boot():
    result = list_apps()
    try:
        events = _events(_BOOT_LOG, "*[System[EventID=100]]", 1)
        if events:
            stamp, _, fields, _ = _event_data(events[0])
            seconds = int(fields["BootTime"]) / 1000
            return Result(True, f"Son kaydedilen açılış {seconds:.1f} saniye sürdü. {result.say}",
                          f"{stamp.astimezone():%Y-%m-%d %H:%M} | Açılış: {seconds:.1f} saniye\n{result.detail}")
    except _EVENT_ERRORS as exc:
        return Result(result.ok, f"Açılış süresi okunamadı. {result.say}", f"{result.detail}\n{exc}")
    return Result(result.ok, f"Açılış süresi kaydı bulunamadı. {result.say}", result.detail)


def _event_data(event):
    system = event.find("{*}System")
    stamp = datetime.fromisoformat(system.find("{*}TimeCreated").attrib["SystemTime"])
    nodes = event.findall("./{*}EventData/{*}Data")
    return (stamp, system.findtext("{*}EventID"), {n.get("Name"): n.text for n in nodes},
            [n.text for n in nodes])


def _week_events(channel, condition, errors):
    try:
        query = f"*[System[({condition}) and TimeCreated[timediff(@SystemTime) <= {_WEEK}]]]"
        for event in _events(channel, query):
            yield _event_data(event)
    except _EVENT_ERRORS as exc:
        errors.append(f"{channel} geçmişi okunamadı: {exc}")


def _run_history(runs, errors):
    import pywintypes
    import win32api
    import win32con
    import win32security

    try:
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            user_sid, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
            sid = win32security.ConvertSidToStringSid(user_sid)
        finally:
            token.Close()
    except pywintypes.error as exc:
        raise OSError(str(exc)) from exc
    prefixes = {"HKLM": r"\registry\machine", "HKCU": rf"\registry\user\{sid}".casefold()}
    paths = {prefix + "\\" + path.casefold(): f"{root} {kind}" for root, prefix in prefixes.items()
             for path, kind in _RUN_KEYS}
    for stamp, _, fields, _ in _week_events("Security", "EventID=4657", errors):
        path = (fields.get("ObjectName") or "").casefold()
        value = (fields.get("ObjectValueName") or "").casefold()
        if fields.get("OperationType") == "%%1904" and (name := runs.get((paths.get(path), value))):
            yield stamp.astimezone().date(), path, name


def recent_changes():
    from tools.updates import _uninstall_entries

    now = datetime.now(timezone.utc)
    start = now - timedelta(days=7)
    changes, errors = {}, []
    for app in _uninstall_entries(errors):
        date = app["date"]
        if date and start.astimezone().date() <= date <= now.astimezone().date():
            changes[date, "kurulum", app["name"].casefold()] = app["name"]
    for stamp, event_id, fields, data in _week_events(
            "Application", "Provider[@Name='MsiInstaller'] and (EventID=11707 or EventID=11724)", errors):
        name = fields.get("ProductName") or (data[0] if data else None)
        if name:
            # MsiInstaller ilk değer olarak "Product: … -- Installation …" yazabilir.
            match = re.match(r"^[^:]+:\s*(.+)\s+--\s+.+$", name)
            name = match[1].strip() if match else name.strip()
            kind = "kurulum" if event_id == "11707" else "kaldırma"
            changes[stamp.astimezone().date(), kind, name.casefold()] = name
    for stamp, _, fields, _ in _week_events(
            "System", "Provider[@Name='Microsoft-Windows-WindowsUpdateClient'] and EventID=19", errors):
        title = fields.get("updateTitle")
        # Windows Update günlüğünde Store ürünleri de ürün kimliğiyle yer alır.
        if title and not re.match(r"^9[A-Z0-9]{11}-", title):
            changes[stamp.astimezone().date(), "Windows güncellemesi", title] = title
    entries, inventory_errors = _inventory()
    errors.extend(inventory_errors)
    for entry in entries:
        if entry.created and start <= entry.created <= now:
            changes[entry.created.astimezone().date(), "başlangıç öğesi", entry.command] = entry.name
    tasks = {e.source[6:].casefold(): e.name for e in entries if e.approval is None}
    if tasks:
        for stamp, _, fields, _ in _week_events("Microsoft-Windows-TaskScheduler/Operational", "EventID=106", errors):
            if name := tasks.get((fields.get("TaskName") or "").casefold()):
                changes[stamp.astimezone().date(), "başlangıç öğesi", fields["TaskName"]] = name
    # Run değerlerinin ayrı zaman damgası yok. Varsa yeni değer oluşturma denetimini kullan.
    runs = {(e.source, e.name.casefold()): e.name for e in entries if e.source.endswith((" Run", " Run32"))}
    if runs:
        try:
            for date, path, name in _run_history(runs, errors):
                changes[date, "başlangıç öğesi", (path, name)] = name
        except (ImportError, OSError) as exc:
            errors.append(f"Run geçmişi okunamadı: {exc}")
    counts = [f"{sum(k == kind for _, k, _ in changes)} {kind}"
              for kind in ("kurulum", "kaldırma", "Windows güncellemesi", "başlangıç öğesi")
              if any(k == kind for _, k, _ in changes)]
    say = f"Son yedi günde {', '.join(counts)} kaydı buldum." if counts else "Son yedi güne ait değişiklik kaydı bulamadım."
    if errors:
        say += " Bazı kaynakları okuyamadım."
    detail = [f"{date} | {kind} | {name}" for date, kind, name in sorted(
        ((date, kind, name) for (date, kind, _), name in changes.items()), reverse=True)]
    detail.append("Run değerleri için Windows kayıt defteri denetimi açıksa yeni öğeler görülebilir.")
    return Result(True, say, "\n".join(detail + errors))
