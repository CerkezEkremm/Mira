"""Hız iyileştirmelerinin davranışı: erken çözümleme, sohbet ısıtması, hoparlör gecikmesi, günlük koruması."""
import sys
import threading

import numpy as np

import audio.pocket as pocket
import llm
import main
from audio.listen import EarlyText
from audio.vad import Endpointer
from test_pocket import _Out, _tts

BLOCK = 1536                                         # 3 × 32 ms pencere


class _Vad:
    def reset(self):
        pass

    def probs(self, chunk):
        return [float(chunk[0])] * (len(chunk) // 512)


def _feed(ep, early, pattern):
    """'k' konuşma, '.' sessizlik; sözü bitiren Utterance."""
    for c in pattern:
        u = ep.feed(0.0, np.full(BLOCK, c == "k", np.int16))
        if u:
            return u
        early.watch(ep)
    return None


def _early(log):
    def run(audio):
        log.append(len(audio))
        return f"söz {len(audio)}", -0.1, 5.0
    return EarlyText(run)


def test_early_text_is_used_when_speech_really_ended():
    runs, ep = [], Endpointer(_Vad())
    early = _early(runs)
    ep.start()
    u = _feed(ep, early, "kkkk" + "." * 12)
    assert u.reason == "sessizlik"
    text = early.text(ep.quiet_key(0), u.audio)[0]
    assert len(runs) == 1 and runs[0] < len(u.audio) and text == f"söz {runs[0]}"


def test_early_text_is_dropped_when_speech_continues():
    runs, ep = [], Endpointer(_Vad())
    early = _early(runs)
    ep.start()
    u = _feed(ep, early, "kkkk......kkkk" + "." * 12)
    text = early.text(ep.quiet_key(0), u.audio)[0]
    assert text == f"söz {runs[-1]}" and runs[-1] > 14 * BLOCK       # ikinci yarı da çözümde


def test_early_text_never_leaks_into_next_utterance():
    runs, ep = [], Endpointer(_Vad())
    early = _early(runs)
    ep.start()
    _feed(ep, early, "kkkk......")                   # Esc: söz bitmeden bırakıldı
    ep.start()
    audio = np.zeros(99, np.int16)
    u = _feed(ep, EarlyText(lambda a: None), "kkkk" + "." * 12)
    assert u and early.text(ep.quiet_key(0), audio)[0] == "söz 99"


def test_transcriptions_never_overlap():
    busy, overlap = threading.Lock(), []

    def run(audio):
        overlap.append(not busy.acquire(blocking=False))
        threading.Event().wait(0.02)
        busy.release()
        return "x", 0.0, 0.0
    ep, early = Endpointer(_Vad()), EarlyText(run)
    ep.start()
    u = _feed(ep, early, "kkkk......kkkk......kkkk" + "." * 12)
    early.text(None, u.audio)
    assert not any(overlap)


def test_quiet_key_needs_speech_first():
    ep = Endpointer(_Vad())
    ep.start()
    for _ in range(10):
        ep.feed(0.0, np.zeros(BLOCK, np.int16))
    assert ep.quiet_key(0) is None


def test_warm_uses_real_system_prompt_and_keeps_history_clean(monkeypatch):
    sent = {}

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "Tamam"}}
    monkeypatch.setattr(llm.requests, "post", lambda url, json, timeout: sent.update(json) or R())
    c = llm.Chat("m", address="patron")
    c.warm()
    assert sent["messages"][0] == c._messages("x")[0] and c.history == []


def test_speaker_latency_falls_back_after_underflow(monkeypatch):
    seen = []

    class Out(_Out):
        def __init__(self, **k):
            super().__init__(**k)
            seen.append(k["latency"])

        def write(self, a):
            return len(seen) == 2                    # ikinci konuşmada tampon boşaldı
    t = _tts(monkeypatch)
    monkeypatch.setattr(pocket.sd, "OutputStream", Out)
    for _ in range(3):
        t.say_stream(["Bir."], tail_ms=0)
    assert seen == ["low", "low", "high"]


def test_second_start_does_not_touch_running_log(monkeypatch):
    def forbidden():
        raise AssertionError("çalışan Mira'nın günlüğü silinirdi")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr(main, "CONSOLE", False)
    monkeypatch.setattr(main, "single_instance", lambda: False)
    monkeypatch.setattr(main, "to_logfile", forbidden)
    assert main.main() == 0
