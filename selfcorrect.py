"""Kullanıcının kendini düzeltmesi ve kısa devam sözleri.

- Aynı cümlede: "Chrome'u aç… yok, Edge'i aç" → yalnız son istek; "Chrome'u aç, pardon Edge" → "Edge'i aç".
- Ardından: "Yok, elli dakika" → az önceki işlem (hatırlatma, zamanlayıcı, ses…) yeni değerle yeniden yapılır.
- "Biraz daha" / "bir tık daha" → az önceki ses/parlaklık değişikliği aynı yönde bir kademe daha.
Hiçbiri bir konuşmadaki itirazı kalıcı tercih olarak kaydetmez.
"""
from __future__ import annotations

import re
import time

from commands import Intent, route
from textutil import fold, tr_lower

# düzeltme işaretleri: cümlenin ortasında, ardından yeni istek gelir
_MARK = re.compile(r"(?:^|[\s,.…;-]+)(?:yok(?: yok)?|hayır|pardon|yanlış söyledim|şey|aslında|dur(?: dur)?|"
                   r"yok canım|değil değil)[\s,.…!-]+")
_CHATTY = ("chat", "empty", "research", "unsupported")
_NUM = r"(?:\d+|bir|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on|yirmi|otuz|kırk|elli|altmış|yetmiş|seksen|doksan|yüz|yarım|buçuk)"
_DURATION = re.compile(rf"((?:{_NUM}\s*)+)\s*(saniye|dakika|saat|gün)\w*")
_PERCENT = re.compile(rf"yüzde\s*((?:{_NUM}\s*)+)")
_MORE = re.compile(r"^(?:biraz|bir tık|bir kademe|azıcık|bi tık|bir az)? ?daha(?: da)?(?: (kıs|azalt|düşür|aç|artır|arttır|"
                   r"yükselt))?$|^(?:bir tık|bir kademe) (?:daha )?(kıs|azalt|düşür|aç|artır|arttır|yükselt)$")
_STEP_INTENTS = ("volume_change", "media_volume", "brightness_change")


def _is_command(text: str) -> bool:
    return route(text).name not in _CHATTY


def inline(text: str) -> str | None:
    """Aynı cümledeki düzeltme: geçerli son isteği döndür; düzeltme yoksa None."""
    t = tr_lower(text).strip(" .!?")                  # kesme işareti korunur: "edge'i aç" → uygulama adı "edge"
    parts = [p.strip(" ,.…") for p in _MARK.split(t)]
    if len(parts) < 2 or not parts[0] or not parts[-1]:
        return None
    before, after = parts[-2], parts[-1]
    if not _is_command(before):                    # "yok canım, bugün yorgunum" gibi sohbet: dokunma
        return None
    if _is_command(after):
        return after
    return _replace(before, after)


def _replace(before: str, after: str) -> str | None:
    """'on beş dakikaya hatırlat' + 'elli dakika' → 'elli dakikaya hatırlat'; 'chrome'u aç' + 'edge' → 'edge aç'."""
    for pat in (_DURATION, _PERCENT):
        new, old = pat.search(after), pat.search(before)
        if new and old:                            # yalnız sayı değişir, ek kalır: "on beş dakikaya" → "elli dakikaya"
            return _put(before, old, new.group(1))
    num = re.fullmatch(rf"((?:{_NUM}\s*)+)", after)
    old = _DURATION.search(before) or _PERCENT.search(before)
    if num and old:                                # "yok, elli": yalnız sayı
        return _put(before, old, num.group(1))
    if len(after.split()) <= 3:                    # "chrome'u aç" + "edge" → nesne değişir, fiil kalır
        it = route(before)
        if it.name in ("app_open", "app_close", "app_install", "app_uninstall", "app_update", "folder_open"):
            verb = before.split()[-1]
            name = re.sub(r"['’]\w+$", "", after)
            candidate = f"{name} {verb}"
            if route(candidate).name == it.name:
                return candidate
    return None


def _put(text: str, m: re.Match, number: str) -> str:
    return (text[:m.start(1)] + number.strip() + " " + text[m.end(1):].lstrip()).strip()


def followup(text: str, last) -> str | None:
    """'Yok, elli dakika' gibi ayrı cümlede düzeltme. last: az önceki Done. Yeni tam komut metni ya da None."""
    t = tr_lower(text).strip(" .!?")
    m = re.search(r"(?:^|[.,!;]\s*|\bvazgeçtim\W*)(?:yok|hayır|pardon|yanlış(?: söyledim)?)[\s,]+([^.!;]+)", t)
    if not m or last is None or time.time() - last.at > 120 or last.intent in _CHATTY:
        return None
    rest = m.group(1).strip(" ,")                  # "Vazgeçtim. Yok elli dakika. Tek hatırlatma kalsın." → "elli dakika"
    if _is_command(rest):                          # "yok, Edge'i aç": zaten tam komut
        return rest
    return _replace(tr_lower(last.text).strip(" .!?"), rest)


def more(text: str, last) -> Intent | None:
    """'Biraz daha' → son kademeli değişiklik aynı yönde; fiil söylendiyse o yönde."""
    t = fold(text).strip(" .!?")
    m = _MORE.match(t)
    if not m or last is None or last.intent not in _STEP_INTENTS or time.time() - last.at > 120:
        return None
    delta = last.args.get("delta")
    if delta is None:
        return None
    verb = m.group(1) or m.group(2)
    if verb:
        delta = -abs(delta) if verb in ("kıs", "azalt", "düşür") else abs(delta)
    return Intent(last.intent, {**last.args, "delta": delta})
