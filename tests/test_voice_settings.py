from types import SimpleNamespace

import pytest

import config
import main
import startup
from assistant import Assistant
from context import History
from ui.window import Api


class Voice:
    def __init__(self, name, played=None):
        self.voice_name = name
        self.played = played

    def synth(self, text):
        return self

    def any(self):
        return True

    def say(self, text, mic):
        self.played.append((self.voice_name, text, mic))
        return text


def test_female_4_selection_survives_reload(tmp_path, monkeypatch):
    import audio.enpe

    settings = tmp_path / "configs" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text('[tts]\nengine = "pocket" # motor\npocket_voice = "female_2"\n', encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "EDITABLE", {
        key: kind for key, kind in config.EDITABLE.items() if key[0] == "tts"
    })
    api = Api(SimpleNamespace(voice_status="Ses yükleniyor."))
    assert api.prefs_get()["tts.selection"] == "pocket:female_2"
    assert api.prefs_save({"tts.selection": "enpe:kadin_4"}).startswith("Kaydedildi.")
    assert api.prefs_get()["tts.selection"] == "enpe:kadin_4"
    assert 'engine = "enpe" # motor' in settings.read_text(encoding="utf-8")
    monkeypatch.setattr(audio.enpe, "EnpeTTS", lambda path, voice: Voice(f"Enpe {voice}"))
    tts, checks = main._load_tts(config.load(), None)
    assert tts.voice_name == "Enpe kadin_4"
    assert checks[-1].detail == "Etkin ses: Enpe kadin_4"


def test_missing_selection_reports_actual_fallback(monkeypatch):
    def create(settings, engine):
        if engine == "enpe":
            raise FileNotFoundError("Model yok.")
        return Voice("Microsoft Tolga")

    monkeypatch.setattr(main, "_create_tts", create)
    tts, checks = main._load_tts({"tts": {"engine": "enpe", "enpe_voice": "kadin_4"}}, None)
    assert tts.voice_name == "Microsoft Tolga"
    assert not checks[0].ok and "Female 4" in checks[0].detail
    assert "Female 4" in checks[-1].detail and "Etkin ses: Microsoft Tolga" in checks[-1].detail


def test_console_voice_status_is_written_to_log(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(main, "CONSOLE", True)
    detail = "Enpe · Female 4 yüklenemedi. Etkin ses: Microsoft Tolga"
    main.log_voice_status(detail)
    assert detail in (tmp_path / "data" / "mira.log").read_text(encoding="utf-8")


def test_voice_preview_uses_unsaved_selection_and_never_falls_back(monkeypatch):
    played = []
    mic = object()

    def create(settings, engine):
        if engine == "pocket":
            raise FileNotFoundError("Model yok.")
        assert engine == "enpe"
        return Voice(settings["enpe_voice"], played)

    monkeypatch.setattr(main, "_create_tts", create)
    settings = {"engine": "pocket", "pocket_voice": "female_1"}
    assert main._preview_voice("enpe:kadin_4", settings, mic) == "Dinlenen ses: kadin_4"
    assert played == [("kadin_4", "Merhaba, ben Mira. Sizi dinliyorum.", mic)]
    assert "dinletilemedi" in main._preview_voice("pocket:female_3", settings, mic)
    assert len(played) == 1 and settings["engine"] == "pocket"


def test_welcomes_are_varied_and_often_skip_address(monkeypatch):
    def check(phrases):
        assert len(set(phrases)) == len(phrases)
        assert 0 < sum("patron" in phrase for phrase in phrases) < len(phrases) / 2

    def choose(phrases):
        check(phrases)
        return phrases[-1]

    monkeypatch.setattr(startup.random, "choice", choose)
    welcomes = startup.voice_welcomes("patron")
    check([next(welcomes) for _ in range(10)])


@pytest.mark.parametrize("with_desktop", [True, False])
def test_goodnight_finishes_before_waiting(tmp_path, with_desktop):
    events = []

    def speak(sentences):
        events.append("konuşma başladı")
        spoken = " ".join(sentences)
        events.append("konuşma bitti")
        return spoken

    bot = Assistant(None, speak, silent_withdraw=True, history=History(tmp_path / "history.jsonl"))
    reply = bot.handle("İyi geceler, Mira!")
    assert reply.intent == "goodnight" and reply.spoken == "İyi geceler."
    assert reply.withdraw and not reply.follow_up and not reply.quit
    mic = SimpleNamespace(flush=lambda: events.append("mikrofon temizlendi"))
    desktop = SimpleNamespace(park=lambda: events.append("bekleme")) if with_desktop else None
    main._wait_silently(mic, desktop, lambda state: events.append(state))
    assert events == ["konuşma başladı", "konuşma bitti", "mikrofon temizlendi",
                      "bekleme" if with_desktop else "idle"]


def test_welcome_follows_time_of_day():
    assert [startup.welcome("efendim", h) for h in (8, 13, 20, 1)] == [
        "Günaydın efendim.", "İyi öğlenler efendim.", "İyi akşamlar efendim.", "İyi geceler efendim."]
    assert startup.welcome("", 8) == "Günaydın."
