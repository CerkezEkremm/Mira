"""Kişisel asistan: alarm/zamanlayıcı/hatırlatıcı, eksik bilgi sorusu, Türkçe zaman çözümü."""
import datetime as dt
import time

import pytest

from assistant import Assistant
from textutil import fold
from tools.timers import Scheduler, parse_clock, parse_duration


@pytest.fixture
def bot(tmp_path):
    fired = []
    s = Scheduler(fired.append, tmp_path / "z.json")
    b = Assistant(None, lambda x: " ".join(x), timers=s)
    b.fired = fired
    yield b
    s.stop()


@pytest.mark.parametrize("text,sec", [("5 dakika", 300), ("on beş dakikalık", 900), ("yarım saat", 1800),
                                      ("1 saat 20 dakika", 4800), ("1 saat yarım saat", 5400),
                                      ("2 buçuk saat", 9000), ("90 saniye", 90)])
def test_duration(text, sec):
    assert parse_duration(fold(text)) == sec


@pytest.mark.parametrize("text,now,want", [
    ("saat üçte", (16, 40), (11, 15, 0)), ("saat 7de", (16, 40), (10, 19, 0)), ("sabah yedide", (16, 40), (11, 7, 0)),
    ("akşam 8 buçukta", (16, 40), (10, 20, 30)), ("yarın saat 8de", (6, 30), (11, 8, 0)),
    ("yarın dokuzda", (16, 40), (11, 9, 0)), ("saat 7de", (6, 30), (10, 7, 0)),
    ("saat 18.30'a alarm kur", (18, 10), (10, 18, 30)), ("18.30'a alarm kur", (18, 10), (10, 18, 30)),
    ("18.30", (18, 10), (10, 18, 30)), ("altı buçuk", (18, 10), (10, 18, 30)),
    ("altı buçukta", (18, 40), (11, 18, 30)), ("sabah yediye", (16, 40), (11, 7, 0))])
def test_clock(text, now, want):
    at = parse_clock(fold(text), dt.datetime(2026, 12, 10, *now))
    assert (at.day, at.hour, at.minute) == want


def test_timer_fires(bot):
    assert "haber vereceğim" in bot.handle("1 saniye sonra haber ver").spoken
    time.sleep(1.4)
    assert [f["kind"] for f in bot.fired] == ["timer"]


def test_alarm_asks_time(bot):
    r = bot.handle("alarm kur")
    assert "Saat kaça" in r.spoken and r.follow_up
    assert "Alarm kuruldu" in bot.handle("sabah yedide").spoken
    assert bot.timers.pending("alarm")[0]["kind"] == "alarm"


@pytest.mark.parametrize("answer", ["18.30", "Altı buçuk."])
def test_alarm_answer_digits_or_half(bot, answer):
    bot.handle("alarm kur")
    assert "Alarm kuruldu" in bot.handle(answer).spoken
    at = dt.datetime.fromtimestamp(bot.timers.pending("alarm")[0]["at"])
    assert (at.hour, at.minute) == (18, 30)


def test_reminder_asks_text_then_time(bot):
    assert "Neyi" in bot.handle("bana hatırlat").spoken
    assert "Ne zaman" in bot.handle("ilacımı içmeyi").spoken
    r = bot.handle("on dakika sonra")
    assert "ilacımı içmeyi" in r.spoken
    assert bot.timers.pending()[0]["label"] == "ilacımı içmeyi"


def test_bare_number_is_minutes(bot):
    bot.handle("zamanlayıcı kur")
    assert "10 dakika" in bot.handle("10").spoken


def test_unclear_answer_asks_again_then_gives_up(bot):
    bot.handle("zamanlayıcı kur")
    assert "Tekrar eder misiniz" in bot.handle("bilmem").spoken
    assert "vazgeçiyorum" in bot.handle("hmm").spoken
    assert not bot.timers.pending()


def test_cancel_and_list(bot):
    bot.handle("10 dakikalık zamanlayıcı kur")
    assert "kaldı" in bot.handle("kalan süre ne").spoken
    assert bot.handle("zamanlayıcıyı iptal et").ok and not bot.timers.pending()


def test_persisted(tmp_path):
    s = Scheduler(lambda i: None, tmp_path / "z.json")
    s.add("alarm", time.time() + 3600, "")
    s.stop()
    s2 = Scheduler(lambda i: None, tmp_path / "z.json")
    assert len(s2.pending()) == 1
    s2.stop()


@pytest.mark.parametrize("text,conf,want", [("Not Defteri'ni aç.", -0.3, False), ("Vazgeç", -0.69, False),
                                            ("PIN Touch", -1.51, True), ("", -9, True), ("...", -0.2, True),
                                            ("Bu videoyu izlediğiniz için teşekkür ederim.", -0.5, True),
                                            ("Bu konuda, " + "birçok ülkede, " * 12, -0.21, True),
                                            ("Bugün akşam saat yedide annemi ara, sonra da bana bir hatırlatma kur", -0.3, False)])
def test_unclear(text, conf, want):
    from audio.stt import unclear
    assert unclear(text, conf) is want


@pytest.mark.parametrize("text,want", [("İzlediğiniz için teşekkür ederim.", True), ("Abone olmayı unutmayın", True),
                                       ("Bu konuda, " + "birçok ülkede, " * 12, True), ("Kullan", False),
                                       ("Teşekkür ederim.", False)])
def test_invented_speech_gets_no_reply(text, want):
    from audio.stt import invented
    assert invented(text) is want
