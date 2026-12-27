"""Araya girme: Mira'nın kendi sesi onu susturuyor mu, kullanıcının "Hey Mira"sı duyuluyor mu?

Yanlış: Pocket sesiyle cümleler üretilir (içinde "dur", "sus", "yeter", "Mira" geçenler dahil) ve dinleyiciye verilir.
Doğru: data/uyandirma ve (varsa) benchmarks/wake_set içindeki "kabul" kayıtları, tek başına ve Mira'nın sesinin üstüne
karıştırılarak verilir. Hoparlör → mikrofon yankısı yok: gerçek odada sonuç daha kötü olabilir.
    .venv\\Scripts\\python benchmarks\\barge_eval.py
"""
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.barge import Barge  # noqa: E402
from audio.clap import ClapDetector  # noqa: E402
from audio.pocket import PocketTTS  # noqa: E402
from audio.vad import SileroVAD  # noqa: E402

OWN = [
    "Tamam, müziği durdurdum.", "Sus demediniz ama sesi kıstım.", "Yeterince bilgi bulamadım patron.",
    "Ben Mira, size nasıl yardımcı olabilirim?", "Dur bakalım, bir daha deneyeyim.", "Peki, yeter ki siz isteyin.",
    "Hey, bu harika bir fikir!", "Mira burada, dinliyorum.", "Durum şöyle: dört uygulama açık.",
    "Bugün hava parçalı bulutlu, en yüksek sıcaklık on iki derece olacak.",
    "Peki, mesela dünya genelinde en çok teknolojiyi kullanan ülkelerden biri hangisi?",
    "Evet, bunu yapabilirim ama önce hangi klasörü kastettiğinizi söyler misiniz?",
    "Sus.", "Dur.", "Yeter.", "Hey Mira.",
]


def to16k(x: np.ndarray, sr: int) -> np.ndarray:
    t = np.arange(0, len(x) / sr, 1 / 16000)
    return (np.clip(np.interp(t, np.arange(len(x)) / sr, x), -1, 1) * 32767).astype(np.int16)


def run(b: Barge, audio: np.ndarray) -> str | None:
    b.reset()
    audio = np.concatenate([audio, np.zeros(8000, np.int16)])
    for k in range(0, len(audio) - 1279, 1280):
        why = b.feed(audio[k:k + 1280])
        if why:
            return why
    return None


def load(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def main() -> None:
    cfg = config.load()
    t = cfg["tts"]
    tts = PocketTTS(config.resolve(t.get("pocket_path", "models/pocket-tr")), t.get("pocket_voice", "female_1"))
    from vosk import Model, SetLogLevel
    from win32api import GetShortPathName

    SetLogLevel(-1)
    model = Model(GetShortPathName(str(config.resolve(cfg["wake"]["model_path"]))))
    b = Barge(SileroVAD(), model, 16000, ClapDetector(16000, **cfg["clap"]))
    own = {}
    false = 0
    print("Mira'nın kendi sesi (tetiklememeli; tek kelimelik son dört satır hariç):")
    for s in OWN:
        a = to16k(tts._tts.generate(s, voice=tts.voice, seed=0), tts.sr)
        own[s] = a
        why = run(b, a)
        single = s in ("Sus.", "Dur.", "Yeter.", "Hey Mira.")
        false += bool(why) and not single
        print(f"  {'KESTİ: ' + why if why else 'geçti':20} {s}")
    print(f"Yanlış kesme: {false} / {len(OWN) - 4}")

    files = sorted(Path("data/uyandirma").glob("*kabul.wav"))
    labels = Path("benchmarks/wake_set/etiketler.csv")
    rows = labels.read_text("utf-8").splitlines()[1:] if labels.is_file() else []
    files += [Path("benchmarks/wake_set") / r.split(",")[0].strip('"') for r in rows if '"kabul"' in r]
    files = [f for f in files if f.exists()]
    bed = own["Bugün hava parçalı bulutlu, en yüksek sıcaklık on iki derece olacak."]
    alone = mixed = 0
    for f in files:
        x = load(f)
        alone += run(b, x) == "Hey Mira"
        n = min(len(x), len(bed))
        mix = np.clip(x[:n].astype(np.int32) + (bed[:n] * 0.35).astype(np.int32), -32768, 32767).astype(np.int16)
        mixed += run(b, mix) == "Hey Mira"
    print(f"Gerçek 'Hey Mira' kayıtları ({len(files)}): tek başına {alone}, Mira'nın sesi üstünde {mixed}")
    echo_test(b, own, files)


def echo_test(b: Barge, own: dict, files: list) -> None:
    """Hoparlör → oda → mikrofon benzetimi (gecikme, yansıma, kazanç), yankı gidericiyle ve onsuz."""
    from audio.aec import EchoCanceller

    rng = np.random.default_rng(0)
    ref = np.concatenate([own[s] for s in OWN[:12]]).astype(np.float64)

    def room(delay_ms: int, gain: float) -> np.ndarray:
        h = np.zeros(8000)
        d = int(delay_ms * 16)
        h[d] = gain
        h[d:] += rng.standard_normal(8000 - d) * np.exp(-np.arange(8000 - d) / 800) * gain / 6
        return h

    def chunks(a, x):
        return np.concatenate([a.process(x[0][k:k + 1280], x[1][k:k + 1280]) for k in range(0, len(x[0]) - 1279, 1280)])

    for delay, gain in ((120, 0.15), (250, 0.3)):
        h = room(delay, gain)
        echo = np.convolve(ref, h)[:len(ref)] + rng.standard_normal(len(ref)) * 30
        a = EchoCanceller()
        warm = int(20 * 16000)
        chunks(a, (echo[:warm], ref[:warm]))                      # ilk cevaplarda öğrenir
        rest_e, rest_r = echo[warm:], ref[warm:]
        out = chunks(a, (rest_e, rest_r)).astype(np.float64)
        erle = 10 * np.log10(np.mean(rest_e[:len(out)] ** 2) / np.mean(out ** 2))
        own_false = sum(bool(run(b, seg)) for seg in np.array_split(out.astype(np.int16), 6))
        hits = raw_hits = 0
        for f in files:
            x = load(f).astype(np.float64)
            off = int(rng.integers(0, len(rest_e) - len(x) - 16000))
            mic = rest_e[off:off + len(x) + 16000].copy()
            mic[8000:8000 + len(x)] += x
            r = rest_r[off:off + len(mic)]
            snap = (a.W.copy(), a.X.copy(), a.prev.copy(), a.erle)
            clean = chunks(a, (mic, r))
            a.W, a.X, a.prev, a.erle = snap
            hits += run(b, clean) == "Hey Mira"
            raw_hits += run(b, mic.astype(np.int16)) == "Hey Mira"
        print(f"Oda benzetimi gecikme {delay} ms, kazanç {gain}: yankı {erle:.1f} dB azaldı; Mira'nın kendi sesi yanlış "
              f"kesme {own_false}/6; 'Hey Mira' yankı gidericisiz {raw_hits}/{len(files)}, yankı gidericiyle {hits}/{len(files)}")


if __name__ == "__main__":
    main()
