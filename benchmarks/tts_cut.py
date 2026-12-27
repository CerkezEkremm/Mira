"""Pocket sesi cümleyi yarıda kesiyor mu? Hoparlöre çalmadan üretir, Whisper'la geri okur.

ham: modelin çıktısı; son: Mira'nın çaldığı (TailGuard + PauseTrim sonrası). Eksik kelime hamda da varsa sebep model,
yalnız sonda varsa sebep Mira'nın kırpması.
    .venv\\Scripts\\python benchmarks\\tts_cut.py --seeds 3
"""
import argparse
import logging
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from audio.pocket import PauseTrim, PocketTTS, TailGuard  # noqa: E402
from audio.stt import STT  # noqa: E402
from textutil import fold  # noqa: E402

SENTENCES = [
    "Harika patron, proje hakkında daha detaylı anlatır mısınız?",
    "Bugün hava parçalı bulutlu, en yüksek sıcaklık on iki derece olacak.",
    "Peki, mesela dünya genelinde en çok teknolojiyi kullanan ülkelerden biri hangisi?",
    "Tamam, alarmı yarın sabah yediye kurdum, başka bir şey ister misiniz?",
    "Bu şarkı sakin bir akşam için çok uygun, sesini biraz kısayım mı?",
    "İstanbul'un fethi bin dört yüz elli üç yılında, Fatih Sultan Mehmet döneminde gerçekleşti.",
    "Bilgisayarınızda şu an dört uygulama açık, en çok belleği tarayıcı kullanıyor.",
    "Anladım efendim, hata yapılmışsa onu düzeltirim.",
    "Not aldım: yarın akşam annemi aramayı unutma.",
    "Evet, bunu yapabilirim ama önce hangi klasörü kastettiğinizi söyler misiniz?",
]


def words(s: str) -> list[str]:
    return re.findall(r"\w+", fold(s))


def missing_tail(want: str, got: str) -> int:
    """Sondan kaç kelime duyulmadı (son kelimeden geriye, duyulan ilk kelimeye kadar)."""
    w, g = words(want), set(words(got))
    n = 0
    for x in reversed(w):
        if x in g or any(x[:4] == y[:4] for y in g):
            break
        n += 1
    return n


def to16k(x: np.ndarray, sr: int) -> np.ndarray:
    t = np.arange(0, len(x) / sr, 1 / 16000)
    y = np.interp(t, np.arange(len(x)) / sr, x)
    return (np.clip(y, -1, 1) * 32767).astype(np.int16)


class Warnings(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.seen = []

    def emit(self, record):
        self.seen.append(record.getMessage())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    a = ap.parse_args()
    cfg = config.load()
    t = cfg["tts"]
    tts = PocketTTS(config.resolve(t.get("pocket_path", "models/pocket-tr")), t.get("pocket_voice", "female_1"),
                    t.get("pocket_emotion", ""))
    stt = STT(**{**cfg["stt"], "model_path": str(config.resolve(cfg["stt"]["model_path"]))})
    warn = Warnings()
    logging.getLogger().addHandler(warn)
    rows, cut_model, cut_mira = [], 0, 0
    for s in SENTENCES:
        for seed in range(a.seeds):
            warn.seen.clear()
            trim, guard = PauseTrim(tts.sr), TailGuard(tts.sr)
            raw, played = [], []
            for chunk in tts._tts.stream(s, voice=tts.voice, emotion=tts.emotion, seed=seed):
                raw.append(np.asarray(chunk, np.float32).ravel())
                played.append(trim(guard(chunk)))
            guard.end()
            raw_a, play_a = np.concatenate(raw), np.concatenate(played)
            raw_t = stt.transcribe(to16k(raw_a, tts.sr))
            play_t = stt.transcribe(to16k(play_a, tts.sr))
            m_raw, m_play = missing_tail(s, raw_t), missing_tail(s, play_t)
            cut_model += m_raw > 0
            cut_mira += m_play > m_raw
            mark = "MODEL" if m_raw else ("MIRA" if m_play else "")
            print(f"{mark:5} s{seed} {len(raw_a) / tts.sr:4.1f}sn atılan {guard.dropped_ms:3d}ms "
                  f"{'UYARI ' if warn.seen else ''}| {s}\n      ham: {raw_t}\n      son: {play_t}", flush=True)
            rows.append((s, seed, m_raw, m_play, guard.dropped_ms, bool(warn.seen)))
    n = len(rows)
    print(f"\n{n} üretim: model sonu kesti {cut_model}, Mira'nın kırpması kesti {cut_mira}, "
          f"azami uzunluk uyarısı {sum(r[5] for r in rows)}")


if __name__ == "__main__":
    main()
