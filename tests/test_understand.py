"""Kalıba uymayan söz modelle komuta çevrilir; yalnız güvenli işler, sohbet sözleri modele hiç gitmez."""
import pytest

import understand
from assistant import Assistant
from commands import route


class FakeChat:
    def __init__(self, answers):
        self.answers, self.asked, self.chatted = answers, [], []

    def ask_json(self, user, system, fields, **_):
        self.asked.append(user)
        return {"komut": self.answers.get(user, "SOHBET")}

    def stream(self, user, extra="", **_):
        self.chatted.append(user)
        yield "Sohbet cevabı."


def bot(answers):
    chat = FakeChat(answers)
    return Assistant(chat, lambda x: " ".join(x), log=lambda *_: None), chat


def test_examples_route_to_safe_commands():
    for e in understand.EXAMPLES:
        assert route(e).name in understand.SAFE, e


@pytest.mark.parametrize("text", ["Kapatabilirsin bile.", "18.5 Alankur.", "Sesi biraz kısar mısın?",
                                  "Şu şarkıyı geç bakalım", "Elinizi aç."])
def test_candidates(text):
    assert understand.candidate(text)


@pytest.mark.parametrize("text", ["Nasılsın?", "Mesela", "Onu da bilmiyoruz.", "Windows 11 Pro olanı.",
                                  "Bugün çok yoruldum."])
def test_chat_is_not_sent_to_model(text):
    assert not understand.candidate(text)


@pytest.mark.parametrize("text,want", [("Sen hiç müzik dinler misin?", "chat"),
                                       ("İnternetim gitti galiba bakar mısın", "internet"),
                                       ("internette kara delikleri ara", "research"),
                                       ("internetten Tarkan konserine bak", "research"),
                                       ("müzik dinlemek istiyorum", "music_suggest")])
def test_parser_traps(text, want):
    assert route(text).name == want


def test_off_pattern_becomes_command(monkeypatch):
    from tools import timers
    b, chat = bot({"18.5 Alankur.": "saat 18.30'a alarm kur"})
    done = []
    monkeypatch.setattr(b, "_timer", lambda name, args: done.append((name, args)) or
                        __import__("assistant").Reply(name, "Alarm kuruldu."))
    r = b.handle("18.5 Alankur.")
    assert r.intent == "alarm_set" and done[0][0] == "alarm_set" and chat.chatted == []


def test_unsafe_translation_is_ignored():
    text = "Bitirebilir misin artık şunu"
    assert route(text).name == "chat"
    b, chat = bot({text: "bilgisayarı kapat"})
    r = b.handle(text)
    assert chat.asked == [text] and r.intent == "chat" and chat.chatted == [text]


def test_known_command_skips_model():
    b, chat = bot({})
    b.handle("Sesi biraz kısar mısın canım benim hadi")
    assert chat.asked == []


def test_model_error_falls_back_to_chat():
    class Broken(FakeChat):
        def ask_json(self, *a, **k):
            raise TimeoutError
    chat = Broken({})
    b = Assistant(chat, lambda x: " ".join(x), log=lambda *_: None)
    assert b.handle("18.5 Alankur.").intent == "chat"


@pytest.mark.parametrize("text", ["Mesela", "Onu da bilmiyoruz.", "Windows 11 Pro olanı.", "Kalibrasyon yanı.",
                                  "Oyunu geçeceğim.", "Kardeşim yemeğe geliyorum"])
def test_said_to_someone_else(text):
    assert not understand.addressed(text)


@pytest.mark.parametrize("text", ["Nasılsın?", "Naber Mira?", "Bir fıkra anlatır mısın", "Bana bir not tut",
                                  "Teşekkürler", "Sen ne düşünüyorsun", "Bugün nasıl geçti sence?"])
def test_said_to_mira(text):
    assert understand.addressed(text)


def test_false_claims_are_not_spoken():
    out = list(understand.no_false_claims(["Tamam, kapattım patron.", "Şimdi ne yapmak istersiniz?"]))
    assert out == ["Şimdi ne yapmak istersiniz?"]


def test_only_false_claim_asks_again():
    class Claimer(FakeChat):
        def stream(self, user, extra="", **_):
            yield "Tamam, kapattım patron."
    chat = Claimer({})
    b = Assistant(chat, lambda x: " ".join(x), log=lambda *_: None)
    r = b.handle("Bitirebilir misin artık şunu")
    assert "kapattım" not in r.spoken and "anlayamadım" in r.spoken


@pytest.mark.parametrize("text,want", [("Bana bir not tut", ("remember", {})),
                                       ("şunu not et ekmek al", ("remember", {"fact": "ekmek al"})),
                                       ("notlarımı oku", ("recall", None)),
                                       ("not al yarın süt alınacak", ("remember", {"fact": "yarın süt alınacak"}))])
def test_note_routes(text, want):
    it = route(text)
    assert it.name == want[0] and (want[1] is None or it.args == want[1])


def test_note_without_content_asks(tmp_path):
    from memory import Memory
    b, _ = bot({})
    b.memory = Memory(tmp_path / "m.json")
    r = b.handle("Bana bir not tut")
    assert r.follow_up and "Ne not" in r.spoken
    r = b.handle("Yarın sabah süt al")
    assert r.intent == "remember" and any("süt" in f for f in str(b.memory.snapshot()["facts"]).split("'"))
