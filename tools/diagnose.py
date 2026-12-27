"""Windows teşhisi: ölçümleri ve mevcut günlüğü okur."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import os
from pathlib import Path
import re
import shutil
import socket
from statistics import mean
import subprocess
import time
import winreg

import numpy as np
import psutil
import sounddevice as sd

from tools import Result
from textutil import fold
from tools.sysmon import _SKIP


def _output(args, timeout):
    try:
        out = subprocess.run(args, capture_output=True, timeout=timeout, encoding="utf-8",
                             errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        return out.stdout if out.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _gpu(exe):
    out = _output([exe, "--query-gpu=utilization.gpu,memory.used,memory.total",
                   "--format=csv,noheader,nounits"], 1)
    for index, line in enumerate(out.splitlines(), 1):
        try:
            util, used, total = map(float, line.split(","))
            if total > 0:
                yield index, util, 100 * used / total
        except ValueError:
            continue


def _disk_ms(disk):
    # Windows'ta busy_time yoksa okuma ve yazma süreleri yaklaşık etkinliği verir.
    return disk.busy_time if hasattr(disk, "busy_time") else disk.read_time + disk.write_time


def _processes():
    rows = {}
    for proc in psutil.process_iter(["name", "memory_info"]):
        name = proc.info["name"]
        if not name or name in _SKIP:
            continue
        try:
            rss = proc.info["memory_info"]
            cpu = proc.cpu_times()
            rows[proc.pid] = (name, cpu.user + cpu.system, rss.rss if rss else 0)
        except psutil.Error:
            continue
    return rows


def _gb(size):
    return f"{size / 2**30:.1f}".replace(".", ",") + " GB"


def slow(seconds=5):
    samples = defaultdict(list)
    cpu_seconds, names = Counter(), {}
    exe = shutil.which("nvidia-smi")
    psutil.cpu_percent()
    processes = _processes()
    disks = psutil.disk_io_counters(perdisk=True) or {}
    start = previous = time.monotonic()
    deadline = start + max(0.1, seconds)
    while previous < deadline:
        time.sleep(max(0, min(previous + 0.5, deadline) - time.monotonic()))
        samples["CPU"].append(psutil.cpu_percent())
        samples["RAM"].append(psutil.virtual_memory().percent)
        current = _processes()
        current_disks = psutil.disk_io_counters(perdisk=True) or {}
        now = time.monotonic()
        elapsed = max(now - previous, 0.001)
        for name in disks.keys() & current_disks.keys():
            delta = _disk_ms(current_disks[name]) - _disk_ms(disks[name])
            samples[f"Disk {name}"].append(min(100, max(0, delta / (10 * elapsed))))
        for pid, (name, cpu, _) in current.items():
            old_name, old_cpu, _ = processes.get(pid, (name, cpu, 0))
            if name == old_name:
                cpu_seconds[pid] += max(0, cpu - old_cpu)
            names[pid] = name
        previous, processes, disks = now, current, current_disks
        if exe:
            for index, util, vram in _gpu(exe):
                samples[f"GPU {index}"].append(util)
                samples[f"VRAM {index}"].append(vram)

    scale = 100 / ((previous - start) * (psutil.cpu_count() or 1))
    cpu_load = Counter({pid: value * scale for pid, value in cpu_seconds.items()})
    ram_bytes = Counter({pid: row[2] for pid, row in processes.items()})
    detail, bottlenecks = [], []
    for name, values in samples.items():
        avg, peak = mean(values), max(values)
        threshold = 85 if name == "CPU" else 90
        status = "sürekli yüksek" if avg > threshold else "anlık sıçrama" if peak > threshold else "normal"
        detail.append(f"{name}: ortalama %{avg:.1f}, tepe %{peak:.1f} ({status})")
        if avg > threshold:
            bottlenecks.append((avg, name))
    if not any(name.startswith("Disk ") for name in samples):
        detail.append("Disk etkinliği ölçülemedi.")
    if exe and not any(name.startswith("GPU ") for name in samples):
        detail.append("NVIDIA GPU ve VRAM ölçülemedi.")

    def label(pid):
        return f"{names[pid]} (PID {pid})"

    detail.append("En çok CPU: " + ", ".join(f"{label(p)} %{v:.1f}" for p, v in cpu_load.most_common(3)))
    detail.append("En çok RAM: " + ", ".join(f"{label(p)} {_gb(v)}" for p, v in ram_bytes.most_common(3)))
    pid = os.getpid()
    detail.append(f"Mira (PID {pid}): CPU %{cpu_load[pid]:.1f}, RAM {_gb(ram_bytes[pid])}"
                  if pid in names else f"Mira (PID {pid}): ölçülemedi")
    ollama = [p for p, name in names.items() if name.lower().startswith("ollama")]
    detail.extend(f"Ollama {label(p)}: CPU %{cpu_load[p]:.1f}, RAM {_gb(ram_bytes[p])}" for p in ollama)
    if not ollama:
        detail.append("Ollama süreci görülmedi.")

    say = "Bilgisayar yavaş değil gibi görünüyor."
    if bottlenecks:
        avg, name = max(bottlenecks)
        say = f"{name} kullanımı sürekli yüksek, ortalama yüzde {avg:.0f}."
        top = ram_bytes if name == "RAM" else cpu_load if name == "CPU" else None
        if top:
            p, value = top.most_common(1)[0]
            usage = _gb(value) if name == "RAM" else f"%{value:.1f}".replace(".", ",")
            say = f"{name} kullanımı yüzde {avg:.0f}, en çok {names[p].removesuffix('.exe')} kullanıyor ({usage})."
    return Result(True, say, "\n".join(detail))


_MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def _permission(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "Value")[0]
    except OSError:
        return "bilinmiyor"


def mic():
    privacy, desktop = _permission(_MIC_KEY), _permission(_MIC_KEY + r"\NonPackaged")
    detail = f"Windows mikrofon izni: {privacy}. Masaüstü uygulamaları: {desktop}."
    try:
        device = sd.query_devices(kind="input")
        rate = int(device["default_samplerate"])
        detail += f" Varsayılan giriş: {device['name']} ({rate} Hz)."
    except (sd.PortAudioError, ValueError, OSError) as exc:
        return Result(False, "Varsayılan mikrofon bulunamadı veya sorgulanamadı.", f"{detail} {exc}")
    if privacy == "Deny" or desktop == "Deny":
        scope = "Windows" if privacy == "Deny" else "Windows masaüstü uygulamaları için"
        return Result(False, f"{scope} mikrofon erişimini engelliyor.", detail)
    try:
        with sd.InputStream(samplerate=rate, channels=1, dtype="float32") as stream:
            audio, overflow = stream.read(rate)
    except (sd.PortAudioError, ValueError, OSError) as exc:
        return Result(False, "Mikrofon açılamadı, cihaz kullanımda olabilir.", f"{detail} {exc}")
    rms = float(np.sqrt(np.mean(np.square(audio))))
    detail += f" Bir saniyelik RMS: {rms:.5f} (eşik 0,001)."
    if overflow:
        detail += " Giriş tamponu taştı."
    if rms < 0.001:
        return Result(False, "Mikrofon seçili ama ses gelmiyor.", detail)
    return Result(True, "Mikrofon ses alıyor.", detail)


def _gateway():
    out = _output(["route.exe", "print", "-4"], 3)
    routes = re.findall(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+([\d.]+)\s+[\d.]+\s+(\d+)\s*$",
                        out, re.M)
    return min(routes, key=lambda row: int(row[1]))[0] if routes else None


def _ping(host):
    out = _output(["ping.exe", "-4", "-n", "2", "-w", "1000", host], 4)
    # TTL gerçek hedef yanıtını ayırır; süre/zaman sözcüğüne bağlı kalma.
    times = [int(value) for value in re.findall(r"[=<]\s*(\d+)\s*ms[^\r\n]*\bTTL\s*=", out, re.I)]
    return (mean(times) if times else None), len(times)


def network():
    gateway = _gateway()
    local, local_count = _ping(gateway) if gateway else (None, 0)
    public, public_count = _ping("1.1.1.1")
    start = time.monotonic()
    try:
        socket.getaddrinfo("www.google.com", None)
        dns = (time.monotonic() - start) * 1000
        dns_detail = f"{dns:.0f} ms"
    except OSError as exc:
        dns = None
        dns_detail = f"çözümlenemedi ({exc})"

    def ping_detail(ms, count):
        return f"{ms:.0f} ms ({count}/2 yanıt)" if ms is not None else "yanıt yok"

    detail = f"Ağ geçidi ({gateway}): {ping_detail(local, local_count)}" if gateway else "Varsayılan IPv4 ağ geçidi bulunamadı."
    detail += f"\n1.1.1.1: {ping_detail(public, public_count)}\nDNS www.google.com: {dns_detail}"
    issues = []
    if not gateway:
        issues.append("Varsayılan ağ geçidi bulunamadı")
    for label, ms, count, limit in (("Ağ geçidi", local, local_count, 50),
                                    ("İnternet", public, public_count, 150)):
        if label == "Ağ geçidi" and not gateway:
            continue
        if count == 0:
            issues.append(f"{label} ping isteğine yanıt vermedi")
        elif count < 2 or ms > limit:
            issues.append(f"{label} ping yanıtı " + ("eksik" if count < 2 else "yavaş"))
    if dns is None or dns > 500:
        issues.append("DNS " + ("adresi çözümleyemedi" if dns is None else "yavaş"))
    return Result(not issues, ", ".join(issues) + "." if issues else "Ağ geçidi, internet ve DNS yanıt veriyor.", detail)


def app_wont_open(name, restart_targets=None):
    from tools import apps, events

    label, cmd, check = apps.resolve(name)
    if not cmd:
        return Result(False, f"{label} kurulu uygulamalarda bulunamadı. Başlat menüsündeki adını kontrol edin.")
    path = apps.executable(cmd) if not cmd.endswith(":") else None
    if not path and not cmd.endswith(":"):
        return Result(False, f"{label} için çalışan bir kurulum hedefi bulunamadı. Kurulumu onarın.", cmd)
    exe = check if check and check.lower().endswith(".exe") else path.name if path else ""
    now = datetime.now()
    condition = ("(Provider[@Name='Application Error'] and EventID=1000) or "
                 "(Provider[@Name='Application Hang'] and EventID=1002) or "
                 "Provider[@Name='SideBySide'] or Provider[@Name='Application Popup']")
    rows, error = events.diagnostic_events("Application", now - timedelta(minutes=30), now, condition)
    pattern = re.compile(rf"(?<![\w.-]){re.escape(exe)}(?![\w.-])", re.I)
    rows = [row for row in rows if exe and pattern.search(
        row.summary if row.provider.casefold() in ("application error", "application hang") else row.detail)]
    processes = []
    for proc in psutil.process_iter(["name", "exe", "create_time"]):
        if exe and (proc.info["name"] or "").casefold() == exe.casefold():
            actual = proc.info["exe"]
            if not actual or not path or path.name.casefold() != exe.casefold() or Path(actual) == path:
                processes.append(proc)
    visible = {pid for _, pid, _ in apps.win.windows()} if processes else set()
    background = [p.pid for p in processes if p.pid not in visible]
    if restart_targets is not None:
        # Doğrulanmış çalıştırılabilir dosyaya ait süreçleri onay için sakla.
        verified = [p for p in processes if path and p.info["exe"]
                    and Path(p.info["exe"]) == path and p.info["create_time"] is not None]
        if len(verified) == len(processes):
            restart_targets.append((label, name, verified))
    detail = [f"Kurulum hedefi: {path or cmd}"]
    if processes:
        detail.append("Arka planda penceresiz PID: " + (", ".join(map(str, background)) or "yok"))
        detail.append("Pencereli PID: " + (", ".join(str(p.pid) for p in processes if p.pid in visible) or "yok"))
    else:
        detail.append(f"{exe or 'Uygulama'} için çalışan süreç görülmedi.")
    detail.extend(f"{row.stamp:%H:%M:%S} | {row.detail}" for row in rows)
    detail.append(error or ("" if rows else "Son 30 dakikada bu exe için ilgili olay bulunamadı."))
    dependency = next((row for row in rows if re.search(r"microsoft\.vc\d+\.crt|"
                      r"\b(?:vcruntime|msvcp|msvcr)\d+(?:_\d+)?\.dll\b|visual c\+\+",
                      row.detail, re.I) and re.search(
                          r"sidebyside|not found|missing|could not|bulunamadı|eksik|0xc0000135",
                          row.detail, re.I)), None)
    failures = [row for row in rows if row.provider.casefold() in ("application error", "application hang")]
    if dependency:
        say = f"{label} için Visual C++ bileşeni hatası kaydedilmiş. İlgili Visual C++ paketini onarın."
    elif failures:
        say = f"{failures[0].summary} Uygulamayı yeniden başlatmayı deneyin."
    elif background:
        say = f"{label} arka planda penceresiz çalışıyor. Uygulamayı yeniden başlatmayı deneyin."
    elif processes:
        say = f"{label} çalışıyor ve penceresi var. Görev çubuğundan penceresini seçin."
    else:
        evidence = "Olay günlüğü okunamadı." if error else "Son otuz dakikada ilgili hata kaydı yok."
        say = f"{label} kurulu görünüyor. {evidence} Başlat menüsünden açmayı deneyin."
    return Result(True, say, "\n".join(filter(None, detail)))


def restart_app(label, name, processes):
    from tools import apps

    try:
        for proc in processes:
            if proc.is_running():
                proc.terminate()
        _, alive = psutil.wait_procs(processes, timeout=4)
    except psutil.Error as exc:
        return Result(False, f"{label} kapatılamadı.", str(exc))
    if alive:
        return Result(False, f"{label} kapanmadı.")
    return apps.open_app(name)


def after_sleep(name):
    from tools import events, winmaint

    now = datetime.now()
    sources = ("(Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=107) or "
               "(Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1)")
    wakes, wake_error = events.diagnostic_events("System", now - timedelta(days=30), now, sources, 1)
    device = winmaint.device_problem(name)
    detail = [device.detail or device.say]
    say = "Windows uyanma günlüğü okunamadı." if wake_error else "Son otuz günde uyanma kaydı bulunamadı."
    if wakes:
        wake = wakes[0]
        rows, error = events.diagnostic_events("System", wake.stamp, min(now, wake.stamp + timedelta(minutes=5)),
                                               "Level=1 or Level=2 or Level=3")
        terms = winmaint.device_terms(name)
        drivers = ("kernel-pnp", "driverframeworks", "usbhub", "display", "nvlddmkm", "wudf", "ndis")
        rows = [row for row in rows if any(term in fold(row.detail).replace("ı", "i") for term in terms)
                or any(term in row.provider.casefold() for term in drivers)]
        say = (f"Son uyanma saat {wake.stamp:%H.%M}." if wake.stamp.date() == now.date()
               else f"Son uyanma {wake.stamp:%d.%m.%Y} tarihinde saat {wake.stamp:%H.%M}.")
        say += (" Aygıt olayları okunamadı." if error else
                f" Ardından {len(rows)} aygıt veya sürücü olayı kaydedildi." if rows else
                " İlk beş dakikada ilgili aygıt veya sürücü hatası bulunamadı.")
        detail.extend([f"{wake.stamp:%d.%m.%Y %H:%M:%S} | {wake.detail}",
                       *(f"{row.stamp:%H:%M:%S} | {row.detail}" for row in rows), error])
    else:
        detail.append(wake_error)
    return Result(bool(wakes) or device.ok, f"{say} {device.say}", "\n".join(filter(None, detail)))


def wake_report(log_path, wav_dir):
    path = Path(log_path)
    now = datetime.now()
    cutoff = now - timedelta(minutes=30)
    try:
        anchor = datetime.fromtimestamp(path.stat().st_mtime)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return Result(False, "Uyandırma günlüğü okunamadı.", f"{path}: {exc}")

    recent = []
    # Günlük saat içeriyor. Dosya tarihi ve satır sırası gece yarısını da kapsar.
    for line in reversed(lines):
        match = re.match(r"^\[((?:[01]\d|2[0-3])):([0-5]\d):([0-5]\d)\] (.*)", line)
        if not match:
            continue
        stamp = anchor.replace(hour=int(match[1]), minute=int(match[2]), second=int(match[3]), microsecond=0)
        if stamp > anchor:
            stamp -= timedelta(days=1)
        anchor = stamp
        if stamp < cutoff:
            break
        if stamp <= now:
            recent.append((match[0][:10], match[4]))

    rejected = Counter()
    accepts = wakes = unanswered = 0
    pending = False
    heard_command = False
    wake_errors, mic_rows = [], []
    blocks, peak = 0, 0.0
    for stamp, msg in reversed(recent):
        key = fold(msg)
        sample = re.match(r"mikrofon veri: (\d+) blok, ses seviyesi tepe ([\d.]+)", msg, re.I)
        if sample:
            blocks += int(sample[1])
            peak = max(peak, float(sample[2].rstrip(".")))
        if sample or "mikrofon" in key or "ses seviyesi" in key:
            mic_rows.append(f"{stamp} {msg}")
        if msg.startswith("Uyandırma: ret"):
            reason = re.sub(r"^Uyandırma: ret — Vosk '.*?', ", "", msg)
            rejected[reason] += 1
        elif msg.startswith("Uyandırma: kabul"):
            accepts += 1
        elif msg.startswith("Uyandım ("):
            wakes += 1
            unanswered += pending
            pending = True
            heard_command = False
        elif pending and msg.startswith("Siz:"):
            heard_command = True
            if key.startswith("siz hey mira çalışmadı"):
                wakes -= 1
                pending = False
        elif pending and msg.startswith("Mira (") and ", başarısız)" not in msg:
            pending = False
        elif pending and (re.search(r"\bhata\w*|\berror\b|\bexception\b", key) or
                          msg.startswith(("Konuşma duyulmadı", "Anlaşılmadı:", "Mira ("))):
            wake_errors.append(f"{stamp} {msg}")
            unanswered += 1
            pending = False
    unanswered += pending
    wavs = []
    for wav in Path(wav_dir).glob("*.wav"):
        try:
            stamp = datetime.strptime(wav.name[:15], "%Y%m%d-%H%M%S")
        except ValueError:
            continue
        if cutoff <= stamp <= now:
            wavs.append(wav.name)
    count = sum(rejected.values())
    detail = (f"Son 30 dakika: {accepts} kabul, {count} ret, {wakes} uyanma, {unanswered} yanıtsız uyanma."
              f"\nSes örnekleri: {', '.join(sorted(wavs)) or 'yok'}")
    detail += "".join(f"\n{n} ret: {reason}" for reason, n in rejected.most_common())
    detail += "".join(f"\n{stamp} {msg}" for stamp, msg in reversed(recent)
                      if msg.startswith(("Uyandırma:", "Uyandım (")))
    mic = (f"Mikrofon {blocks} ses bloğu aldı, en yüksek seviye {peak:.4f}." if blocks else
           "Mikrofon ölçümünde ses bloğu yok." if any("Mikrofon veri:" in row for row in mic_rows) else
           "Mikrofonun veri aldığına dair ölçüm kaydı yok.")
    detail += "\n" + "\n".join([mic, *mic_rows[-10:], *wake_errors])
    if unanswered:
        say = ("Mira uyandı, komut yazıya döküldü ama cevap kaydedilmedi." if pending and heard_command else
               "Mira uyandı ama ardından komut veya cevap kaydedilmedi.")
        return Result(False, say + (" Yazılı hata kaydına bakın." if wake_errors else
                                   " Uyandıktan sonra komutu tekrar söyleyin."), detail)
    if count:
        reason = rejected.most_common(1)[0][0]
        return Result(False, f"Ses algılandı ama çağrı sözü {count} kez eşleşmedi. Ret nedeni: {reason.rstrip('.')}. "
                             "Hey Mira'yı ayrı ve net söyleyin.", detail)
    if wakes:
        return Result(True, "Mira uyandı ve ardından komut veya cevap kaydedildi.", detail)
    if accepts:
        return Result(False, "Çağrı sözü kabul edildi ama uyanma kaydedilmedi. Mira'yı yeniden başlatmayı deneyin.", detail)
    if blocks and peak >= 0.001:
        return Result(False, "Mikrofon ses aldı ama çağrı sözü adayı oluşmadı. Hey Mira'yı daha yakından söyleyin.", detail)
    if blocks:
        return Result(False, "Mikrofon veri aldı ama ses seviyesi çok düşük, çağrı sözü adayı yok. "
                             "Windows mikrofon giriş seviyesini kontrol edin.", detail)
    return Result(False, f"Son otuz dakikada konuşma algılandığına dair kayıt yok, çağrı sözü adayı da yok. "
                         f"{mic} Mikrofon teşhisini çalıştırın.", detail)
