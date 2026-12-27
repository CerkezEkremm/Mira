"""Windows ve Mira günlüklerinden yakın zamanda kayda geçen olaylar."""
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta

import config
from textutil import fold
from tools import Result


@dataclass
class Event:
    stamp: datetime
    level: int
    topic: str
    summary: str
    detail: str
    provider: str = ""
    event_id: int = 0
    data: tuple[str, ...] = ()


def _describe(provider, event_id, data, fields, level):
    app = fields.get("AppName") or fields.get("P1") or (data[0] if data else "")
    app = app.strip() or "Bir uygulama"
    if provider == "application error" and event_id == 1000:
        return "uygulama", f"{app} çöktü."
    if provider == "application hang" and event_id == 1002:
        return "uygulama", f"{app} yanıt vermeyi bıraktı."
    if provider == "windows error reporting" and event_id == 1001:
        kind = fields.get("EventName", "").casefold()
        if kind.startswith(("appcrash", "bex", "moappcrash")):
            return "uygulama", f"{app} için çökme raporu kaydedildi."
        if kind.startswith(("apphang", "moapphang")):
            return "uygulama", f"{app} için yanıt vermeme raporu kaydedildi."
    if provider == "display" and event_id == 4101:
        return "ekran kartı", "Ekran kartı sürücüsü yanıt vermeyi bıraktı ve Windows sürücüyü kurtardı."
    if provider == "nvlddmkm":
        return "ekran kartı", f"NVIDIA ekran kartı sürücüsü için {event_id} numaralı olay kaydedildi."
    if (provider, event_id) in {("microsoft-windows-kernel-power", 41), ("eventlog", 6008)}:
        return "bilgisayar", "Windows beklenmedik bir kapanma kaydetti."
    if "audio" in provider or (provider == "service control manager" and
                               any("audio" in value.casefold() or "windows ses" in fold(value) for value in data)):
        return "mikrofon ses", f"Windows ses hizmetiyle ilgili {event_id} numaralı olay kaydetti."
    if provider in {"disk", "ntfs", "microsoft-windows-ntfs", "storahci", "stornvme", "iastorac"}:
        return "disk", f"Windows disk veya depolamayla ilgili {event_id} numaralı olay kaydetti."
    kind = {1: "kritik olay", 2: "hata", 3: "uyarı", 4: "olay"}[level]
    return "", f"Windows, {provider} kaynağından {event_id} numaralı bir {kind} kaydetti."


