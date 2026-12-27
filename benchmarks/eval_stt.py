"""Kayıtlı test setinde WER ve STT süresi ölçer.

  python benchmarks/eval_stt.py                         # settings.toml modeli
  python benchmarks/eval_stt.py --model models/bitig-large-v1.0-ct2 --beam 2 --dir benchmarks/recordings
"""
import argparse
import statistics
import sys
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import config  # noqa: E402
from audio.stt import STT  # noqa: E402
from trtext import edit_distance, normalize  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--dir", default=str(HERE / "recordings"))
ap.add_argument("--model")
ap.add_argument("--compute")
ap.add_argument("--beam", type=int)
ap.add_argument("--no-prompt", action="store_true")
a = ap.parse_args()

s = dict(config.load()["stt"])
s["model_path"] = str(config.resolve(a.model or s["model_path"]))
if a.compute:
    s["compute_type"] = a.compute
if a.beam:
    s["beam_size"] = a.beam
if a.no_prompt:
    s["initial_prompt"] = None
stt = STT(**s)

files = sorted(Path(a.dir).glob("*.wav"))
if not files:
    sys.exit(f"Kayıt yok: {a.dir}")
err = words = dogru = 0
sureler = []
for f in files:
    with wave.open(str(f)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    ref = f.with_suffix(".txt").read_text("utf-8-sig").strip()
    t = time.perf_counter()
    hyp = stt.transcribe(x)
    sureler.append(1000 * (time.perf_counter() - t))
    r, h = normalize(ref), normalize(hyp)
    e = edit_distance(r, h)
    err += e
    words += len(r)
    dogru += e == 0
    if e:
        print(f"{f.stem}: {e} hata | ref: {ref} | çıktı: {hyp}")

n = len(files)
sureler.sort()
print(f"\nModel: {Path(s['model_path']).name} {s['compute_type']} beam={s['beam_size']} prompt={'evet' if s['initial_prompt'] else 'hayır'}")
print(f"SONUÇ WER: %{100 * err / words:.2f} ({err}/{words} kelime) | tam doğru cümle: {dogru}/{n}")
print(f"STT süresi: ort {statistics.mean(sureler):.0f} ms | p50 {sureler[n // 2]:.0f} | p95 {sureler[min(n - 1, int(n * 0.95))]:.0f} ms")
