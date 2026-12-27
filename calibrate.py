"""Mikrofonu ölç ve yalnız onaylanan konuşma ayarlarını kaydet."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

import config
from tools import Result


def _record(seconds: int, sr: int, device) -> np.ndarray:
    import sounddevice as sd

    try:
        with sd.InputStream(samplerate=sr, channels=1, dtype="int16", device=device) as stream:
            samples, overflow = stream.read(seconds * sr)
    except sd.PortAudioError as exc:
        raise OSError("Mikrofon kaydı başlatılamadı veya tamamlanamadı.") from exc
    if overflow:
        raise ValueError("Mikrofon kaydında veri kaybı oldu.")
    return samples[:, 0]


def _dbfs(samples: np.ndarray) -> float:
    rms = np.sqrt(np.mean((samples.astype(np.float64) / 32768) ** 2))
    return float(20 * np.log10(max(rms, 1e-5)))


def _decimal(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


@dataclass(frozen=True)
class Measurement:
    noise: float
    speech: float
    level: float
    threshold: float

    def report(self) -> str:
        from audio.wake import SPEECH_P, STRONG

        return (f"Taban gürültüsü {_decimal(self.noise, 1)} dBFS. "
                f"Konuşma {_decimal(self.speech, 1)} dBFS. "
                f"Önerilen konuşma seviyesi {_decimal(self.level, 2)}, algılama eşiği "
                f"{_decimal(self.threshold, 2)}. Hey Mira konuşma eşiği {_decimal(SPEECH_P, 2)}, "
                f"doğrudan uyandırma eşiği {_decimal(STRONG, 2)}.")


def measure(prompt: Callable[[str], str], settings: dict | None = None) -> Measurement:
    from audio.vad import SileroVAD

    audio = (config.load() if settings is None else settings).get("audio", {})
    sr = audio.get("samplerate", 16000)
    if sr != 16000:
        raise ValueError("Konuşma ölçümü 16 kHz gerektiriyor.")
    device = audio.get("device")
    device = None if device in ("", None) else device
    prompt("İki saniye sessiz kalın.")
    quiet = _record(2, sr, device)
    prompt("Şimdi dört saniye normal sesle konuşun.")
    talking = _record(4, sr, device)
    if len(quiet) != 2 * sr or len(talking) != 4 * sr:
        raise ValueError("Mikrofon kaydı eksik.")
    noise, speech = _dbfs(quiet), _dbfs(talking)
    vad = SileroVAD(sr)
    background = float(np.quantile(vad.probs(quiet), 0.95))
    vad.reset()
    voiced = float(np.quantile(vad.probs(talking), 0.75))
    peak = np.max(np.abs(talking.astype(np.float32))) / 32768
    if speech - noise < 6 or voiced < max(0.35, background + 0.20) or peak >= 0.99:
        raise ValueError("Konuşma net ölçülemedi. Daha sessiz bir ortamda yeniden deneyin.")
    level = 0.35 if peak < 0.35 else 0.0
    threshold = round(float(np.clip((background + voiced) / 2, 0.30, 0.80)), 2)
    return Measurement(noise, speech, level, threshold)


def save(measurement: Measurement, *, confirmed: bool = False) -> Result:
    if confirmed is not True:
        return Result(False, "Ayarları kaydetmek için onay gerekiyor.")
    try:
        config.save_calibration(measurement.level, measurement.threshold)
    except (OSError, ValueError) as exc:
        return Result(False, "Ayarları kaydedemedim.", str(exc))
    return Result(True, "Ayarları kaydettim. Mira yeniden açılınca uygulanacak.")
