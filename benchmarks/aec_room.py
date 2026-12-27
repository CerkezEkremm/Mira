"""Gerçek odada yankı giderme: Mira'nın sesi hoparlörden çalınır, mikrofon aynı anda kaydedilir.

Ölçülen: hoparlör → mikrofon gecikmesi (zaman damgası tahmini doğru mu), yankının ne kadar azaldığı.
    .venv\\Scripts\\python benchmarks\\aec_room.py [kayıt klasörü] [--talk]
--talk: Mira konuşurken kullanıcı birkaç kez "Hey Mira" der; kullanıcının sesi mikrofona ulaşıyor mu, dinleyici yakalıyor mu.
"""
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.aec import EchoCanceller, Reference  # noqa: E402
from audio.mic import Mic  # noqa: E402
from audio.pocket import PocketTTS  # noqa: E402

LONG = ["Şimdi biraz uzun konuşacağım, siz de arada Hey Mira deyin.",
        "Bugün hava parçalı bulutlu, en yüksek sıcaklık on iki derece olacak, akşama doğru rüzgâr biraz artabilir.",
        "Bilgisayarınızda şu an dört uygulama açık, en çok belleği tarayıcı kullanıyor, disk ise yarı yarıya dolu.",
        "Peki, mesela dünya genelinde en çok teknolojiyi kullanan ülkelerden biri hangisi diye merak ediyorsanız, "
        "Güney Kore ve Japonya ilk akla gelenler arasında.",
        "Müzik listenizde en çok dinlediğiniz sanatçı Teoman, onu Sezen Aksu ve Mustafa Ceceli izliyor.",
        "Ölçüm bitti, teşekkür ederim."]
TEXT = ["Merhaba, ben Mira. Şimdi yankı giderme ölçümü yapıyorum.",
        "Bugün hava parçalı bulutlu, en yüksek sıcaklık on iki derece olacak.",
        "Bilgisayarınızda şu an dört uygulama açık, en çok belleği tarayıcı kullanıyor.",
        "Peki, mesela dünya genelinde en çok teknolojiyi kullanan ülkelerden biri hangisi?",
        "Ölçüm bitti, teşekkür ederim."]


def save(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(np.clip(x, -32768, 32767).astype(np.int16).tobytes())


def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    cfg = config.load()
    a, t = cfg["audio"], cfg["tts"]
    tts = PocketTTS(config.resolve(t.get("pocket_path", "models/pocket-tr")), t.get("pocket_voice", "female_1"))
    ref = Reference(16000, lead_ms=0)
    tts.reference = ref
    mic = Mic(a["samplerate"], a["chunk"], a["device"], a["ring_seconds"])
    talk = "--talk" in sys.argv
    mic.start()
    q = mic.tap_start()
    parts, done = [], threading.Event()

    def drain() -> None:                                 # kuyruk 8 sn'de dolar: sürekli boşalt
        while not done.is_set() or not q.empty():
            try:
                parts.append(q.get(timeout=0.1))
            except Exception:
                pass
    th = threading.Thread(target=drain, daemon=True)
    th.start()
    if talk:
        print("5 sn sonra Mira konuşacak; konuşurken 3-4 kez 'Hey Mira' deyin.", flush=True)
        time.sleep(5)
    tts.say_stream(LONG if talk else TEXT, mic=mic, tail_ms=600)   # mic.mute: konuşma tap kuyruğuna gider
    mic.mute()
    time.sleep(0.2)
    done.set()
    th.join()
    mic.tap_stop()
    mic.stop()
    t0 = parts[0][0]
    mic_sig = np.concatenate([c for _, c in parts]).astype(np.float64)
    ref_sig = np.concatenate([ref.read(tc, len(c)) for tc, c in parts]).astype(np.float64)
    save(out_dir / "oda_mikrofon.wav", mic_sig)
    save(out_dir / "oda_calinan.wav", ref_sig)
    if talk:
        listen(mic_sig, ref_sig, cfg)
        return
    print(f"{len(mic_sig) / 16000:.1f} sn kayıt; mikrofon tepe {np.abs(mic_sig).max():.0f}, çalınan tepe "
          f"{np.abs(ref_sig).max():.0f}; ilk parça zamanı {t0:.2f}, tampon boşalması {tts.underflows}")
    n = min(len(mic_sig), 16000 * 8)
    best = max(range(-4000, 8000, 16), key=lambda lag: abs(np.dot(mic_sig[max(lag, 0):n + min(lag, 0)],
                                                                  ref_sig[max(-lag, 0):n - max(lag, 0)])))
    print(f"Gerçek gecikme (mikrofon, çalınan zamandan sonra): {best / 16:.0f} ms "
          f"(süzgeç 150 ms önden başlar, 0,5 sn geriye bakar: -150…+350 ms arası sığar)")
    for lead in (150, 0, 300):
        r = Reference(16000, lead_ms=lead)
        r.t0, r.buf = ref.t0, ref.buf
        rs = np.concatenate([r.read(tc, len(c)) for tc, c in parts]).astype(np.float64)
        e = EchoCanceller()
        out = np.concatenate([e.process(c, rs[k:k + len(c)]) for k, (_, c) in
                              zip(np.cumsum([0] + [len(c) for _, c in parts[:-1]]), parts)]).astype(np.float64)
        sec = [(0, 3), (3, 6), (6, 9), (9, len(out) / 16000)]
        dbs = [10 * np.log10(np.mean(mic_sig[int(x * 16000):int(y * 16000)] ** 2) /
                             (np.mean(out[int(x * 16000):int(y * 16000)] ** 2) + 1e-9)) for x, y in sec]
        print(f"önden {lead} ms: yankı azalması 0-3/3-6/6-9/9-son sn: " + " / ".join(f"{d:.1f}" for d in dbs) + " dB")
        if lead == 150:
            save(out_dir / "oda_temiz.wav", out)


def listen(mic_sig: np.ndarray, ref_sig: np.ndarray, cfg: dict) -> None:
    from vosk import Model, SetLogLevel
    from win32api import GetShortPathName

    from audio.barge import Barge
    from audio.clap import ClapDetector
    from audio.vad import SileroVAD

    SetLogLevel(-1)
    print(f"{len(mic_sig) / 16000:.1f} sn kayıt. Saniye saniye mikrofon RMS / çalınan RMS:")
    print("  " + " ".join(f"{np.sqrt(np.mean(mic_sig[i:i + 16000] ** 2)):.0f}/{np.sqrt(np.mean(ref_sig[i:i + 16000] ** 2)):.0f}"
                          for i in range(0, len(mic_sig), 16000)))
    model = Model(GetShortPathName(str(config.resolve(cfg["wake"]["model_path"]))))
    b = Barge(SileroVAD(), model, 16000, ClapDetector(16000, **cfg["clap"]))
    e = EchoCanceller()
    clean = np.concatenate([e.process(mic_sig[k:k + 1280], ref_sig[k:k + 1280])
                            for k in range(0, len(mic_sig) - 1279, 1280)])
    hits = []
    for k in range(0, len(clean) - 1279, 1280):
        why = b.feed(clean[k:k + 1280])
        if why:
            hits.append(f"{k / 16000:.1f} sn: {why}")
            b.reset()
    print("Dinleyicinin yakaladıkları:", hits or "hiçbiri")


if __name__ == "__main__":
    main()
