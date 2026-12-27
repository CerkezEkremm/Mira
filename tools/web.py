"""İnternet: hava durumu (wttr.in), döviz (Frankfurter / Avrupa Merkez Bankası), araştırma (Vikipedi + Google Haberler RSS).

Hepsi ücretsiz ve anahtarsız. Arama sonuçlarını sohbet modeli kısa bir cevaba çevirir (assistant._research).
"""
from __future__ import annotations

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET

import requests

from tools import Result

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/130.0 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9"}
CURRENCIES = {"dolar": "USD", "euro": "EUR", "avro": "EUR", "sterlin": "GBP", "pound": "GBP", "frank": "CHF",
              "yen": "JPY", "ruble": "RUB"}
OFFLINE = "İnternete bağlanamadım."
NO_CITY = "Hangi şehirde olduğunuzu bilmiyorum. 'Şehrim Ankara' gibi söylerseniz hatırlarım."


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def _news(query: str, n: int, timeout: float) -> list[dict]:
    """Google Haberler RSS: güncel başlıklar (tarihli)."""
    r = requests.get("https://news.google.com/rss/search", params={"q": query, "hl": "tr", "gl": "TR", "ceid": "TR:tr"},
                     headers=_UA, timeout=timeout)
    r.raise_for_status()
    out = []
    for item in re.findall(r"<item>(.*?)</item>", r.text, re.S)[:n]:
        title = _text(re.search(r"<title>(.*?)</title>", item, re.S).group(1))
        date = re.search(r"<pubDate>\w+, (\d+ \w+ \d{4})", item)
        link = re.search(r"<link>(.*?)</link>", item)
        out.append({"title": title, "snippet": f"(haber, {date.group(1)})" if date else "(haber)",
                    "url": link.group(1) if link else ""})
    return out


def _wiki(query: str, n: int, timeout: float) -> list[dict]:
    """Türkçe Vikipedi: en ilgili maddelerin ilk cümleleri."""
    r = requests.get("https://tr.wikipedia.org/w/api.php", headers={"User-Agent": "Mira/1.0 (yerel asistan)"},
                     params={"action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": n,
                             "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exsentences": 3,
                             "inprop": "url", "format": "json"}, timeout=timeout)
    r.raise_for_status()
    pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    return [{"title": p["title"], "snippet": " ".join(p.get("extract", "").split()), "url": p.get("fullurl", "")}
            for p in pages if p.get("extract")]


def article(topic: str, sentences: int = 8, timeout: float = 8.0) -> dict | None:
    """Konunun Türkçe Vikipedi maddesinin başı, sesli okunacak cümleler hâlinde: {title, sentences, url}."""
    r = requests.get("https://tr.wikipedia.org/w/api.php", headers={"User-Agent": "Mira/1.0 (yerel asistan)"},
                     params={"action": "query", "generator": "search", "gsrsearch": topic, "gsrlimit": 1,
                             "prop": "extracts|info", "explaintext": 1, "exlimit": 1, "inprop": "url",
                             "format": "json"}, timeout=timeout)
    r.raise_for_status()
    for page in r.json().get("query", {}).get("pages", {}).values():
        out = spoken_sentences(page.get("extract", ""), sentences)
        if out:
            return {"title": page["title"], "sentences": out, "url": page.get("fullurl", "")}
    return None


def spoken_sentences(extract: str, n: int) -> list[str]:
    """Başlıklar, parantez içleri, liste girişleri ve kelime kökeni bölümü atılır; ilk n cümle."""
    out: list[str] = []
    skip = False
    for line in extract.splitlines():
        line = line.strip()
        if line.startswith("=="):
            skip = bool(re.search(r"etimoloji|köken|adlandırma|terminoloji", line, re.I))
            continue
        if skip or not line.endswith((".", "!", "?")):
            continue
        while (short := re.sub(r"\s*[(\[][^()\[\]]*[)\]]", "", line)) != line:
            line = short
        parts = re.split(r"(?<=[^\W\d_]{3}[.!?])\s+(?=[A-ZÇĞİÖŞÜ])", line)
        out += [" ".join(p.split()) for p in parts]
        if len(out) >= n:
            break
    return out[:n]


