"""Mic tamponları (cihazsız test)."""
import numpy as np

from audio.mic import Mic


class _St:
    input_overflow = False


def _feed(mic: Mic, values: list[int]) -> None:
    for v in values:
        mic._cb(np.full((mic.chunk, 1), v, np.int16), mic.chunk, None, _St())


def test_after_cue_drops_queued_audio():
    mic = Mic(chunk=1280)
    _feed(mic, [1, 2, 3])                  # bip sırasında gelen ses
    mic.after_cue(0)
    assert mic.read(0.01) is None          # bip kayda girmez
    _feed(mic, [4])
    _, x = mic.read(0.01)
    assert x[0] == 4


def test_preroll_returns_recent_chunks():
    mic = Mic(chunk=1280)
    _feed(mic, [1, 2, 3, 4, 5])
    pre = mic.preroll(240)                 # son 3 parça
    assert list(pre[::1280]) == [3, 4, 5]


def test_muted_audio_is_dropped():
    mic = Mic(chunk=1280)
    mic.mute()
    _feed(mic, [7, 8])
    mic.unmute()
    assert mic.read(0.01) is None
    assert mic.preroll(400).size == 0


def test_user_off_survives_speech_unmute():
    mic = Mic(chunk=1280)
    _feed(mic, [1])
    mic.set_off(True)
    assert mic.off and mic.read(0.01) is None and mic.preroll(400).size == 0
    mic.mute()
    mic.unmute()                           # Mira konuşmasını bitirdi: kullanıcının kapattığı mikrofon açılmaz
    _feed(mic, [2])
    assert mic.read(0.01) is None
    mic.set_off(False)
    _feed(mic, [3])
    assert mic.read(0.01)[1][0] == 3


def test_tap_hears_while_muted_but_main_queue_does_not():
    mic = Mic(chunk=1280)
    q = mic.tap_start()
    mic.mute()
    _feed(mic, [5])
    assert mic.read(0.01) is None and q.get_nowait()[1][0] == 5
    mic.set_off(True)
    _feed(mic, [6])
    assert q.empty()                       # kullanıcının kapattığı mikrofon araya girmeyi de duymaz
    mic.tap_stop()
