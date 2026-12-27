"""İki katmanlı dinleme: sabit komutları kısıtlı dilbilgili Vosk tanır, gerisini Whisper.

Neden: Whisper serbest metin yazar ve "ajan modu"nu "ajan mutlu" diye duyabilir. Vosk'a yalnız Mira'nın komut
cümleleri verilince seçim bu listeyle sınırlanır: ya listedeki bir komutu tam ve güvenle duyar ya da hiçbir şey
demez (o zaman söz Whisper'a gider). Vosk CPU'da ~50–150 ms; komutlarda Whisper hiç çalışmaz.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

# ---------- komut cümleleri ----------
_ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]


def number_words(n: int) -> str:
    if n == 100:
        return "yüz"
    return " ".join(w for w in (_TENS[n // 10], _ONES[n % 10]) if w) or "sıfır"


def _expand(template: str) -> list[str]:
    """'sesi (biraz )?aç' gibi değil, basit {a|b} seçenekleri: 'sesi {biraz |}aç' → 2 cümle."""
    m = re.search(r"\{([^{}]*)\}", template)
    if not m:
        return [" ".join(template.split())]
    out = []
    for option in m.group(1).split("|"):
        out += _expand(template[:m.start()] + option + template[m.end():])
    return out


# Bilerek yok: "evet", "onaylıyorum" (kapatma onayı) ve "kod dört" (ajan şifresi). Bunları yalnız daha doğru olan
# Whisper duyarsa geçerli; küçük model ya da düzeltme yanlışlıkla onay veremez.
_TEMPLATES = """
sesi {biraz |}{aç|kıs|artır|azalt|yükselt|düşür}
sesi {kapat|tekrar aç|yarıya indir|sonuna kadar aç|en sona kadar aç}
müziğin sesini {biraz |}{kıs|aç}
hoparlörü sustur
{ses|ses seviyesi} {şu an |}kaç
{müziği|şarkıyı|videoyu} {durdur|duraklat}
{müziği|şarkıyı} devam ettir
{sonraki|önceki} {şarkı|şarkıya geç|şarkıyı çal}
{bir şarkı|müzik|şarkı} aç
ajan {moduna geç|modunu aç|modu}
ajan {modundan çık|modunu kapat}
normal moda geç
{turbo|ofis|dengeli|oyun|özel} {moda|moduna} geç
{hangi moddayız|performans modu ne}
saat kaç
{bugün günlerden ne|bugünün tarihi ne|bugün ayın kaçı}
pil {yüzde |}kaç
bilgisayar şarjda mı
{işlemci|bellek} kullanımı ne kadar
disk alanı ne kadar kaldı
internet bağlantım var mı
{işlemci sıcaklığı|bilgisayar} kaç derece
bilgisayar ne zamandır açık
pencereyi {küçült|büyüt}
bütün pencereleri küçült
masaüstünü göster
ekran görüntüsü al
bilgisayarı {kilitle|kapat|yeniden başlat|uyku moduna al}
oturumu kapat
parlaklığı {biraz |}{artır|azalt}
ekranı karart
gece ışığını {aç|kapat}
rahatsız etme modunu {aç|kapat}
uçak modunu {aç|kapat}
{zamanlayıcıyı|alarmı|hatırlatmayı} iptal et
{zamanlayıcı|alarm} kur
kalan süre ne kadar
{vazgeç|iptal|iptal et|dur|bekle|sus}
tekrar et
{teşekkür ederim|teşekkürler|sağ ol}
{çekilebilirsin|beklemeye dön|arka planda bekle}
iyi geceler{ mira|}
{kendini kapat|mira kendini kapat}
"""


# Yalnız düzeltmede: Vosk'un küçük sözlüğünde olmayan sözcükler (uygulama adları) dilbilgisine girmez.
_SNAP_ONLY = """
en çok {bellek|işlemci} kullanan {program|uygulama} hangisi
{bir |}önceki pencereye geç
bilgisayarı yeniden başlat
kronometreyi {başlat|durdur|sıfırla}
{wifi|bluetooth}{yi|yu} {aç|kapat}
{görev yöneticisini|not defterini|hesap makinesini|komut istemini|denetim masasını|dosya gezginini|ayarları} {aç|kapat|başlat|çalıştır}
{chrome|paint|word|excel|spotify|steam|discord|visual studio code}{u|ı|i|ü|} {aç|kapat|başlat|çalıştır}
{mirayı|kendini} kapat
edge{i|} {aç|kapat}
{kalibrasyon yap|mikrofonu ayarla}
son {sunumu|belgeyi|raporu} bul
{bu|şu} {hata|uyarı|mesaj} ne
"""


def _snap_only() -> list[str]:
    out = []
    for line in _SNAP_ONLY.strip().splitlines():
        out += _expand(line)
    return out


def phrases() -> list[str]:
    out = []
    for line in _TEMPLATES.strip().splitlines():
        out += _expand(line)
    for n in range(5, 101, 5):                       # sayılı komutlar: yüzde beş … yüz
        w = number_words(n)
        out += [f"sesi yüzde {w} yap", f"parlaklığı yüzde {w} yap", f"ekran parlaklığını yüzde {w} yap"]
    for n in (1, 2, 3, 5, 10, 15, 20, 25, 30, 40, 45, 60):
        w = number_words(n)
        out += [f"{w} dakikalık zamanlayıcı kur", f"{w} dakika sonra haber ver"]
    return sorted(set(out))


# ---------- en yakın komuta düzeltme ----------
_ALL = None


def snap(text: str, max_ratio: float = 0.25) -> str:
    """Whisper çıktısı bilinen bir komuta çok yakınsa ("ajan mutlu" → "ajan modu") o komutu ver; değilse aynen.
    Yalnız kısa sözlerde (en çok 7 kelime): uzun cümleler sohbettir, düzeltilmez."""
    global _ALL
    from textutil import fold
    t = re.sub(r"[^\w\s]", " ", fold(text))
    t = re.sub(r"\bwi fi", "wifi", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > 7 or re.search(r"\d", t):    # rakamlı söz düzeltilmez: "yüzde 40" ≠ "yüzde on"
        return text
    last = t.split()[-1]
    if len(last) > 3 and re.search(r"(ma|me)(yın|yin)?$|([dt][ıiuü](m|n|k|nız|niz|lar|ler)?|yor(um|sun|uz|lar)?|"
                                   r"m[ıiuü]ş(tı|tır)?)$", last) and not re.search(r"(dur|tur|dır|tır|dür|tür)$", last):
        return text                                 # "kapatma", "kapandı", "açıyor": olumsuz/anlatım korunur
    if _ALL is None:
        _ALL = sorted(set(phrases() + _snap_only()))
    best, dist = None, 10 ** 9
    for p in _ALL:
        if abs(len(p) - len(t)) > max(3, max_ratio * len(p)):
            continue
        if _flips(t, p) or _numbers(t) != _numbers(p):   # fiil ve sayı asla değişmez ("elli" → "iki" olmaz)
            continue
        if _risky_object(t, p):                         # "Mire'yi kapat" → "wifiyi kapat" olmaz (2026-12-11)
            continue
        d = _lev(t, p)
        if d < dist:
            best, dist = p, d
    if best is None or dist == 0 or dist > max_ratio * len(best):
        return text
    return best


# anlamı değiştiren fiiller: söz bunlardan birini içeriyorsa düzeltme başka birine çeviremez
_VERBS = {"aç", "kapat", "başlat", "çalıştır", "durdur", "duraklat", "artır", "azalt", "kıs", "yükselt", "düşür",
          "kilitle", "küçült", "büyüt", "sustur", "sıfırla", "kur", "iptal"}
_OPPOSITE = {"aç": "kapat", "başlat": "kapat", "çalıştır": "kapat", "artır": "azalt", "yükselt": "düşür", "kıs": "aç",
             "küçült": "büyüt", "kur": "iptal"}


# bilgisayarı etkileyen nesneler: düzeltme bunlara ancak söylenen kelime de açıkça benziyorsa götürebilir
_RISKY = ("wifi", "bluetooth", "bilgisayar", "internet", "ağ")


def _risky_object(t: str, p: str) -> bool:
    obj = p.split()[0]
    if not obj.startswith(_RISKY):
        return False
    said = t.split()[0]
    return _lev(said, obj) > 1 and not said.startswith(obj[:3])


def _flips(t: str, p: str) -> bool:
    """t'deki fiil p'de yoksa ve p karşıt ya da başka bir fiil getiriyorsa True."""
    tw, pw = set(t.split()), set(p.split())
    mine = {w for w in tw if w in _VERBS}
    theirs = {w for w in pw if w in _VERBS}
    if not mine or mine & theirs:
        return False
    return bool(theirs) or any(_OPPOSITE.get(v) in pw or v in {_OPPOSITE.get(x) for x in pw} for v in mine)


_NUMBER_WORDS = set(_ONES + _TENS + ["yüz", "bin", "yarım", "çeyrek"]) - {""}


def _numbers(s: str) -> list[str]:
    return [w for w in s.split() if w in _NUMBER_WORDS]


def _lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# ---------- erken çözümleme ----------
class EarlyText:
    """Konuşma sonu sessizliği (900 ms) sayılırken sözü arka planda çöz; konuşma sürerse sonuç atılır.
    120 kayıtta doğru işlem 480 ms'de 114, 900 ms'de 113. Bütün çözümlemeler tek iş parçacığında sırayla yapılır."""

    AFTER_MS = 480

    def __init__(self, run):
        from concurrent.futures import ThreadPoolExecutor

        self._run = run                      # ses → (metin, güven, ms)
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="çözümleme")
        self._key = self._job = None

    def watch(self, ep) -> None:
        key = ep.quiet_key(self.AFTER_MS)
        if key is None or key == self._key:
            return
        if self._job:
            self._job.cancel()
        self._key, self._job = key, self._pool.submit(self._run, ep.audio())

    def text(self, key, audio: np.ndarray) -> tuple:
        """Söz bitti: aynı konuşma önceden çözüldüyse o sonuç, değilse şimdi çöz."""
        job = self._job if key is not None and key == self._key else None
        self._key = self._job = None
        return (job or self._pool.submit(self._run, audio)).result()


# ---------- tanıyıcı ----------
class CommandListener:
    """Kısıtlı dilbilgili Vosk. transcribe(): komut güvenle duyulduysa onu, değilse Whisper'ın çıktısını verir."""

    MIN_CONF = 0.90          # her kelime için Vosk güveni; gerçek kayıtlarla ayarlandı

    def __init__(self, directory: Path | None, samplerate: int, model=None):
        """model: "Hey Mira" tanıyıcısının yüklü Vosk modeli verilirse yeniden yüklenmez."""
        from vosk import KaldiRecognizer, Model, SetLogLevel
        from win32api import GetShortPathName

        SetLogLevel(-1)
        self._model = model or Model(GetShortPathName(str(directory)))
        self._sr = samplerate
        self._make = KaldiRecognizer
        # küçük Türkçe modelin sözlüğünde olmayan kelimeli komutlar Vosk'a verilmez (Whisper'a kalır)
        self.phrases = {p for p in phrases() if all(self._model.vosk_model_find_word(w) >= 0 for w in p.split())}
        self._grammar = json.dumps([*sorted(self.phrases), "[unk]"], ensure_ascii=False)
        self.hits = 0
        self.last_source = ""
        self.last_raw = self.last_snapped = ""

    @classmethod
    def from_config(cls, cfg: dict) -> CommandListener:
        import config
        return cls(config.resolve(cfg["wake"]["model_path"]), cfg["audio"]["samplerate"])

    def recognize(self, audio_i16: np.ndarray) -> str:
        """Komut cümlesi ya da '' (emin değil)."""
        rec = self._make(self._model, self._sr, self._grammar)
        rec.SetWords(True)
        rec.AcceptWaveform(audio_i16.tobytes())
        words = json.loads(rec.FinalResult()).get("result", [])
        if not words or any(w["word"] == "[unk]" or w["conf"] < self.MIN_CONF for w in words):
            return ""
        text = " ".join(w["word"] for w in words)
        return text if text in self.phrases else ""

    def transcribe(self, audio_i16: np.ndarray, whisper) -> str:
        """Whisper önce gelir; Vosk'un komutu yalnız Whisper bir komut çıkaramadıysa geçer.
        (Vosk "Visual Studio Code'u aç" sözünü bir kez "kod dört" sandı: tek başına güvenilmez.)"""
        from commands import route
        self.last_raw = whisper.transcribe(audio_i16)            # aşamalar "son konuşmamıza bak" için saklanır
        text = self.last_snapped = snap(self.last_raw)
        self.last_source = "whisper"
        if route(text).name not in ("chat", "empty", "research", "unsupported"):
            return text
        command = self.recognize(audio_i16)
        if command:
            self.hits += 1
            self.last_source = "komut"
            return command
        return text
