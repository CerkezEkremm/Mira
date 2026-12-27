"""STT duman testi: model GPU'ya yükleniyor mu, VRAM ne kadar, süre ne kadar.
İsteğe bağlı: --wav ile 16 kHz mono wav dosyası yazıya çevrilir."""
import argparse
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.stt import STT  # noqa: E402


def vram_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])


ap = argparse.ArgumentParser()
ap.add_argument("--model", default=None, help="model klasörü (varsayılan: settings.toml)")
ap.add_argument("--compute", default=None)
ap.add_argument("--wav", nargs="*", default=[])
a = ap.parse_args()

s = dict(config.load()["stt"])
s["model_path"] = str(config.resolve(a.model or s["model_path"]))
if a.compute:
    s["compute_type"] = a.compute
v0 = vram_mib()
stt = STT(**s)
v1 = vram_mib()
print(f"Model: {Path(s['model_path']).name} {s['compute_type']} | yükleme {stt.load_s:.1f} sn | VRAM +{v1 - v0} MiB")

for sec in (2, 5):
    x = (np.random.default_rng(0).normal(0, 300, 16000 * sec)).astype(np.int16)
    t = time.perf_counter()
    stt.transcribe(x)
    print(f"{sec} sn gürültü: {1000 * (time.perf_counter() - t):.0f} ms")

for w in a.wav:
    with wave.open(w) as f:
        assert f.getframerate() == 16000 and f.getnchannels() == 1
        x = np.frombuffer(f.readframes(f.getnframes()), np.int16)
    t = time.perf_counter()
    txt = stt.transcribe(x)
    print(f"{Path(w).name} ({len(x)/16000:.1f} sn): {1000 * (time.perf_counter() - t):.0f} ms → {txt}")
