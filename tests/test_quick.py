"""Anında cevaplar: hesap, birim, gün sayma, şans; haber başlıkları; bekletmeli kapatma; hava ve ses düzeltmeleri."""
import datetime as dt

import pytest

import schedule
from commands import route, run
from tools import quick


@pytest.mark.parametrize("text,want", [
    ("15 çarpı 23 kaç", "345."), ("on iki kere on iki kaç eder", "144."), ("1250 bölü 5", "250."),
    ("(3 + 4) * 5", "35."), ("2 üzeri 10", "1.024."), ("7 bölü 2", "3,5."),
    ("250'nin yüzde 18'i kaç", "250 sayısının yüzde 18'i 45."),
])
def test_calc(text, want):
    it = route(text)
    assert it.name == "calc" and run(it).say == want


def test_divide_by_zero():
    assert not quick.calc("5 bölü 0").ok


@pytest.mark.parametrize("text,want", [("5 mil kaç kilometre", "8,05 kilometre"), ("2 gigabayt kaç megabayt", "2.048"),
                                       ("100 fahrenhayt kaç derece", "37,78 derece")])
def test_convert(text, want):
    it = route(text)
    assert it.name == "convert" and want in run(it).say


def test_convert_mismatch():
    assert not quick.convert("5 kilo kaç metre").ok


@pytest.mark.parametrize("text", ["kaç gün kaldı yılbaşına", "yılbaşına kaç gün var"])
def test_countdown(text):
    assert route(text).name == "countdown"
    assert quick.countdown(text, dt.date(2026, 12, 19)).say == "Yılbaşı için 13 gün kaldı."


def test_countdown_date():
    assert quick.countdown("23 nisana kaç gün kaldı", dt.date(2026, 12, 19)).say == "23 nisan için 125 gün kaldı."


@pytest.mark.parametrize("text,kind", [("yazı tura at", "coin"), ("zar at", "dice"),
                                       ("1 ile 100 arasında sayı tut", "number")])
def test_chance(text, kind):
    it = route(text)
    assert it.name == "chance" and it.args["kind"] == kind and run(it).ok


@pytest.mark.parametrize("text", ["bugünün haberleri", "haberler", "gündemde ne var", "son dakika haberleri"])
def test_news(text):
    assert route(text).name == "news"


@pytest.mark.parametrize("text", ["Windows 11", "2026 yılı", "3 kişi geliyoruz", "sesi 30 yap", "Tarkan haberleri"])
def test_not_quick(text):
    assert route(text).name not in ("calc", "convert", "countdown", "chance", "news")


@pytest.mark.parametrize("text,command,hm", [
    ("bir saat sonra bilgisayarı kapat", "bilgisayarı kapat", "00:30"),
    ("bilgisayarı 1 saat sonra kapat", "bilgisayarı kapat", "00:30"),
    ("yarım saat sonra bilgisayarı kapat", "bilgisayarı kapat", "00:00"),
    ("1 saat ve 20 dakika sonra müziği durdur", "müziği durdur", "00:50"),
])
def test_delayed_command(text, command, hm):
    task = schedule.parse(text, dt.datetime(2026, 12, 19, 23, 30))
    assert task.command == command and dt.datetime.fromtimestamp(task.at).strftime("%H:%M") == hm


def test_delay_does_not_steal_timers():
    assert schedule.parse("10 dakika sonra haber ver", dt.datetime(2026, 12, 19, 23, 30)) is None


@pytest.mark.parametrize("text,want", [
    ("sesi biraz daha aç", ("volume_change", {"delta": 10})), ("sesi aç", ("unmute", {})),
    ("sesi bir tık aç", ("volume_change", {"delta": 10})),
    ("şu şarkının adı ne", ("media_what", {})),
    ("hafta sonu yağmur yağacak mı", ("weather", None)), ("kaç derece dışarısı", ("weather", None)),
    ("yarın Ankara'da yağmur var mı", ("weather", {"city": "ankara", "day": 1})),
])
def test_phrasings(text, want):
    it = route(text)
    assert it.name == want[0] and (want[1] is None or it.args == want[1])


def test_briefing(tmp_path):
    import time
    from assistant import Assistant
    from tools import Result
    from tools.timers import Scheduler
    b = Assistant(None, lambda x: " ".join(x), log=lambda *_: None)
    b.timers = Scheduler(lambda *_: None, tmp_path / "t.json")
    b.timers.add("reminder", time.time() + 60, "ilacını iç")
    r = b._briefing(True, weather=lambda city, timeout: Result(True, "Ankara şu an 3 derece."))
    assert r.spoken.startswith("Günaydın") and "3 derece" in r.spoken and "ilacını iç" in r.spoken


@pytest.mark.parametrize("text", ["günaydın", "bugün ne yapmam gerekiyor", "bugünkü planım ne", "günü özetle"])
def test_briefing_routes(text):
    assert route(text).name == "briefing"


