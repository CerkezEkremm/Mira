import time

import numpy as np
import pytest

from assistant import Assistant
from commands import route
from context import Done
from tools import audiopeaks, files


def test_peaks_merge_and_keep_at_most_twenty():
    rate = 8000
    samples = np.full((2, rate * 25), 0.01, dtype=np.float32)
    samples[1, 1000:1200] = -1
    samples[1, 1700] = 1
    samples[0, rate:rate + 400] = 0.4
    samples[0, 2 * rate::rate] = 1
    marks = audiopeaks.analyze_samples(samples, rate)
    assert len(marks) == 20
    assert marks[0].time == pytest.approx(0.125)
    assert marks[0].clipped
    assert marks[1].time == pytest.approx(1)
    assert marks[1].jumped and not marks[1].clipped
    assert not audiopeaks.analyze_samples(np.zeros(rate), rate)


def test_pyav_wav_report_and_explicit_save(tmp_path, monkeypatch):
    av = pytest.importorskip("av")
    path = tmp_path / "deneme.wav"
    rate = 8000
    samples = np.full((1, rate), 300, dtype=np.int16)
    samples[0, 4100:4300] = -32768
    with av.open(str(path), "w") as output:
        stream = output.add_stream("pcm_s16le", rate=rate)
        stream.layout = "mono"
        frame = av.AudioFrame.from_ndarray(samples, format="s16", layout="mono")
        frame.sample_rate = rate
        output.mux(stream.encode(frame))
        output.mux(stream.encode(None))

    monkeypatch.setattr(files, "search", lambda query, **_: [path] if query.words == "deneme" else [])
    bot = Assistant(None, " ".join)
    bot.history.add(Done(time.time(), "", "file_open", {"path": str(path)}))
    reply = bot.handle("Videoda sesin patladığı yerleri işaretle")
    assert reply.ok and reply.intent == "audio_peaks"
    assert "00:00:00,512 — kırpılma" in reply.detail
    marker_file = tmp_path / "deneme.isaretler.txt"
    assert not marker_file.exists()
    assert bot.handle("deneme.wav'da sesin patladığı yerleri işaretle ve kaydet").ok
    assert "00:00:00,512" in marker_file.read_text(encoding="utf-8")
    assert not bot.handle("İşaretleri kaydet").ok


@pytest.mark.parametrize("text", [
    "Videoda sesin patladığı yerleri işaretle dedim.",
    "Videoda sesin patladığı yerleri işaretle?",
    "İşaretleri kaydetmek zor mu?",
])
def test_peaks_conversation_is_not_a_report(text):
    assert route(text).name == "chat"
