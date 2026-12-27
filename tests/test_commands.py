"""Komut yönlendirici: test cümlelerinden örnekler (STT çıktısı gibi noktalama/büyük harf içerir)."""
import pytest

from commands import route

CASES = [
    ("Bilgisayar neden yavaş?", "diag_slow", {}),
    ("Bilgisayar yavaşladı.", "diag_slow", {}),
    ("Neden kasıyor?", "diag_slow", {}),
    ("Mikrofon çalışmıyor.", "diag_mic", {}),
    ("Mikrofonum neden çalışmıyor?", "diag_mic", {}),
    ("Mikrofonu kapat.", "unsupported", {"what": "mikrofon ayarı"}),
    ("İnternet ağır.", "diag_network", {}),
    ("İnternet neden yavaş?", "diag_network", {}),
    ("İnternet çalışmıyor.", "diag_network", {}),
    ("İnternet var mı?", "internet", {}),
    ("Hey Mira çalışmadı.", "diag_wake", {}),
    ("Neden uyanmadın?", "diag_wake", {}),
    ("Uyandırma neden çalışmıyor?", "diag_wake", {}),
    ("Güncellemeleri kontrol et.", "updates_check", {}),
    ("Güncelleme var mı?", "updates_check", {}),
    ("Hangi uygulamaların güncellemesi var?", "updates_check", {}),
    ("Hangi uygulamalar kurulu?", "apps_installed", {}),
    ("Chrome kurulu mu?", "apps_installed", {"name": "chrome", "version": False}),
    ("VS Code hangi sürüm?", "apps_installed", {"name": "vs code", "version": True}),
    ("Windows güncellemesi var mı?", "win_updates", {}),
    ("Windows güncel mi?", "win_updates", {}),
    ("Ekran kartı sürücüm güncel mi?", "gpu_driver", {}),
    ("Sürücü sürümü ne?", "gpu_driver", {}),
    ("Bluetooth sürücüsünü düzelt", "device_problem", {"name": "Bluetooth"}),
    ("Bluetooth neden çalışmıyor?", "device_problem", {"name": "Bluetooth"}),
    ("Realtek aygıtında sorun var mı?", "device_problem", {"name": "realtek"}),
    ("BIOS güncellemesi var mı?", "bios_info", {}),
    ("BIOS sürümü ne?", "bios_info", {}),
    ("Bluetooth aç", "radio", {"kind": "Bluetooth", "on": True}),
    ("Bluetooth kapat", "radio", {"kind": "Bluetooth", "on": False}),
    ("Sesi yüzde otuz yap.", "volume_set", {"pct": 30}),
    ("Sesi yüzde yetmiş beş yap.", "volume_set", {"pct": 75}),
    ("Sesi %45 yap", "volume_set", {"pct": 45}),
    ("Sesi yarıya indir.", "volume_set", {"pct": 50}),
    ("Sesi yüzde on azalt.", "volume_change", {"delta": -10}),
    ("Müziğin sesini biraz kıs.", "volume_change", {"delta": -10}),
    ("Sesi biraz artır.", "volume_change", {"delta": 10}),
    ("Sesi kapat.", "mute", {}),
    ("Hoparlörü sustur.", "mute", {}),
    ("Sesi aç.", "unmute", {}),
    ("Ses kaç?", "volume_get", {}),
    ("Not Defteri'ni aç.", "app_open", {"name": "not defteri"}),
    ("Chrome'u aç.", "app_open", {"name": "chrome"}),
    ("Hesap Makinesi'ni aç.", "app_open", {"name": "hesap makinesi"}),
    ("Görev Yöneticisi'ni aç.", "app_open", {"name": "görev yöneticisi"}),
    ("Excel'i aç.", "app_open", {"name": "excel"}),
    ("Spotify'ı çalıştır.", "app_open", {"name": "spotify"}),
    ("Chrome'u kapat.", "app_close", {"name": "chrome"}),
    ("İşlemci kullanımı ne kadar?", "cpu", {}),
    ("Bellek kullanımı kaç gigabayt?", "memory", {}),
    ("En çok bellek kullanan program hangisi?", "top_memory", {}),
    ("Pil yüzde kaç?", "battery", {}),
    ("Bilgisayar şarjda mı?", "battery", {}),
    ("Disk alanı ne kadar kaldı?", "disk", {}),
    ("Saat kaç?", "time", {}),
    ("Bugün günlerden ne?", "date", {}),
    ("Masaüstünü göster.", "show_desktop", {}),
    ("Müziği duraklat.", "media_pause", {}),
    ("Videoyu duraklat.", "media_pause", {}),
    ("Müziği devam ettir.", "media_resume", {}),
    ("Sonraki şarkıya geç.", "media_next", {}),
    ("Önceki şarkı.", "media_prev", {}),
    ("Ne çalıyor?", "media_what", {}),
    ("Barış Manço çal.", "music_play", {"query": "barış manço"}),
    ("Sezen Aksu'dan bir şarkı çal.", "music_play", {"query": "sezen aksu"}),
    ("Bir şarkı aç.", "music_suggest", {"mood": ""}),
    ("Sakin bir müzik aç.", "music_suggest", {"mood": "sakin"}),
    ("YT Music'i aç.", "music_app", {}),
    ("Bu şarkıyı beğendim.", "music_like", {}),
    ("Bunu bir daha açma.", "music_dislike", {}),
    ("Hüzünlü bir şarkı aç.", "music_suggest", {"mood": "hüzünlü"}),
    ("Bunu çok sevdim.", "music_like", {}),
    ("Bu şarkıyı hiç beğenmedim.", "music_dislike", {}),
    ("Bu fikri beğendim.", "chat", None),
    ("Bu güzel bir fikir.", "chat", None),
    ("Dur.", "stop", {}),
    ("Bekle.", "stop", {}),
    ("Vazgeç.", "stop", {}),
    ("Çekilebilirsin.", "withdraw", {}),
    ("Arka planda bekle.", "withdraw", {}),
    ("Tamam sağ ol.", "withdraw", {}),
    ("Sonra konuşuruz.", "withdraw", {}),
    ("Mira, kendini kapat.", "quit", {}),
    ("Kuantum bilgisayar nedir?", "chat", None),
    ("Bana kısa bir fıkra anlat.", "fun", {"kind": "joke"}),
    ("Mira, beni duyuyor musun?", "chat", None),
    ("Teşekkür ederim.", "withdraw", {}),
]


