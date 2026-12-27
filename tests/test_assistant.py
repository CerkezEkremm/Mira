"""Assistant: karar ve konuşma akışı (gerçek ses/LLM yok; zararsız araçlar gerçek)."""
from assistant import Assistant


class FakeChat:
    def __init__(self, fail=False):
        self.fail, self.history = fail, []

    def stream(self, text, extra_system="", num_predict=220):
        if self.fail:
            raise ConnectionError("ollama yok")
        yield "Merhaba patron."
        yield "Size nasıl yardımcı olabilirim?"


def make(chat=FakeChat()):
    said = []

    def speak(sentences):
        s = " ".join(sentences)
        said.append(s)
        return s
    return Assistant(chat, speak, "patron", log=lambda *_: None), said


def test_chat_streams_and_keeps_listening():
    a, said = make()
    r = a.handle("Mira, nasılsın?")
    assert r.intent == "chat" and r.follow_up
    assert said == ["Merhaba patron. Size nasıl yardımcı olabilirim?"]


def test_chat_failure_is_spoken_not_raised():
    a, said = make(FakeChat(fail=True))
    r = a.handle("Kuantum nedir?")
    assert not r.ok and "ulaşamadım" in said[0]


def test_chat_disabled():
    a, said = make(chat=None)
    assert not a.handle("Bana kara delikleri anlat").ok
    assert "kapalı" in said[0]


def test_stop_is_silent_and_withdraw_speaks():
    a, said = make()
    assert a.handle("Dur.").intent == "stop" and said == []
    r = a.handle("Arka planda bekle.")
    assert r.withdraw and "bekliyorum" in said[0]


def test_tool_result_is_spoken():
    a, said = make()
    r = a.handle("Saat kaç?")
    assert r.intent == "time" and r.ok and said[0].startswith("Saat ")
    assert r.ms_route < 50


def test_quit():
    a, said = make()
    assert a.handle("Mira, kendini kapat.").quit


def test_app_name_answer_after_not_found(monkeypatch):
    """"Netflix'i başlat" bulunamadı → "Adını tekrar söyler misiniz?" → yalnız "Netflix": ad olarak denenir."""
    import assistant
    calls = []

    def fake_run(it):
        calls.append(it.args.get("name"))
        if len(calls) == 1:
            return assistant.Result(False, "netflix adında bir uygulama bulamadım.")
        return assistant.Result(True, "Netflix açıldı.")
    monkeypatch.setattr(assistant, "run", fake_run)
    a, said = make()
    r = a.handle("Netflix'i başlat")
    assert not r.ok and r.follow_up and "tekrar söyle" in said[-1]
    r = a.handle("Netflix.")
    assert r.intent == "app_open" and r.ok and calls[-1] == "Netflix"


def test_new_command_after_app_reask_is_not_a_name(monkeypatch):
    import assistant
    monkeypatch.setattr(assistant, "run", lambda it: assistant.Result(False, "x adında bir uygulama bulamadım."))
    a, _ = make()
    a.handle("x'i aç")
    assert a.handle("saat kaç").intent == "time"
