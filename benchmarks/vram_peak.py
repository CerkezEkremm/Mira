"""Ses tanıma + sohbet modeli birlikte, ikisi de çalışırken ekran kartı belleğinin tepe değeri.

python benchmarks/vram_peak.py qwen3:8b
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from audio.stt import STT  # noqa: E402

model = sys.argv[1] if len(sys.argv) > 1 else "qwen3:8b"
URL = "http://127.0.0.1:11434"


def used() -> tuple[int, int]:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.split(",")
    return int(out[0]), int(out[1])


peak, stop = [0], threading.Event()


def watch() -> None:
    while not stop.is_set():
        peak[0] = max(peak[0], used()[0])
        time.sleep(0.2)


print(f"başlangıç: {used()[0]} / {used()[1]} MiB")
s = config.load()["stt"]
stt = STT(str(config.resolve(s["model_path"])), device=s["device"], compute_type=s["compute_type"])
print(f"ses tanıma yüklendi: {used()[0]} MiB")
requests.post(f"{URL}/api/chat", json={"model": model, "stream": False, "think": False, "keep_alive": "2m",
                                       "messages": [{"role": "user", "content": "Merhaba"}],
                                       "options": {"num_ctx": 4096, "num_predict": 8}}, timeout=120)
ps = requests.get(f"{URL}/api/ps").json()["models"]
m = next(x for x in ps if x["name"] == model)
print(f"sohbet modeli yüklendi: {used()[0]} MiB | modelin ekran kartında: {100 * m['size_vram'] / m['size']:.0f}%")
threading.Thread(target=watch, daemon=True).start()
files = sorted((ROOT / "benchmarks" / "recordings").glob("*.wav"))[:10]
for f in files:
    with wave.open(str(f)) as w:
        stt.transcribe(np.frombuffer(w.readframes(w.getnframes()), np.int16))
    requests.post(f"{URL}/api/chat", json={"model": model, "stream": False, "think": False, "keep_alive": "2m",
                                           "messages": [{"role": "user", "content": "Bana uzunca bir hikâye anlat."}],
                                           "options": {"num_ctx": 4096, "num_predict": 200}}, timeout=120)
stop.set()
total = used()[1]
print(f"tepe: {peak[0]} / {total} MiB  → boş kalan en az {total - peak[0]} MiB")
requests.post(f"{URL}/api/generate", json={"model": model, "keep_alive": 0})
