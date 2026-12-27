"""Boşta kaynak ölçümü: main.py'yi başlatır, ısınmadan sonra N saniye CPU/RAM örnekler."""
import argparse
import subprocess
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]

ap = argparse.ArgumentParser()
ap.add_argument("--seconds", type=int, default=30)
ap.add_argument("--warmup", type=int, default=5)
ap.add_argument("args", nargs="*", help="main.py argümanları (ör. -- --no-stt)")
a = ap.parse_args()

p = subprocess.Popen([sys.executable, str(ROOT / "main.py"), *a.args], cwd=ROOT,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
ps = psutil.Process(p.pid)
try:
    # hazır satırını bekle
    for line in p.stdout:
        print(line.rstrip())
        if "Hazır." in line:
            break
    time.sleep(a.warmup)
    # venv python.exe Windows'ta asıl yorumlayıcıyı alt süreç olarak başlatır: hepsini say
    procs = [ps, *ps.children(recursive=True)]
    for q in procs:
        q.cpu_percent(None)
    cpu, ram = [], []
    for _ in range(a.seconds):
        time.sleep(1)
        cpu.append(sum(q.cpu_percent(None) for q in procs) / psutil.cpu_count())  # tüm çekirdeklere göre %
        ram.append(sum(q.memory_info().rss for q in procs) / 2**20)
    print(f"BOŞTA {a.seconds} sn | CPU ort %{sum(cpu)/len(cpu):.2f} tepe %{max(cpu):.2f} | "
          f"RAM ort {sum(ram)/len(ram):.0f} MB tepe {max(ram):.0f} MB | {psutil.cpu_count()} mantıksal çekirdek")
finally:
    for q in ps.children(recursive=True):
        q.terminate()
    p.terminate()
