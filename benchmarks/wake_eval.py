""""Hey Mira" kararını kayıtlı seslerle yeniden çalıştır: Vosk ne duydu, Whisper ne yazdı, karar ne.

python benchmarks/wake_eval.py data/uyandirma
Etiket: klasörde etiketler.csv varsa ("dosya","beklenen" = kabul/ret) ona göre doğru/yanlış sayılır.
"""
from __future__ import annotations

import csv
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
from audio.stt import STT  # noqa: E402
from audio.vad import SileroVAD  # noqa: E402
from audio.wake import WakeListener  # noqa: E402


def main() -> None:
    dirs = [Path(d) for d in sys.argv[1:]] or [ROOT / "data" / "uyandirma"]
    cfg = config.load()
    stt = STT(**{**cfg["stt"], "model_path": str(config.resolve(cfg["stt"]["model_path"]))})
    lines = []
    w = WakeListener(SileroVAD(16000), config.resolve(cfg["wake"]["model_path"]), 16000,
                     lambda a: stt.transcribe_wake(a)[0], lines.append)
    right = total = 0
    for d in dirs:
        labels = {}
        if (d / "etiketler.csv").exists():
            with open(d / "etiketler.csv", encoding="utf-8") as f:
                labels = {r["dosya"]: r["beklenen"] for r in csv.DictReader(f)}
        for f in sorted(d.glob("*.wav")):
            with wave.open(str(f)) as wf:
                x = np.frombuffer(wf.readframes(wf.getnframes()), np.int16)
            lines.clear()
            hit = w._check(x)
            got = "kabul" if hit else "ret"
            want = labels.get(f.name, "")
            mark = "" if not want else ("✓" if got == want else "✗")
            if want:
                total += 1
                right += got == want
            print(f"{mark:1} {f.parent.name}/{f.name:28} {got:5} {(lines[-1] if lines else '(Vosk aday görmedi)')[:110]}")
    if total:
        print(f"\nEtiketli: {right}/{total} doğru")


if __name__ == "__main__":
    main()
