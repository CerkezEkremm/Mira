"""Konu anlatımı: yönlendirme ve Vikipedi metninin sesli okunacak hâle gelmesi."""
import pytest

from commands import route
from tools import web


@pytest.mark.parametrize("text,topic,long", [
    ("Bana uzay hakkında uzun bir şey anlat.", "uzay", True),
    ("Uzay hakkında uzun bir şey anlat.", "uzay", True),
    ("Kara delikler hakkında bilgi ver", "kara delikler", False),
    ("Osmanlı tarihi ile ilgili bir şeyler anlatır mısın?", "osmanlı tarihi", False),
])
def test_routes_topic(text, topic, long):
    it = route(text)
    assert it.name == "narrate" and it.args["topic"] == topic and it.args["long"] is long


@pytest.mark.parametrize("text", [
    "Kendin hakkında bir şey anlat", "Bu belge hakkında bilgi ver", "Bilgisayarım hakkında bilgi ver",
    "Bana bir fıkra anlat", "Arabam ve eşim hakkında bir şey anlat",
])
def test_personal_requests_are_not_sent_out(text):
    assert route(text).name != "narrate"


def test_spoken_sentences():
    text = ("Uzay (Arapça: feza (eski)), geniş bir boşluktur. Osman Gazi 13. yüzyılda yaşadı.\n"
            "== Etimoloji ==\nKelime Türkçedir.\n== Tarihçe ==\nListe girişi:\nİkinci bölüm başlar. Dördüncü cümle.")
    assert web.spoken_sentences(text, 3) == [
        "Uzay, geniş bir boşluktur.", "Osman Gazi 13. yüzyılda yaşadı.", "İkinci bölüm başlar."]
