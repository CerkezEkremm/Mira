"""100 cümlelik STT test setini kullanıcının sesiyle kaydeder (kaldığı yerden devam eder).

  python benchmarks/record_stt.py
  python benchmarks/record_stt.py --dir benchmarks/recordings2 --only 9,12,13   # seçili cümleler, ayrı klasör
Her cümlede: Enter = kaydet (bipten sonra okuyun), t = son kaydı tekrarla, s = atla, q = çık.
"""
import argparse
import sys
import wave
import winsound
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.mic import Mic  # noqa: E402
from audio.vad import Endpointer, SileroVAD  # noqa: E402

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--dir", default=str(HERE / "recordings"))
ap.add_argument("--only", default="", help="virgülle cümle numaraları, ör. 9,12,13")
ap.add_argument("--sentences", default=str(HERE / "stt_sentences_tr.txt"),
                help="cümle dosyası (bağımsız doğrulama: benchmarks/dogrulama_cumleleri.txt)")
args = ap.parse_args()
OUT = Path(args.dir)
OUT.mkdir(parents=True, exist_ok=True)
cumleler = [c.strip() for c in Path(args.sentences).read_text("utf-8").splitlines()
            if c.strip() and not c.startswith("#")]
secili = {int(x) for x in args.only.split(",") if x.strip()}

cfg = config.load()
au = cfg["audio"]
mic = Mic(au["samplerate"], au["chunk"], au["device"], au["ring_seconds"])
ep = Endpointer(SileroVAD(), au["samplerate"], **dict(cfg["vad"], start_timeout_s=6))
mic.start()
print(f"Mikrofon: {mic.device_name}. Normal sesinizle, bilgisayarın başında konuşur gibi okuyun.\n")


def kaydet(i: int, metin: str) -> bool:
    winsound.Beep(880, 90)
    mic.after_cue(au["cue_tail_ms"])
    ep.start()
    while True:
        it = mic.read(1.0)
        if not it:
            continue
        u = ep.feed(*it)
        if u:
            break
    if u.reason == "konuşma_yok":
        print("   Konuşma duyulmadı, tekrar deneyin.")
        return False
    with wave.open(str(OUT / f"{i:03d}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(au["samplerate"])
        w.writeframes(u.audio.tobytes())
    (OUT / f"{i:03d}.txt").write_text(metin, "utf-8")
    print(f"   kaydedildi ({len(u.audio) / au['samplerate']:.1f} sn)")
    return True


try:
    son = None
    i = 0
    while i < len(cumleler):
        n = i + 1
        if (OUT / f"{n:03d}.wav").exists() or (secili and n not in secili):
            i += 1
            continue
        cmd = input(f"[{n}/{len(cumleler)}] «{cumleler[i]}»  Enter/t/s/q: ").strip().lower()
        if cmd == "q":
            break
        if cmd == "s":
            i += 1
            continue
        if cmd == "t" and son:
            kaydet(son, cumleler[son - 1])
            continue
        if kaydet(n, cumleler[i]):
            son = n
            i += 1
    kayitli = len(list(OUT.glob("*.wav")))
    print(f"\n{kayitli}/{len(secili) or len(cumleler)} cümle kayıtlı: {OUT}")
finally:
    mic.stop()
