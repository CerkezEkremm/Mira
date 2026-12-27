""""Hey Mira" ile uyandırma: beklemedeyken kısa konuşma parçalarında çağrı sözünü arar.

Akış: Silero VAD konuşmayı parçalar → Vosk (yalnız "hey mira" / "mira" dilbilgisiyle) dinler →
güçlü eşleşme hemen uyandırır; sınırdakini Whisper doğrular (yüklüyse). "Hey Mira, sesi aç" tek nefeste
söylenirse komutun kalanı kaybolmaz: WakeHit.rest olarak dinlemeye devredilir.
Her deneme günlüğe yazılır ve sesi data/uyandirma/ klasörüne kaydedilir (son 40): eşikler gerçek sesle ayarlanır.
"""
from __future__ import annotations

import json
import re
import time
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from textutil import fold

_GRAMMAR = json.dumps(["hey mira", "ey mira", "hey miran", "mira", "miran", "[unk]"])
_NAME = {"mira", "miran"}
_HELLO = {"hey", "ey"}
_CONFIRM = re.compile(r"\b[mn][iıe]r[ae]n?\b")       # Whisper doğrulaması: Mira, Miran, Mera, Nira…
# Whisper kısa "Hey Mira"yı bazen kelimenin içinde duyar ("Emirat", "Teğmirden", "Mirak"; kullanıcının gerçek
# denemeleri): Vosk da eminse bu da yeter. "Hey Siri", "Bu şey miydi" bunu içermez.
_CONFIRM_LOOSE = re.compile(r"[mn][iıe]r")
# Whisper kısa "Hey Mira"nın sonunu yutar: "Heym'i de." (2026-12-11 gerçek deneme). Yalnız sözün BAŞINDA "hey mi…" ve
# Vosk da "hey" ile eminse (STRONG, eşik aynı). Kayıtlı 20 ret sesinde yalnız bu gerçek çağrıyı kabul etti.
_CONFIRM_HEY = re.compile(r"^\W*h?e[yi]+ ?m[iı]")


def _one_letter_off(text: str) -> bool:
    """Sözün tamamı "(h)ey mira"dan tek harf farklı mı: "Eyvira." (2026-12-25, uzaktan gerçek çağrı)."""
    said = re.sub(r"\W", "", text)
    return any(len(said) == len(want) and sum(a != b for a, b in zip(said, want)) <= 1
               for want in ("heymira", "eymira"))


SPEECH_P = 0.40          # VAD konuşma olasılığı eşiği
END_QUIET_W = 10         # 10 × 32 ms = 320 ms sessizlik: söz bitti
DECIDE_S = 1.8           # hâlâ konuşuyorsa bu kadar sesten sonra karar ver ("Hey Mira, sesi aç…")
STRONG = 0.60            # "hey mira": Mira kelimesinin Vosk güveni bunun üstündeyse doğrudan uyan
SURE = 0.90              # Whisper tek harf farklı duyduysa Vosk bu kadar emin olmalı
BARE = 0.85              # tek başına "Mira": daha sıkı (gündelik konuşmada geçebilir)
WEAK = 0.35              # bunun altındaki adaylar hiç doğrulanmaz


@dataclass
class WakeHit:
    rest: np.ndarray     # çağrı sözünden sonra aynı nefeste gelen ses (komutun başı)
    heard: str
    how: str             # "vosk" | "whisper doğruladı"


