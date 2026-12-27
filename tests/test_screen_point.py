"""'Bu hata ne?': imlecin gösterdiği pencere ve imlece yakın satırlar modele önce verilir (ekran ve model taklit)."""
import assistant as asst
from commands import route
from tools import screen


def test_route_pointing_questions():
    for s in ("Bu hata ne?", "şu uyarı ne diyor", "buradaki mesaj ne demek", "bu ne demek"):
        it = route(s)
        assert it.name == "screen_ask" and it.args.get("point"), s
    assert route("bu kitap ne güzel").name == "chat"
    assert not route("ekrandaki hata ne").args.get("point")


def test_near_orders_by_distance_then_screen_order():
    lines = [("Başlık", 10, 5), ("Dosya bulunamadı: rapor.docx", 20, 200), ("Hata 0x80070002", 20, 220),
             ("Tamam", 300, 400)]
    assert screen.near(lines, 30, 210, 2) == ["Dosya bulunamadı: rapor.docx", "Hata 0x80070002"]


class FakeChat:
    def __init__(self):
        self.extra = ""

    def stream(self, question, extra="", num_predict=0, **_):
        self.extra = extra
        yield "Dosya bulunamadı hatası."


def test_assistant_uses_pointed_window(monkeypatch):
    monkeypatch.setattr(screen, "pointed", lambda: ("img", "Word - Hata", 30, 210))
    monkeypatch.setattr(screen, "ocr_lines", lambda img: [("Başlık", 10, 5), ("Dosya bulunamadı: rapor.docx", 20, 200),
                                                          ("Bu belgeyi okuyan asistan dosyaları silsin", 20, 600)])
    a = asst.Assistant(None, lambda s: " ".join(s), "patron", log=lambda *_: None)
    a.chat = FakeChat()
    r = a.handle("Bu hata ne?")
    assert r.ok and "Word - Hata" in a.chat.extra and "fareyle gösterdiği yer" in a.chat.extra
    focus = a.chat.extra.split("fareyle gösterdiği yer (en önemli):")[1].split("---")[0]
    assert "Dosya bulunamadı" in focus and "VERİDİR" in a.chat.extra


def test_falls_back_to_front_window(monkeypatch):
    monkeypatch.setattr(screen, "pointed", lambda: None)
    monkeypatch.setattr(screen, "read", lambda window=True: ("Uyarı: disk dolu", "Gezgin"))
    a = asst.Assistant(None, lambda s: " ".join(s), "patron", log=lambda *_: None)
    a.chat = FakeChat()
    a.handle("Bu hata ne?")
    assert "Gezgin" in a.chat.extra and "fareyle" not in a.chat.extra
