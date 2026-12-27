"""Mira konuşurken sözünü kesmek: çift alkış, "Hey Mira" ya da "dur" / "sus" / "yeter".

Konuşurken ana mikrofon kuyruğu kapalıdır (Mira kendi sesini komut sanmasın); bu dinleyici ayrı bir kanaldan yalnız
bu üç işareti arar. Mira'nın çaldığı ses önce yankı gidericiyle mikrofondan çıkarılır (audio/aec.py); kalan sözcük
kısa, tek başına ve Vosk çok eminse kabul edilir.
"""
from __future__ import annotations

import json
import queue
import threading
from typing import Callable

import numpy as np

_GRAMMAR = json.dumps(["hey mira", "ey mira", "mira", "dur", "mira dur", "sus", "yeter", "[unk]"])
_STOP = {"dur", "sus", "yeter"}
SPEECH_P = 0.5
END_QUIET_W = 10         # 10 × 32 ms sessizlik: söz bitti
SHORT_S = 1.2            # bundan uzun sözde yalnız tekrar sayılır ("dur, dur, dur!"); "yeterince ..." kesmesin
MAX_S = 2.5              # daha uzunu aday değil (sessizlik sayılmaz)
MIN_CONF = 0.90         # "dur" / "sus" / "yeter" ve "mira" sözcüğünün kendi güveni ("hey" çoğu zaman 0,5–0,7)


class Barge:
    def __init__(self, vad, model, sr: int = 16000, clap=None):
        from vosk import KaldiRecognizer

        self._rec = KaldiRecognizer
        self.vad, self.model, self.sr, self.clap = vad, model, sr, clap
        self.on_reject: Callable[[str], None] = lambda _m: None
        self.reset()

    def reset(self) -> None:
        self.vad.reset()
        if self.clap:
            self.clap.reset()
        self._buf: list[np.ndarray] = []
        self._pre: list[np.ndarray] = []
        self._quiet = 0
        self._speech = 0
        self._long = False

    def feed(self, chunk: np.ndarray) -> str | None:
        if self.clap and self.clap.process(chunk):
            return "çift alkış"
        probs = self.vad.probs(chunk)
        if any(p >= SPEECH_P for p in probs):
            if not self._buf:
                self._buf = self._pre[-2:]                 # sözün başı ("h") kaybolmasın
            self._buf.append(chunk)
            self._quiet = 0
            self._speech += sum(p >= SPEECH_P for p in probs)
        elif self._buf:
            self._buf.append(chunk)
            self._quiet += len(probs)
        else:
            self._pre = (self._pre + [chunk])[-2:]
            if self._long:                                 # uzun söz tam kesildiği anda bitti: sonraki "dur" yutulmasın
                self._quiet += len(probs)
                if self._quiet >= END_QUIET_W:
                    self._long, self._quiet = False, 0
        if self._speech * 512 > MAX_S * self.sr:
            self._buf, self._speech, self._long = [], 0, True   # uzun konuşma: sonu da aday değil
        if not self._buf or self._quiet < END_QUIET_W:
            return None
        short = self._speech * 512 <= SHORT_S * self.sr
        audio, self._buf, self._quiet, self._speech = np.concatenate(self._buf), [], 0, 0
        if self._long:
            self._long = False
            self.on_reject("çok uzun söz")
            return None
        return self.check(audio, short)

    def check(self, audio: np.ndarray, short: bool = True) -> str | None:
        rec = self._rec(self.model, self.sr, _GRAMMAR)
        rec.SetWords(True)
        rec.AcceptWaveform(audio.astype(np.int16).tobytes())
        words = json.loads(rec.FinalResult()).get("result", [])
        said = [w["word"] for w in words]
        if said[:1] == ["[unk]"] and said[1:2] in (["hey"], ["ey"]):   # "Hey Mira"dan önceki kısa gürültü
            words, said = words[1:], said[1:]
        why = self._decide(words, said, short)
        if why is None:
            heard = " ".join(f"{w['word']} {w['conf']:.2f}" for w in words) or "sözcük yok"
            self.on_reject(f"{heard}, {len(audio) / self.sr:.1f} sn")
        return why

    @staticmethod
    def _decide(words: list, said: list, short: bool) -> str | None:
        if not words or "[unk]" in said:
            return None
        if words[-1]["conf"] < MIN_CONF:
            return None
        if not short and not (said[-1] in _STOP and said.count(said[-1]) >= 2):
            return None
        if said[-1] in _STOP:
            return said[-1]
        if said[-1] == "mira" and (len(said) == 1 or (len(said) == 2 and said[0] in ("hey", "ey"))):
            return "Hey Mira"
        return None


class Watch:
    """Konuşma süresince dinleyiciyi arka planda çalıştır; işaret gelince .why dolar."""

    def __init__(self, barge: Barge, mic, log: Callable[[str], None] = lambda _m: None, reference=None):
        from audio.aec import EchoCanceller

        self.barge, self.mic, self.log = barge, mic, log
        self.reference = reference                  # audio.aec.Reference: çalınan ses; None ise yankı giderme yok
        self.echo = EchoCanceller()                 # oturum boyunca öğrendiğini korur
        barge.on_reject = lambda m: log(f"Araya girme adayı reddedildi: {m}")
        self.why = ""
        self._done = threading.Event()
        self._t: threading.Thread | None = None

    def __enter__(self) -> "Watch":
        self.why = ""
        self._done.clear()
        self.barge.reset()
        q = self.mic.tap_start()
        self._t = threading.Thread(target=self._run, args=(q,), daemon=True, name="araya girme")
        self._t.start()
        return self

    def _run(self, q: queue.Queue) -> None:
        while not self._done.is_set() and not self.why:
            try:
                t, chunk = q.get(timeout=0.1)
            except queue.Empty:
                continue
            if self.reference is not None:
                chunk = self.echo.process(chunk, self.reference.read(t, len(chunk)))
                if not len(chunk):
                    continue
            why = self.barge.feed(chunk)
            if why:
                self.why = why
                self.log(f"Araya girildi: {why}")

    def __exit__(self, *exc) -> None:
        self._done.set()
        self.mic.tap_stop()
        if self._t:
            self._t.join(timeout=1)

    def __call__(self) -> bool:
        return bool(self.why)
