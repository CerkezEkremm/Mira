"""Oyuna geçiş: plan (kapsam söylenir), onaydan sonra kapatma ve Mira'nın kapanması. Sistem taklit edilir."""
from commands import route
from tools import Result, gameprep

TARGETS = [(1, 10, "Bütçe.docx - Word"), (2, 11, "YouTube - Google Chrome"), (3, 12, "Steam"),
           (4, 13, "Belgeler"), (5, 11, "Gmail - Google Chrome")]
NAMES = {10: "winword", 11: "chrome", 12: "steam", 13: "explorer"}
PROCS = [(20, "ollama app"), (21, "ollama"), (22, "chrome")]


def test_phrases():
    for t in ("Mira oyuna geçeceğim", "oyuna geçiyorum", "şimdi oyun oynayacağım", "oyuna gireceğim",
              "bilgisayarı oyuna hazırla", "oyun oynamaya başlıyorum"):
        assert route(t).name == "game_prep", t
    assert route("oyun moduna geç").name == "perf_set"              # performans modu ayrı kalır
    assert route("oyunu başka diske taşı").name == "game_move"


def test_plan_keeps_launchers_and_names_apps():
    p = gameprep.plan(TARGETS, NAMES.get, PROCS)
    assert [h for h, _, _ in p.windows] == [1, 2, 5]                # Steam ve dosya gezgini kalır
    assert p.apps == ["Word", "Google Chrome"] and p.ollama == [20, 21]
    s = p.say()
    assert "Word, Google Chrome, Ollama ve en son kendimi" in s and "Onaylıyor musun" in s


def test_run_closes_windows_and_ollama():
    p = gameprep.plan(TARGETS, NAMES.get, PROCS)
    closed, stopped = [], []
    r = gameprep.run(p, close_windows=lambda w: closed.extend(w) or Result(True, "3 pencere kapandı."),
                     stop=lambda pids: stopped.extend(pids) or len(pids))
    assert [h for h, _, _ in closed] == [1, 2, 5] and stopped == [20, 21]
    assert r.say == "3 pencere kapandı. Ollama kapandı."


def test_assistant_asks_then_quits(monkeypatch):
    import assistant
    from test_assistant import make
    plan = gameprep.plan(TARGETS, NAMES.get, PROCS)
    ran = []
    monkeypatch.setattr(gameprep, "plan", lambda: plan)
    monkeypatch.setattr(gameprep, "run", lambda p: ran.append(p) or Result(True, "Kapandı."))
    a, said = make()
    r = a.handle("oyuna geçeceğim")
    assert r.follow_up and not r.quit and "Onaylıyor musun" in said[-1] and "• Mira" in r.detail
    assert not ran
    r = a.handle("evet")
    assert ran == [plan] and r.quit and "İyi oyunlar" in said[-1]


def test_assistant_no_closes_nothing(monkeypatch):
    from test_assistant import make
    ran = []
    monkeypatch.setattr(gameprep, "plan", lambda: gameprep.Plan())
    monkeypatch.setattr(gameprep, "run", lambda p: ran.append(p))
    a, _ = make()
    a.handle("oyuna geçeceğim")
    r = a.handle("hayır")
    assert not ran and not r.quit
