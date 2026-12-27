"""Konuşma izi: 'son konuşmamıza bak' ne duyulduğunu, düzeltmeyi, kararı ve cevabı söyler; gizli söz yazılmaz."""
import json

import assistant as asst
from commands import route
from dialog import Trace


def test_routes():
    for s in ("Son konuşmamıza bak", "Mira son konuşmayı incele", "az önce ne duydun", "neden öyle cevap verdin"):
        assert route(s).name == "dialog_review", s


def test_explain_shows_stages(tmp_path):
    tr = Trace(tmp_path / "iz.jsonl")
    tr.add(raw="Ajan bu", snapped="Ajan bu", final="ajan modu", source="komut", intent="agent_enter", args={},
           spoken="Ajan moduna geçtim.", ok=True)
    say, detail = tr.explain()
    assert "sorun görmedim" in say and "ajan modu" in say
    assert "Ajan bu → ajan modu" in detail
    assert Trace(tmp_path / "iz.jsonl").rows[-1]["son"] == "ajan modu"          # yeniden açılınca da var


def test_secret_is_not_written(tmp_path):
    tr = Trace(tmp_path / "iz.jsonl")
    tr.add(raw="şifrem elma123", snapped="şifrem elma123", final="şifrem elma123", source="whisper", intent="chat",
           args={}, spoken="Tamam.", ok=True)
    assert "elma123" not in (tmp_path / "iz.jsonl").read_text("utf-8")


def test_assistant_answers_from_trace(tmp_path):
    a = asst.Assistant(None, lambda s: " ".join(s), "patron", log=lambda *_: None)
    a.trace = Trace(tmp_path / "iz.jsonl")
    a.trace.add(raw="Sesi kızım açtı", snapped="Sesi kızım açtı", final="Sesi kızım açtı", source="whisper",
                intent="chat", args={}, spoken="Kızınız iyi yapmış.", ok=True)
    r = a.handle("Son konuşmamıza bak")
    assert r.intent == "dialog_review" and "sohbet olarak anladım" in r.spoken and "sorun görmedim" in r.spoken
    assert len(a.trace.rows) == 1                                                # inceleme kendini izlemez
    json.loads((tmp_path / "iz.jsonl").read_text("utf-8").splitlines()[0])


def test_review_names_real_problems(tmp_path):
    """2026-12-11 gerçek testindeki konuşma: Mira'nın kendi hatalarını sade dille söylemesi gerekir."""
    tr = Trace(tmp_path / "iz.jsonl")
    def add(said, intent, answer, ok=True):
        tr.add(raw=said, snapped=said, final=said, source="whisper", intent=intent, args={}, spoken=answer, ok=ok)
    add("Saat kaç?", "time", "Saat 19.07.")
    add("Chrome'u aç, yok etkiyi aç.", "app_open", "etkiyi adında bir uygulama bulamadım.", ok=False)
    add("Vazgeçtim. Yok elli dakika. Tek hatırlatma kalsın.", "timers_cancel", "İptal ettim.")
    add("Ekranda bir hata var. Bu hata ne?", "çoklu", "Fareyi hata penceresine götürdüm ama neydi?")
    add("Son sunumu bu ve pdf kopyasını hazırla.", "chat", "Son sunumunuzu ve PDF kopyasını hazırlayacağım.")
    say, detail = tr.explain()
    assert "4 sorun" in say and "iş olmadı" in say and "iptal ettim" in say and "ekrana bakmam gerekirdi" in say
    assert "agent" not in say and "çoklu" not in say and "SORUN: hiçbir iş yapmadığım" in detail
