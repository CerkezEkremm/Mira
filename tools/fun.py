"""Fıkra ve bilmece: küçük model bunları iyi uyduramıyor (reddediyor ya da anlamsız oluyor), burada elle yazılmış
kısa ve temiz bir derleme var. Aynısı arka arkaya gelmesin diye son söylenenler hatırlanır."""
from __future__ import annotations

import random
from collections import deque

JOKES = [
    "Temel'e sormuşlar: en sevdiğin mevsim hangisi? Temel demiş ki: hamsi.",
    "Temel bilgisayar almış. Dursun sormuş: ne yapacaksın bununla? Temel: işlerimi yarıya indirecekmiş, iki tane aldım.",
    "Öğretmen sormuş: dünyanın en hızlı şeyi ne? Öğrenci: düşünce. Öğretmen: neden? Öğrenci: aklıma gelir gelmez unutuyorum.",
    "Adamın biri doktora gitmiş: doktor bey, herkes beni görmezden geliyor. Doktor: sıradaki!",
    "Nasreddin Hoca'ya sormuşlar: dünyanın ortası neresi? Hoca: şu an bastığım yer, inanmazsan ölç.",
    "Nasreddin Hoca eşeğini kaybetmiş, şükretmiş. Neden diye sormuşlar. Hoca: iyi ki üstünde değildim, yoksa ben de kaybolurdum.",
    "Temel'e telefon gelmiş: alo, Karadeniz mi? Temel: yok, burası oda, deniz biraz aşağıda.",
    "Dursun fırına gitmiş: ekmek taze mi? Fırıncı: dünkü kadar taze. Dursun: o zaman bugünkünden verin.",
    "Bilgisayar tamircisine sormuşlar: en zor arıza hangisi? Tamirci: klavye ile sandalye arasındaki.",
    "Temel trene binmiş, kondüktör bilet istemiş. Temel: biletim yok ama acelem de yok, ben yürürüm.",
    "Çocuk babasına sormuş: baba, kar neden beyaz? Baba: çünkü renkli olsaydı adı boya olurdu.",
    "İki domates yolda yürüyormuş. Biri ezilmiş, diğeri demiş ki: hadi salça, yetiş!",
    "Adam saatçiye gitmiş: saatim hep geri kalıyor. Saatçi: siz de biraz önden gidin.",
    "Temel uçağa binmiş, hostes sormuş: cam kenarı mı istersiniz? Temel: yok, ben uçmayı içeriden izlerim.",
    "Dursun'a sormuşlar: neden hep gülümsüyorsun? Dursun: fotoğraf çekilecekmiş diye duydum, hazırlıklı olayım.",
    "Nasreddin Hoca kazan ödünç almış, geri verirken içine küçük bir tencere koymuş: kazanınız doğurdu demiş.",
    "Öğretmen sormuş: suyun formülü nedir? Öğrenci: H, I, J, K, L, M, N, O. Öğretmen: o ne? Öğrenci: H'den O'ya.",
    "Temel bakkala gitmiş: bir kilo unutmuş. Bakkal: neyi? Temel: onu da unuttum.",
]

RIDDLES = [
    ("Ağzı var dili yok, durmadan konuşur. Nedir?", "radyo"),
    ("Kat kat yaprak, ne ağaç ne toprak. Nedir?", "kitap"),
    ("Gündüz dolar, gece boşalır. Nedir?", "ayakkabı"),
    ("Benim bir küçük kutum var, açması kapaması yok. Nedir?", "yumurta"),
    ("Yer altında yeşil saçlı kız. Nedir?", "havuç"),
    ("Dışı var içi yok, ses verir dili yok. Nedir?", "davul"),
    ("Ne kadar çok alırsan o kadar büyür. Nedir?", "çukur"),
    ("Islandıkça kurur. Nedir?", "havlu"),
    ("Herkesin var ama kimse göremez, adı söylenince bozulur. Nedir?", "sessizlik"),
    ("Akşam gelir sabah gider, karanlıkta parlar. Nedir?", "yıldız"),
    ("Bir evim var, dört kapısı, girersen çıkamazsın. Nedir?", "satranç tahtası"),
    ("Yürür ama ayağı yok, ağlar ama gözü yok. Nedir?", "bulut"),
    ("Önce yeşil sonra kırmızı, içi su dolu. Nedir?", "karpuz"),
    ("Tik tak eder, hiç uyumaz. Nedir?", "saat"),
]

_recent: deque[str] = deque(maxlen=8)


def _pick(items: list):
    fresh = [i for i in items if str(i) not in _recent] or items
    item = random.choice(fresh)
    _recent.append(str(item))
    return item


def joke() -> str:
    return _pick(JOKES)


def riddle() -> tuple[str, str]:
    return _pick(RIDDLES)
