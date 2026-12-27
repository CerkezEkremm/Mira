"""Sistem bilgisi: işlemci, bellek, pil, disk, saat, tarih."""
from __future__ import annotations

import datetime as dt
import shutil

import psutil

from tools import Result

_GUN = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
_AY = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def cpu() -> Result:
    p = psutil.cpu_percent(interval=0.3)
    return Result(True, f"İşlemci kullanımı yüzde {p:.0f}.")


def memory() -> Result:
    m = psutil.virtual_memory()
    return Result(True, f"Bellek yüzde {m.percent:.0f} dolu, {m.used / 2**30:.1f} gigabayt kullanılıyor.")


def top_memory() -> Result:
    best = max(psutil.process_iter(["name", "memory_info"]),
               key=lambda p: p.info["memory_info"].rss if p.info["memory_info"] else 0)
    name = (best.info["name"] or "?").removesuffix(".exe")
    return Result(True, f"En çok belleği {name} kullanıyor, {best.info['memory_info'].rss / 2**30:.1f} gigabayt.")


def battery() -> Result:
    b = psutil.sensors_battery()
    if b is None:
        return Result(False, "Pil bilgisi okunamadı.")
    plug = "şarjda" if b.power_plugged else "şarjda değil"
    return Result(True, f"Pil yüzde {b.percent:.0f}, {plug}.")


def disk() -> Result:
    u = shutil.disk_usage("C:\\")
    return Result(True, f"C sürücüsünde {u.free / 2**30:.0f} gigabayt boş yer var.")


def gpu() -> Result:
    from tools.sysmon import gpu as read_gpu
    g = read_gpu()
    if g is None:
        return Result(False, "Ekran kartı bilgisi okunamadı.")
    return Result(True, f"Ekran kartı belleği yüzde {100 * g['vram_used'] / g['vram_total']:.0f} dolu, "
                        f"kullanım yüzde {g['util']:.0f}, sıcaklık {g['temp']:.0f} derece.")


def uptime() -> Result:
    s = int(dt.datetime.now().timestamp() - psutil.boot_time())
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    parts = ([f"{d} gün"] if d else []) + ([f"{h} saat"] if h else []) + [f"{m} dakika"]
    return Result(True, f"Bilgisayar {' '.join(parts)}dır açık.")       # son parça hep "dakika"


def internet() -> Result:
    import socket
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=1.5).close()
        return Result(True, "İnternet bağlantısı var.")
    except OSError:
        return Result(True, "İnternet bağlantısı yok.")


def time_now() -> Result:
    n = dt.datetime.now()
    return Result(True, f"Saat {n.hour:02d}.{n.minute:02d}.")


def date_today() -> Result:
    n = dt.date.today()
    return Result(True, f"Bugün {n.day} {_AY[n.month - 1]}, {_GUN[n.weekday()]}.")


def temperature() -> Result:
    from tools.sysmon import cpu_temp, gpu
    t, g = cpu_temp(), gpu()
    if t is None and g is None:
        return Result(False, "Sıcaklığı okuyamadım.")
    parts = ([f"işlemci {t:.0f}"] if t is not None else []) + ([f"ekran kartı {g['temp']:.0f}"] if g else [])
    warn = " Epey sıcak." if (t or 0) >= 90 else ""
    return Result(True, "Sıcaklık: " + ", ".join(parts) + " derece." + warn)
