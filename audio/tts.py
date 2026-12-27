"""Yerel Türkçe TTS ve cümle cümle oynatma.

Konuşurken mikrofon susturulur (yarım-dubleks); stop() ile anında susar.
"""
from __future__ import annotations

import asyncio
import io
import re
import threading
import time
import wave
from typing import Callable, Iterable

import numpy as np
import sounddevice as sd
from winrt.windows.media.speechsynthesis import SpeechSynthesizer
from winrt.windows.storage.streams import DataReader

# emoji ve sesli okunmayacak işaretler
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
_MARKUP = re.compile(r"[*_#`>|~]+")


def clean(text: str) -> str:
    """Sesli okuma için metni sadeleştir."""
    text = _EMOJI.sub("", text)
    text = _MARKUP.sub("", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.M)
    text = re.sub(r",\s+(patron|efendim)\b", r" \1", text, flags=re.I)   # "Selam, patron" → "Selam patron": duraksız
    return re.sub(r"\s+", " ", text).strip()


class TTS:
    def __init__(self, voice: str = "Tolga", rate: float = 1.1, volume: float = 1.0):
        voices = [v for v in SpeechSynthesizer.all_voices if voice.lower() in v.display_name.lower()]
        if not voices:
            raise RuntimeError(f"'{voice}' sesi bulunamadı (Ayarlar > Zaman ve dil > Konuşma).")
        self._s = SpeechSynthesizer()
        self._s.voice = voices[0]
        self._s.options.speaking_rate = rate
        self._s.options.audio_volume = volume
        self.voice_name = voices[0].display_name
        self._loop = asyncio.new_event_loop()
        self._init_playback()

    def _init_playback(self) -> None:
        self._stop = threading.Event()
        self._playing = False
        self.sr = 16000

    async def _synth_async(self, text: str) -> bytes:
        st = await self._s.synthesize_text_to_stream_async(text)
        r = DataReader(st.get_input_stream_at(0))
        await r.load_async(st.size)
        buf = bytearray(st.size)
        r.read_bytes(buf)
        return bytes(buf)

    def synth(self, text: str) -> np.ndarray:
        """Metin → int16 ses (baştaki/sondaki sessizlik kırpılmış)."""
        with wave.open(io.BytesIO(self._loop.run_until_complete(self._synth_async(text)))) as w:
            self.sr = w.getframerate()
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        loud = np.flatnonzero(np.abs(x) > 300)
        if not len(loud):
            return x[:0]
        pad = self.sr // 50                                   # 20 ms
        return x[max(0, loud[0] - pad): loud[-1] + 4 * pad]

    def stop(self) -> None:
        self._stop.set()
        sd.stop()

    def say(self, text: str, mic=None) -> str:
        return self.say_stream([text], mic)

    def _wait(self, interrupt: Callable[[], bool] | None) -> None:
        """Çalan cümle bitene ya da kesilene kadar bekle (50 ms'de bir kesme kontrolü)."""
        while sd.get_stream().active if self._playing else False:
            if self._stop.wait(0.05) or (interrupt and interrupt()):
                self.stop()
                return

    def say_stream(self, sentences: Iterable[str], mic=None, interrupt: Callable[[], bool] | None = None,
                   tail_ms: int = 220, on_play: Callable[[], None] | None = None,
                   on_level: Callable[[float], None] | None = None) -> str:
        """Cümleleri sırayla seslendir: ilk cümle hazır olur olmaz çalar, sonrakiler o çalarken üretilir.

        Okunan metni döndürür. interrupt() True dönerse susar (ör. Esc). tail_ms: hoparlör gecikmesi;
        bitene kadar mikrofon kapalı kalır (Mira kendi sesini duymasın).
        """
        self._stop.clear()
        self._playing = False
        said: list[str] = []
        if mic:
            mic.mute()
        try:
            for s in sentences:
                if self._stop.is_set() or (interrupt and interrupt()):
                    break
                s = clean(s)
                if not s:
                    continue
                audio = self.synth(s)
                self._wait(interrupt)            # önceki cümle bitsin
                if self._stop.is_set() or (interrupt and interrupt()):
                    break
                if len(audio):
                    sd.play(audio, self.sr)
                    self._playing = True
                    if on_play and not said:
                        on_play()
                    if on_level:
                        on_level(float(np.sqrt(np.mean((audio.astype(np.float32) / 32768) ** 2))) * 4)
                    said.append(s)
            self._wait(interrupt)
            return " ".join(said)
        finally:
            self._playing = False
            if mic:
                time.sleep(tail_ms / 1000)
                mic.unmute()
