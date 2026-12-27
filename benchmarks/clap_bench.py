"""Çift alkış ölçümü.

  yakalama:       python benchmarks/clap_bench.py capture --n 20
  yanlış uyanma:  python benchmarks/clap_bench.py false --minutes 60
                  (bu sürede ALKIŞLAMAYIN; konuşun, müzik çalın, klavye kullanın)
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.clap import ClapDetector  # noqa: E402
from audio.mic import Mic  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("mode", choices=["capture", "false"])
ap.add_argument("--n", type=int, default=20)
ap.add_argument("--timeout", type=float, default=6.0)
ap.add_argument("--minutes", type=float, default=60)
a = ap.parse_args()

cfg = config.load()
au = cfg["audio"]
mic = Mic(au["samplerate"], au["chunk"], au["device"], au["ring_seconds"])
det = ClapDetector(au["samplerate"], **cfg["clap"])
mic.start()
print(f"Mikrofon: {mic.device_name}")


def listen(seconds: float) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        it = mic.read(0.2)
        if it and det.process(it[1]):
            return True
    return False


try:
    if a.mode == "capture":
        hits = 0
        for i in range(1, a.n + 1):
            det.reset()
            mic.flush()
            print(f"[{i}/{a.n}] Şimdi iki kez alkışlayın...", end=" ", flush=True)
            ok = listen(a.timeout)
            hits += ok
            print("YAKALANDI" if ok else "kaçtı")
            time.sleep(1.0)
        print(f"\nSONUÇ yakalama: {hits}/{a.n} = %{100 * hits / a.n:.1f}")
    else:
        print(f"{a.minutes:g} dakika boyunca alkışlamayın. Normal çalışın, konuşun, müzik çalın. Ctrl+C ile erken bitirilebilir.")
        t0 = time.perf_counter()
        fires = []
        try:
            while time.perf_counter() - t0 < a.minutes * 60:
                if listen(1.0):
                    m = (time.perf_counter() - t0) / 60
                    fires.append(m)
                    print(f"  yanlış uyanma #{len(fires)} @ {m:.1f}. dk", flush=True)
        except KeyboardInterrupt:
            pass
        dk = (time.perf_counter() - t0) / 60
        print(f"\nSONUÇ yanlış uyanma: {len(fires)} / {dk:.1f} dk = {len(fires) / (dk / 60):.2f} / saat")
finally:
    mic.stop()
