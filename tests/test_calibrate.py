import sys
from types import SimpleNamespace

import numpy as np

import calibrate
import config
from assistant import Assistant
from audio import vad
from commands import route


def test_mic_measurement_and_save_require_confirmation(tmp_path, monkeypatch):
    settings = tmp_path / "configs/settings.toml"
    settings.parent.mkdir()
    settings.write_text('[audio]\ndevice = "USB"\n[stt]\n[vad]\nthreshold = 0.5\n[wake]\nthreshold = 0.4\n',
                        encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "machine_id", lambda: "TEST-PC")
    before = settings.read_bytes()
    actions = []

    class Stream:
        def __init__(self, **kwargs):
            assert kwargs == {"samplerate": 16000, "channels": 1, "dtype": "int16", "device": "USB"}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, frames):
            actions.append(frames)
            return np.full((frames, 1), 50 if frames == 32000 else 5000, dtype=np.int16), False

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Stream, PortAudioError=OSError))
    monkeypatch.setattr(vad, "SileroVAD", lambda sr: SimpleNamespace(
        probs=lambda samples: [0.03 if len(samples) == 32000 else 0.95] * 10, reset=lambda: None))

    def speak(sentences):
        phrase = " ".join(sentences)
        actions.append(phrase)
        return phrase

    bot = Assistant(None, speak)
    reply = bot.handle("kalibrasyon yap")
    assert reply.intent == "mic_calibrate" and reply.follow_up and reply.ok
    assert "sessiz" in actions[0] and actions[1] == 32000
    assert "konuşun" in actions[2] and actions[3] == 64000
    assert "0,49" in reply.spoken and "Hey Mira konuşma eşiği 0,40" in reply.spoken
    assert settings.read_bytes() == before
    bot.handle("hayır")
    assert settings.read_bytes() == before
    bot.handle("Mikrofonu ayarla.")
    assert bot.handle("evet").ok
    assert settings.read_bytes() == before
    updated = config.load()
    assert updated["stt"]["level"] == 0.35
    assert updated["vad"]["threshold"] == 0.49
    assert updated["wake"]["threshold"] == 0.4


def test_failed_microphone_creates_no_confirmation(monkeypatch):
    def fail(*args):
        raise OSError("Mikrofon yok")

    monkeypatch.setattr(calibrate, "measure", fail)
    bot = Assistant(None, " ".join)
    assert not bot.handle("mikrofonu ayarla").ok
    assert bot._confirm is None
    assert route("Mikrofonu ayarlamak zor mu?").name == "chat"
    assert route("Kalibrasyon yapınca ses düzelir mi?").name == "chat"
    assert not calibrate.save(calibrate.Measurement(-40, -15, 0.35, 0.5)).ok
