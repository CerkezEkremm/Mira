"""Kendini düzeltme ve kısa devam sözleri, sesli girişten eyleme (uygulamalar, ses, müzik taklit edilir)."""
import assistant as asst
import selfcorrect
from tools import Result, apps, media, music, volume
from test_update_flow import FakeTimers


def bot(monkeypatch):
    log = []
    monkeypatch.setattr(apps, "open_app", lambda n: (log.append(("aç", n)), Result(True, f"{n} açıldı."))[1])
    monkeypatch.setattr(apps, "close_app", lambda n: (log.append(("kapat", n)), Result(True, f"{n} kapandı."))[1])
    monkeypatch.setattr(volume, "media_change", lambda d: (log.append(("müzik sesi", d)), Result(True, "Tamam."))[1])
    monkeypatch.setattr(media, "pause", lambda: (log.append(("duraklat",)), Result(True, "Durdu."))[1])
    monkeypatch.setattr(music, "play_suggestion", lambda mood="": (log.append(("öner", mood)), Result(True, "Çalıyor."))[1])
    said = []
    a = asst.Assistant(None, lambda s: (said.append(" ".join(s)), " ".join(s))[1], "patron",
                       log=lambda *_: None, timers=FakeTimers())
    return a, log, said


def test_inline_correction_opens_only_the_last(monkeypatch):
    a, log, _ = bot(monkeypatch)
    a.handle("Chrome'u aç… yok, Edge'i aç.")
    assert log == [("aç", "edge")]
    a, log, _ = bot(monkeypatch)
    a.handle("Chrome'u aç, pardon Edge")
    assert log == [("aç", "edge")]


def test_followup_correction_leaves_a_single_reminder(monkeypatch):
    a, _, _ = bot(monkeypatch)
    a.handle("On beş dakikaya hatırlat, çayı al.")
    assert len(a.timers.items) == 1
    a.handle("Yok, elli dakika.")
    assert len(a.timers.items) == 1                       # önceki silindi, tek hatırlatma kaldı
    import time
    left = a.timers.items[0]["at"] - time.time()
    assert 49 * 60 < left <= 50 * 60


def test_more_repeats_same_app_same_direction(monkeypatch):
    a, log, _ = bot(monkeypatch)
    a.handle("Müziği biraz kıs.")
    a.handle("Biraz daha.")
    assert log == [("müzik sesi", -10), ("müzik sesi", -10)]
    a.handle("bir tık daha aç")
    assert log[-1] == ("müzik sesi", 10)


def test_more_without_recent_change_is_not_a_command(monkeypatch):
    a, log, _ = bot(monkeypatch)
    a.handle("Biraz daha.")
    assert log == []


def test_pronoun_with_two_candidates_asks_once(monkeypatch):
    a, log, said = bot(monkeypatch)
    a.handle("Chrome'u aç ve Edge'i aç")
    log.clear()
    r = a.handle("Onu kapat.")
    assert log == [] and r.follow_up and "Chrome mı, Edge mı?" in said[-1]
    a.handle("Edge'i")
    assert log == [("kapat", "edge")]


def test_pronoun_with_one_clear_target_just_closes(monkeypatch):
    a, log, _ = bot(monkeypatch)
    a.handle("Spotify'ı aç")
    log.clear()
    a.handle("Onu kapat.")
    assert log == [("kapat", "spotify")]


def test_music_objection_stops_and_asks_without_saving_preference(monkeypatch):
    a, log, said = bot(monkeypatch)
    saved = []
    monkeypatch.setattr(music, "feedback", lambda liked: saved.append(liked))
    monkeypatch.setattr(music, "block", lambda *x: saved.append(x))
    r = a.handle("Müzik dedim, ilahi ne alaka?")
    assert log == [("duraklat",)] and r.follow_up and "Ne tarz" in said[-1]
    a.handle("Pop olsun")
    assert log[-1][0] == "öner" and "pop" in log[-1][1].lower()
    assert saved == []                                     # itiraz kalıcı tercih olarak kaydedilmez


def test_question_about_shutdown_is_not_shutdown(monkeypatch):
    a, log, _ = bot(monkeypatch)
    from tools import power
    called = []
    monkeypatch.setattr(power, "schedule", lambda *x, **k: called.append(x), raising=False)
    r = a.handle("Bilgisayarı kapatırsam indirme yarıda kalır mı?")
    assert r.intent in ("chat", "research") and not called


def test_chat_with_correction_word_is_untouched():
    assert selfcorrect.inline("yok canım, bugün çok yorgunum") is None
    assert selfcorrect.inline("başka yok") is None


def test_real_session_2026_12_11(monkeypatch):
    """Gerçek testte bozulanlar: düzeltme iptal sanıldı, tek 'kapat' sohbete gitti, 'Mira'yı kapat' anlaşılmadı."""
    import time as _t
    import selfcorrect
    from commands import route

    class Last:
        text, at, intent = "on beş dakika sonra hatırlat çayı al", _t.time(), "reminder_set"
    assert selfcorrect.followup("Vazgeçtim. Yok elli dakika. Tek hatırlatma kalsın.", Last()) == \
        "elli dakika sonra hatırlat çayı al"
    assert route("Kapat.").name == "app_close" and route("Kapat.").args["name"] == "onu"
    assert route("Mira'yı kapat").name == "quit"
    assert route("Ekranda bir hata var. Bu hata ne?").args.get("point")
    assert route("Son sunumu bu ve pdf kopyasını hazırla.").name == "errand"


def test_bare_close_asks_without_target():
    import assistant as asst
    a = asst.Assistant(None, lambda s: " ".join(s), "patron", log=lambda *_: None)
    r = a.handle("Kapat.")
    assert "Hangisini" in r.spoken and r.intent != "chat"