@pytest.mark.parametrize("text,city", [("şehrim Ankara", "Ankara"), ("İzmir'de yaşıyorum", "İzmir"),
                                       ("benim şehrim Eskişehir", "Eskişehir"),
                                       ("şehrim Diyarbakır Silvan", "Diyarbakır Silvan"),
                                       ("Diyarbakır Silvan'da yaşıyorum", "Diyarbakır Silvan"),
                                       ("şehrim Kadıköy İstanbul", "Kadıköy İstanbul")])
def test_city_routes(text, city):
    it = route(text)
    assert it.name == "remember" and it.args["fact"].startswith("Kullanıcının şehri ")
    assert it.args["fact"].lower().endswith(city.lower()[1:])


@pytest.mark.parametrize("text", ["şehrim neresi", "şehrim çok güzel", "yaşadığım şehir hangisi", "hala evde oturuyorum"])
def test_not_a_city(text):
    assert "şehri" not in str(route(text).args.get("fact", ""))


@pytest.mark.parametrize("said,want", [("şehrim Ankara", "ankara"), ("şehrim Diyarbakır Silvan", "diyarbakır silvan")])
def test_home_city_used_for_weather(tmp_path, monkeypatch, said, want):
    from assistant import Assistant
    from memory import Memory
    from tools import Result
    asked = []
    monkeypatch.setattr("tools.web.weather", lambda city="", day=0, timeout=8: asked.append(city) or Result(True, "ok"))
    b = Assistant(None, lambda x: " ".join(x), log=lambda *_: None)
    b.memory = Memory(tmp_path / "m.json")
    b.handle(said)
    b.handle("hava nasıl")
    assert asked == [want]


def test_cancel_removes_planned_shutdown(tmp_path, monkeypatch):
    import time
    from assistant import Assistant
    from tools import Result, power
    from tools.timers import Scheduler
    monkeypatch.setattr(power, "cancel", lambda: Result(False, "İptal edilecek kapatma yok."))
    b = Assistant(None, lambda x: " ".join(x), log=lambda *_: None)
    b.timers = Scheduler(lambda *_: None, tmp_path / "t.json")
    b.timers.add("task", time.time() + 3600, "bilgisayarı kapat")
    b.timers.add("task", time.time() + 3600, "sesi kıs")
    r = b.handle("bilgisayarı kapatma")
    assert r.intent == "power_cancel" and "iptal ettim" in r.spoken
    assert [i["label"] for i in b.timers.pending("task")] == ["sesi kıs"]


@pytest.mark.parametrize("text,want", [("kronometre başlat", ("stopwatch", {"action": "start"})),
                                       ("kronometreyi durdur", ("stopwatch", {"action": "stop"})),
                                       ("kronometre kaç oldu", ("stopwatch", {"action": "status"})),
                                       ("pomodoro başlat", ("timer_set", {"seconds": 1500})),
                                       ("geri dönüşüm kutusunu aç", ("recycle_bin", {}))])
def test_small_tools_route(text, want):
    it = route(text)
    assert (it.name, it.args) == want


def test_stopwatch():
    from assistant import Assistant
    b = Assistant(None, lambda x: " ".join(x), log=lambda *_: None)
    assert "yok" in b._stopwatch("status", 0).spoken
    assert "başladı" in b._stopwatch("start", 100).spoken
    assert b._stopwatch("status", 175).spoken == "1 dakika 15 saniye oldu."
    assert b._stopwatch("stop", 3800).spoken == "Kronometreyi durdurdum: 1 saat 1 dakika 40 saniye."
    assert "yok" in b._stopwatch("stop", 3900).spoken


def test_timer_ids_unique(tmp_path):
    from tools.timers import Scheduler
    s = Scheduler(lambda *_: None, tmp_path / "t.json")
    ids = [s.add("task", 1e10, str(k))["id"] for k in range(50)]
    assert len(set(ids)) == 50
    s.remove(ids[0])
    assert len(s.pending()) == 49


@pytest.mark.parametrize("text,kind", [("bana bir fıkra anlat", "joke"), ("bir fıkra daha", "joke"),
                                       ("Temel fıkrası anlatır mısın", "joke"), ("şaka yap", "joke"),
                                       ("bir bilmece sor", "riddle"), ("bilmece", "riddle")])
def test_fun_routes(text, kind):
    it = route(text)
    assert it.name == "fun" and it.args["kind"] == kind


def test_jokes_do_not_repeat_soon():
    from tools import fun
    seen = [fun.joke() for _ in range(6)]
    assert len(set(seen)) == 6


@pytest.mark.parametrize("guess,want", [("radyo", "Bildiniz"), ("radyo mu", "Bildiniz"), ("bilmiyorum", "Cevap: radyo")])
def test_riddle_answer(monkeypatch, guess, want):
    from assistant import Assistant
    from tools import fun
    monkeypatch.setattr(fun, "riddle", lambda: ("Ağzı var dili yok, durmadan konuşur. Nedir?", "radyo"))
    b = Assistant(None, lambda x: " ".join(x), log=lambda *_: None)
    assert b.handle("bir bilmece sor").follow_up
    assert want in b.handle(guess).spoken
