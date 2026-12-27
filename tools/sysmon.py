"""Ajan modu için canlı sistem ölçümü: işlemci (çekirdek çekirdek), sıcaklık, bellek, ekran kartı, işlemler, ağ, disk, pil.

Sıcaklık: Windows termal bölge sayaçları (Win32_PerfFormattedData_Counters_ThermalZoneInformation) —
yönetici izni gerektirmez. Ekran kartı: nvidia-smi.
"""
from __future__ import annotations

import subprocess
import threading
import time

import psutil

_SKIP = {"System Idle Process", "System", "Idle", "Registry", "Memory Compression"}


def cpu_temp() -> float | None:
    """En sıcak termal bölge (°C) ya da None."""
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        wmi = win32com.client.GetObject("winmgmts:root\\cimv2")
        zones = wmi.ExecQuery("SELECT HighPrecisionTemperature FROM Win32_PerfFormattedData_Counters_ThermalZoneInformation")
        temps = [z.HighPrecisionTemperature / 10 - 273.15 for z in zones if z.HighPrecisionTemperature]
        return round(max(temps), 1) if temps else None
    except Exception:
        return None


def gpu() -> dict | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total,"
                              "power.draw", "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             timeout=3, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        t, u, used, total, power = (float(x) for x in out.split(","))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return {"temp": t, "util": u, "vram_used": round(used / 1024, 1), "vram_total": round(total / 1024, 1),
            "power": round(power)}


class Monitor:
    """snapshot() her çağrıda önceki çağrıdan bu yana ortalamaları verir (ilk çağrı kısa bir ölçüm yapar)."""

    def __init__(self):
        self._net = psutil.net_io_counters()
        self._t = time.monotonic()
        self._procs: dict[int, psutil.Process] = {}
        self._lock = threading.Lock()
        psutil.cpu_percent(percpu=True)
        self._prime_procs()

    def _prime_procs(self) -> None:
        for p in psutil.process_iter(["name"]):
            if p.pid not in self._procs:
                try:
                    p.cpu_percent(None)
                    self._procs[p.pid] = p
                except psutil.Error:
                    pass

    def _top(self, n: int) -> list[dict]:
        ncpu = psutil.cpu_count() or 1
        usage: dict[str, float] = {}
        for pid, p in list(self._procs.items()):
            try:
                name = p.name()
                if name in _SKIP:
                    continue
                usage[name] = usage.get(name, 0) + p.cpu_percent(None) / ncpu
            except psutil.Error:
                self._procs.pop(pid, None)
        self._prime_procs()
        top = sorted(usage.items(), key=lambda kv: -kv[1])[:n]
        return [{"name": k.removesuffix(".exe"), "cpu": round(v, 1)} for k, v in top]

    def snapshot(self) -> dict:
        with self._lock:
            now, net = time.monotonic(), psutil.net_io_counters()
            dt = max(now - self._t, 1e-3)
            down, up = (net.bytes_recv - self._net.bytes_recv) / dt, (net.bytes_sent - self._net.bytes_sent) / dt
            self._net, self._t = net, now
            cores = psutil.cpu_percent(percpu=True)
            mem = psutil.virtual_memory()
            bat = psutil.sensors_battery()
            disk = psutil.disk_usage("C:\\")
            return {
                "cpu": round(sum(cores) / len(cores)), "cores": [round(c) for c in cores],
                "temp": cpu_temp(), "ram": round(mem.percent), "ram_used": round(mem.used / 2**30, 1),
                "ram_total": round(mem.total / 2**30, 1), "gpu": gpu(), "procs": self._top(5),
                "down": round(down / 1024), "up": round(up / 1024), "disk_free": round(disk.free / 2**30),
                "battery": round(bat.percent) if bat else None, "plugged": bool(bat and bat.power_plugged),
            }
