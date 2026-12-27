"""Pocket TTS Türkçe (wite-tech/pocket-tts-turkish): canlı, duygu etiketli kadın sesi. İşlemcide çalışır.

Kod: pocket-tts (Kyutai, MIT) + pocket-tts-turkish (Apache-2.0). Model ağırlıkları ve sesler: CC BY 4.0.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import sounddevice as sd

from audio.tts import TTS, clean


@contextmanager
def _ascii_paths(directory: Path):
    """sentencepiece Türkçe karakterli yolu ("Müziğim") açamıyor: config'deki yolları Windows kısa yoluna çevir."""
    import pocket_tts_turkish.model as m
    import win32api

    long_dir = directory.resolve().as_posix()
    short_dir = Path(win32api.GetShortPathName(str(directory.resolve()))).as_posix()
    original = m._local_config

    def local_config(folder: Path) -> tuple[str, Path]:
        path, tokenizer = original(folder)
        p = Path(path)
        p.write_text(p.read_text("utf-8").replace(long_dir, short_dir), "utf-8")
        return path, Path(tokenizer.as_posix().replace(long_dir, short_dir))

    m._local_config = local_config
    try:
        yield
    finally:
        m._local_config = original


class PauseTrim:
    """Cümle içi sessizlikleri kısalt. Pocket kelime arasına 160–190 ms, virgülde ~350 ms sessizlik koyuyor
    ("Selam,     patron"); en fazla keep_ms kalır. Akışta çalışır: parça parça verilir, gecikme eklemez."""

    def __init__(self, sr: int, keep_ms: int = 90, frame_ms: int = 10, rel: float = 0.03):
        self.f = int(sr * frame_ms / 1000)
        self.keep = keep_ms // frame_ms
        self.rel = rel                       # sessizlik: o ana kadarki en yüksek seviyenin %3'ünün altı
        self.peak, self.quiet = 0.05, 0      # başlangıç tabanı: cümle başındaki sessizlik de kısalır (daha erken ses)
        self.rest = np.zeros(0, np.float32)

    def __call__(self, chunk: np.ndarray) -> np.ndarray:
        x = np.concatenate([self.rest, np.asarray(chunk, np.float32).ravel()])
        n = len(x) // self.f
        frames = x[: n * self.f].reshape(n, self.f) if n else np.zeros((0, self.f), np.float32)
        self.rest = x[n * self.f:]
        keep = []
        for fr in frames:
            e = float(np.sqrt(np.mean(fr ** 2)))
            self.peak = max(self.peak, e)
            if e < self.rel * self.peak:
                self.quiet += 1
                if self.quiet > self.keep:
                    continue
            else:
                self.quiet = 0
            keep.append(fr)
        return np.concatenate(keep) if keep else np.zeros(0, np.float32)


class TailGuard:
    """Cümle sonundaki artık sesi at. Pocket tek kelimelik cümleden sonra ("Hazırım.") ~0,35 sn susup kısa bir
    hece daha üretmeye başlıyor ve akış onu yarıda kesiyor: kullanıcı "hazırım… hazır—" duyuyor (2026-12-12 ölçümü:
    24 denemenin 8'inde, artık parça 110–190 ms). Uzun bir sessizlikten sonra gelen ses, junk_ms'yi geçene kadar
    bekletilir; geçerse gerçek konuşmadır ve çalınır, cümle o süre dolmadan biterse atılır."""

    def __init__(self, sr: int, gap_ms: int = 250, junk_ms: int = 250, frame_ms: int = 10, rel: float = 0.03):
        self.f = int(sr * frame_ms / 1000)
        self.gap, self.junk = gap_ms // frame_ms, junk_ms // frame_ms
        self.rel, self.peak = rel, 0.05
        self.quiet = self.voiced = 0
        self.holding = False
        self.held: list[np.ndarray] = []
        self.rest = np.zeros(0, np.float32)
        self.dropped_ms = 0

    def __call__(self, chunk: np.ndarray) -> np.ndarray:
        x = np.concatenate([self.rest, np.asarray(chunk, np.float32).ravel()])
        n = len(x) // self.f
        self.rest = x[n * self.f:]
        out = []
        for fr in (x[: n * self.f].reshape(n, self.f) if n else []):
            e = float(np.sqrt(np.mean(fr ** 2)))
            self.peak = max(self.peak, e)
            silent = e < self.rel * self.peak
            if not self.holding:
                out.append(fr)
                self.quiet = self.quiet + 1 if silent else 0
                if self.quiet >= self.gap:
                    self.holding, self.held, self.voiced = True, [], 0
                continue
            self.held.append(fr)
            self.voiced += not silent
            if self.voiced > self.junk:              # gerçek konuşma: bekletileni ver
                out.extend(self.held)
                self.holding, self.held, self.quiet, self.voiced = False, [], 0, 0
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def end(self) -> None:
        """Cümle bitti: bekletilen (sessizlik ya da yarım kalmış artık) çalınmaz."""
        if self.voiced:
            self.dropped_ms = self.voiced * 10
        self.held, self.rest = [], np.zeros(0, np.float32)


