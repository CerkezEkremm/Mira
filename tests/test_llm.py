"""llm.Chat: akışı cümlelere bölme ve geçmiş (Ollama yok, sahte akış)."""
import json

import llm
from audio.tts import clean


class _Resp:
    def __init__(self, pieces):
        self.lines = [json.dumps({"message": {"content": p}, "done": False}).encode() for p in pieces]
        self.lines.append(json.dumps({"message": {"content": ""}, "done": True}).encode())

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self.lines)


def test_stream_splits_sentences_and_records_history(monkeypatch):
    pieces = ["Merhaba ", "patron! Bugün ", "hava güzel. Ne ", "yapalım", "?", " Son kısım"]
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: _Resp(pieces))
    c = llm.Chat("m")
    out = list(c.stream("selam"))
    assert out == ["Merhaba patron!", "Bugün hava güzel.", "Ne yapalım?", "Son kısım"]
    assert c.history[-1] == {"role": "assistant", "content": " ".join(out)}


def test_interrupted_stream_keeps_only_spoken_part(monkeypatch):
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: _Resp(["Bir. ", "İki. ", "Üç."]))
    c = llm.Chat("m")
    g = c.stream("say")
    assert next(g) == "Bir."
    g.close()                                   # kullanıcı Esc ile susturdu
    assert c.history[-1]["content"] == "Bir."


def test_clean_removes_emoji_and_markup():
    assert clean("**Tamam** patron! 😊\n- madde") == "Tamam patron! madde"


def test_number_not_split_across_chunks(monkeypatch):
    """Akış "86." ile bitip "092.168" ile sürünce sayı bölünmemeli."""
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: _Resp(["Nüfus 86.", "092.168 kişi.", " Bu kadar."]))
    out = list(llm.Chat("m").stream("kaç"))
    assert out == ["Nüfus 86.092.168 kişi.", "Bu kadar."]
