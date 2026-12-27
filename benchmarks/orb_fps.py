"""Küre çizim süresi (pencere açmadan): durum başına kare süresi ve bir çekirdekteki yük.

python benchmarks/orb_fps.py
"""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ui import orb  # noqa: E402


def main() -> None:
    o = orb.FloatingOrb.__new__(orb.FloatingOrb)
    scale = orb.user32.GetDpiForSystem() / 96
    o.size, o.level, o._flow, o._light = int(120 * scale), 0.0, 0.0, False
    print(f"küre {o.size}px (ölçek {scale:.2f}), süper örnekleme {orb.SS}x")
    for state in ("idle", "listening", "processing", "speaking"):
        o.state, o._m = state, list(orb.MOTION[state])
        o.level = .6 if state == "speaking" else 0.0
        ts = []
        for k in range(40):
            t0 = time.perf_counter()
            o._render(k * .03)
            ts.append(1000 * (time.perf_counter() - t0))
        med = statistics.median(ts)
        fps = orb.IDLE_FPS if state == "idle" else 1000 / 30          # tk döngüsü ~30 ms
        print(f"  {state:11} kare {med:5.1f} ms  (en kötü {max(ts):5.1f})  ~{fps:.0f} kare/sn → çekirdek %{med * fps / 10:.0f}")


if __name__ == "__main__":
    main()