class PocketTTS(TTS):
    _latency = "low"                 # ilk ses ~90 ms erken; tampon bir kez boşalırsa "high"a döner

    def __init__(self, directory: Path, voice: str = "female_1", emotion: str = "", device: str = "cpu"):
        """voice: female_1..3 / male_1..3; emotion: mutlu, şaşkın, sakin, üzgün, kızgın ya da boş (nötr)."""
        import torch
        from pocket_tts_turkish import TurkishTTS

        torch.set_num_threads(4)                       # STT ve arayüze çekirdek bırak
        with _ascii_paths(Path(directory)):
            self._tts = TurkishTTS.from_pretrained(directory, device=device)
        if voice not in self._tts.voices:
            raise ValueError(f"'{voice}' sesi yok; var olanlar: {', '.join(self._tts.voices)}")
        self.voice, self.emotion = voice, emotion or None
        self.voice_name = f"Pocket {voice}" + (f" ({emotion})" if emotion else "")
        self._init_playback()
        self.sr = self._tts.sample_rate

    def synth(self, text: str) -> np.ndarray:
        if not text.strip():
            return np.empty(0, dtype=np.int16)
        audio = self._tts.generate(text, voice=self.voice, emotion=self.emotion)
        return (np.clip(audio, -1, 1) * 32767).astype(np.int16)

    def say_stream(self, sentences: Iterable[str], mic=None, interrupt: Callable[[], bool] | None = None,
                   tail_ms: int = 220, on_play: Callable[[], None] | None = None,
                   on_level: Callable[[float], None] | None = None) -> str:
        """Sesi üretilirken çal: ilk parça ~130 ms'de hoparlörde (cümlenin tamamı beklenmez).

        Üretim gerçek zamandan hızlı (RTF ~0.4), yazma çalınan kadar bekler; kesme parça aralarında denetlenir.
        """
        self._stop.clear()
        self.underflows = 0
        ref = getattr(self, "reference", None)      # audio.aec.Reference: yankı giderici çalınanı bilsin
        played = {"n": 0, "t": None}

        def play(out, samples: np.ndarray) -> None:
            if played["t"] is None:
                played["t"] = time.perf_counter() + getattr(out, "latency", 0.0)
            if ref is not None:
                ref.write(played["t"] + played["n"] / self.sr, samples, self.sr)
            played["n"] += len(samples)
            if out.write(samples):                  # tampon boşalmıştı: çalma zamanı kaydı, yeniden eşle
                self.underflows += 1
                played["t"] = time.perf_counter() + getattr(out, "latency", 0.0) - played["n"] / self.sr

        said: list[str] = []
        stopped = lambda: self._stop.is_set() or bool(interrupt and interrupt())
        if mic:
            mic.mute()
        try:
            with sd.OutputStream(samplerate=self.sr, channels=1, dtype="float32",
                                 latency=self._latency) as out:
                if ref is not None:
                    ref.start(time.perf_counter())
                for s in sentences:
                    s = clean(s)
                    if not s or stopped():
                        if stopped():
                            break
                        continue
                    started = False
                    trim, guard = PauseTrim(self.sr), TailGuard(self.sr)
                    if said:
                        play(out, np.zeros((int(self.sr * 0.15), 1), np.float32))   # cümleler arası doğal ara
                    for chunk in self._tts.stream(s, voice=self.voice, emotion=self.emotion):
                        if stopped():
                            out.abort()
                            return " ".join(said)
                        if not started:
                            if on_play and not said:
                                on_play()
                            said.append(s)
                            started = True
                        samples = trim(guard(chunk)).reshape(-1, 1)
                        if not samples.size:
                            continue
                        if on_level and samples.size:
                            on_level(float(np.sqrt(np.mean(samples ** 2))) * 4)
                        play(out, samples)
                    guard.end()
                if not stopped():
                    play(out, np.zeros((int(self.sr * 0.05), 1), np.float32))   # son hece kesilmesin
                    out.stop()       # kapatmak (close) tampondaki çalınmamış sesi atar; stop sonuna kadar çalar
            return " ".join(said)
        finally:
            if self.underflows:
                self._latency = "high"
            if mic:
                time.sleep(tail_ms / 1000)
                mic.unmute()
