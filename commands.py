"""Kural tabanlı komut yönlendirici: metin → Intent → doğrulamalı araç. Eşleşmezse sohbet (LLM).

Komutlar LLM'e gitmez: anında karar, gecikme yok.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from textutil import find_number, fold, sayi_yazi, tr_lower
from tools import Result


# ---------- temel tanımlar ve kalıplar ----------
@dataclass
class Intent:
    name: str
    args: dict = field(default_factory=dict)


def _has(t: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", t) for w in words)


# geri çekilme: "çekilebilirsin", "arka planda bekle", "sonra konuşuruz", "tamam sağ ol"…
_WITHDRAW = re.compile(r"\bçekil|\b(?:beklemeye|bekemeye) dön\b|arka ?plan(?!\w* (?:iş\w*|ne yapıyorsun|ne var|neler))|sonra konuş|şimdilik bu kadar|^(tamam )?(sağ ?ol|teşekkür|eyvallah)|"
                       r"görüşürüz|işim (yok|bitti)|gidebilirsin|kaybol")
# "Başka isteğiniz var mı?" sorusuna kısa olumsuz cevap: arka plana dön (yalnız cümlenin tamamıysa)
_NOTHING_MORE = re.compile(r"(yok|hayır|başka yok|o kadar|bu kadar|gerek yok|(yok|hayır) (teşekkür(ler| ederim)|sağ ?ol))")
_STOP = re.compile(r"^(dur|sus|bekle|vazgeç|iptal|boş ?ver|tamam dur)\b|"
                   r"^(bir (dakika|saniye)|(dur|bekle) bir( dakika| saniye)?)( (dur|bekle|sus))?$")  # "bir dakika" (yalnız)
_APP_VERB = r"(aç|başlat|çalıştır)"
_NOT_APP = ("ses", "müzik", "şarkı", "gece ışığ", "bluetooth", "wi ?fi", "wifi", "uçak mod", "rahatsız etme",
            "parlaklı", "mikrofon", "hoparlör", "bilgisayar", "oturum", "kronometre", "zamanlayıcı", "alarm",
            "pencere", "klasör")
# onaysız yapılmayan sistem komutları (★ onay akışı gelene kadar reddedilir)
_DANGEROUS = re.compile(r"geri dönüşüm kutusunu boşalt")          # kalıcı silme: yapılmaz
# güç işlemleri: assistant önce onay alır
_POWER = [(re.compile(r"yeniden başlat"), "restart"),
          (re.compile(r"(bilgisayar\w*|pc\w*|sistem\w*) (uyku|uyut)|uyku mod"), "sleep"),
          (re.compile(r"oturum\w* kapat|oturumdan çık"), "logoff"),
          (re.compile(r"(bilgisayar\w*|\bpc( ?y?i)?|sistem\w*) kapat|bilgisayarı kapa\b"), "shutdown")]
# henüz desteklenmeyen cihaz işleri: LLM'e gitmesin ("kapattım" diye uydurmasın), dürüstçe söylensin
_UNSUPPORTED = [
    (r"mikrofon", "mikrofon ayarı"), (r"geri al", "geri alma"), (r"borsa", "borsa bilgisi"),
]
# internet: "araştır" komut sözcüğü; "Google'da/internette ara"; haberler
_RESEARCH = re.compile(r"\baraştır\w*|\b(google\w*|(?:internet|web)['’]? ?(?:te|ten|de|den|e))\b.*\b(ara|bak)\w*|"
                       r"\bgoogle ?la\w*|"
                       r"\bhaber(ler)?\b")
_NARRATE = re.compile(r"(?:mira )?(?:bana |bize )?(?:biraz )?(?P<topic>.+?) (?:hakkında|ile ilgili) (?:bana )?"
                      r"(?P<how>(?:(?:biraz|daha|uzun|uzunca|kısa|kısaca|ayrıntılı|detaylı|bir|bir şey|bir şeyler|şeyler|"
                      r"bilgi) )*)(?:anlat|ver)(?:ır mısın|ir misin|ır mısınız|ir misiniz|sana)?")
_NOT_TOPIC = re.compile(r"\b(sen|seni|kendi\w*|ben|beni|benim|bizim|bu|şu|o|bunun|şunun|onun|mira|ekran\w*|bilgisayar\w*|"
                        r"bugün\w*|dün\w*|yarın\w*|haber\w*|gündem\w*|son|fıkra|masal|hikaye|belge\w*|dosya\w*|"
                        r"toplantı\w*|not\w*|annem|babam|(?!bilim|iklim|eğitim|evrim|devrim)\w+(?:ım|im|um|üm))\b")
_RESEARCH_FILLER = re.compile(r"\b(araştır\w*|google\w*|internet\w*|web\w*|ara(r mısın|sana|yın|)|bak(ar mısın|)|"
                              r"bana|bir|biraz|lütfen|hakkında|ile ilgili)\b|['’]")
_CURRENCY = r"(dolar|euro|avro|sterlin|pound|frank|yen|ruble)"


_DOC_ASK = re.compile(r"\b(belgelerim\w*|belgeler\w*|notlarım\w*|notlar\w*|dosyalarım\w*|kayıtlarım\w*) "
                      r"(göre|bak\w*|ara\w*)|\bbelgelerde ara\b|\bbelgelerden (bul|bak|söyle)")


# ---------- özel istek türleri ----------
def _documents(raw: str) -> Intent | None:
    if _DOC_ASK.search(fold(raw)):                      # "belgelerime göre garanti ne zaman bitiyor"
        return Intent("doc_answer", {"question": raw.strip()})
    m = re.fullmatch(r"(.+?)\s+diye\s+(?:bir\s+)?belge\s+oluştur"
                     r"(?:\s*,?\s*(?:ve\s+)?içine\s+(?:şunu\s+)?yaz\b\s*[:,]?\s*(.*))?[.!?]*",
                     raw, re.I | re.S)
    if m:
        return Intent("doc_create", {"name": m[1], "content": m[2] or ""})
    m = re.fullmatch(r"(.+?)\s+diye\s+(?:bir\s+)?tablo\s+oluştur[,\s]+sütunlar\b[\s:]+(.+)",
                     raw, re.I | re.S)
    if m:
        columns = [column.strip() for column in re.split(r"\s+ve\s+|[,;]", m[2].rstrip(".!?"), flags=re.I)]
        return Intent("sheet_create", {"name": m[1], "columns": [column for column in columns if column]})
    t = fold(raw)
    if re.fullmatch(r"(?:bu |son |açık )?(?:belgeyi|dosyayı) özetle(?:r misin)?", t):
        return Intent("doc_summarize")
    if re.search(r"\b(?:e ?posta|mail|eposta)(?: taslağı(?:nı)?)? (?:hazırla|oluştur|yaz)\w*\b", t):
        return Intent("email_draft", {"request": raw})
    return None


def _comparison_and_peaks(raw: str) -> Intent | None:
    question = "?" in raw
    raw = re.sub(r"^lütfen\s+", "", raw.strip().rstrip(".!?"), flags=re.I)
    body, save = re.subn(r"(?:\s*,\s*|\s+)(?:ve\s+)?kaydet$", "", raw, flags=re.I)
    if not question and re.fullmatch(r"(?:karşılaştırmayı|karşılaştırma sonucunu) kaydet", raw, re.I):
        return Intent("doc_compare", {"save_only": True})
    if not question and re.fullmatch(r"(?:işaretleri|ses işaretlerini) kaydet", raw, re.I):
        return Intent("audio_peaks", {"save_only": True})
    if re.fullmatch(r"(?:bu |son )?iki (pdf|belge)(?:de|lerde|['’]de)? ne değiş(?:ti|miş)", body, re.I):
        return Intent("doc_compare", {"pdf_only": "pdf" in fold(body), "save": bool(save)})
    if question:
        return None
    if re.fullmatch(r"(?:bu |son )?iki (pdf|belge)(?:yi|leri|['’]yi)? karşılaştır", body, re.I):
        return Intent("doc_compare", {"pdf_only": "pdf" in fold(body), "save": bool(save)})
    if m := re.fullmatch(r"(.+?)\s+ile\s+(.+?)(?:['’](?:y?[ıiuü]|n[ıiuü]))?\s+karşılaştır", body, re.I):
        return Intent("doc_compare", {"names": [m[1], m[2]], "save": bool(save)})
    if m := re.fullmatch(r"(.+?)\s+sesin patladığı yerleri işaretle", body, re.I):
        source = m[1]
        if re.fullmatch(r"(?:(?:bu|son|son açılan) )?(?:videoda|ses dosyasında)", source, re.I):
            source = ""
        elif named := re.fullmatch(r"(.+?) (?:videosunda|videoda|ses dosyasında)", source, re.I):
            source = named[1]
        elif named := re.fullmatch(r"(.+\.\w+?)['’](?:da|de|ta|te)", source, re.I):
            source = named[1]
        else:
            return None
        return Intent("audio_peaks", {"source": source, "save": bool(save)})
    return None


def _hardware_report(raw: str) -> Intent | None:
    if fold(raw) in ("bu bilgisayarda neler çalışıyor", "özellik raporu", "özellik raporunu göster"):
        return Intent("hardware_report")
    return None


def _errand(raw: str) -> Intent | None:
    """Tek istekte birkaç iş ("son sunumu bul, taslakla karşılaştır, PDF'ini hazırla, dokuzda hatırlat")."""
    import errand
    plan = errand.parse(raw)
    return Intent("errand", {"text": raw}) if plan else None

def _machine_settings(raw: str) -> Intent | None:
    if fold(raw) in ("bu bilgisayarın ayarları", "bu bilgisayarın ayarlarını göster"):
        return Intent("machine_settings")
    return None


def _portable(text: str, raw: str) -> Intent | None:
    t = fold(text)
    if re.fullmatch(r"(?:hey mira )?(?:lütfen )?mirayı (?:bu )?bilgisayardan kaldır", t) and "?" not in text:
        return Intent("mira_remove")
    if re.fullmatch(r"(?:lütfen )?(?:kalibrasyon yap|mikrofonu ayarla)", fold(raw)) and "?" not in text:
        return Intent("mic_calibrate")
    if re.search(r"\bmirayı (?:bu )?bilgisayardan kaldır\w*\b|\bmikrofonu ayarla\w*\b|\bkalibrasyon yap\w*\b", t):
        return Intent("chat", {"text": text})
    return None


_QUIT = re.compile(r"(?:hey )?(?:mira ?(?:yı|yi)?|kendini|kendinizi) (?:kapat|kapan)\w*(?: (?:mısın|misin|musun))?|"
                   r"kapat kendini|kapan(?:abilirsin)?")


# ---------- ana yönlendirme ----------
_NEWS = re.compile(r"(?:bugünün |günün |son |bugünkü |güncel )?(?:haberler\w*|son dakika haberler\w*|haber başlıkları\w*|son dakika\w*|"
                   r"gündem\w*)(?: neler| ne var| ne| ne diyor| oku| söyle| anlat|i? oku(?:r musun)?)?|"
                   r"(?:bugün |dünyada |türkiyede )?neler oluyor|gündemde ne var|haberlerde ne var")


def _quick(raw: str, t: str) -> Intent | None:
    from tools import quick
    from tools.timers import words_to_digits
    if _NEWS.fullmatch(t):
        return Intent("news")
    if re.search(r"\bkronometre\w*\b", t):
        if re.search(r"\b(durdur|kapat|bitir|dursun|sıfırla)\w*", t):
            return Intent("stopwatch", {"action": "stop"})
        if re.search(r"\b(kaç|ne kadar|ne durumda|nerede)\b", t):
            return Intent("stopwatch", {"action": "status"})
        return Intent("stopwatch", {"action": "start"})
    if re.fullmatch(r"(?:bana )?(?:bir |kısa bir |güzel bir )?(?:fıkra|şaka|espri)(?: daha)?(?:sı)?"
                    r"(?: anlat\w*| yap\w*| söyle\w*| patlat\w*)?(?: mısın| misin)?|(?:temel|nasreddin hoca) fıkrası\w*"
                    r"(?: anlat\w*)?(?: mısın| misin)?|beni güldür\w*", t):
        return Intent("fun", {"kind": "joke"})
    if re.fullmatch(r"(?:bana )?(?:bir )?bilmece(?: daha)?(?: sor\w*| söyle\w*)?(?: mısın| misin)?", t):
        return Intent("fun", {"kind": "riddle"})
    if re.fullmatch(r"(?:biraz |bir )?sessizlik(?: lütfen| rica ediyorum| istiyorum| olsun)?", t):
        return Intent("mute")
    if re.fullmatch(r"(?:bir )?pomodoro(?: başlat\w*| kur\w*| aç\w*| yap\w*)?", t):
        return Intent("timer_set", {"seconds": 25 * 60})
    if re.fullmatch(r"(?:geri dönüşüm|çöp) kutusu\w* (?:aç|göster)\w*", t):
        return Intent("recycle_bin")
    if re.fullmatch(r"günaydın|(?:bugün|bugünkü) (?:ne(?:ler)? (?:yapmam gerekiyor|var|yapacağım|işim var)|planım\w*|"
                    r"programım\w*|işlerim\w*)(?: ne)?|günün özeti\w*|(?:bana )?günü özetle", t):
        return Intent("briefing", {"greet": t == "günaydın"})
    if re.fullmatch(r"(?:bir )?yazı tura (?:at\w*|yap\w*)|(?:bir )?para at\w*", t):
        return Intent("chance", {"kind": "coin"})
    if re.fullmatch(r"(?:bir )?zar at\w*", t):
        return Intent("chance", {"kind": "dice"})
    if m := re.search(r"(\d+) (?:ile|ila|-) (\d+) arası\w* (?:bir )?sayı (?:tut|seç|söyle)\w*", words_to_digits(t)):
        return Intent("chance", {"kind": "number", "low": int(m.group(1)), "high": int(m.group(2))})
    if quick.COUNTDOWN.search(words_to_digits(t)):
        return Intent("countdown", {"text": t})
    if quick.CONVERT.search(words_to_digits(t)) and re.search(r"\b(kaç|ne kadar|eder|çevir)\b", t):
        return Intent("convert", {"text": t})
    if quick.PERCENT.search(words_to_digits(t)) and re.search(r"\b(kaç|ne|eder|yapar|hesapla)\b", t):
        return Intent("calc", {"text": t})
    if quick.expression(raw) is not None:
        return Intent("calc", {"text": raw})
    return None


_EVENT = (r"randevu\w*|toplantı\w*|ders\w*|maç\w*|sınav\w*|görüşme\w*|doğum günü\w*|düğün\w*|doktor\w*|uçağ\w*|"
          r"uçuş\w*|yemeğ\w*|davet\w*|konser\w*|prova\w*|nişan\w*|kına\w*|tören\w*|seminer\w*|webinar\w*")


def _agenda(t: str) -> Intent | None:
    """Takvim: "yarın 3te diş randevum var", "takvime ekle cuma 10da toplantı", "bu hafta neyim var",
    "yarınki toplantıyı iptal et". Hatırlatıcı ("toplantımı hatırlat") ve toplantı modu buraya girmez."""
    from tools.agenda import parse_day
    from tools.timers import parse_clock

    if re.search(r"hatırlat|alarm|toplantı mod", t):
        return None
    calendar = re.search(r"\b(takvim|ajanda)\w*", t)
    event = re.search(rf"\b({_EVENT})", t)
    if (calendar or event) and re.search(r"\b(iptal|sil\w*|kaldır\w*|çıkar\w*|vazgeç)", t):
        return Intent("agenda_remove", {"text": t})
    if re.search(r"\bne(yim|lerim| işim| planım| programım)? var\b|neler var|programım\w*|planım\w*|"
                 r"takvim\w* (oku|göster|bak|ne)|ne zaman", t) and (calendar or event or parse_day(t)
                                                                      or re.search(r"\bbu (hafta|ay)|haftaya", t)):
        if re.fullmatch(r"(?:bugün|bugünkü) (?:ne(?:ler)? (?:var|işim var)|planım\w*|programım\w*)(?: ne)?", t):
            return None                                      # günaydın özeti (hava + kayıtlar) cevaplar
        return Intent("agenda_list", {"text": t})
    if (calendar or event) and re.search(r"\bvar m[ıi]\b", t):
        return Intent("agenda_list", {"text": t})
    adding = calendar and re.search(r"\b(ekle|yaz|kaydet|not et|koy)\w*", t)
    stated = event and re.search(r"\b(var|olacak)\b(?! mı)", t) and not re.search(r"\bvar m[ıi]\b", t)
    if adding or (stated and (parse_day(t) or parse_clock(t))):
        return Intent("agenda_add", {"text": t})
    return None


def route(text: str) -> Intent:
    if _QUIT.fullmatch(re.sub(r"['’,.!?]", "", fold(text)).strip()):
        return Intent("quit")                        # "Mira'yı kapat", "kendini kapatır mısın": gerçekten kapanır
    raw = re.sub(r"^(hey )?mira(?![\w'’])[\s,]*", "", text.strip(), flags=re.I)
    if it := _comparison_and_peaks(raw): return it
    it = _documents(raw)
    if it:
        return it
    if it := _hardware_report(raw): return it
    if it := _machine_settings(raw): return it
    if it := _portable(text, raw): return it
    if it := _errand(raw): return it
    text = re.sub(r"%\s*(\d+)", r"yüzde \1", text)          # Whisper "yüzde otuz"u "%30" yazar
    text = _APOS_SUFFIX.sub(r"\1", text)                     # "Spotify'ı aç" = "Spotify'i aç" = "Spotify aç"
    t = re.sub(r"\bmasa üstü", "masaüstü", fold(text))    # Whisper bazen ayrı yazar
    if t == "hey mira çalışmadı":
        return Intent("diag_wake")
    t = re.sub(r"^(hey )?mira\b\s*", "", t).strip()
    if not t:
        return Intent("empty")
    if it := _quick(raw, t):
        return it

    if re.fullmatch(r"çok yük bindiriyor mu(?:sun)?|ne kadar kaynak kullanıyor(?:sun)?|"
                    r"bilgisayarı yoruyor mu(?:sun)?", t):
        return Intent("selfload")

    if _DIALOG_REVIEW.search(t):                  # "son konuşmamıza bak", "az önce ne duydun"
        return Intent("dialog_review")
    if _STOP.search(t):
        return Intent("stop")
    if _conditional(t):                           # "bilgisayarı kapatırsam indirme yarıda kalır mı?": soru, komut değil
        return Intent("chat", {"text": text})
    if re.fullmatch(r"(?:bilgisayarı |pcyi )?(?:kapatma|kapatmayalım|kapatmaktan vazgeçtim|kapatma artık|"
                    r"kapatmana gerek yok)", t):
        return Intent("power_cancel")                 # planlı kapatma varsa iptal eder, yoksa "iptal edilecek yok"
    if _negated(t):                               # "Chrome'u açma": komut değil
        return Intent("chat", {"text": text})
    if it := _skill(raw): return it
    if it := _agenda(t): return it
    if it := _routine(raw):
        return it
    import changes
    asked = changes.parse(t)
    if asked:                                     # "son bir saatte neler değiştirdin", "son değişikliği geri al"
        return Intent("change_undo") if asked.get("undo") else Intent("changes", asked)
    it = _long_task(t) or _fault(t)
    if it:                                        # arka plan işleri; "oyun dondu, bir bak"; "bir daha olursa göster"
        return it
    if re.fullmatch(r"(?:(?:mirayı|mira yı|yı|projeyi) )?yedekle|yedek al", t):
        return Intent("backup_make")
    if re.fullmatch(r"yedek sağlam mı|yedeği kontrol et", t):
        return Intent("backup_verify")
    if re.fullmatch(r"yedekler nerede|son yedek ne zaman", t):
        return Intent("backup_list", {"latest": t == "son yedek ne zaman"})
    if re.fullmatch(r"dünkü sürümü geri getir|yedeği geri yükle|(?:(?:dünkü )?yedeği )?ayrı (?:bir )?klasöre çıkar", t):
        return Intent("backup_restore", {"extract": t.endswith("çıkar"), "yesterday": t.startswith("dünkü")})
    # hafıza: kullanıcının anlattıkları (asıl yazımla saklanır: büyük harf, kesme işareti korunur)
    raw = re.sub(r"^(hey )?mira\b[\s,]*", "", text.strip(), flags=re.I)
    m = re.match(r"(?:şunu |bunu )?(?:hatırla|aklında tut|unutma|not al|not et|not tut)\b[\s:,]*(?:ki\s+)?(.{3,})",
                 raw, re.I)
    if m:
        return Intent("remember", {"fact": m.group(1).strip()})
    if re.fullmatch(r"(?:bana |bir |şunu |bunu )*not (?:al|tut|et)(?:ır mısın|ar mısın|sana|abilir misin)?", t):
        return Intent("remember", {})
    if re.search(r"\bnotlar[ıi]m\w* (?:oku|neler|ne)|\bne not (?:aldın|tuttun)|\bnotlar[ıi]m[ıi] söyle", t):
        return Intent("recall")
    m = re.fullmatch(r"(?:benim )?(?:şehrim|yaşadığım şehir) (\w+(?: \w+)?)|"
                     r"(?:ben )?((?:\w+ )?\w+?)['’]?(?:d[ae]|t[ae]) (?:yaşıyorum|oturuyorum)", t)
    city = (m.group(1) or m.group(2)).split() if m else []
    if city and city[0] not in ("ne", "neresi", "hangi", "hangisi") and (len(city) == 1 or _PROVINCES & set(city)):
        name = " ".join(("İ" if w[0] == "i" else w[0].upper()) + w[1:] for w in city)      # "Diyarbakır Silvan"
        return Intent("remember", {"fact": f"Kullanıcının şehri {name}"})
    m = re.match(r"(?:benim )?ad[ıi]m\s+(\w+)", raw, re.I)
    if m and m.group(1).lower() in ("ne", "nedir", "neydi", "neymiş"):
        return Intent("recall", {"all": False})
    if m and len(t.split()) <= 4:
        return Intent("remember", {"fact": f"Kullanıcının adı {m.group(1).capitalize()}"})
    if re.search(r"(hakkımda|benimle ilgili) ne (biliyorsun|hatırlıyorsun)|neleri hatırlıyorsun|hafızanda ne var|"
                 r"^ben kimim|beni tanıyor musun", t):
        return Intent("recall")
    if re.search(r"(her şeyi|hafızanı|hafızayı) (unut|sil|temizle)", t):
        return Intent("forget", {"needle": ""})
    m = re.match(r"(.{2,}?)\s*(?:bilgisini |olduğunu )?unut$", t)
    if m:
        return Intent("forget", {"needle": re.sub(r"(yı|yi|yu|yü|ı|i|u|ü)$", "", m.group(1).strip())})
    if re.fullmatch(r"iyi geceler(?: mira)?", t):
        return Intent("goodnight")
    it = _layout(t)
    if it:
        return it
    if _WITHDRAW.search(t) or _NOTHING_MORE.fullmatch(t):
        return Intent("withdraw")
    if _has(t, "kendini kapat", "mira yı kapat", "programı kapat") or re.fullmatch(r"mira(yı)? (kapat|kapan)\w*", t):
        return Intent("quit")
    if re.fullmatch(r"(kapat|kapa|kapatsana|kapat onu|kapatır mısın|kapatabilir misin|kapatabilirsin(?:iz)?)"
                    r"(?: bile| artık| lütfen| hadi)?", t):
        return Intent("app_close", {"name": "onu"})     # tek başına "kapat": az önce açılan; yoksa "hangisini?" sorulur
    if re.fullmatch(r"(tekrar et|tekrarla|bir daha söyle|ne dedin|anlamadım)", t):
        return Intent("repeat")
    if re.search(r"(kapatma\w*|kapanma\w*|yeniden başlatma\w*) (iptal|vazgeç|durdur)", t):
        return Intent("power_cancel")
    if _DANGEROUS.search(t):
        return Intent("dangerous")
    m = re.fullmatch(r"(?:uyku sonrası|uykudan sonra) (.+?) (?:çalışmıyor|gitti|açılmıyor)", t)
    if m:
        return Intent("after_sleep", {"name": m[1]})
    m = re.fullmatch(r"(?:(.+?) )?oyunu? başka (?:bir )?diske taşı(?:mak istiyorum|r mısın)?", t)
    if not m:
        m = re.fullmatch(r"(.+?) başka (?:bir )?diske taşı(?:r mısın)?", t)
    if m:
        return Intent("game_move", {"name": _strip_case(m[1]) if m[1] else ""})
    if re.fullmatch(r"(?:indirilenlerdeki )?eski yükleyiciler(?:i)?(?: (?:bul|göster|listele))?", t):
        return Intent("disk_installers")
    if t == "uygulamayı yeniden başlat":
        return Intent("app_restart")
    if m := re.fullmatch(r"(?:lütfen )?(.+?) (?:düğmesine|butonuna|tuşuna|sekmesine|menüsüne|bağlantısına|linkine|"
                         r"seçeneğine) (?:bas|tıkla)\w*(?: lütfen)?|(?:lütfen )?(.+?) tıkla(?:r mısın|yın|)?(?: lütfen)?", t):
        name = (m[1] or m[2]).strip()
        if not re.fullmatch(r"(bir|iki|çift|sağ|sol)( kez| kere)?", name):
            return Intent("screen_press", {"name": name})
    if re.search(r"\b(imlec|fare)\w* (altındaki|gösterdiği|üstündeki|üzerindeki)\w*( şey)? ne|"
                 r"^(bu|şu) (düğme|buton|simge|ikon)\w* (ne|ne işe yarar|neymiş)", t):
        return Intent("screen_point")
    if re.search(r"\bhangi (düğme|buton|seçenek)\w* var|(burada|ekranda|pencerede|sayfada) ne(ler)? yapabilirim|"
                 r"(düğme|buton)\w* (say|oku|listele|neler)|(ekran|pencere|sayfa)\w* (hangi|neler) (düğme|buton|seçenek)", t):
        return Intent("screen_controls")
    if re.fullmatch(r"(?:.*[.!,] )?(bu|şu|buradaki|şuradaki|oradaki) (hata|uyarı|mesaj|yazı|pencere|kod|satır)\w* "
                    r"(ne|ne diyor|ne demek|ne anlama geliyor|neden çıktı|nasıl düzelir|nasıl çözülür)( acaba)?|"
                    r"(?:.*[.!,] )?(bu|şu) ne demek", re.sub(r"[?]", "", tr_lower(text)).strip()):
        return Intent("screen_ask", {"question": text, "point": True})   # kullanıcı imleçle gösteriyor
    if re.search(r"\b(ekran\w*|pencere\w*|sayfa\w*)\b.*\b(özetle|anlat|açıkla|ne diyor|ne demek|çevir|hata\w*|"
                 r"ne yapmalıyım|ne anlama)|^ekrana bak", t):
        return Intent("screen_ask", {"question": text})
    if re.search(r"(ekran|pencere|sayfa)\w* ne yazıyor|^ne yazıyor|(ekran|pencere|sayfa)\w* oku|^(şunu|bunu) oku", t):
        return Intent("screen_read", {"window": not re.search(r"\b(tüm|bütün) ekran", t)})
    it = _folder_watch(t) or _file_operation(raw) or _file(t)
    if it:
        return it
    for pat, action in _POWER:
        if pat.search(t):
            return Intent("power", {"action": action})
    if re.fullmatch(r"(?:ben )?(?:şimdi |birazdan |hemen )?(?:oyun[au] (?:geç|gir|başl)\w*|oyun oynaya(?:cağım|cam)|"
                    r"oyun oynamaya (?:geç|başl)\w*|bilgisayarı oyun(?:a| için) hazırla)"
                    r"(?: (?:her şeyi|hepsini|gereksizleri) kapat\w*)?", t):    # "oyunu geçireceğim" = duyulma hatası
        return Intent("game_prep")                    # yük bindiren her şeyi + Ollama + Mira'yı kapat (onaylı)
    if re.fullmatch(
        r"(?:(?:açık(?: olan)? )?(?:(?:tüm|bütün) )?(?:uygulamaları|programları|pencereleri)|"
        r"(?:uygulamaların|programların|pencerelerin) (?:hepsini|tamamını)|her şeyi|hepsini) "
        r"(?:kapat(?:ır mısın)?|kapa)",
        t,
    ):
        return Intent("app_close_all")
    # ajan modu ve Game Garaj Kontrol Merkezi performans ayarları
    # Whisper "ajan modu"nu bazen "ajan mutlu / motu / modun", "acan modu" diye yazar: hepsi ajan modu
    if re.search(r"\b(ajan|acan|ayan|ajans)[ıi]? ?(mod|mut|mot|mud)\w*", t):
        if _has(t, "çık", "kapat", "bitir", "kapa"):
            return Intent("agent_exit")
        return Intent("agent_enter")
    if re.search(r"normal mod(a|u)|ajan(dan)? çık", t):
        return Intent("agent_exit")
    if re.search(r"hız aşırt|\boc\b|overclock", t) and _has(t, "aç", "kapat", "kapa", "etkinleştir", "devre dışı"):
        return Intent("oc_set", {"on": not _has(t, "kapat", "kapa", "devre dışı")})
    m = re.search(r"\b(turbo|ofis|office|dengeli|oyun|özel|custom)\b.*\bmod", t)
    if m and _has(t, "geç", "al", "aç", "yap", "getir", "değiştir", "moduna", "moda"):
        key = {"ofis": "ofis", "office": "ofis", "dengeli": "dengeli", "oyun": "dengeli", "özel": "ozel", "custom": "ozel",
               "turbo": "turbo_oc" if _has(t, "hız aşırt", "overclock", "oc") else "turbo"}[m.group(1)]
        return Intent("perf_set", {"mode": key})
    if re.search(r"(hangi|ne) mod(da|dayız|dasın)|performans mod\w* (ne|nedir|hangisi)|şu anki mod", t):
        return Intent("perf_status")
    if re.search(r"\bwindows(?:un)? güncelleme\w* (?:gece|akşam|geceleyin) (?:kur|yap|yükle)\w*|gece windows güncelle", t):
        return Intent("win_night")
    if re.search(r"\bwindows(?:un)? (?:güncelleme|güncel mi\b)", t):
        return Intent("win_updates")
    if re.search(r"\bb[iı]os\b.*\b(?:güncelleme|güncel mi|sürüm)", t):
        return Intent("bios_info")
    if re.fullmatch(r"(?:(?:ekran kartı\w*|gpu\w*) )?sürücü\w* (?:güncel mi|sürümü (?:ne|nedir))", t):
        return Intent("gpu_driver")
    if re.search(r"\b(?:bluetooth|blutut|bluetut) (?:sürücüsünü düzelt|neden çalışmıyor)\b", t):
        return Intent("device_problem", {"name": "Bluetooth"})
    m = re.fullmatch(r"(.+?) aygıtında sorun var mı", t)
    if m:
        return Intent("device_problem", {"name": m[1]})
    if re.fullmatch(r"güncellemeleri kontrol et|güncelleme var mı|hangi uygulamaların güncellemesi var", t):
        return Intent("updates_check")
    if re.fullmatch(r"güncellemeleri (?:kur|yükle|yap)\w*", t):
        return Intent("update_all")
    if re.fullmatch(r"(hepsini|tümünü|bütün uygulamaları|tüm güncellemeleri|güncellemelerin hepsini) "
                    r"(güncelle|kur|yükle)\w*", t):
        return Intent("update_all")
    m = re.fullmatch(r"(.+?) (?:şimdi |hemen )?(?:güncelle|güncellemesini (?:yap|kur))(?:r mısın| bakalım)?", t)
    if m and not re.search(r"\b(windows|sürücü|bios)", m[1]):
        return Intent("app_update", {"name": _strip_case(re.sub(r"\b(şimdi|hemen)\b", "", m[1]).strip())})
    m = re.fullmatch(r"(.+?) (?:bu )?(?:sürümünü|sürümde) (?:koru|sabitle|tut|kalsın)\w*|(.+?) güncellenmesin", t)
    if m:
        return Intent("app_pin", {"name": _strip_case(m[1] or m[2]), "on": True})
    m = re.fullmatch(r"(.+?) (?:sabitlemesini|sürüm korumasını) kaldır\w*", t)
    if m:
        return Intent("app_pin", {"name": _strip_case(m[1]), "on": False})
    if re.fullmatch(r"bu sürümü koru\w*", t):
        return Intent("app_pin", {"name": "", "on": True})
    m = re.fullmatch(r"(.+?) (?:uygulamasını |programını |oyununu )?onar\w*", t)
    if m:
        return Intent("app_repair", {"name": _strip_case(m[1])})
    m = re.fullmatch(r"(.+?) (?:uygulamasını|programını|oyununu) (?:kaldır|sil)\w*|(.+?) bilgisayardan (?:kaldır|sil)\w*", t)
    if m:
        return Intent("app_uninstall", {"name": _strip_case(m[1] or m[2])})
    m = re.fullmatch(r"(.+?) (?:uygulamasını |programını |oyununu )?(?:indir(?: ve)? )?(?:kur|yükle)(?:ar mısın|"
                     r"abilir misin|ur musun|r mısın)?", t)
    if m and not re.search(r"\b(alarm|zamanlayıcı|sayaç|hatırlat|güncelleme|düzen|saat|dakika|görev|bağlantı|"
                           r"wifi|bluetooth|yazılım güncelleme)", m[1]):
        return Intent("app_install", {"name": _strip_case(m[1])})
    m = re.fullmatch(r"(.+?) (?:dahil etme|dokunma|hariç tut|karıştırma|güncelleme)", t)
    if m:
        groups = [g for g, w in (("oyun", r"\boyun"), ("sürücü", r"sürücü|ekran kart")) if re.search(w, m[1])]
        return Intent("update_exclude", {"what": m[1], "groups": groups})
    if re.match(r"(?:(?:işler|iş|hepsi|güncelleme\w*|yedekleme|dönüştürme) )?(bitince|bittiğinde|işin bitince|tamamlanınca)\b.*\b(söyle|bildir|haber ver)", t):
        return Intent("report_ack")
    if re.search(r"(güncelleme\w*|arka plan\w*|işler\w*|yedekleme\w*|dönüştürme\w*) (ne durumda|nerede kaldı|bitti mi|"
                 r"ne kadar kaldı)|arka planda ne yapıyorsun", t):
        return Intent("jobs_status")
    if t == "hangi uygulamalar kurulu":
        return Intent("apps_installed")
    m = re.fullmatch(r"(.+?) (kurulu mu|hangi sürüm(?:de)?)", t)
    if m:
        return Intent("apps_installed", {"name": _strip_case(m[1]), "version": m[2] != "kurulu mu"})
    for pattern, name in (
        (r"açılışta ne çalışıyor|başlangıçta ne çalışıyor", "startup_list"),
        (r"bilgisayar neden geç açılıyor", "slow_boot"),
        (r"son değişiklikleri açıkla|ayarlarda ne değişti", "recent_changes"),
    ):
        if re.fullmatch(pattern, t):
            return Intent(name)
    for pattern, name in (
        (r"(.+?) (?:açılıştan|başlangıçtan) kaldır", "startup_disable"),
        (r"(?:açılışta|başlangıçta) (.+?) çalışmasın", "startup_disable"),
        (r"(.+?) (?:açılışa|başlangıca) geri ekle", "startup_enable"),
    ):
        if m := re.fullmatch(pattern, raw.rstrip(" .!?"), re.I):
            return Intent(name, {"name": _strip_case(m[1])})
    for pattern, name in (
        (r"bilgisayar (neden yavaş|yavaşladı)|neden kasıyor", "diag_slow"),
        (r"mikrofon çalışmıyor|mikrofonum neden çalışmıyor", "diag_mic"),
        (r"internet (ağır|neden yavaş|çalışmıyor)", "diag_network"),
        (r"neden uyanmadın|uyandırma neden çalışmıyor", "diag_wake"),
    ):
        if re.fullmatch(pattern, t):
            return Intent(name)
    m = re.fullmatch(r"(.+?) (?:neden )?açılmıyor", raw.strip().rstrip(" .!?"), re.I)
    if m:
        return Intent("app_wont_open", {"name": _strip_case(m[1])})
    m = re.fullmatch(r"son (.{1,30}) dakikada ne oldu", t)
    if m and (minutes := find_number(m[1])):
        return Intent("what_happened", {"minutes": minutes})
    if t == "az önce ne oldu":
        return Intent("what_happened")
    m = re.fullmatch(r"(?:(.+?) )?neden (kapandı|dondu|sustu)", t)
    if m:
        return Intent("what_happened", {"about": m[1] or ""})
    # Ses ve ağ sorguları, genel mikrofon ve radyo kurallarından önce gelir.
    if re.fullmatch(r"hangi ses cihazları var|ses cihazlarını listele", t):
        return Intent("audio_devices")
    if re.fullmatch(r"ses nereden çıkıyor|hangi mikrofon seçili", t):
        return Intent("audio_devices", {"status": True})
    m = re.fullmatch(r"(?:sesi )?(kulaklığa|hoparlöre) (?:geç|ver)", t)
    if m:
        return Intent("audio_switch", {"kind": "output", "name": "kulaklık" if m[1] == "kulaklığa" else "hoparlör"})
    m = re.fullmatch(r"(mikrofonu|çıkışı)\s+(.+?)\s+yap[.!?]*", raw, re.I)
    if m:
        return Intent("audio_switch", {"kind": "input" if fold(m[1]) == "mikrofonu" else "output", "name": m[2]})
    if re.fullmatch(r"ağ durumu|hangi (?:w[iı] ?f[iı]|kablosuz ağ)(?:ye|ya|a)? bağlıyım|"
                    r"(?:w[iı] ?f[iı]|kablosuz ağ) sinyali nasıl", t):
        return Intent("net_status")
    it = _device(t)                                          # "10 dakika sonra haber ver" araştırma değil
    if it:
        return it
    m = _NARRATE.fullmatch(t.strip(" .!?"))
    if m and not _NOT_TOPIC.search(m["topic"]) and not _RESEARCH.search(t):
        return Intent("narrate", {"topic": m["topic"], "text": raw,
                                  "long": bool(re.search("uzun|ayrıntılı|detaylı", m["how"]))})
    if _RESEARCH.search(t):
        q = re.sub(r"^(da|de|ta|te) ", "", " ".join(_RESEARCH_FILLER.sub(" ", t).split()))
        return Intent("research", {"query": q or t})
    if re.search(r"\bhava (durumu|nasıl|kaç derece|ne durumda)|\bhava(da)? (yağmur|kar)|yağmur yağacak|"
                 r"\b(yağmur|kar) (var|yağ\w*) m[ıi]|\b(kaç derece|soğuk mu|sıcak mı)\b.*\b(dışarı\w*|hava)|"
                 r"\bdışarı\w* (kaç derece|soğuk mu|sıcak mı)|\bkaç derece dışarı", t):
        head = re.split(r"\b(?:hava|yağmur|kar|kaç derece|dışarı\w*|soğuk|sıcak)\b", t, maxsplit=1)[0]
        head = re.sub(r"\b(yarın|bugün|hafta ?sonu|bu akşam|akşam|sabah|öğlen?|gece)\b", "", head).strip()
        day = 2 if re.search(r"\b(öbür gün|ertesi gün|yarından sonra)\b", t) else 1 if re.search(r"\byarın\b", t) else 0
        if re.search(r"\bhafta ?sonu\b", t):                                            # cumartesi
            day = (5 - __import__("datetime").date.today().weekday()) % 7
        return Intent("weather", {"city": _city(head), "day": day})
    m = re.search(rf"\b{_CURRENCY}( kuru| kaç| ne kadar| bugün)", t)
    if m or _has(t, "döviz"):
        return Intent("fx", {"name": "avro" if m and m.group(1) == "euro" else (m.group(1) if m else "dolar")})
    for pat, label in _UNSUPPORTED:
        if re.search(pat, t):
            return Intent("unsupported", {"what": label})

    if _statement(t):                             # "kızım sesi açtı", "müzik çalıyor": anlatım, komut değil
        return Intent("chat", {"text": text})
    # ses düzeyi
    if _has(t, "ses", "hoparlör", "volüm"):
        n = find_number(t)
        if _has(t, "sustur", "kapat", "kıs.*tamamen"):
            return Intent("mute")
        if "yarı" in t:
            return Intent("volume_set", {"pct": 50})
        if _has(t, "sonuna kadar", "en sona", "sona kadar", "tam ses", "en yüksek", "fulle"):
            return Intent("volume_set", {"pct": 100})
        if re.search(r"\b(bir tık|azıcık)\b", t):
            n = None
        step = (n or 1) * 10 if "kademe" in t else (n or 10)          # "iki kademe" = 20
        if _has(t, "azalt", "kıs", "düşür", "alçalt"):
            return Intent("volume_change", {"delta": -step})
        if _has(t, "artır", "arttır", "yükselt", "fazlala", "biraz aç", "daha aç", "biraz daha aç", "daha da aç",
                "bir tık aç", "azıcık aç"):
            return Intent("volume_change", {"delta": step})
        if n is not None and _has(t, "yap", "ayarla", "getir", "yüzde", "e kadar"):
            return Intent("volume_set", {"pct": n})
        if _has(t, "aç"):
            return Intent("unmute")
        if _has(t, "kaç", "ne kadar", "seviye"):
            return Intent("volume_get")

    # medya
    if _MUSIC_OBJECTION.search(t):                # "müzik dedim, ilahi ne alaka?": itiraz, kalıcı tercih değil
        return Intent("music_objection")
    if _has(t, "duraklat", "durdur") and not _has(t, "kronometre", "zamanlayıcı"):
        return Intent("media_pause")
    if re.fullmatch(r"(?:bu )?(?:müzi|şarkı|parça)\w* (?:kapat|kapa|sustur)\w*(?: m[ıi]s[ıi]n\w*| bile| artık| lütfen)?", t):
        return Intent("media_pause")                # "müziği kapat": çalanı durdur, "müziği" diye uygulama arama
    if _has(t, "devam ettir", "devam et", "kaldığı yerden") and _has(t, "müzi", "şarkı", "video", "çal"):
        return Intent("media_resume")
    if _has(t, "sonraki", "sıradaki", "geç", "atla") and _has(t, "şarkı", "parça", "müzi") or t in ("sonraki", "geç"):
        return Intent("media_next")
    if re.search(r"\b(az önceki|demin(?:ki)?|biraz önceki|son çalan) (şarkı|parça)\w* (tekrar |yeniden |bir daha )?"
                 r"(aç|çal|dinlet)", t):
        return Intent("music_previous")             # geçmişten: çalar kapalı olsa da
    if _has(t, "önceki") and _has(t, "şarkı", "parça", "müzi") or t == "önceki":
        return Intent("media_prev")
    if _has(t, "ne çalıyor", "hangi şarkı", "bu şarkı ne", "çalan şarkı ne") or \
            re.search(r"\b(bu|şu|çalan) (şarkı|parça)\w* (ad[ıi]|ismi) ne|\b(şarkı|parça)\w* ad[ıi] ne", t):
        return Intent("media_what")

    # müzik
    # beğeni yalnızca şarkıya işaret edilince ("bu fikri beğendim" sohbettir)
    if re.search(r"\b(bu şarkıyı|bu parçayı|bunu) (çok )?(beğendim|sevdim)", t):
        return Intent("music_like")
    if re.search(r"\b(bu sanatçıyı|bu şarkıcıyı|bunu söyleyeni) (bir daha )?(açma|çalma|önerme)", t):
        return Intent("music_block", {"kind": "artist", "value": ""})
    m = re.search(r"^(?:bana )?(.+?) (?:türünü|tarzını|türü|şarkılarını) (?:bir daha )?(?:açma|çalma|önerme)", t)
    if m:
        return Intent("music_block", {"kind": "word", "value": "" if m[1] in ("bu", "böyle", "bu tür") else m[1]})
    if re.search(r"\b(bu şarkıyı|bu parçayı|bunu) (hiç )?(beğenmedim|sevmedim|bir daha açma)|bir daha açma", t):
        return Intent("music_dislike")
    m = re.fullmatch(r"(pdf|word|excel|resim|fotoğraf|foto|video|film|müzik|şarkı|metin|zip|arşiv|rar|sunum)\w*"
                     r" (?:dosyalarını |belgelerini )?(?:okuyucu\w*|açan (?:uygulama|program)\w*|oynatıcı\w*|"
                     r"görüntüleyici\w*) aç\w*", t)
    if m:
        return Intent("app_for_type", {"kind": m[1]})
    m = re.fullmatch(r"toplantı mod\w* (aç|kapat|kapa|geç|başlat|bitir)\w*|toplantı(?:ya)? (giriyorum|başlıyor|bitti)", t)
    if m:
        return Intent("meeting_mode", {"on": (m[1] or m[2]) not in ("kapat", "kapa", "bitir", "bitti")})
    m = re.fullmatch(r"(?:sadece )?bugün(?:lük)? (?:bana )?(.+?) (?:de|diye hitap et|diye seslen)", t)
    if m:
        return Intent("pref_today", {"address": m[1]})
    if re.fullmatch(r"(?:sadece )?bugün(?:lük)? (?:bana )?(?:başka (?:bir )?isteğim var mı diye |başka bir şey )?"
                    r"(?:sorma|soru sorma)", t):
        return Intent("pref_today", {"ask_more": False})
    m = re.fullmatch(r"(.+?) (?:youtube|yt) (?:music|müzik)\w*(?: üzerinden)? (?:aç|çal|dinlet|başlat)\w*", t)
    if m:                                           # "Ah Bu Sevdalık'ı YouTube Müzik'ten aç": o şarkıyı ara
        return Intent("music_play", {"query": re.sub(r"\b(bana|şarkısını|parçasını)\b", "", m[1]).strip()})
    if _has(t, "yt music", "youtube music", "youtube müzik") and _has(t, "aç", "başlat"):
        return Intent("music_app")
    if re.search(r"\b(az önceki|demin(?:ki)?|biraz önceki|son çalan|deminki çalan) (şarkı|parça)\w* "
                 r"(tekrar |yeniden |bir daha )?(aç|çal|dinlet)", t):
        return Intent("music_previous")
    m = re.match(r"(.+?)['’]?(dan|den|tan|ten) bir (şarkı|parça)", t)       # "Sezen Aksu'dan bir şarkı çal"
    if m and _has(t, "çal", "aç", "dinlet"):
        return Intent("music_play", {"query": m.group(1).strip()})
    m = re.match(r"(.+?) (şarkısını |parçasını )?(çal|dinlet|aç)$", t)
    if m and _has(t, "çal", "dinlet", "şarkı", "parça") and not _has(m.group(1), "bir şarkı", "müzik", "bir şey"):
        q = re.sub(r"\b(bana|bir|biraz|şarkısını|parçasını|ı|i|u|ü|yı|yi|yu|yü|nı|ni|nu|nü)$", "", m.group(1)).strip()
        return Intent("music_play", {"query": q})
    if _has(t, "şarkı", "müzik", "parça", "bir şey çal", "bir şeyler çal") and _has(t, "aç", "çal", "dinle", "koy", "öner") \
            and not re.search(r"\b(dinler|sever|seviyor)\s+m[ıi]s[ıi]n|\bhiç\b", t):     # "sen hiç müzik dinler misin"
        t = re.sub(r"\s+m[ıiuü]s[ıiuü]n(?:[ıiuü]z)?$", "", t)
        t = re.sub(r"\brastgele\b", "", t)
        mood = re.sub(r"\b(bir|bana|şarkı|müzik|parça|aç|çal|dinlet|koy|şey|şeyler|öner|dinle|istiyorum)\w*", "", t).strip()
        return Intent("music_suggest", {"mood": mood})

    # sistem bilgisi
    if _has(t, "işlemci", "cpu"):
        return Intent("cpu")
    if _has(t, "ekran kartı", "gpu", "vram"):
        return Intent("gpu")
    if _has(t, "ne zamandır açık", "ne kadar süredir açık", "açık kalma"):
        return Intent("uptime")
    m = re.fullmatch(r"(?:müziğin|videonun|şarkının) sesini yüzde (\d+) yap", t)
    if m:
        return Intent("media_volume", {"pct": int(m.group(1))})
    m = re.fullmatch(r"(?:müziği|şarkıyı|videoyu|müziğin sesini|şarkının sesini|videonun sesini) ((?:biraz|azıcık|bir tık|"
                     r"çok) )?(kıs|azalt|aç|artır|arttır|yükselt)\w*", t)
    if m:
        small = m.group(1) and m.group(1).strip() != "çok"
        step = 10 if small else 20                                 # "biraz kıs": yarım adım
        return Intent("media_volume", {"delta": -step if m.group(2) in ("kıs", "azalt") else step})
    if _has(t, "internet"):
        return Intent("internet")
    if _has(t, "bellek", "ram"):
        return Intent("top_memory" if _has(t, "en çok", "hangi") else "memory")
    if _has(t, "pil", "şarj", "batarya"):
        return Intent("battery")
    if re.search(r"(disk\w*|depolama\w*|c\w*) (ne|neden|niye|niçin) (doldu|dolu)|ne (doldurdu|yer kaplıyor)|"
                 r"en çok yer (kaplayan|tutan)|ne kadar yer kaplıyor|yer kaplayan\w*", t):
        return Intent("disk_overview")
    if re.search(r"\byer aç\w*|disk\w* temizle|yer (boşalt|kazan)\w*", t):
        return Intent("disk_plan", {"gb": find_number(t) or 0})
    if _has(t, "disk", "depolama", "boş yer"):
        return Intent("disk")
    if re.search(r"\bsaat kaç(?!t[aı])|\bsaati söyle|\bsaat ne\b", t):
        return Intent("time")
    if _has(t, "günlerden", "bugün ne", "tarih", "ayın kaçı", "bugünün tarihi"):
        return Intent("date")
    if _has(t, "masaüstünü göster", "masa üstünü göster", "bütün pencereleri küçült"):
        return Intent("show_desktop")

    # "Bütün tarayıcı pencerelerini kapat" → uygulamanın tüm pencereleri
    m = re.match(r"(bütün |tüm )?(.+?) pencereleri(ni)? kapat$", t)
    if m:
        return Intent("app_close", {"name": m.group(2)})
    # klasörler: "İndirilenler klasörünü aç"
    m = re.match(r"(.+?) klasör\w* aç$", t)
    if m:
        return Intent("folder_open", {"name": m.group(1)})
    # uygulamalar: "Not Defteri'ni aç", "Chrome'u kapat"
    m = re.match(rf"(.+?) {_APP_VERB}$", t)
    if m and not any(re.search(w, m.group(1)) for w in _NOT_APP):
        return Intent("app_open", {"name": _strip_store(_strip_case(m.group(1)))})
    m = re.match(r"(.+?) kapat$", t)
    if m and not any(re.search(w, m.group(1)) for w in _NOT_APP):
        return Intent("app_close", {"name": _strip_case(m.group(1))})
    it = _window(t)
    if it:
        return it

    return Intent("chat", {"text": text})


# ---------- beceriler ve rutinler ----------
def _skill(raw: str) -> Intent | None:
    import skills

    if "?" in raw:
        return None
    raw = raw.strip(" .!")
    lower = tr_lower(raw)
    if m := re.fullmatch(r"([\w][\w -]{0,39}) becerisini (dene|göster|çalıştır)", lower):
        return Intent("skill", {"action": m[2], "name": m[1]})
    if m := re.fullmatch(r"(?:(?:([\w][\w -]{0,39}) becerisinde) )?cuma yerine ayın son iş günü yap", lower):
        return Intent("skill", {"action": "takvim", "name": m[1] or ""})
    if lower == "becerileri listele":
        return Intent("skill", {"action": "listele"})
    if m := re.fullmatch(r"beceri (?:oluştur|öğret)\s*:\s*(.+)", lower):
        recipe = raw[m.start(1):]
        named = re.fullmatch(r"([\w][\w -]{0,39}):\s+(.+)", recipe)
        return Intent("skill", {"action": "tarif", "recipe": named[2] if named else recipe,
                                "name": named[1] if named else ""})
    if skills.implicit(raw):
        return Intent("skill", {"action": "tarif", "recipe": raw})
    return None


def _routine(raw: str) -> Intent | None:
    t = fold(raw)
    go = r"(dön|dönelim|dönsene|dönebilir miyiz|devam et|devam edelim|devam edebilir miyiz)$"   # "dönmek iyi olurdu" değil
    if re.search(rf"\b(dünkü|dün akşamki|dün geceki|son) (çalışmam\w*|işim\w*) {go}|"
                 rf"\b(dün|dün akşam|dün gece|en son)\b.*\bkaldığım (yere|yerden) {go}", t):
        return Intent("workspace_restore")
    if t == "bunu rutin yap":
        return Intent("routine_save", {"count": 3})
    if m := re.fullmatch(r"son (.+?) işi (.+?) diye kaydet[.!]*", raw, re.I):
        number = fold(m[1])
        count = find_number(number)
        if count is not None and (number.isdecimal() or number == " ".join(sayi_yazi(count))):
            return Intent("routine_save", {"count": count, "name": m[2].strip(" \"'‘’“”")})
    if t == "rutinlerimi göster":
        return Intent("routine_list")
    if m := re.fullmatch(r"(.+?) rutininden (.+?) adımı sil", t):
        return Intent("routine_remove_step", {"name": m[1], "ordinal": m[2]})
    if m := re.fullmatch(r"(?:(.+?) )?rutini(?:ni)? sil", t):
        return Intent("routine_delete", {"name": m[1] or ""})
    if m := re.fullmatch(r"(.+?) rutinini (?:çalıştır|aç|başlat)", t):
        return Intent("routine_run", {"name": m[1]})
    return None


# ---------- cihaz ayarları, alarm/zamanlayıcı, ekran ----------
def _switch(t: str) -> bool | None:
    """Aç/kapat isteği: True / False; durum sorusu ya da belirsiz: None."""
    if re.search(r"açık mı|kapalı mı|durum|ne durumda", t):
        return None
    if _has(t, "kapat", "kapa\\b", "devre dışı", "sustur", "kes"):
        return False
    if _has(t, "aç", "etkinleştir", "devreye", "başlat", "yak"):
        return True
    return None


_TIME_WORDS = re.compile(r"\b(\d+(?: buçuk)? ?(?:saniye|sn|dakika|dk|saat|gün)\w*|yarım saat\w*|sonra|içinde|"
                         r"yarın|bugün|sabah|öğleden sonra|öğlen|akşam|gece|saat \d{1,2}(?: \d{2})?(?: buçuk)?\w*|"
                         r"\d{1,2} \d{2}\w*|bana|beni|bunu|lütfen|hatırlat\w*|hatırlatıcı\w*|kur|ayarla|için)\b")


def _when(t: str) -> dict:
    from tools.timers import parse_clock, parse_duration
    d = parse_duration(t)
    if d:
        return {"seconds": d}
    at = parse_clock(t)
    return {"at": at.timestamp()} if at else {}


def _device(t: str) -> Intent | None:
    from tools.timers import words_to_digits
    # alarm / zamanlayıcı / hatırlatıcı
    kind = ("task" if re.search(r"zamanlanmış|planlı (iş|görev)|görevler\w*\b.*(neler|listele|iptal|sil)", t) else
            "reminder" if re.search(r"hatırlat|hatırlatıcı|hatırlatma", t) else
            "alarm" if re.search(r"\balarm|uyandır", t) else
            "timer" if re.search(r"zamanlayıcı|geri sayım|kronometre|(sonra|içinde) (haber ver|söyle|uyar|seslen)", t)
            else None)
    if kind or re.search(r"kalan süre|ne kadar süre kaldı", t):        # "disk ne kadar kaldı" değil
        if re.search(r"iptal|sil\b|kaldır|vazgeç|kapat|durdur|sustur", t):
            return Intent("timers_cancel", {"kind": None if _has(t, "hepsi", "tüm", "bütün") else kind})
        if re.search(r"neler|var mı|listele|kaç tane|hangi|kalan süre|ne kadar (süre )?kaldı|ne zaman", t):
            return Intent("timers_list", {"kind": kind})
        tt = words_to_digits(t)
        args = _when(tt)
        if kind == "reminder":
            what = " ".join(_TIME_WORDS.sub(" ", tt).split())
            what = re.sub(r"^(da|de|ta|te|ya|ye|a|e) ", "", what).strip()
            args["text"] = what
        return Intent(f"{kind or 'timer'}_set", args)
    theme = re.fullmatch(
        r"(?:(?:windows(?:u|ı)?|sistem(?:i)?|bilgisayar(?:ı)?|temayı) )?"
        r"(açık|beyaz|koyu|karanlık|siyah) (?:moda|temaya|modu|temayı|mod|tema) "
        r"(?:geçir|geç|aç|etkinleştir|yap|ayarla)(?:ir misin| misin|ar mısın)?",
        t,
    )
    if theme:
        return Intent("windows_theme", {"light": theme[1] in ("açık", "beyaz")})
    # parlaklık
    if re.search(r"parlaklı|ekran\w* (karart|aydınlat|parlat)", t):
        from textutil import find_number
        n = find_number(t)
        if n is not None and not re.search(r"(artır|azalt|kıs|düşür)", t):
            return Intent("brightness_set", {"pct": n})
        if _has(t, "artır", "arttır", "yükselt", "aydınlat", "parlat", "aç"):
            return Intent("brightness_change", {"delta": n or 20})
        if _has(t, "azalt", "kıs", "düşür", "karart"):
            return Intent("brightness_change", {"delta": -(n or 20)})
        return Intent("brightness_get")
    # kablosuz
    if re.search(r"uçak mod", t):
        on = _switch(t)
        return Intent("airplane", {"on": on}) if on is not None else Intent("radio_status")
    for pat, kind in ((r"\bwi ?fi|\bvay ?fay|kablosuz ağ|\bwifi", "WiFi"), (r"bluetooth|blutut|bluetut", "Bluetooth")):
        if re.search(pat, t):
            on = _switch(t)
            return Intent("radio", {"kind": kind, "on": on}) if on is not None else Intent("radio_status")
    if re.search(r"gece ışığ|mavi ışık|göz koruma", t):
        on = _switch(t)
        return Intent("night_light", {"on": True if on is None else on})
    if re.search(r"rahatsız etme|sessiz mod|bildirimleri (kapat|sustur|aç)", t):
        on = _switch(t)
        if "bildirim" in t:                                  # bildirimleri kapat = rahatsız etme aç
            on = None if on is None else not on
        return Intent("dnd", {"on": True if on is None else on})
    if re.search(r"\bkilitle", t):
        return Intent("lock")
    if re.search(r"ekran görüntüsü|ekran resmi|ekranın fotoğrafı|\bss al", t):
        return Intent("screenshot")
    if re.search(r"(işlemci|cpu|bilgisayar\w*|sistem\w*|kasa) (sıcaklı|kaç derece|ısın)|sıcaklık kaç|kaç derece oldu", t):
        return Intent("temp")
    return None


_WIN_VERBS = [(r"küçült|aşağı al|simge durumuna", "minimize"), (r"büyüt|tam ekran yap|ekranı kapla", "maximize"),
              (r"eski boyut|normal boyut|küçük pencere yap", "restore"), (r"öne getir|öne al|göster$", "focus")]


_PLACE_VERB = r"(al|yasla|taşı|koy|geçir|gönder|getir|at)\w*"
_WIN_OBJ = r"(?:\s*(?:penceresini|penceresi|pencereyi|pencere))?"


def _layout(t: str) -> Intent | None:
    """Kaybolan pencereler ve çalışma düzenleri (çekilme/müzik/uygulama kurallarından önce bakılır)."""
    if re.search(r"(kaybol\w*|ekran dışında\w*|görünmeyen) pencere|pencereleri (ekrana|geri) getir", t):
        return Intent("window_rescue")
    m = re.match(r"(?:çalışma )?düzen(?:imi|i)?(?: olarak)?(?: (.+?) (?:adıyla|diye|olarak))? kaydet$|"
                 r"(.+?) düzeni(?:ni)? kaydet$", t)
    if m:
        return Intent("layout_save", {"name": m.group(1) or m.group(2) or "çalışma"})
    m = re.match(r"(?:(.+?) )?düzen(?:imi|ini|i)? (?:aç|yükle|kur|geri getir|uygula)\w*$", t)
    if m:
        return Intent("layout_load", {"name": m.group(1) or "çalışma"})
    return None


def _window(t: str) -> Intent | None:
    m = re.match(rf"^(.*?){_WIN_OBJ}\s*(?:(sağ|sol|diğer|öbür|ikinci|birinci|ana|laptop|asıl) )?"
                 rf"(?:ekran|monitör)\w* {_PLACE_VERB}$", t)
    if m and m.group(2):
        screen = {"öbür": "diğer", "ikinci": "2", "birinci": "1", "laptop": "ana", "asıl": "ana"}.get(m.group(2), m.group(2))
        name = re.sub(r"^(bu|şu|aktif)$", "", m.group(1).strip())
        return Intent("window_place", {"where": "monitor", "screen": screen, "name": _strip_case(name)})
    m = re.match(rf"^(.*?){_WIN_OBJ}\s*(?:ekranın )?(sol|sağ)(?:a| yarı\w*| tarafa| tarafına)? {_PLACE_VERB}$", t)
    if m:
        name = re.sub(r"^(bu|şu|aktif)$", "", m.group(1).strip())
        return Intent("window_place", {"where": "left" if m.group(2) == "sol" else "right", "name": _strip_case(name)})
    for pat, action in _WIN_VERBS:
        m = re.search(rf"^(.*?)\s*(?:penceresini|penceresi|pencereyi|pencere)?\s*(?:{pat})", t)
        if m:
            name = re.sub(r"^(bu|şu|aktif|açık|şimdiki)$", "", m.group(1).strip())
            name = "" if "önceki" in name else name
            return Intent("window", {"action": action, "name": _strip_case(name) if name else ""})
    m = re.match(r"(.+?)(ya|ye|a|e) geç$", t)
    if m and "mod" not in t:
        name = "" if "önceki" in m.group(1) else _strip_case(m.group(1))
        return Intent("window", {"action": "focus", "name": name})
    return None


# ---------- dosyalar ----------
_FILE_WORD = re.compile(r"\b(dosya|belge|pdf|word|excel|tablo|sunum|powerpoint|fotoğraf|resim|ekran görüntü|video|"
                        r"zip|arşiv|yükleyici|metin)\w*")
_DOC_NOUN = re.compile(r"\b(rapor|fatura|sözleşme|ödev|özgeçmiş|cv|makale|tez|dekont|makbuz|bilet)\w*")  # ad olarak aranır
_FILE_VERB = re.compile(r"\b(bul|ara|göster|listele|getir)(ur|ır|abilir)?( (musun|mısın|misin))?( bana)?$")
_FILE_KINDS = ["ekran görüntü", "powerpoint", "fotoğraf", "yükleyici", "excel", "tablo", "sunum", "resim", "video",
               "arşiv", "word", "metin", "zip", "pdf", "müzik", "şarkı", "belge"]
_FILE_DAYS = [(r"\bbugün", 1), (r"\bdün", 2), (r"bu hafta", 7), (r"geçen hafta", 14), (r"bu ay", 31)]
_FILE_FOLDERS = [(r"\bindir", "Downloads"), (r"masa ?üstü", "Desktop"), (r"belgelerim", "Documents")]
_FILE_FILLER = re.compile(r"\b(bana|bir|tüm|bütün|adlı|adında|isimli|olan|en|son|ki|şu|o|bu|benim|lütfen|"
                          r"içinde|geçen|yazan|hafta|ay|ne|neydi|hangisi|aç|ve)\b")


def _folder_watch(t: str) -> Intent | None:
    """ "İndirilenlere yeni pdf gelince haber ver", "masaüstünü izlemeyi bırak", "hangi klasörleri izliyorsun"."""
    if re.search(r"hangi klasör\w* izliyorsun|klasör izleme\w* (ne durumda|neler)", t):
        return Intent("watch_status")
    folder = next((key for pat, key in _FILE_FOLDERS if re.search(pat, t)), None)
    if re.search(r"izleme\w* (bırak|kapat|durdur)|izlemeyi kes", t):
        return Intent("watch_stop", {"folder": folder or ""})
    if folder and re.search(r"(gelince|inince|eklenince|düşünce|gelirse|inerse)\b.*\b(haber ver|söyle|bildir)|\bizle\b", t):
        kind = next((k for k in _FILE_KINDS if k in t), "")
        return Intent("watch_add", {"folder": folder, "kind": kind})
    return None


def _fault_kind(t: str) -> str:
    for kind, pat in (("mikrofon", r"mikrofon"), ("wifi", r"w[iı] ?f[iı]|kablosuz|internet"),
                      ("bluetooth", r"bluetooth"), ("donma", r"\bdon(ma|du|arsa|uyor)|takıl|kitlen|kilitlen")):
        if re.search(pat, t):
            return kind
    return ""


def _fault(t: str) -> Intent | None:
    """'Oyun dondu, bir bak' / 'bir daha olursa sebebini göster' / 'donma izlemeyi bırak'."""
    m = re.search(r"\b(arıza|donma|mikrofon|w[iı] ?f[iı]|bluetooth)\w* izlemey?i? (bırak|durdur|kapat)", t)
    if m:
        return Intent("fault_stop", {"kind": _fault_kind(m[1]) if m[1] != "arıza" else ""})
    if re.search(r"\b(bir daha|tekrar|yine)\b.{0,25}\b(olursa|ederse|donarsa|koparsa|kesilirse|kaybolursa|giderse)\b|"
                 r"^(mikrofon\w* kesilirse|w[iı] ?f[iı]\w* koparsa|bluetooth\w* (giderse|kaybolursa)|"
                 r"(oyun\w*|bilgisayar\w*) donarsa|donma olursa)\b", t) and \
            re.search(r"sebebini|nedenini|haber ver|göster|yakala|söyle|bildir|izle", t):
        h = re.search(r"(\d+) saat", t)
        return Intent("fault_watch", {"kind": _fault_kind(t), "hours": int(h[1]) if h else 6})
    if re.match(r"(oyun\w*|bilgisayar\w*|ekran\w*|pc)\s+(dondu|donuyor|takıldı|takılıyor|kitlendi|kilitlendi|"
                r"kasıyor|kastı)\b", t):
        return Intent("freeze_check")
    return None


# kesme işaretinden sonraki ek, ardından uygulama fiili gelirse atılır (ad kurulu olmasa da aynı kalsın)
# ---------- komut olmayan cümleleri ayırma ----------
_APOS_SUFFIX = re.compile(r"(\w)['’](?:n?[ıiuü]|y[ıiuü]|n?[ae]|y[ae])(?=\s+(?:aç|kapat|kapa|başlat|çalıştır|kur|"
                          r"kaldır|güncelle|onar|küçült|büyüt|öne getir|yeniden başlat)\b)", re.I)


# komut fiilleri: olumsuz emir ("kapatma") ya da geçmiş/süren zaman ("açtı", "açıyor") komut sayılmaz
_CMD_VERB = r"(?:aç|kapat|kapa|kıs|sustur|durdur|duraklat|başlat|çalıştır|kilitle|yükselt|artır|azalt|düşür|küçült|" \
            r"büyüt|kaldır|sil|kur|yeniden başlat|geç|oynat|çal|dinle|kapan|açıl)"


def _negated(t: str) -> bool:
    """Cümle olumsuz emirle bitiyor mu: 'Chrome'u açma', 'bilgisayarı kapatma', 'sesi kısma'. Engel listeleri
    ('bu sanatçıyı açma', 'oyunları güncelleme', 'açılışta çalışmasın') kendi kurallarında kalır."""
    if re.search(r"sanatçı|şarkıcı|türü|türünü|açılış|başlangıç|güncelleme\b|sorma\b|haber verme|bir daha", t):
        return False
    return bool(re.search(rf"\b{_CMD_VERB}(?:ma|me)(?:yın|yin|sın|sin)?[.!]?$", t))


_SUBJECT = re.compile(r"\b(kızım|oğlum|annem|babam|eşim|kardeşim|arkadaşım|biri|birisi|çocuk\w*|o|onlar|ben|sen|"
                      r"dün|az önce|demin|bugün|sabah|akşam|herkes|kim)\b")


_DIALOG_REVIEW = re.compile(r"\bson konuşma(mız|mıza|yı)\b.*\b(bak|incele|kontrol et)|\b(az önce|demin|en son) (ne|neyi) "
                            r"(duydun|anladın)|\b(neden|niye) (öyle|böyle|bunu) (cevap verdin|dedin|yaptın)|"
                            r"\bbeni nasıl anladın|\bne duydun\b")
_MUSIC_OBJECTION = re.compile(r"\b(müzik|şarkı|parça|ilahi|türkü|rap|pop|rock|arabesk|klasik|caz)\w*\b.*"
                              r"(\bne alaka|\bbunu (istemedim|açmanı istemedim)|\bbu (ne|nasıl) (şarkı|müzik)|"
                              r"\b(dedim|istedim|istemiştim)\b.*\b(niye|neden|ne alaka|bu ne)\b)")


def _conditional(t: str) -> bool:
    """Komut fiili şart/zaman ekiyle yan cümlede: 'kapatırsam … kalır mı', 'açınca ne olur', 'silersem geri gelir mi'."""
    return bool(re.search(rf"\b{_CMD_VERB}\w*(?:[ıiuü]?r?s[ae](?:m|n|k|nız|niz)?|[ıiuü]?nca|[ıiuü]?nce|[ıiuü]?rken)\b", t)
                and not re.search(rf"\b{_CMD_VERB}\w*$", t.rstrip("?.! ")))


def _statement(t: str) -> bool:
    """Anlatım, komut değil: 'kızım sesi açtı', 'bilgisayar kapandı', 'dün müzik dinledim'.
    Whisper kısa emirleri bazen geçmiş zaman yazar ('sesi yükseltti', 'önceki şarkıyı çaldı'): öznesiz kısa cümle
    komut sayılır. 'kapandı', 'açıldı' gibi kendiliğinden olan fiiller hiçbir zaman komut değildir."""
    if re.search(r"\b(mı|mi|mu|mü|mısın|misin|ne|neden|niye|nasıl)\b|\?$", t):
        return False
    if re.search(r"\b(kapan|açıl)(dı|mış|ıyor)\w*$", t):
        return True
    past = re.search(rf"\b{_CMD_VERB}(?:tı|ti|tu|tü|dı|di|du|dü|ıyor|iyor|uyor|üyor|mış|miş|muş|müş)\w*$", t)
    return bool(past) and (bool(_SUBJECT.search(t)) or len(t.split()) > 6)


_COUNT = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}


# ---------- uzun işler ve dosya işlemleri ----------
def _long_task(t: str) -> Intent | None:
    """Uzun arka plan işleri (tools/tasks.py)."""
    if re.search(r"\bağır işleri (beklet|duraklat|durdur)\w*|\barka plan işlerini (beklet|duraklat)\w*", t):
        return Intent("tasks_pause", {"game": bool(re.search(r"\boyun", t))})
    if re.fullmatch(r"(?:arka plan )?işler(?:e|ine) devam(?: et)?|işleri sürdür|"
                    r"(?:yedeklemeye|dönüştürmeye) devam(?: et)?", t):
        return Intent("tasks_resume")
    if re.fullmatch(r"(?:her şeyi|hepsini|tüm işleri|bütün işleri|arka plan işlerini) durdur", t):
        return Intent("tasks_stop")
    m = re.fullmatch(r"(?:(.+?) klasörünü|(?:bu|şu) klasörü) yedekle", t)
    if m:
        return Intent("task_backup", {"folder": m[1] or ""})
    m = re.fullmatch(r"(bunları|onları|bu videoları|bu videoyu|bunu) (?:mp4(?:'?e|'?ye)? )?(?:dönüştür|çevir)\w*", t)
    if m:
        return Intent("task_convert", {"recent": True, "n": None if "ları" in m[1] else 1})
    m = re.fullmatch(r"(?:(.+?)(?:daki|deki|taki|teki) )?(?:(?:en )?son )?(\d+|" + "|".join(_COUNT) +
                     r")? ?video(yu|ları) (?:mp4(?:'?e|'?ye)? )?(?:dönüştür|çevir)\w*", t)
    if m:
        n = int(m[2]) if m[2] and m[2].isdigit() else _COUNT.get(m[2] or "", None if m[3] == "ları" else 1)
        return Intent("task_convert", {"folder": m[1] or "", "n": n})
    return None


def _file_operation(raw: str) -> Intent | None:
    t = fold(raw)
    if re.search(r"\bkalıcı (?:olarak )?sil\w*\b", t):
        return Intent("dangerous")
    if re.fullmatch(r"(?:son )?(dosya işlemini|taşımayı|kopyalamayı|yeniden adlandırmayı) geri al", t):
        kind = {"taşımayı": "move", "kopyalamayı": "copy", "yeniden adlandırmayı": "rename"}
        return Intent("file_undo", {"kind": kind.get(t.removeprefix("son ").removesuffix(" geri al"), "")})
    if re.fullmatch(r"(kopya|özdeş|yinelenen) dosyaları (bul|listele)", t):
        return Intent("file_dupes")
    raw = raw.strip().rstrip(" .!?")
    m = re.fullmatch(r"(?:(.+?)\s+)?(?:adını|ismini)\s+(.+?)\s+(?:yap|olarak değiştir)", raw, re.I)
    if not m:
        m = re.fullmatch(r"(.+?)\s+(.+?)\s+olarak yeniden adlandır", raw, re.I)
    if m:
        return Intent("file_rename", {"source": m[1] or "bu dosya", "name": m[2].strip("\"'“”")})
    m = re.fullmatch(r"(.+?)\s+(\S+|masa üstü\S*)\s+(kopyala|taşı)", raw, re.I)
    if m:
        return Intent("file_copy" if fold(m[3]) == "kopyala" else "file_move",
                      {"source": m[1], "folder": m[2]})
    m = re.fullmatch(r"(.+?)\s+(?:(?:geri dönüşüm kutusuna|çöp kutusuna|çöpe) at|sil)", raw, re.I)
    if m and (not t.endswith(" sil") or _FILE_WORD.search(t) or _DOC_NOUN.search(t)
              or "." in m[1] or fold(m[1]) in ("bunu", "şunu", "onu")):
        return Intent("file_trash", {"source": m[1]})
    return None


def _file(t: str) -> Intent | None:
    m = re.search(r"\biçinde (.+?) (geçen|yazan)\b", t)
    latest = re.fullmatch(r"(en )?son indirdiğim (dosya|şey)\w*( ne(ydi)?| hangisi| (aç|göster|bul)\w*)?", t)
    if not latest and not (_FILE_VERB.search(t) and (m or _FILE_WORD.search(t) or _DOC_NOUN.search(t))):
        return None
    a: dict = {"open": bool(latest and t.endswith(("aç", "açar mısın")))}
    if latest:
        return Intent("file_find", {**a, "folder": "Downloads", "newest": True})
    if m:
        a.update(words=m.group(1), content=True)
    a["kind"] = next((k for k in _FILE_KINDS if re.search(rf"\b{k}", t) and not (k == "belge" and "belgelerim" in t)),
                     "")
    a["days"] = next((d for p, d in _FILE_DAYS if re.search(p, t)), None)
    a["folder"] = next((f for p, f in _FILE_FOLDERS if re.search(p, t)), "")
    if a["kind"] == "ekran görüntü" and not a["folder"]:
        a["folder"] = "Pictures"                             # Windows ekran görüntülerini Resimler'e kaydeder
    a["newest"] = bool(re.search(r"\b(en )?son\b", t))
    if not m:
        rest = _FILE_VERB.sub("", t)
        for p in [_FILE_WORD.pattern, *[p + r"\w*" for p, _ in _FILE_DAYS + _FILE_FOLDERS],
                  *[rf"\b{k}\w*" for k in _FILE_KINDS], r"\b\w*(dki|deki|daki|teki|taki|ki)\b"]:
            rest = re.sub(p, " ", rest)
        a["words"] = " ".join(_FILE_FILLER.sub(" ", rest).split())
    return Intent("file_find", a)


# ---------- ad ayıklama ----------
_PROVINCES = set("""adana adıyaman afyon afyonkarahisar ağrı aksaray amasya ankara antalya ardahan artvin aydın balıkesir
bartın batman bayburt bilecik bingöl bitlis bolu burdur bursa çanakkale çankırı çorum denizli diyarbakır düzce edirne elazığ
erzincan erzurum eskişehir gaziantep antep giresun gümüşhane hakkari hatay ığdır ısparta istanbul izmir kahramanmaraş maraş
karabük karaman kars kastamonu kayseri kırıkkale kırklareli kırşehir kilis kocaeli konya kütahya malatya manisa mardin mersin
muğla muş nevşehir niğde ordu osmaniye rize sakarya samsun siirt sinop sivas şanlıurfa urfa şırnak tekirdağ tokat trabzon
tunceli uşak van yalova yozgat zonguldak""".split())


def _city(before: str) -> str:
    """"istanbulda bugün", "ankara için", "izmir de" → şehir; yoksa boş (hava servisi konumu kendi bulur)."""
    words = before.split()
    for i, w in enumerate(words):
        if w in ("burada", "orada", "dışarıda", "bugün", "yarın", "şu", "an"):
            continue
        if i + 1 < len(words) and words[i + 1] in ("da", "de", "için"):
            return w
        m = re.fullmatch(r"(\w{3,}?)(n?[dt][ae])", w)
        if m:
            return m.group(1)
    return ""


def _strip_case(name: str) -> str:
    """"uygulamasını" gibi sözcükleri at; belirtme ekini (Defteri'ni, Chrome'u) apps.resolve çözer."""
    return re.sub(r"\b(uygulamasını|uygulaması|programını|programı)$", "", name).strip()


def _strip_store(name: str) -> str:
    """"Epic Games'ten Battlefield 6" → "Battlefield 6"."""
    m = re.match(r"(?:epic(?: games)?|steam|ea(?: app| uygulaması)?|origin)'?(?:[dt][ae]n|[dt][ae]) (.+)", name)
    return m.group(1) if m else name


# ---------- araçları çalıştırma ----------
def _perf():
    from tools import control_center, powerplan
    return control_center if control_center.installed() else powerplan


def _diag():
    from tools import diagnose
    return diagnose


def _q():
    from tools import quick
    return quick


def run(intent: Intent) -> Result | None:
    """Aracı çalıştır. Sohbet/özel durumlar için None (çağıran halleder)."""
    import config
    from tools import apps, audiodev, backup, control_center, device, disk, fileops, media, music, netinfo, power
    from tools import docs, events, folderwatch, startup_apps, system, updates, volume, web, winmaint
    from tools import windows as win

    a = intent.args
    table = {
        "doc_create": lambda: docs.doc_create(a["name"], a["content"]),
        "sheet_create": lambda: docs.sheet_create(a["name"], a["columns"]),
        "file_undo": lambda: fileops.undo(a.get("kind", "")),
        "file_dupes": fileops.dupes,
        "backup_make": backup.backup,
        "backup_verify": lambda: backup.use_latest(backup.verify),
        "backup_list": backup.latest if a.get("latest") else backup.list_backups,
        "backup_restore": lambda: backup.use_latest(
            backup.extract_to_side if a.get("extract") else backup.restore_plan, yesterday=a.get("yesterday", False)),
        "updates_check": updates.check,
        "startup_list": startup_apps.list_apps,
        "slow_boot": startup_apps.slow_boot,
        "recent_changes": startup_apps.recent_changes,
        "win_updates": winmaint.windows_updates,
        "win_night": winmaint.night_plan,
        "gpu_driver": winmaint.gpu_driver,
        "device_problem": lambda: winmaint.device_problem(a["name"]),
        "bios_info": winmaint.bios,
        "apps_installed": lambda: updates.find(a["name"], version=a.get("version", False)) if a.get("name")
        else updates.installed(),
        "audio_devices": audiodev.status_say if a.get("status") else audiodev.devices,
        "audio_switch": lambda: audiodev.set_default(a["kind"], a["name"]),
        "net_status": netinfo.status,
        "volume_set": lambda: volume.set_level(a["pct"]),
        "volume_change": lambda: volume.change(a["delta"]),
        "media_volume": lambda: volume.media_set(a["pct"]) if "pct" in a else volume.media_change(a["delta"]),
        "volume_get": lambda: Result(True, f"Ses yüzde {volume.get()}."),
        "mute": lambda: volume.mute(True),
        "unmute": lambda: volume.mute(False),
        "media_pause": media.pause,
        "media_resume": media.resume,
        "media_next": lambda: media.skip("next"),
        "media_prev": lambda: media.skip("prev"),
        "media_what": media.what_is_playing,
        "music_app": music.open_app,
        "music_play": lambda: music.play(a["query"]),
        "music_previous": music.play_previous,
        "watch_add": lambda: folderwatch.add(a["folder"], a["kind"]),
        "watch_stop": lambda: folderwatch.remove(a["folder"]),
        "watch_status": folderwatch.status,
        "music_block": lambda: music.block(a["kind"], a["value"]),
        "music_like": lambda: music.feedback(True),
        "music_dislike": lambda: music.feedback(False),
        "perf_set": lambda: _perf().set_mode(a["mode"]),
        "perf_status": lambda: _perf().status(),
        "oc_set": lambda: control_center.set_oc(a["on"]) if control_center.installed()
        else Result(False, "Bu bilgisayarda hız aşırtma ayarı yok."),
        "weather": lambda: web.weather(a["city"], a.get("day", 0)),
        "fx": lambda: web.fx(a["name"]),
        "news": web.headlines,
        "recycle_bin": apps.open_recycle_bin,
        "calc": lambda: _q().calc(a["text"]),
        "convert": lambda: _q().convert(a["text"]),
        "countdown": lambda: _q().countdown(a["text"]),
        "chance": lambda: _q().chance(a["kind"], a.get("low", 1), a.get("high", 100)),
        "cpu": system.cpu,
        "gpu": system.gpu,
        "uptime": system.uptime,
        "internet": system.internet,
        "diag_slow": lambda: _diag().slow(),                 # teşhis ağır içe aktarır (ses kartı): yalnız gerekince
        "diag_mic": lambda: _diag().mic(),
        "diag_network": lambda: _diag().network(),
        "what_happened": lambda: events.explain(**a),
        "diag_wake": lambda: _diag().wake_report(config.resolve("data/mira.log"), config.resolve("data/uyandirma")),
        "app_wont_open": lambda: _diag().app_wont_open(a["name"]),
        "after_sleep": lambda: _diag().after_sleep(a["name"]),
        "folder_open": lambda: apps.open_folder(a["name"]),
        "brightness_set": lambda: device.set_brightness(a["pct"]),
        "brightness_change": lambda: device.change_brightness(a["delta"]),
        "brightness_get": device.brightness_status,
        "windows_theme": lambda: device.set_windows_theme(a["light"]),
        "radio": lambda: device.set_radio(a["kind"], a["on"]),
        "radio_status": device.radio_status,
        "airplane": lambda: device.airplane(a["on"]),
        "night_light": lambda: device.night_light(a["on"]),
        "dnd": lambda: device.do_not_disturb(a["on"]),
        "lock": device.lock,
        "screenshot": device.screenshot,
        "temp": system.temperature,
        "window": lambda: win.act(a["action"], a["name"]),
        "window_place": lambda: win.place(a["where"], a["name"], a.get("screen", "")),
        "window_rescue": win.rescue,
        "disk_overview": disk.overview,
        "disk_plan": lambda: disk.plan(a.get("gb", 0)),
        "disk_installers": lambda: disk.installer_report(disk.installers()),
        "game_move": lambda: disk.game_move(a.get("name", "")),
        "layout_save": lambda: win.layout_save(a["name"], config.resolve("data/duzenler.json")),
        "layout_load": lambda: win.layout_load(a["name"], config.resolve("data/duzenler.json")),
        "unsupported": lambda: Result(False, f"{a['what'].capitalize()} henüz elimde değil, bunu yapamıyorum."),
        "dangerous": lambda: Result(False, "Kalıcı silme yapmıyorum, çöp kutusuna atabilirim."),
        "power_cancel": power.cancel,
        "memory": system.memory,
        "top_memory": system.top_memory,
        "battery": system.battery,
        "disk": system.disk,
        "time": system.time_now,
        "date": system.date_today,
        "show_desktop": lambda: (win.minimize_all(), Result(True, "Masaüstü."))[1],
        "app_open": lambda: apps.open_app(a["name"]),
        "app_for_type": lambda: apps.open_for_type(a["kind"]),
        "app_close": lambda: apps.close_app(a["name"]),
    }
    fn = table.get(intent.name)
    if fn is None:
        return None
    try:
        return fn()
    except Exception as e:                      # araç hatası Mira'yı düşürmesin
        return Result(False, "Bunu yaparken bir hata oldu.", f"{type(e).__name__}: {e}")


# ---------- aynı anda birden fazla komut ----------
_JOIN = re.compile(r"\s*(?:,|;|[.!?](?=\s)|\bve\b|\bdaha sonra\b|\bsonra da\b|\bsonra\b|\bardından\b|\bbir de\b)\s*", re.I)
_SINGLE_ONLY = {"chat", "empty", "research", "narrate", "unsupported"}


_LATER = re.compile(r"^(.+?) ((?:bu )?akşama|geceye|yarına|sabaha|yarın sabaha) (?:bırak|ertele)\w*$")


def _is_task(p: str) -> bool:
    from schedule import parse
    return parse(p) is not None


def split_commands(text: str) -> list[str]:
    """'Sesi aç ve Chrome'u aç' → iki komut. Yalnız her parça tek başına bir komutsa böler ('10 dakika sonra haber
    ver', 'Ali ve Ayşe'ye mesaj' bölünmez). 'Chrome ve Spotify'ı aç': eylem öndeki adlara da verilir."""
    text = re.sub(r"([^,.;!?]+?)\s+(dahil etme|dokunma|hariç tut|karıştırma)\b",           # "oyunları ve sürücüyü
                  lambda m: m.group(1).replace(" ve ", " ile ") + " " + m.group(2), text)  # dahil etme": tek parça
    parts = [p.strip(" .!?") for p in _JOIN.split(text) if p and p.strip(" .!?")]
    if len(parts) < 2:
        return []
    whole = route(text)
    if whole.name == "reminder_set" and whole.args.get("text"):   # "on beş dakikaya hatırlat, çayı al": tek iş
        return []
    if whole.name == "game_prep":                                 # "oyuna geçeceğim, her şeyi kapat": tek iş
        return []
    verb = re.search(r"\s(aç|kapat|başlat|çalıştır|küçült|büyüt)$", fold(parts[-1]))
    out = []
    for k, p in enumerate(parts):
        own = re.search(r"(?:acağım|eceğim|acam|ecem|[ıiuü]yorum|d[ıiuü]m|t[ıiuü]m)$", fold(p))   # kendi anlatısı
        if route(p).name in _SINGLE_ONLY and verb and not own and route(f"{p} {verb.group(1)}").name not in _SINGLE_ONLY:
            p = f"{p} {verb.group(1)}"
        last = k == len(parts) - 1
        if route(p).name in _SINGLE_ONLY and k and _LATER.match(fold(p)):     # "VS Code'u akşama bırak": önceki eylem
            prev = re.search(r"(\w+)$", fold(out[-1] if out else parts[k - 1]))
            m = _LATER.match(fold(p))
            p = f"{m.group(1)} {prev.group(1)} {m.group(2)}" if prev else p
        if route(p).name in _SINGLE_ONLY and _is_task(p):
            out.append(p)
            continue
        if route(p).name in _SINGLE_ONLY and not (last and route(p).name in ("chat", "research")):
            return []                                # son parça sohbet olabilir: "sesi kıs ve bir fıkra anlat"
        out.append(p)
    return out
