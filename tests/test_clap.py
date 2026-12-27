"""Sentetik sinyallerle çift alkış testleri (gerçek cihaz testinin yerine geçmez)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio.clap import ClapDetector  # noqa: E402

SR = 16000
rng = np.random.default_rng(0)


def noise(sec, amp=0.003):
    return rng.normal(0, amp, int(SR * sec))


def clap(amp=0.5, tau_ms=8):
    n = int(SR * 0.06)
    env = np.exp(-np.arange(n) / (SR * tau_ms / 1000))
    x = rng.normal(0, 1, n)
    x = np.diff(x, prepend=0)          # yüksek frekans ağırlıklı
    return amp * env * x / np.abs(x).max()


def place(sig, ev, at_s):
    i = int(at_s * SR)
    sig[i:i + len(ev)] += ev
    return sig


def run(sig):
    d = ClapDetector(SR)
    pcm = (np.clip(sig, -1, 1) * 32767).astype(np.int16)
    hits = sum(d.process(pcm[k:k + 1280]) for k in range(0, len(pcm) - 1279, 1280))
    return hits, d


def test_double_clap_detected():
    for gap in (0.2, 0.35, 0.6):
        s = noise(3.0)
        place(s, clap(), 1.0)
        place(s, clap(), 1.0 + gap)
        hits, d = run(s)
        assert hits == 1, (gap, hits, d.claps)


def test_single_clap_ignored():
    s = place(noise(3.0), clap(), 1.0)
    assert run(s)[0] == 0


def test_gap_too_long_ignored():
    s = noise(4.0)
    place(s, clap(), 1.0)
    place(s, clap(), 2.0)
    assert run(s)[0] == 0


def test_vowel_like_tone_ignored():
    t = np.arange(int(SR * 0.3)) / SR
    vowel = 0.4 * sum(np.sin(2 * np.pi * 180 * h * t) / h for h in range(1, 6))
    vowel *= np.minimum(1, t / 0.01)   # sert başlangıç bile olsa
    s = noise(3.0)
    place(s, vowel, 1.0)
    place(s, vowel, 1.4)
    assert run(s)[0] == 0


def test_steady_noise_no_trigger():
    assert run(noise(10.0, amp=0.05))[0] == 0


def test_quiet_claps_in_loud_room_still_work():
    s = noise(3.0, amp=0.02)
    place(s, clap(amp=0.6), 1.0)
    place(s, clap(amp=0.6), 1.3)
    assert run(s)[0] == 1
