"""Ses tanıma: ekran kartı mı işlemci mi? Aynı kayıtlarda süre ve doğruluk (8B sohbet modeline yer açmak için).

python benchmarks/stt_device.py [--n 20] [--threads 16]
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from audio.stt import STT  # noqa: E402
from textutil import fold  # noqa: E402


def load(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def run(device: str, compute: str, files: list[Path], threads: int) -> tuple[list[float], int, float]:
    s = config.load()["stt"]
    if device == "cpu":
        import faster_whisper
        orig = faster_whisper.WhisperModel.__init__

        def init(self, *a, **k):
            orig(self, *a, **{**k, "cpu_threads": threads})
        faster_whisper.WhisperModel.__init__ = init
    stt = STT(str(config.resolve(s["model_path"])), device=device, compute_type=compute,
              beam_size=s.get("beam_size", 1), initial_prompt=s.get("initial_prompt"))
    times, right = [], 0
    for f in files:
        audio = load(f)
        t = time.perf_counter()
        text = stt.transcribe(audio)
        times.append(time.perf_counter() - t)
        want = f.with_suffix(".txt").read_text("utf-8").strip()
        right += fold(text).strip(" .!?") == fold(want).strip(" .!?")
    return times, right, stt.load_s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--only", choices=["cuda", "cpu"])
    a = ap.parse_args()
    files = sorted((ROOT / "benchmarks" / "recordings").glob("*.wav"))[: a.n]
    secs = statistics.mean(len(load(f)) / 16000 for f in files)
    print(f"{len(files)} kayıt, ortalama {secs:.1f} sn ses")
    for device, compute in (("cuda", "int8_float16"), ("cpu", "int8")):
        if a.only and device != a.only:
            continue
        times, right, load_s = run(device, compute, files, a.threads)
        print(f"{device:4} {compute:13} yükleme {load_s:5.1f} sn | ortalama {statistics.mean(times):.2f} sn, "
              f"en kötü {max(times):.2f} sn | birebir doğru {right}/{len(files)}")


if __name__ == "__main__":
    main()
