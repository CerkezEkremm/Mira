"""Dinleme modüllerini gerçek kayıtlarda karşılaştır: kelime hatası (WER) ve asıl önemlisi komut doğruluğu.

Komut doğruluğu: kayıttaki doğru cümle ile modelin çıktısı Mira'da aynı işe (niyet + bilgiler) gidiyor mu?

  python benchmarks/eval_intent.py models/bitig-large-v1.0-ct2
  python benchmarks/eval_intent.py models/bitig-large-v1.0-ct2 --commands      # Vosk komut katmanı + Whisper
"""
import argparse
import gc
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
from commands import route  # noqa: E402
from trtext import edit_distance, normalize  # noqa: E402


def intent_key(text: str) -> tuple:
    it = route(text)
    args = {k: v for k, v in it.args.items() if k not in ("at", "text")}
    if it.name in ("app_open", "app_close") and "name" in args:      # "Not Defteri aç" = "Not Defteri'ni aç"
        from tools.apps import resolve
        args["name"] = resolve(args["name"])[0].lower()
    return it.name, tuple(sorted(args.items()))


def load_set(dirs: list[Path]) -> list[tuple[str, np.ndarray, str]]:
    out = []
    for d in dirs:
        for f in sorted(d.glob("*.wav")):
            with wave.open(str(f)) as w:
                x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
            out.append((f"{d.name}/{f.stem}", x, f.with_suffix(".txt").read_text("utf-8-sig").strip()))
    return out


def evaluate(name: str, transcribe, data, show: bool) -> dict:
    err = words = exact = intents = 0
    ms, wrong = [], []
    for key, x, ref in data:
        t = time.perf_counter()
        hyp = transcribe(x)
        ms.append(1000 * (time.perf_counter() - t))
        r, h = normalize(ref), normalize(hyp)
        e = edit_distance(r, h)
        err, words, exact = err + e, words + len(r), exact + (e == 0)
        ok = intent_key(ref) == intent_key(hyp)
        intents += ok
        if not ok:
            wrong.append(f"   {key}: {ref!r} → {hyp!r}  ({route(hyp).name}, doğrusu {route(ref).name})")
    n = len(data)
    if show:
        print(f"\n{name} — yanlış anlaşılan komutlar:")
        print("\n".join(wrong) or "   yok")
    return {"ad": name, "wer": 100 * err / words, "tam": exact, "komut": intents, "n": n,
            "ms": statistics.median(ms)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="+", help="CTranslate2 Whisper klasörleri")
    ap.add_argument("--dirs", nargs="*", default=[str(HERE / "recordings"), str(HERE / "recordings2")])
    ap.add_argument("--commands", action="store_true", help="Vosk komut katmanını da dene (her modelle)")
    ap.add_argument("--snap", action="store_true", help="en yakın komuta düzeltmeyi de dene")
    ap.add_argument("--level", type=float, default=0.0, help="ses seviyesi dengeleme hedefi (ör. 0.5)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    data = load_set([Path(d) for d in a.dirs])
    cfg = config.load()
    rows = []
    for m in a.models:
        s = dict(cfg["stt"], model_path=str(config.resolve(m)), level=a.level)
        stt = STT(**s)
        label = Path(m).name + (f" +seviye {a.level}" if a.level else "")
        cache = {}

        def whisper(x, stt=stt, cache=cache):              # aynı kaydı varyantlar arasında yeniden çözme
            k = x.tobytes()[:4000] + len(x).to_bytes(4, "little")
            if k not in cache:
                cache[k] = stt.transcribe(x)
            return cache[k]

        rows.append(evaluate(label, whisper, data, not a.quiet))
        if a.snap:
            from audio.listen import snap
            rows.append(evaluate(f"{label} +düzeltme", lambda x: snap(whisper(x)), data, not a.quiet))
        if a.commands:
            from audio.listen import CommandListener, snap
            cl = CommandListener.from_config(cfg)
            W = type("W", (), {"transcribe": staticmethod(whisper)})
            rows.append(evaluate(f"{label} +düzeltme +Vosk yedek",
                                 lambda x: cl.transcribe(x, W), data, not a.quiet))
            print(f"   (Vosk komut katmanı {cl.hits}/{len(data)} kaydı kendisi çözdü)")
        del stt
        gc.collect()
    print(f"\n{len(data)} gerçek kayıt")
    print("| Model | WER | Tam doğru cümle | Doğru komut | Süre (ortanca) |\n|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['ad']} | %{r['wer']:.1f} | {r['tam']}/{r['n']} | **{r['komut']}/{r['n']}** | {r['ms']:.0f} ms |")


if __name__ == "__main__":
    main()
