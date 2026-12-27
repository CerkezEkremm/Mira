"""Mira'nın ve bilgisayarın kaynak kullanımını okur."""
from __future__ import annotations

import csv
import subprocess
from collections import defaultdict

import psutil

from tools import Result
from tools.sysmon import _SKIP


def _process_vram(pids: set[int]) -> tuple[float, bool]:
    """Okunabilen süreç belleği (GB) ve ölçümün tam olup olmadığı."""
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_gpu_memory", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0, False

    used, complete = 0, True
    for row in csv.reader(output.splitlines()):
        if not row:
            continue
        try:
            if int(row[0]) in pids:
                used += int(row[1])
        except (ValueError, IndexError):
            complete = False
    return used / 1024, complete


def _tr(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _size(gb: float) -> str:
    """1 GB altı MB ile: '0,0 GB' denmesin."""
    return f"{_tr(gb)} GB" if gb >= 1 else f"{round(gb * 1024 / 10) * 10:.0f} MB"


def measure(chat=None) -> Result:
    root = psutil.Process()
    own = {root.pid: root}
    try:
        own.update((p.pid, p) for p in root.children(recursive=True))
    except psutil.Error:
        pass

    pids = set(own)
    pids.update(p.pid for p in psutil.process_iter())
    sampled = []
    for pid in pids:
        try:
            # Canlı izleyicinin işlemci örneklerini değiştirmeden ölç.
            p = own.get(pid) or psutil.Process(pid)
            name = p.name()
            if name not in _SKIP:
                p.cpu_percent(None)
                sampled.append((p, name))
        except psutil.Error:
            continue

    total_cpu = psutil.cpu_percent(interval=0.25)
    cores = psutil.cpu_count() or 1
    own_cpu = 0.0
    other_cpu = defaultdict(float)
    for p, name in sampled:
        try:
            cpu = p.cpu_percent(None) / cores
        except psutil.Error:
            continue
        if p.pid in own:
            own_cpu += cpu
        else:
            other_cpu[name.casefold().removesuffix(".exe")] += cpu

    rss = 0
    gpu_pids = set(own)
    for p in own.values():
        try:
            rss += p.memory_info().rss
            # Ollama'nın model belleğini API'den sayıyoruz.
            if p.name().casefold().startswith("ollama"):
                gpu_pids.discard(p.pid)
        except psutil.Error:
            continue

    process_vram, gpu_complete = _process_vram(gpu_pids)
    model_vram = chat.vram_usage() if chat is not None else 0.0
    vram = process_vram + (model_vram or 0.0)
    gpu_complete = gpu_complete and model_vram is not None

    say = f"Şu an {_size(rss / 2**30)} bellek kullanıyorum. İşlemci payım yüzde {_tr(own_cpu)}."
    if gpu_complete:
        say += f" Ekran kartı belleğim {_size(vram)}." if vram else " Ekran kartını kullanmıyorum."
    elif vram:
        say += f" Ekran kartında en az {_size(vram)} kullanıyorum."
    else:
        say += " Ekran kartı belleğimi ölçemedim."
    say += f" Bilgisayarda toplam işlemci yüzde {total_cpu:.0f}, bellek yüzde {psutil.virtual_memory().percent:.0f}"
    try:
        from tools import sysmon
        g = sysmon.gpu() or {}
    except Exception:
        g = {}
    if g.get("vram_used") is not None and g.get("vram_total"):
        say += f", ekran kartı belleği {_tr(g['vram_used'])}/{_tr(g['vram_total'])} GB dolu"
    say += "."
    if other_cpu:
        top = max(other_cpu, key=other_cpu.get)
        if other_cpu[top] > own_cpu and other_cpu[top] >= 1:
            say += f" İşlemciyi en çok {top} kullanıyor, yüzde {_tr(other_cpu[top])}."
    return Result(True, say)
