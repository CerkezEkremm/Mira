"""Mira'nın kalıcı hafızası (data/hafiza.json):

- profil: kullanıcının Ayarlar → Hafıza'da doldurduğu bilgiler (ad, Mira'yla ilişkisi, işi, sevdikleri...)
- facts : sohbette "şunu hatırla" dediği kısa bilgiler

Sohbet modeline her mesajda sistem metniyle verilir; böylece Mira kullanıcıyı tanır. Pencere (Ayarlar) ve asistan
ayrı nesneler kullanabilir: dosya değişince her nesne yeniden okur.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

import config

MAX_FACTS = 60
# profil alanları: (anahtar, Ayarlar'daki başlık, sistem metnindeki karşılığı)
PROFILE_FIELDS = [
    ("name", "Adın", "Adı"),
    ("city", "Yaşadığın şehir", "Yaşadığı şehir"),
    ("relation", "Mira için kimsin", "Seninle ilişkisi"),
    ("work", "Ne iş yaparsın", "Yaptığı işler"),
    ("likes", "Sevdiklerin", "Sevdikleri"),
    ("dislikes", "Sevmediklerin", "Sevmedikleri"),
    ("routine", "Günün nasıl geçer", "Günlük düzeni"),
    ("notes", "Mira'nın bilmesi gereken başka şeyler", "Diğer notlar"),
]
_DAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
_MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


class Memory:
    def __init__(self, path: Path | None = None):
        self.path = path or config.resolve("data/hafiza.json")
        self._lock = threading.Lock()
        self._mtime = None
        self.profile: dict[str, str] = {}
        self.facts: list[str] = []
        self._load()

    # ---------- dosya ----------
    def _load(self) -> None:
        try:
            st = self.path.stat()
        except OSError:
            return
        mtime = (st.st_mtime_ns, st.st_size)             # yalnız saat yetmez: art arda iki yazım aynı anda olabilir
        if mtime == self._mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, list):                       # eski biçim: yalnız bilgi listesi
            data = {"facts": data}
        self.profile = {k: str(v) for k, v in data.get("profile", {}).items() if v}
        self.facts = [str(f) for f in data.get("facts", [])]
        self._mtime = mtime

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"profile": self.profile, "facts": self.facts}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(self.path)                            # yarım yazılmış dosya kalmasın
        st = self.path.stat()
        self._mtime = (st.st_mtime_ns, st.st_size)

    # ---------- değiştirme ----------
    def set_profile(self, profile: dict) -> None:
        keys = {k for k, _, _ in PROFILE_FIELDS}
        with self._lock:
            self._load()
            self.profile = {k: str(v).strip() for k, v in profile.items() if k in keys and str(v).strip()}
            self._save()

    def add(self, fact: str) -> None:
        fact = fact.strip().rstrip(".")
        if not fact:
            return
        with self._lock:
            self._load()
            self.facts = [f for f in self.facts if f.lower() != fact.lower()][-(MAX_FACTS - 1):] + [fact]
            self._save()

    def forget(self, needle: str) -> int:
        """`needle` geçen bilgileri sil; kaç tane silindiğini döndür. Boş needle: tüm bilgiler (profil kalır)."""
        with self._lock:
            self._load()
            keep = [f for f in self.facts if needle and needle.lower() not in f.lower()]
            n = len(self.facts) - len(keep)
            self.facts = keep
            self._save()
            return n

    def remove(self, fact: str) -> None:
        """Tam eşleşen tek bilgiyi sil (Ayarlar'daki çarpı)."""
        with self._lock:
            self._load()
            self.facts = [f for f in self.facts if f != fact]
            self._save()

    # ---------- okuma ----------
    def snapshot(self) -> dict:
        with self._lock:
            self._load()
            return {"profile": dict(self.profile), "facts": list(self.facts),
                    "fields": [{"key": k, "label": label} for k, label, _ in PROFILE_FIELDS]}

    def context(self, now: dt.datetime | None = None, *, include_clock: bool = True) -> str:
        """Sistem mesajına eklenecek metin: bugünün tarihi/saati, kullanıcının profili ve söyledikleri."""
        self._load()
        now = now or dt.datetime.now()
        part = ("gece" if now.hour < 6 else "sabah" if now.hour < 12 else "öğleden sonra" if now.hour < 18
                else "akşam" if now.hour < 22 else "gece")
        text = ""
        if include_clock:
            text = (f"Şu an {now.day} {_MONTHS[now.month - 1]} {now.year} {_DAYS[now.weekday()]}, saat {now:%H:%M} ({part}). "
                    "Tarihi ve saati yalnız sorulursa ya da gerçekten gerekiyorsa söyle.")
        name = self.profile.get("name")
        if name:
            text += f" Seninle konuşan kişinin adı {name}."
        about = [f"{said}: {self.profile[k].rstrip('.')}" for k, _, said in PROFILE_FIELDS
                 if k != "name" and self.profile.get(k)]
        if about:
            text += " Onun hakkında bildiklerin — " + ". ".join(about) + "."
        if self.facts:
            text += " Sana daha önce söyledikleri (kendi ağzından): " + "; ".join(self.facts) + "."
        if about or self.facts:
            text += " Bu bilgiler arka plan içindir. Kullanıcının son sözüyle doğrudan ilgiliyse yararlan."
        return text.strip()
