"""PocketTTS akışlı oynatma: sıra, kesme, on_play (model ve hoparlör yok, sahte)."""

import numpy as np

import audio.pocket as pocket


class _Model:
    sample_rate = 24000

    def stream(self, text, voice=None, emotion=None):
        for _ in range(3):
            yield np.zeros(2400, np.float32)


class _Out:
    def __init__(self, **k):
        self.chunks = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def write(self, a):
        self.chunks += 1

    def stop(self):
        self.stopped = True

    def abort(self):
        pass

    def abort(self):
        pass


def _tts(monkeypatch):
    monkeypatch.setattr(pocket.sd, "OutputStream", _Out)
    t = pocket.PocketTTS.__new__(pocket.PocketTTS)
    t._tts, t.voice, t.emotion = _Model(), "female_1", None
    t._init_playback()
    t.sr = 24000
    return t


def test_says_all_sentences_and_calls_on_play_once(monkeypatch):
    t, played = _tts(monkeypatch), []
    out = t.say_stream(["Merhaba patron. 😊", "", "Saat **14.35**."], tail_ms=0, on_play=lambda: played.append(1))
    assert out == "Merhaba patron. Saat 14.35."
    assert played == [1]


def test_interrupt_stops_mid_sentence(monkeypatch):
    t, n = _tts(monkeypatch), {"k": 0}

    def interrupt():
        n["k"] += 1
        return n["k"] > 2
    assert t.say_stream(["Bir.", "İki.", "Üç."], tail_ms=0, interrupt=interrupt) == "Bir."


def _tone(ms, sr=24000, amp=0.2):
    import numpy as np
    t = np.arange(int(sr * ms / 1000)) / sr
    return (amp * np.sin(2 * np.pi * 220 * t)).astype("float32")


def _silence(ms, sr=24000):
    import numpy as np
    return np.zeros(int(sr * ms / 1000), "float32")


def _guard(parts, sr=24000):
    import numpy as np
    from audio.pocket import TailGuard
    g = TailGuard(sr)
    x = np.concatenate(parts)
    out = np.concatenate([g(x[i:i + 1920]) for i in range(0, len(x), 1920)])   # 80 ms parçalar, modeldeki gibi
    g.end()
    return len(out) / sr * 1000, g.dropped_ms


def test_tail_guard_drops_cut_off_babble_after_last_word():
    """"Hazırım." → kelime, 370 ms sessizlik, yarım kalmış 110 ms artık: artık çalınmaz."""
    ms, dropped = _guard([_silence(180), _tone(460), _silence(370), _tone(110)])
    assert 100 <= dropped <= 120 and ms < 180 + 460 + 370


def test_tail_guard_keeps_real_speech_after_long_pause():
    """"Kapanıyorum patron. Görüşmek üzere." → uzun aradan sonraki gerçek konuşma tam çalınır."""
    ms, dropped = _guard([_silence(180), _tone(700), _silence(860), _tone(760)])
    assert dropped == 0 and ms >= 180 + 700 + 860 + 760 - 10
