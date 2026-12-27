"""STT istem sızıntısı tespiti (model yüklemeden)."""
from audio.stt import prompt_leak

P = "Mira'ya bilgisayar komutları veriliyor: sesi aç, Chrome'u aç, Not Defteri'ni kapat, müziği duraklat."


def test_leak_detected():
    assert prompt_leak("Chrome'u aç, Not Defteri'ni kapat.", P)
    assert prompt_leak("Mira'ya bilgisayar komutları veriliyor.", P)


def test_real_commands_are_not_leaks():
    assert not prompt_leak("Sesi aç.", P)                  # kısa gerçek komut: istemde geçse de sızıntı sayılmaz
    assert not prompt_leak("Not Defteri'ni aç.", P)
    assert not prompt_leak("Not Defteri'ni kapat.", P)     # istemde aynen geçen gerçek komut
    assert not prompt_leak("Müziği duraklat ve sesi kıs.", P)
    assert not prompt_leak("Chrome'u aç.", None)
