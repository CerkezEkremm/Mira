"""Uygulama bulunamayınca: bilinen site tarayıcıda, müzik sözü müziğe, değilse "şarkıysa çal deyin" sorusu."""
from assistant import Assistant
from tools import Result, apps


def bot():
    return Assistant(None, lambda x: " ".join(x), log=lambda *_: None)


def test_site_names():
    assert apps.site("netflix")[0] == "Netflix"
    assert apps.site("Netflix'i")[0] == "Netflix"
    assert apps.site("youtubeu") is None or apps.site("youtube")[0] == "YouTube"
    assert apps.site("elinizi") is None


def test_unknown_app_opens_site(monkeypatch):
    opened = []
    monkeypatch.setattr(apps, "resolve", lambda n: (n, None, None))
    monkeypatch.setattr("tools.games.find", lambda n: None)
    monkeypatch.setattr(apps.os, "startfile", opened.append)
    r = apps.open_app("netflix")
    assert r.ok and opened == ["https://www.netflix.com/browse"]


def test_music_word_goes_to_music(monkeypatch):
    b = bot()
    done = []
    monkeypatch.setattr("assistant.run", lambda it: Result(False, f"{it.args['name']} adında bir uygulama bulamadım."))
    real = b._do

    def spy(it):
        if it.name == "music_suggest":
            done.append(it.args)
            from assistant import Reply
            return Reply(it.name, "Çalıyor.")
        return real(it)
    monkeypatch.setattr(b, "_do", spy)
    b.handle("Askeri bir müziği aç")
    assert done and done[0]["mood"] == "askeri"


def test_unknown_name_then_cal_plays_song(monkeypatch):
    b = bot()
    played = []
    monkeypatch.setattr("assistant.run", lambda it: Result(False, f"{it.args['name']} adında bir uygulama bulamadım.")
                        if it.name == "app_open" else (played.append(it.args) or Result(True, "Çalıyor.")))
    r = b.handle("Anders sevdalık aç")
    assert r.follow_up and "çal" in r.spoken
    b.handle("çal")
    assert played and played[0]["query"] == "anders sevdalık"