class WakeListener:
    def __init__(self, vad, model_dir: Path, samplerate: int = 16000,
                 confirm: Callable[[np.ndarray], str | None] | None = None,
                 log: Callable[[str], None] | None = None, save_dir: Path | None = None):
        from vosk import KaldiRecognizer, Model, SetLogLevel
        from win32api import GetShortPathName

        SetLogLevel(-1)
        self.model = Model(GetShortPathName(str(model_dir)))       # komut katmanı da bunu paylaşır
        self._rec = KaldiRecognizer
        self.vad, self.sr = vad, samplerate
        self.confirm = confirm           # ses → Whisper metni; None dönerse doğrulama yok (Whisper yükleniyor)
        self.log = log or (lambda _m: None)
        self.save_dir = save_dir
        self.reset()

    def reset(self) -> None:
        self.vad.reset()
        self._preroll: deque[np.ndarray] = deque(maxlen=5)          # konuşmadan önceki 400 ms
        self._buf: list[np.ndarray] = []
        self._speech_w = self._quiet_w = 0
        self._decided = False

    # ---------- akış ----------
    def feed(self, chunk: np.ndarray) -> WakeHit | None:
        probs = self.vad.probs(chunk)
        speech = any(p >= SPEECH_P for p in probs)
        if not self._buf:
            self._preroll.append(chunk)
            if not speech:
                return None
            self._buf = list(self._preroll)
            self._preroll.clear()
        else:
            self._buf.append(chunk)
        for p in probs:
            if p >= SPEECH_P:
                self._speech_w, self._quiet_w = self._speech_w + 1, 0
            else:
                self._quiet_w += 1
        ended = self._quiet_w >= END_QUIET_W
        long = sum(len(b) for b in self._buf) >= DECIDE_S * self.sr
        hit = None
        if not self._decided and (ended or long):
            if self._speech_w >= 4:                                   # en az ~130 ms konuşma
                hit = self._check(np.concatenate(self._buf))
            self._decided = True                                      # uzun konuşmanın gerisi: aday değil
        if hit or ended:
            self._buf, self._speech_w, self._quiet_w, self._decided = [], 0, 0, False
        return hit

    # ---------- karar ----------
    def _check(self, audio: np.ndarray) -> WakeHit | None:
        words = self._vosk(audio)
        i = next((k for k, w in enumerate(words) if w["word"] in _NAME), None)
        if i is None:
            return None                                               # çağrı sözüne benzer bir şey yok: sessizce geç
        name = words[i]
        hello = words[i - 1] if i > 0 and words[i - 1]["word"] in _HELLO else None
        heard = " ".join(w["word"] for w in words)
        start = (hello or name)["start"]
        if start > 1.2:                                               # cümlenin ortasında geçen "mira"
            return self._reject(audio, heard, "cümlenin ortasında")
        conf = name["conf"]
        if conf < WEAK:
            return self._reject(audio, heard, f"güven düşük {conf:.2f}")
        rest = audio[int((name["end"] + 0.05) * self.sr):]
        # Vosk'un güveni tek başına yanıltır (dilbilgisi seçimi zorlar: "Hey Siri" → 'hey mira' 0.80).
        # Whisper yüklüyse her uyanmayı o doğrular; değilse (açılışın ilk ~20 sn'si) Vosk katı eşikle karar verir.
        text = self.confirm(audio[: int((name["end"] + 0.25) * self.sr)]) if self.confirm else None
        if text is None:
            if conf >= (STRONG if hello else BARE):
                return self._accept(audio, rest, heard, "vosk", conf)
            return self._reject(audio, heard, f"güven {conf:.2f}, Whisper henüz hazır değil")
        if _CONFIRM.search(fold(text)):
            return self._accept(audio, rest, heard, "whisper doğruladı", conf, text)
        if hello and conf >= STRONG and _CONFIRM_HEY.search(fold(text)):
            return self._accept(audio, rest, heard, "whisper başını duydu", conf, text)
        if _CONFIRM_LOOSE.search(fold(text)) and conf >= (STRONG if hello else BARE):
            return self._accept(audio, rest, heard, "whisper benzer duydu", conf, text)
        if hello and conf >= SURE and _one_letter_off(fold(text)):
            return self._accept(audio, rest, heard, "whisper tek harf farklı duydu", conf, text)
        return self._reject(audio, heard, f"güven {conf:.2f}, Whisper '{text}' duydu")

    def _vosk(self, audio: np.ndarray) -> list[dict]:
        x = audio.astype(np.float32)
        peak = float(np.max(np.abs(x), initial=0))
        if 0 < peak < 16000:                                          # kısık laptop mikrofonu: yarım tepeye yükselt
            x *= min(8.0, 16000 / peak)
        rec = self._rec(self.model, self.sr, _GRAMMAR)
        rec.SetWords(True)
        rec.AcceptWaveform(x.astype(np.int16).tobytes())
        return [w for w in json.loads(rec.FinalResult()).get("result", []) if w["word"] != "[unk]"
                or w["end"] - w["start"] > 0.09]

    def _accept(self, audio, rest, heard, how, conf, text="") -> WakeHit:
        self.log(f"Uyandırma: kabul ({how}, Vosk '{heard}' güven {conf:.2f}{f', Whisper {text!r}' if text else ''})")
        self._save(audio, "kabul")
        return WakeHit(rest, heard, how)

    def _reject(self, audio, heard, why) -> None:
        self.log(f"Uyandırma: ret — Vosk '{heard}', {why}")
        self._save(audio, "ret")
        return None

    def _save(self, audio: np.ndarray, tag: str) -> None:
        if self.save_dir is None:
            return
        try:
            self.save_dir.mkdir(parents=True, exist_ok=True)
            with wave.open(str(self.save_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}.wav"), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(self.sr)
                w.writeframes(audio.astype(np.int16).tobytes())
            for old in sorted(self.save_dir.glob("*.wav"))[:-40]:
                old.unlink()
        except OSError:
            pass
