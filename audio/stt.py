"""faster-whisper Türkçe STT (GPU)."""
from __future__ import annotations

import importlib.util
import os
import re
import time
from pathlib import Path

import numpy as np

from textutil import fold


def prompt_leak(text: str, prompt: str | None) -> bool:
    """Whisper bazen anlaşılmayan seste istemi aynen yazar. Çıktı istemin içinde geçiyor VE istemin en az
    %30'u kadar uzunsa sızıntıdır (istemdeki tek bir gerçek komut, ör. "Not Defteri'ni kapat", sayılmaz)."""
    if not prompt:
        return False
    t, p = fold(text), fold(prompt)
    return len(t) >= 0.3 * len(p) and t in p


# Whisper'ın sessizlik ya da gürültüde uydurduğu bilinen cümleler (altyazı verisinden kalma)
_HALLUCINATIONS = ("izlediğiniz için teşekkür", "abone olmayı unutmayın", "altyazı", "bir sonraki videoda görüşmek",
                   "videoyu beğen", "teşekkürler izlediğiniz")


def looping(text: str) -> bool:
    """Whisper gürültüde ya da uzaktaki konuşmada aynı sözü döngüyle yazar: "birçok ülkede, birçok ülkede, …"."""
    words = re.findall(r"\w+", fold(text))
    return len(words) >= 8 and len(set(words)) / len(words) < 0.4


def invented(text: str) -> bool:
    """Whisper'ın sessizlikte uydurduğu video kapanışı; kullanıcı bir şey söylememiştir, cevap verilmez."""
    t = fold(text)
    return any(h in t for h in _HALLUCINATIONS) or looping(t)


def unclear(text: str, confidence: float) -> bool:
    """Söylenen anlaşılmadı mı? Boş, çok düşük güven ya da bilinen uydurma cümle."""
    t = fold(text)
    return (not t or confidence < LOW_CONFIDENCE or invented(t)
            or not any(ch.isalpha() for ch in t))


# ortalama log olasılık. 120 gerçek kayıtta (benchmarks/recordings*): ortanca -0,22; -0,90 altında yalnız anlamsız
# çıktılar ("Miranası zıngı", "PIN Touch"); -0,55…-0,90 arası doğru ve anlamsız karışık → sohbet modeli sorar
LOW_CONFIDENCE = -0.9


def _add_cuda_dlls() -> None:
    """CTranslate2 Windows'ta cuBLAS/cuDNN DLL'lerini torch/lib'den bulsun (torch içe aktarılmadan)."""
    spec = importlib.util.find_spec("torch")
    if spec and spec.origin:
        lib = Path(spec.origin).parent / "lib"
        if lib.is_dir():
            os.add_dll_directory(str(lib))
            os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")


def has_cuda() -> bool:
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def pick_device(device: str, compute_type: str, cuda: bool | None = None) -> tuple[str, str]:
    """Ekran kartı yoksa ("auto" ya da "cuda" denmiş olsa da) işlemci + int8."""
    if device in ("auto", "cuda"):
        if has_cuda() if cuda is None else cuda:
            return "cuda", compute_type if device == "cuda" else (compute_type or "int8_float16")
        return "cpu", "int8"
    return device, compute_type


class STT:
    def __init__(self, model_path: str, device: str = "cuda", compute_type: str = "float16",
                 language: str = "tr", beam_size: int = 1, initial_prompt: str | None = None,
                 level: float = 0.0, **_):
        device, compute_type = pick_device(device, compute_type)
        if device == "cuda":
            _add_cuda_dlls()
        from faster_whisper import WhisperModel
        t = time.perf_counter()
        try:
            self.model = WhisperModel(model_path, device=device, compute_type=compute_type)
        except Exception:
            if device != "cuda":
                raise
            device, compute_type = "cpu", "int8"
            self.model = WhisperModel(model_path, device=device, compute_type=compute_type)
        self.device = device
        self.lang, self.beam, self.prompt = language, beam_size, initial_prompt or None
        self.level = level                  # >0: konuşma bu tepe seviyesine yükseltilir (uzak/kısık mikrofon)
        self.last_confidence = 0.0          # son çözümlemenin ortalama log olasılığı (unclear() için)
        self.transcribe(np.zeros(16000, np.int16))  # ısınma: ilk çağrı gecikmesini yükleme anına al
        self.load_s = time.perf_counter() - t

    def _run(self, x: np.ndarray, prompt: str | None) -> str:
        segs, _ = self.model.transcribe(
            x, language=self.lang, beam_size=self.beam, initial_prompt=prompt,
            vad_filter=False, condition_on_previous_text=False, without_timestamps=True,
            temperature=0.0)
        segs = list(segs)
        self.last_confidence = (sum(s.avg_logprob for s in segs) / len(segs)) if segs else -9.0
        return " ".join(s.text.strip() for s in segs).strip()

    def transcribe(self, audio_i16: np.ndarray) -> str:
        x = audio_i16.astype(np.float32) / 32768.0
        if self.level:
            peak = float(np.max(np.abs(x), initial=0))
            if 0 < peak < self.level:
                x *= np.float32(min(8.0, self.level / peak))      # en fazla 8 kat: gürültü uçmasın
        text = self._run(x, self.prompt)
        if prompt_leak(text, self.prompt):           # nadir: istemsiz yeniden çöz
            text = self._run(x, None)
        return text

    def transcribe_wake(self, audio_i16: np.ndarray) -> tuple[str, float]:
        """Komut istemini eklemeden kısa uyandırma sözünü çöz."""
        audio = audio_i16.astype(np.float32) / 32768.0
        peak = np.max(np.abs(audio), initial=0)
        if 0 < peak < .5:                                    # kısık laptop mikrofonu: Vosk'la aynı seviye
            audio *= np.float32(min(8, .5 / peak))
        return self._run(audio, None), self.last_confidence