@pytest.mark.parametrize("text,name,args", CASES)
def test_route(text, name, args):
    it = route(text)
    assert it.name == name, f"{text!r} → {it}"
    if args is not None:
        assert it.args == args, f"{text!r} → {it.args}"


@pytest.mark.parametrize("spoken,app", [("not defterini", "not defteri"), ("chromeu", "chrome"),
                                        ("hesap makinesini", "hesap makinesi"), ("görev yöneticisini", "görev yöneticisi"),
                                        ("krom", "chrome"), ("paint", "paint")])
def test_app_resolve_known(spoken, app):
    from tools.apps import resolve
    assert resolve(spoken)[0] == app


@pytest.mark.parametrize("spoken", ["cloud", "Cloud'u", "klod"])
def test_misheard_claude_goes_to_claude(spoken):
    from tools.apps import ALIASES, _variants
    assert any(ALIASES.get(v) == "claude" for v in _variants(spoken))


@pytest.mark.parametrize("text,n", [("sesi yüzde otuz yap", 30), ("yüzde yetmiş beşe", 75), ("%45", 45),
                                    ("sesi yüz yap", 100), ("biraz kıs", None), ("yüzde on azalt", 10),
                                    ("kırktan fazla", 40), ("iki yüz elli", 250)])
def test_find_number(text, n):
    from textutil import find_number
    assert find_number(text) == n


@pytest.mark.parametrize("text,args", [
    ("Dünkü PDF dosyalarını bul", {"kind": "pdf", "days": 2, "words": ""}),
    ("Rapor dosyasını bul", {"kind": "", "words": "rapor"}),
    ("İçinde fatura geçen belgeleri bul", {"words": "fatura", "content": True}),
    ("Son indirdiğim dosyayı aç", {"open": True, "folder": "Downloads", "newest": True}),
    ("Masaüstündeki ekran görüntülerini göster", {"kind": "ekran görüntü", "folder": "Desktop"}),
])
def test_file_find(text, args):
    it = route(text)
    assert it.name == "file_find" and args.items() <= it.args.items()


@pytest.mark.parametrize("text", ["Word'ü aç", "Chrome'u aç", "masaüstünü göster", "bana bir şarkı bul"])
def test_not_file_find(text):
    assert route(text).name != "file_find"


@pytest.mark.parametrize("text,name,args", [
    ("Chrome'u sola al", "window_place", {"where": "left"}),
    ("Bu pencereyi sağa yasla", "window_place", {"where": "right", "name": ""}),
    ("Sunumu sağ ekrana al", "window_place", {"where": "monitor", "screen": "sağ"}),
    ("Notları laptop ekranına al", "window_place", {"where": "monitor", "screen": "ana"}),
    ("Kaybolan pencereleri bul", "window_rescue", {}),
    ("Çalışma düzenimi kaydet", "layout_save", {"name": "çalışma"}),
    ("Oyun düzenini aç", "layout_load", {"name": "oyun"}),
])
def test_window_layout(text, name, args):
    it = route(text)
    assert it.name == name and args.items() <= it.args.items()


@pytest.mark.parametrize("text,name", [("Diski ne doldurdu?", "disk_overview"), ("En az 20 GB yer aç", "disk_plan"),
                                       ("Diski temizle", "disk_plan"), ("Disk durumu", "disk")])
def test_disk_routes(text, name):
    assert route(text).name == name


@pytest.mark.parametrize("text,name", [("Ekranda ne yazıyor?", "screen_read"), ("Ekranı oku", "screen_read"),
                                       ("Bu sayfayı özetle", "screen_ask"), ("Ekrandaki hata ne?", "screen_ask"),
                                       ("Ekran görüntüsü al", "screenshot")])
def test_screen_routes(text, name):
    assert route(text).name == name


def test_open_by_file_type():
    from commands import route
    assert route("PDF okuyucuyu aç").args == {"kind": "pdf"}
    assert route("Resimleri açan programı aç").name == "app_for_type"
    assert route("Word programını aç").name == "app_open"


def test_music_blocks(tmp_path, monkeypatch):
    from commands import route
    from tools import music
    assert route("Bu sanatçıyı bir daha açma").args == {"kind": "artist", "value": ""}
    assert route("Arabesk türünü bir daha açma").args == {"kind": "word", "value": "arabesk"}
    assert route("Bu türü açma").args == {"kind": "word", "value": ""}
    monkeypatch.setattr(music, "BLOCKS", tmp_path / "engel.json")
    assert music.block("word", "arabesk").ok
    assert music._blocked("Arabesk Klasikleri", "X") and not music._blocked("Pop", "Y")