def _windows_events(channel, minutes, start, now, condition=None, limit=50):
    levels = "Level=1 or Level=2 or Level=3"
    if channel == "Application":
        # WER çökme ve askıda kalma raporları Bilgi düzeyinde de kaydedilir.
        levels += " or (Provider[@Name='Windows Error Reporting'] and EventID=1001 and Level=4)"
    query = f"*[System[({condition or levels}) and TimeCreated[timediff(@SystemTime) <= {minutes * 60000}]]]"
    raw = subprocess.run(
        ["wevtutil", "qe", channel, f"/q:{query}", "/f:RenderedXml",
         *([f"/c:{limit}"] if limit else []), "/rd:true", "/uni:true"],
        capture_output=True, check=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-16-le" if b"\0" in raw else "utf-8-sig"
    # wevtutil olayları tek bir kök etiket olmadan peş peşe yazabilir.
    xml = re.sub(r"<\?xml[^?]*\?>", "", raw.decode(encoding)).strip()
    root = ET.fromstring(f"<root>{xml}</root>")
    events = []
    for entry in root.findall(".//{*}Event"):
        system = entry.find("{*}System")
        if system is None:
            continue
        try:
            stamp = datetime.fromisoformat(system.find("{*}TimeCreated").attrib["SystemTime"])
            stamp = stamp.astimezone().replace(tzinfo=None)
            provider = system.find("{*}Provider").attrib["Name"]
            event_id = int(system.findtext("{*}EventID", ""))
            level = int(system.findtext("{*}Level", ""))
        except (AttributeError, KeyError, ValueError):
            continue
        if not start <= stamp <= now or level not in (1, 2, 3, 4):
            continue
        nodes = entry.findall("{*}EventData/{*}Data")
        data = [(node.text or "").strip() for node in nodes]
        fields = {node.get("Name"): value for node, value in zip(nodes, data)}
        topic, summary = _describe(provider.casefold(), event_id, data, fields, level)
        if level == 4 and condition is None:
            if channel != "Application" or provider.casefold() != "windows error reporting" or not topic:
                continue
            level = 2
        message = entry.findtext("{*}RenderingInfo/{*}Message", "").strip()
        detail = f"{channel} | {provider} {event_id} | {summary}"
        extra = message or " | ".join(value for value in data if value)
        if extra:
            detail += " | " + " ".join(extra.split())
        events.append(Event(stamp, level, topic, summary, detail, provider, event_id, tuple(data)))
    return events


def diagnostic_events(channel, start, end, condition, limit=None):
    now = datetime.now()
    minutes = max(1, int((now - start).total_seconds() // 60) + 1)
    # Geçmiş pencereyi Windows sorgusunda da daralt; sonraki olaylar sonucu doldurmasın.
    if end < now:
        from datetime import timezone

        utc_end = end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        condition = f"({condition}) and TimeCreated[@SystemTime <= '{utc_end}']"
    try:
        return _windows_events(channel, minutes, start, end, condition, limit), ""
    except (OSError, subprocess.SubprocessError, ET.ParseError, UnicodeError) as exc:
        return [], f"{channel} günlüğü okunamadı: {exc}"


def _mira_events(start, now):
    path = config.resolve("data/mira.log")
    anchor = datetime.fromtimestamp(path.stat().st_mtime)
    events = []
    # Mira yalnız saat yazar. Dosyanın son yazım tarihi ve sıra, gece yarısını belirler.
    for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
        match = re.match(r"^\[([01]\d|2[0-3]):([0-5]\d):([0-5]\d)\]\s*(.*)", line)
        if not match:
            continue
        stamp = anchor.replace(hour=int(match[1]), minute=int(match[2]), second=int(match[3]), microsecond=0)
        if stamp > anchor:
            stamp -= timedelta(days=1)
        anchor = stamp
        if stamp < start:
            break
        msg = match[4]
        if stamp > now or msg.startswith(("Siz:", "Mira (")):
            continue
        issue = re.search(r"\bhata\w*|\berror\b|\bexception\b", fold(msg)) or msg.startswith(("❌", "✗"))
        if re.match(r"^mikrofon\b", fold(msg)):
            topic, summary = "mikrofon ses", "Mira günlüğüne bir mikrofon kaydı yazıldı."
        elif msg.startswith(("Uyandırma:", "Uyandım (")):
            topic, summary = "uyandırma", "Mira günlüğüne bir uyandırma kaydı yazıldı."
        elif issue:
            topic, summary = "", "Mira günlüğüne bir hata kaydı yazıldı."
        else:
            continue
        if msg.startswith("Uyandırma: ret"):
            summary = "Mira bir uyandırma denemesini reddetti."
        elif msg.startswith(("Uyandırma: kabul", "Uyandım (")):
            summary = "Mira bir uyandırma kaydetti."
        elif topic == "mikrofon ses" and issue:
            summary = "Mira günlüğüne bir mikrofon hatası yazıldı."
        events.append(Event(stamp, 2 if issue else 4, topic, summary, f"Mira | {msg}"))
    return events


def recent(minutes=10):
    """Olayları eskiden yeniye ve okunamayan kaynakları ayrı döndür."""
    now = datetime.now()
    start = now - timedelta(minutes=minutes)
    events, errors = [], []
    for channel in ("System", "Application"):
        try:
            events.extend(_windows_events(channel, minutes, start, now))
        except (OSError, subprocess.SubprocessError, ET.ParseError, UnicodeError) as exc:
            errors.append(f"{channel} günlüğü okunamadı: {exc}")
    try:
        events.extend(_mira_events(start, now))
    except OSError as exc:
        errors.append(f"Mira günlüğü okunamadı: {exc}")
    return sorted(events, key=lambda event: event.stamp), errors


def explain(minutes=10, about=""):
    events, errors = recent(minutes)
    detail = "\n".join([f"{event.stamp:%d.%m.%Y %H:%M:%S} | {event.detail}" for event in events] + errors)
    about = fold(about)

    def priority(event):
        relevant = bool(about and about in fold(f"{event.topic} {event.detail}"))
        if about == "oyun" and event.topic in ("uygulama", "ekran kartı"):
            relevant = True
        return not relevant, event.level, -event.stamp.timestamp()

    # Sesli özete yalnız anlamı bilinen olaylar ve gerçek hatalar girer; sıradan uyarılar (ör. DistributedCOM 10016)
    # yalnız yazılı ayrıntıda kalır.
    vague = sum(1 for e in events if not e.topic and e.level <= 2)
    events = [e for e in events if e.topic]
    if vague and not any(e.level <= 3 for e in events):
        return Result(True, f"Son {minutes} dakikada çökme, donma ya da sürücü hatası kaydı yok. {vague} genel Windows "
                            "hata kaydı var; ayrıntısını pencereye yazdım.", detail)
    if not any(event.level <= 3 for event in events) and (not about or not events):
        say = f"Son {minutes} dakikada kayda geçen bir hata yok."
        if errors:
            say = ("Okuyabildiğim günlüklerde bir hata bulamadım." if len(errors) < 3
                   else "Olay günlüklerini okuyamadım.")
        return Result(not errors, say, detail)
    selected = sorted(events, key=priority)
    sentences = []
    for event in selected:
        if sentences and event.level == 4:
            continue
        sentence = f"{event.summary[:-1]} (saat {event.stamp:%H.%M})."
        if sentence not in sentences:
            sentences.append(sentence)
        if len(sentences) == 2:
            break
    return Result(True, " ".join(sentences), detail)
