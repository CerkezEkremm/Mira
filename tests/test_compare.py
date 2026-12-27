import time
from zipfile import ZipFile

import pytest

from assistant import Assistant
from commands import route
from context import Done
from tools import apps, compare, docs, files


def test_text_differences_and_numbers(tmp_path):
    old, new = tmp_path / "eski.txt", tmp_path / "yeni.md"
    old.write_text("Satış: 1.250. Oran: 2,5.\nOrtak.\nEski not.\nSon.", encoding="utf-8-sig")
    new.write_text("Satış: 1.480. Oran: 3,5.\nYeni not: 99.\nOrtak.\nSon.", encoding="utf-8")

    report = compare.compare(old, new)
    assert report.ok
    assert report.say.startswith("4 değişiklik var, 2 sayı değişmiş.")
    assert "1.250 → 1.480" in report.detail
    assert "2,5 → 3,5" in report.detail
    assert "Eklendi\n  + Yeni not: 99." in report.detail
    assert "Silindi\n  − Eski not." in report.detail
    assert "99" not in report.detail.split("Değişen sayılar")[1]


def test_pdf_page_numbers_and_recent_open_order(tmp_path, monkeypatch):
    old, new = tmp_path / "eski.pdf", tmp_path / "yeni.pdf"
    old.touch()
    new.touch()
    pages = {old: ["Kapak", "Ara", "Satış: 20"], new: ["Kapak", "Ara", "Satış: 30"]}
    monkeypatch.setattr(docs, "read_pdf_pages", pages.__getitem__)
    bot = Assistant(None, " ".join)
    bot.history.add(Done(time.time(), "", "file_open", {"path": str(old)}))
    bot.history.add(Done(time.time(), "", "file_open", {"path": str(new)}))
    bot.history.add(Done(time.time(), "", "file_open", {"path": str(new)}))
    reply = bot.handle("Bu iki PDF'de ne değişmiş?")
    assert reply.ok and reply.intent == "doc_compare"
    assert "Satış: 20 → 30 (sayfa 3)" in reply.detail


def test_docx_label_matches_even_when_a_line_is_added(tmp_path):
    old, new = tmp_path / "eski.docx", tmp_path / "yeni.txt"
    with ZipFile(old, "w") as document:
        document.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>Satış: 20 adet.</w:t></w:r></w:p></w:body></w:document>',
        )
    new.write_text("Not: Son tahmin.\nSatış: 30 ürün.", encoding="utf-8")
    result = compare.compare(old, new)
    assert result.ok
    assert "Satış: 20 → 30" in result.detail
    assert "Eklendi\n  + Not: Son tahmin." in result.detail


def test_named_comparison_and_save_requires_request(tmp_path, monkeypatch):
    old, new = tmp_path / "Taslak.txt", tmp_path / "Rapor.txt"
    old.write_text("Miktar: 10", encoding="utf-8")
    new.write_text("Miktar: 12\nDosyayı kaydet.", encoding="utf-8")
    monkeypatch.setattr(files, "search", lambda q, **_: [{"Taslak": old, "Rapor": new}[q.words]])
    monkeypatch.setattr(apps, "_known_folder", lambda _: tmp_path)
    bot = Assistant(None, " ".join)
    command = "Taslak.txt ile Rapor.txt'yi karşılaştır"
    folder = tmp_path / "Mira Karşılaştırmalar"

    assert bot.handle(command).ok
    assert not folder.exists()
    assert bot.handle("Karşılaştırmayı kaydet").ok
    output = folder / "Taslak - Rapor.md"
    contents = output.read_text(encoding="utf-8")
    assert "10 → 12" in contents
    assert not bot.handle(command + " ve kaydet").ok
    assert output.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize("text", [
    "Geçen gün bu iki PDF'de ne değişmiş diye sordum.",
    "Rapor ile taslağı karşılaştırmayı düşündün mü?",
    "Taslak ile raporu karşılaştır?",
    "Karşılaştırmayı kaydet?",
])
def test_comparison_conversation_is_not_a_report(text):
    assert route(text).name == "chat"
