"""'Hey Mira' uyandırma kararları (Vosk ve VAD taklit edilir)."""
from unittest.mock import Mock

import numpy as np
import pytest

from audio.wake import WakeListener

SR = 16000
CHUNK = np.zeros(1280, np.int16)          # 80 ms


def make(words, confirm=None):
    w = WakeListener.__new__(WakeListener)
    w.vad, w.sr, w.confirm, w.log, w.save_dir = Mock(), SR, confirm, Mock(), None
    w._vosk = Mock(return_value=[{"word": a, "conf": c, "start": s, "end": e} for a, c, s, e in words])
    w.reset()
    return w


def speak_then_quiet(w, speech_chunks=8, quiet_chunks=6):
    w.vad.probs.side_effect = [[.9, .9, .9]] * speech_chunks + [[.0, .0, .0]] * quiet_chunks
    return [w.feed(CHUNK) for _ in range(speech_chunks + quiet_chunks)]


def test_hey_mira_wakes_before_whisper_is_ready():
    hits = [h for h in speak_then_quiet(make([("hey", .9, .1, .3), ("mira", .8, .3, .7)])) if h]
    assert len(hits) == 1 and hits[0].how == "vosk"


def test_whisper_vetoes_confident_vosk():
    w = make([("hey", .9, .1, .3), ("mira", .8, .3, .7)], confirm=Mock(return_value="Hey Siri."))
    assert not any(speak_then_quiet(w))


@pytest.mark.parametrize("words", [
    [("mira", .7, .1, .5)],                                  # tek başına "mira" için güven yetmez
    [("hey", .9, 1.5, 1.7), ("mira", .9, 1.7, 2.0)],         # cümlenin ortasında
    [("hey", .9, .1, .3), ("mira", .2, .3, .7)],             # çok düşük güven
    [("hey", .9, .1, .3)],                                   # Mira yok
])
def test_rejects(words):
    assert not any(speak_then_quiet(make(words)))


def test_borderline_is_confirmed_by_whisper():
    w = make([("hey", .6, .1, .3), ("mira", .45, .3, .7)], confirm=Mock(return_value="Hey Mira."))
    assert any(speak_then_quiet(w))
    w = make([("hey", .6, .1, .3), ("mira", .45, .3, .7)], confirm=Mock(return_value="Bu şey miydi"))
    assert not any(speak_then_quiet(w))
    w = make([("hey", .6, .1, .3), ("mira", .45, .3, .7)], confirm=Mock(return_value=None))   # Whisper yükleniyor
    assert not any(speak_then_quiet(w))


def test_command_in_same_breath_is_kept():
    w = make([("hey", .9, .1, .3), ("mira", .9, .3, .6)])
    w.vad.probs.side_effect = [[.9, .9, .9]] * 40                # durmadan konuşuyor: 1,8 sn'de karar
    hits = [h for h in (w.feed(CHUNK) for _ in range(40)) if h]
    assert len(hits) == 1 and len(hits[0].rest) > SR             # "Mira"dan sonraki ses dinlemeye geçer


def test_silence_is_never_decoded():
    w = make([("hey", .9, .1, .3), ("mira", .9, .3, .6)])
    w.vad.probs.side_effect = [[.0, .0, .0]] * 30
    assert not any(w.feed(CHUNK) for _ in range(30))
    w._vosk.assert_not_called()


@pytest.mark.parametrize("heard,conf,wakes", [
    ("Emirat.", .92, True), ("Teğmirden.", .97, True),         # kullanıcının gerçek, reddedilmiş denemeleri
    ("Eyvira.", .96, True), ("Eyvira.", .80, False), ("Eminim.", .99, False), ("Eyvira geldi.", .97, False),
    ("Emirat.", .45, False),                                  # Vosk emin değilse gevşek eşleşme yetmez
    ("Hey Siri.", .97, False), ("Bu şey miydi?", .97, False),
])
def test_loose_whisper_match_needs_confident_vosk(heard, conf, wakes):
    w = make([("hey", .9, .1, .3), ("mira", conf, .3, .7)], confirm=Mock(return_value=heard))
    assert any(speak_then_quiet(w)) == wakes
