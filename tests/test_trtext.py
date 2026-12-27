import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from trtext import edit_distance, normalize, sayi_yazi  # noqa: E402


def test_numbers():
    assert sayi_yazi(30) == ["otuz"]
    assert sayi_yazi(125) == ["yüz", "yirmi", "beş"]
    assert sayi_yazi(1975) == ["bin", "dokuz", "yüz", "yetmiş", "beş"]
    assert sayi_yazi(2000) == ["iki", "bin"]


def test_equivalent_forms():
    assert normalize("Sesi %30 yap.") == normalize("sesi yüzde otuz yap")
    assert normalize("Sesi %50'ye çıkar") == normalize("Sesi yüzde elliye çıkar.")
    assert normalize("Not Defteri'ni Kapat.") == normalize("Not Defterini kapat")
    assert normalize("İŞLEMCI") == ["işlemcı"]          # Türkçe İ/I
    assert normalize("Wi-Fi'yi kapat") == ["wifiyi", "kapat"]
    assert normalize("Saat 7'de") == ["saat", "yedide"]


def test_wer():
    assert edit_distance(normalize("Müziğin sesini biraz kıs."), normalize("Müziğin sesini biraz kısıt.")) == 1
