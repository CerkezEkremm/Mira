"""Endpointer davranış testleri (sessizlikte zaman aşımı, azami süre)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio.vad import Endpointer, SileroVAD  # noqa: E402


def feed_all(ep, pcm):
    for k in range(0, len(pcm) - 1279, 1280):
        u = ep.feed(k / 16000, pcm[k:k + 1280])
        if u:
            return u
    return None


def test_silence_gives_no_speech_timeout():
    ep = Endpointer(SileroVAD(), start_timeout_s=2)
    ep.start(np.zeros(0, np.int16))
    u = feed_all(ep, np.zeros(16000 * 4, np.int16))
    assert u is not None and u.reason == "konuşma_yok"
    assert 1.9 * 16000 <= len(u.audio) <= 2.2 * 16000


def test_vad_probs_window_split():
    v = SileroVAD()
    assert len(v.probs(np.zeros(1280, np.int16))) == 2   # 1280 = 2*512 + 256 artık
    assert len(v.probs(np.zeros(1280, np.int16))) == 3   # 256 + 1280 = 3*512 + 0


def test_speech_only_in_preroll_is_timed_now():
    import time

    class Loud:
        def reset(self):
            pass

        def probs(self, chunk):
            return [1.0] * (len(chunk) // 512)

    ep = Endpointer(Loud())
    before = time.perf_counter()
    ep.start(np.ones(16000, np.int16))
    assert ep._t_last_speech >= before
