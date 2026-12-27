"""Dinlemenin her aşamasını ayrı göster: söylenen → Whisper ham → düzeltme → Vosk yedek → Mira'nın kullandığı son metin.

Önbellek yok: her kayıt bir kez, gerçek sürede çözülür. İki ayrı puan: kelimeler ne kadar doğru duyuldu (WER, ham ve
son) ve doğru işlem seçildi mi (niyet). "Bozdu": ham metin doğru işe gidiyordu ama düzeltme/yedek yanlışa çevirdi.

  python benchmarks/eval_stages.py --out sonuc.json              # şimdiki kod
  python benchmarks/eval_stages.py --raw sonuc.json --out eski.json   # aynı ham metinlerle (başka sürümde) yeniden hesapla
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import config  # noqa: E402
from eval_intent import intent_key, load_set  # noqa: E402
from trtext import edit_distance, normalize  # noqa: E402

_CHATTY = ("chat", "empty", "research", "unsupported")


def wer(pairs) -> float:
    e = w = 0
    for ref, hyp in pairs:
        r = normalize(ref)
        e, w = e + edit_distance(r, normalize(hyp)), w + len(r)
    return 100 * e / max(1, w)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dirs", nargs="*", default=[str(HERE / "recordings"), str(HERE / "recordings2")])
    ap.add_argument("--raw", help="ham Whisper metinlerini bu dosyadan al (sürüm karşılaştırması)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    from audio.listen import CommandListener, snap
    from commands import route
    cfg = config.load()
    data = load_set([Path(d) for d in a.dirs])
    given = {r["kayit"]: r for r in json.loads(Path(a.raw).read_text("utf-8"))} if a.raw else {}
    stt = None if given else __import__("audio.stt", fromlist=["STT"]).STT(**cfg["stt"])
    cl = CommandListener.from_config(cfg)
    rows = []
    for key, x, ref in data:
        t0 = time.perf_counter()
        raw = given[key]["ham"] if given else stt.transcribe(x)
        t1 = time.perf_counter()
        fixed = snap(raw)
        final, source = fixed, "whisper"
        if route(fixed).name in _CHATTY:
            heard = cl.recognize(x)
            if heard:
                final, source = heard, "vosk"
        t2 = time.perf_counter()
        want = intent_key(ref)
        rows.append({"kayit": key, "soylenen": ref, "ham": raw, "duzeltme": fixed, "son": final, "kaynak": source,
                     "ham_dogru": intent_key(raw) == want, "son_dogru": intent_key(final) == want,
                     "ms_whisper": None if given else round(1000 * (t1 - t0)), "ms_sonrasi": round(1000 * (t2 - t1))})
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    n = len(rows)
    broke = [r for r in rows if r["ham_dogru"] and not r["son_dogru"]]
    saved = [r for r in rows if not r["ham_dogru"] and r["son_dogru"]]
    print(f"{n} kayıt | WER ham %{wer((r['soylenen'], r['ham']) for r in rows):.1f} → son "
          f"%{wer((r['soylenen'], r['son']) for r in rows):.1f} | doğru işlem ham {sum(r['ham_dogru'] for r in rows)}"
          f" → son {sum(r['son_dogru'] for r in rows)} | düzeltmenin kurtardığı {len(saved)}, BOZDUĞU {len(broke)}")
    if not given:
        print(f"Whisper ortanca {statistics.median(r['ms_whisper'] for r in rows)} ms (önbelleksiz); düzeltme + yedek "
              f"ortanca {statistics.median(r['ms_sonrasi'] for r in rows)} ms")
    for r in broke:
        print(f"  BOZDU {r['kayit']}: {r['soylenen']!r} → ham {r['ham']!r} → son {r['son']!r}")
    for r in rows:
        if not r["son_dogru"]:
            print(f"  yanlış {r['kayit']}: {r['soylenen']!r} → ham {r['ham']!r} → son {r['son']!r}")


if __name__ == "__main__":
    main()
