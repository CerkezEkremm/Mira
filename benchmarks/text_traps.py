"""Metin tuzakları: doğru duyulmuş bir cümleyi düzeltme ya da yönlendirici bozuyor mu? (ses yok, Whisper yok)

Her satır: söylenen cümle → beklenen niyet (ve önemli bilgi). Düzeltme (snap) sonrası niyet beklenenden farklıysa hata.
Özellikle: olumsuzluk ("açma"), sayılar ("on beş" / "elli"), komuta benzeyen gündelik cümleler.

  python benchmarks/text_traps.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from audio.listen import snap  # noqa: E402
from commands import route  # noqa: E402

# (cümle, beklenen niyet, beklenen bilgi alt kümesi)
CASES = [
    # olumsuzluk: komut yapılmamalı
    ("Chrome'u açma", "!app_open", {}),
    ("Spotify'ı kapatma", "!app_close", {}),
    ("sesi kısma", "!volume_change", {}),
    ("müziği durdurma", "!media_pause", {}),
    ("bilgisayarı kapatma", "!power", {}),
    # sayılar
    ("on beş dakikalık zamanlayıcı kur", "timer_set", {"seconds": 900}),
    ("elli dakikalık zamanlayıcı kur", "timer_set", {"seconds": 3000}),
    ("15 dakikalık zamanlayıcı kur", "timer_set", {"seconds": 900}),
    ("sesi yüzde on beş yap", "volume_set", {"pct": 15}),
    ("sesi yüzde elli yap", "volume_set", {"pct": 50}),
    ("sesi yüzde 40 yap", "volume_set", {"pct": 40}),
    # benzer sesli gündelik cümleler: komuta çevrilmemeli
    ("sesi kızım açtı", "chat", {}),
    ("kızım sesi açtı", "chat", {}),
    ("ajan bu", "chat", {}),
    ("saat kaçta geliyorsun", "chat", {}),
    ("pencereyi kim açtı", "chat", {}),
    ("bugün çok yoruldum", "chat", {}),
    ("annem not defterini aldı", "chat", {}),
    ("şarkı söylemeyi severim", "chat", {}),
    ("dün akşam müzik dinledim", "chat", {}),
    ("bilgisayar kapandı", "!power", {}),
    ("bu sanatçıyı açma", "music_block", {}),
    ("oyunları güncelleme", "update_exclude", {}),
    ("Müziği sen mi kapattın?", "chat", {}),
    ("Bilgisayarı kapatırsam indirme yarıda kalır mı?", "chat", {}),
    ("Chrome'u açınca ne oluyor", "chat", {}),
    ("Mira çalışıyor", "chat", {}),
    # doğru komutlar korunmalı
    ("sesi açar mısın", "unmute", {}),
    ("müziği biraz kıs", "media_volume", {}),
    ("ajan moduna geç", "agent_enter", {}),
    ("sesi kıs", "volume_change", {}),
    ("Chrome'u aç", "app_open", {"name": "chrome"}),
    ("Chrome'u kapat", "app_close", {"name": "chrome"}),
    ("bilgisayarı yeniden başlat", "power", {"action": "restart"}),
]


def check(text: str, want: str, args: dict) -> tuple[bool, str]:
    fixed = snap(text)
    it = route(fixed)
    if want.startswith("!"):
        ok = it.name != want[1:]
    elif want == "chat":
        ok = it.name in ("chat", "research")
    else:
        ok = it.name == want and all(it.args.get(k) == v for k, v in args.items())
    return ok, f"{text!r} → düzeltme {fixed!r} → {it.name} {it.args}"


def main() -> int:
    bad = 0
    for text, want, args in CASES:
        ok, line = check(text, want, args)
        bad += not ok
        print(("   " if ok else "✗  ") + line + ("" if ok else f"   (beklenen {want} {args})"))
    print(f"\n{len(CASES) - bad}/{len(CASES)} doğru")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