def search(query: str, n: int = 6, timeout: float = 10.0) -> list[dict]:
    """[{title, snippet, url}]: Vikipedi + Google Haberler, aynı anda sorgulanır. İkisi de düşerse hata fırlatır."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(_wiki, query, 2, timeout), pool.submit(_news, query, n, timeout)]
    out, errors = [], []
    for job in jobs:
        try:
            out += job.result()
        except (requests.RequestException, ValueError) as e:
            errors.append(e)
    if len(errors) == len(jobs):
        raise errors[0]
    return out


def _rain(day: dict) -> str:
    chance = max((int(h.get("chanceofrain", 0)) for h in day.get("hourly", [])), default=0)
    snow = max((int(h.get("chanceofsnow", 0)) for h in day.get("hourly", [])), default=0)
    if snow >= 30:
        return f" Kar ihtimali yüzde {snow}."
    return f" Yağmur ihtimali yüzde {chance}." if chance >= 30 else " Yağmur beklenmiyor."


def weather(city: str = "", day: int = 0, timeout: float = 8.0) -> Result:
    """Şehir boşsa wttr.in internet adresinden konumu bulur. day: 0 bugün, 1 yarın, 2 öbür gün (wttr 3 gün verir)."""
    try:
        r = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}", params={"format": "j1", "lang": "tr"},
                         timeout=timeout)
        r.raise_for_status()
        d = r.json()
    except (requests.RequestException, ValueError) as e:
        return Result(False, OFFLINE, str(e))
    now, days = d["current_condition"][0], d["weather"]
    area = d.get("nearest_area", [{}])[0]
    population = area.get("population", "0")
    if isinstance(population, list):                  # wttr.in eskiden [{"value": "…"}], 2026-12'den beri "114034"
        population = (population or [{"value": "0"}])[0].get("value", "0")
    if not city and str(population) in ("0", ""):     # IP yalnız ülkeyi verdi
        return Result(False, NO_CITY)
    place = " ".join(w[:1].replace("i", "İ").upper() + w[1:] for w in city.split()) if city else area["areaName"][0]["value"]
    if day > 0:
        if day >= len(days):
            return Result(False, f"Hava tahminini yalnız {len(days) - 1} gün sonrasına kadar biliyorum.")
        f = days[day]
        noon = f["hourly"][len(f["hourly"]) // 2] if f.get("hourly") else {}
        desc = (noon.get("lang_tr") or noon.get("weatherDesc") or [{"value": ""}])[0]["value"].lower()
        when = "Yarın" if day == 1 else "Öbür gün"
        return Result(True, f"{place} için {when.lower()} en düşük {f['mintempC']}, en yüksek {f['maxtempC']} derece"
                            f"{', ' + desc if desc else ''}.{_rain(f)}")
    desc = (now.get("lang_tr") or now["weatherDesc"])[0]["value"].lower()
    return Result(True, f"{place} şu an {now['temp_C']} derece, {desc}. Bugün en düşük {days[0]['mintempC']}, "
                        f"en yüksek {days[0]['maxtempC']} derece.{_rain(days[0])}")


def headlines(n: int = 5, timeout: float = 8.0) -> Result:
    """Google Haberler Türkiye ana başlıkları (anahtarsız RSS)."""
    try:
        r = requests.get("https://news.google.com/rss", params={"hl": "tr", "gl": "TR", "ceid": "TR:tr"},
                         timeout=timeout)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except (requests.RequestException, ET.ParseError) as e:
        return Result(False, OFFLINE, str(e))
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        source = (it.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        if title:
            items.append((title, source))
        if len(items) >= n:
            break
    if not items:
        return Result(False, "Şu an haber başlığı alamadım.")
    spoken = " ".join(f"{k}. {t}." for k, (t, _) in enumerate(items[:3], 1))
    return Result(True, f"Öne çıkan haberler: {spoken}", "\n".join(f"• {t} ({s})" for t, s in items))


def fx(name: str, timeout: float = 8.0) -> Result:
    code = CURRENCIES.get(name)
    if code is None:
        return Result(False, f"{name} kurunu bilmiyorum.")
    try:
        r = requests.get("https://api.frankfurter.app/latest", params={"from": code, "to": "TRY"}, timeout=timeout)
        r.raise_for_status()
        rate = r.json()["rates"]["TRY"]
    except (requests.RequestException, ValueError, KeyError) as e:
        return Result(False, OFFLINE, str(e))
    lira, kurus = int(rate), round((rate - int(rate)) * 100)
    return Result(True, f"Bir {name} {lira} lira {kurus} kuruş.", "Avrupa Merkez Bankası verisi, günlük")
