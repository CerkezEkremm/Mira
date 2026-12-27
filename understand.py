"""Kalıba uymayan söz: sohbet modeli onu Mira'nın bildiği bir komut cümlesine çevirir, çeviri yine route()'tan geçer.

"Kapatabilirsin bile" → "müziği kapat", "18.5 Alankur" → "saat 18.30'a alarm kur". Model yalnız aşağıdaki örneklerin
kalıbında cümle kurabilir; sonuç geri alınamayan bir işe (kapatma, silme, güç, kurma/kaldırma) gidiyorsa yok sayılır.
"""
from __future__ import annotations

import re

from commands import Intent, route
from textutil import fold, tr_lower

EXAMPLES = [
    "sesi aç", "sesi kıs", "sesi yüzde 40 yap", "sesi kapat", "ses kaç",
    "müziği durdur", "müziği kapat", "müziği devam ettir", "sonraki şarkı", "önceki şarkı", "ne çalıyor",
    "Tarkan çal", "bir müzik aç", "sakin bir şarkı aç", "az önceki şarkıyı aç", "YouTube Music'i aç",
    "Chrome'u aç", "İndirilenler klasörünü aç", "pencereyi büyüt", "pencereyi küçült", "masaüstünü göster",
    "parlaklığı artır", "parlaklığı azalt", "parlaklığı yüzde 50 yap", "gece ışığını aç", "rahatsız etmeyi aç",
    "10 dakikalık zamanlayıcı kur", "saat 7'de alarm kur", "yarın sabah 8'de alarm kur",
    "yarın saat 9'da ilacımı içmeyi hatırlat", "alarmları listele",
    "saat kaç", "bugün günlerden ne", "hava nasıl", "pil durumu", "işlemci kullanımı", "ekran kartı durumu",
    "disk durumu", "internet çalışıyor mu", "bilgisayar ne zamandır açık", "en çok bellek kullanan ne",
    "kara delikleri araştır", "haberleri oku", "15 çarpı 23 kaç", "5 mil kaç kilometre", "yılbaşına kaç gün var", "zar at", "ekranda ne yazıyor", "ekran görüntüsü al", "çekilebilirsin", "dur",
]

SAFE = {
    "unmute", "mute", "volume_change", "volume_set", "volume_get",
    "media_pause", "media_resume", "media_next", "media_prev", "media_what", "media_volume",
    "music_play", "music_suggest", "music_previous", "music_app",
    "app_open", "folder_open", "window", "window_place", "show_desktop",
    "brightness_change", "brightness_set", "brightness_get", "night_light", "dnd",
    "timer_set", "alarm_set", "reminder_set", "timers_list",
    "time", "date", "weather", "battery", "cpu", "gpu", "disk", "internet", "net_status", "uptime", "top_memory",
    "research", "news", "briefing", "stopwatch", "recycle_bin", "fun", "calc", "convert", "countdown", "chance", "screen_read", "screenshot", "withdraw", "stop",
}

# komut sözcüğü ya da rica kalıbı geçmiyorsa ("Nasılsın", "Mesela") modele hiç sorulmaz: sohbet gecikmesin
_HINT = re.compile(
    r"(aç|kapa|kıs|yükselt|artır|azalt|çal|durdur|dur\b|devam|geç|sustur|kur\b|kur[ua]|alarm|hatırlat|zamanlayıcı|"
    r"göster|büyüt|küçült|başlat|bul|ara\b|araştır|söyle|oku|ses\w*|müzik|şarkı|parlaklık|ekran|pencere|klasör|"
    r"saat|hava|pil|internet|disk|çekil|tekrar|dinle|uyandır|sessiz|yalnız|parlak|"
    r"\w+(?:abilir|ebilir) ?mi(?:sin|siniz)|\w+(?:ır|ir|ur|ür|ar|er) ?mı"
    r"(?:sın|sin|sınız|siniz))")

RULE = ("Sen bir sesli asistanın komut çözücüsüsün. Kullanıcının sözü bir bilgisayar komutuysa onu aşağıdaki örneklerden "
        "birinin kalıbında, kısa bir Türkçe komut cümlesine çevir: ad, sayı ve saat gibi bilgileri sözden al, uydurma. "
        "Ses tanıma sözcükleri yanlış yazmış olabilir (\"Alankur\" = \"alarm kur\", \"18.5\" = \"18.30\"). "
        "Söz sohbet, soru, duygu ya da başkasına söylenmiş bir laf gibiyse komut alanına yalnız SOHBET yaz. "
        "Emin değilsen SOHBET yaz.\nÖrnekler: " + " | ".join(EXAMPLES))


_TO_MIRA = re.compile(
    r"\bmira\b|\?|\b(sen|sana|seni|senin|sende|senden|siz|size|sizi|sizin|bana|beni|benim için)\b|"
    r"\w+(?:sın|sin|sun|sün|sınız|siniz|sunuz|sünüz)\b|"
    r"\b(naber|merhaba|selam|günaydın|iyi geceler|iyi akşamlar|teşekkür\w*|sağ ?ol\w*|eyvallah|nasılsın\w*)\b|"
    r"\b(anlat|söyle|öner|açıkla|yaz|bul|hesapla|çevir|tut)\w*")

_CLAIM = re.compile(r"\b(kapattım|açtım|kurdum|ayarladım|başlattım|durdurdum|kıstım|yükselttim|sildim|"
                    r"kaydettim|gönderdim|indirdim|yükledim|değiştirdim|hazırladım|kapatıyorum|açıyorum)\b")


def addressed(text: str) -> bool:
    """Takip dinlemesinde duyulan söz Mira'ya mı? ("Mesela", "Windows 11 Pro olanı." başkasına söylenmiş sayılır)"""
    return bool(_TO_MIRA.search(tr_lower(text)))


def no_false_claims(sentences):
    """Sohbet modeli yapmadığı işi yaptım demesin ("Tamam, kapattım patron"): o cümleler söylenmez."""
    for s in sentences:
        if not _CLAIM.search(fold(s)):
            yield s


def candidate(text: str) -> bool:
    t = fold(text)
    return 0 < len(t.split()) <= 12 and bool(_HINT.search(t))


def to_command(chat, text: str) -> tuple[Intent | None, str]:
    """(güvenli niyet ya da None, modelin yazdığı komut)."""
    try:
        said = str(chat.ask_json(text, RULE, ("komut",)).get("komut", "")).strip(" .!\"'")
    except Exception:
        return None, ""
    if not said or fold(said) in ("sohbet", "yok", "bilmiyorum"):
        return None, said
    it = route(said)
    return (it if it.name in SAFE else None), said
