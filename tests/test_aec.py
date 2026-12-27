"""Yankı giderici: benzetilmiş oda yankısını azaltır, kullanıcının sesini bırakır; çalınan sesin zaman çizelgesi."""
import numpy as np

from audio.aec import EchoCanceller, Reference


def _run(a, mic, ref):
    return np.concatenate([a.process(mic[k:k + 1280], ref[k:k + 1280])
                           for k in range(0, len(mic) - 1279, 1280)]).astype(np.float64)


def test_echo_is_removed_and_user_voice_kept():
    rng = np.random.default_rng(1)
    n = 16000 * 12
    ref = rng.standard_normal(n) * 3000
    h = np.zeros(3000)
    h[1600] = 0.3                                             # 100 ms gecikme
    h[1600:] += rng.standard_normal(1400) * np.exp(-np.arange(1400) / 300) * 0.05
    echo = np.convolve(ref, h)[:n]
    a = EchoCanceller()
    out = _run(a, echo, ref)
    tail = slice(len(out) - 16000 * 3, len(out))
    assert 10 * np.log10(np.mean(echo[tail] ** 2) / np.mean(out[tail] ** 2)) > 15
    voice = np.sin(np.arange(16000) / 16000 * 2 * np.pi * 300) * 2000   # öğrendikten sonra kullanıcı konuşur
    mic = np.convolve(ref[:16000], h)[:16000] + voice
    clean = _run(a, mic, ref[:16000])
    assert np.mean(clean[4000:] ** 2) > 0.5 * np.mean(voice[4000:len(clean)] ** 2)


def test_reference_reads_what_was_played_at_that_time():
    r = Reference(16000, seconds=5, lead_ms=0)
    r.start(100.0)
    r.write(100.5, np.full(800, 0.5, np.float32), 16000)     # 0,5 sn sonra 50 ms çalındı
    x = r.read(100.5, 1600)
    assert np.allclose(x[:800], 0.5 * 32767) and not x[800:].any()
    assert not r.read(100.0, 1600).any()
    r24 = Reference(16000, seconds=5, lead_ms=0)
    r24.start(0.0)
    r24.write(0.0, np.ones(2400, np.float32), 24000)        # 24 kHz → 16 kHz
    assert np.count_nonzero(r24.read(0.0, 3200)) == 1600


def test_passes_mic_through_when_device_already_removed_echo():
    rng = np.random.default_rng(2)
    ref = rng.standard_normal(16000 * 6) * 3000
    mic = rng.standard_normal(16000 * 6) * 50                 # sürücü yankıyı silmiş: yalnız oda gürültüsü
    out = _run(EchoCanceller(), mic, ref)
    assert np.allclose(out, np.clip(mic[:len(out)], -32768, 32767).astype(np.int16), atol=1)
