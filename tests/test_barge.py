"""Araya girme kararı (Vosk yerine sahte tanıyıcı)."""
import json

import numpy as np
import pytest

from audio.barge import Barge


class _Rec:
    words: list = []

    def __init__(self, *_):
        pass

    def SetWords(self, _):
        pass

    def AcceptWaveform(self, _):
        pass

    def FinalResult(self):
        return json.dumps({"result": [{"word": w, "conf": c} for w, c in _Rec.words]})


class _Vad:
    def reset(self):
        pass


@pytest.mark.parametrize("words,want", [
    ([("dur", 0.97)], "dur"), ([("mira", 0.99), ("dur", 0.95)], "dur"), ([("sus", 0.8)], None),
    ([("ey", 0.57), ("mira", 1.0)], "Hey Mira"), ([("mira", 0.99)], "Hey Mira"),
    ([("[unk]", 0.9), ("dur", 0.99)], None),            # "durdurdum": tanınmayan parça varsa kesme
    ([("mira", 0.99), ("[unk]", 0.5)], None), ([("yeter", 0.93)], "yeter"),
    ([("[unk]", 0.99), ("hey", 1.0), ("mira", 1.0)], "Hey Mira"), ([("[unk]", 0.99), ("mira", 1.0)], None),
])
def test_barge_words(words, want):
    b = Barge(_Vad(), None)
    b._rec = _Rec
    _Rec.words = words
    assert b.check(np.zeros(1600, np.int16)) == want


@pytest.mark.parametrize("words,want", [
    ([("dur", 1.0)] * 3, "dur"), ([("yeter", 1.0)], None), ([("hey", 1.0), ("mira", 1.0)], None),
])
def test_long_speech_needs_repeated_stop_word(words, want):
    b = Barge(_Vad(), None)
    b._rec = _Rec
    _Rec.words = words
    assert b.check(np.zeros(1600, np.int16), short=False) == want


def test_stop_after_overlong_speech_is_not_swallowed():
    class Vad(_Vad):
        def probs(self, chunk):
            return [float(chunk[0])]

    b = Barge(Vad(), None)
    b._rec = _Rec
    _Rec.words = [("dur", 1.0)]
    loud, quiet = np.ones(512, np.int16), np.zeros(512, np.int16)
    while not b._long:
        assert b.feed(loud) is None
    assert not any(b.feed(quiet) for _ in range(12))
    b.feed(loud)
    assert "dur" in [b.feed(quiet) for _ in range(12)]
