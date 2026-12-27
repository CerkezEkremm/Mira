"""YT Music (Chrome'a yüklü uygulama). "X'i çal": ara → parçayı uygulamada aç → medya oturumundan doğrula.

Arama için internet gerekir (müzik zaten internetten gelir); Mira'nın geri kalanı internetsiz çalışır.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from tools import Result
from tools import media

CHROME_PROXY = r"C:\Program Files\Google\Chrome\Application\chrome_proxy.exe"
APP_ID = "cinhimbnkkaeohfgghhklpknlkffjgod"
HISTORY = Path(__file__).resolve().parents[1] / "data" / "music_history.json"
_yt = None


def _launch(url: str | None = None) -> None:
    args = [CHROME_PROXY, "--profile-directory=Default", f"--app-id={APP_ID}"]
    if url:
        args.append(f"--app-launch-url-for-shortcuts-menu-item={url}")
    subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW)


def _api():
    global _yt
    if _yt is None:
        from ytmusicapi import YTMusic
        _yt = YTMusic(language="tr", location="TR")
    return _yt


def _track(r: dict) -> dict | None:
    if not r.get("videoId"):
        return None
    return {"videoId": r["videoId"], "title": r.get("title", ""),
            "artist": ", ".join(a["name"] for a in r.get("artists") or [])}


def search(query: str) -> dict | None:
    """İlk şarkı sonucu: {videoId, title, artist} ya da None."""
    for filt in ("songs", "videos"):
        for r in _api().search(query, filter=filt, limit=3):
            if t := _track(r):
                return t
    return None


# ruh hali yoksa saate göre arama (YT Music'in gerçek çalma listelerinde aranır)
BLOCKS = HISTORY.with_name("muzik_engel.json")      # "bu sanatçıyı / arabesk türünü bir daha açma"


def blocks() -> dict:
    try:
        return json.loads(BLOCKS.read_text("utf-8"))
    except (OSError, ValueError):
        return {"artists": [], "words": []}


def _blocked(*parts: str) -> bool:
    from textutil import fold
    b, text = blocks(), fold(" ".join(parts))
    return any(fold(a) in text for a in b["artists"] if a) or any(fold(w) in text.split() for w in b["words"] if w)


def block(kind: str, value: str = "") -> Result:
    """Öneriden çıkar. kind: "artist" (çalan şarkının sanatçısı ya da verilen ad) / "word" (tür: arabesk, rap…)."""
    if kind == "artist" and not value:
        n = media.now_playing()
        h = history(1)
        value = (h[-1]["artist"] if h and n and n.title and same_title(h[-1]["title"], n.title) else "") \
            or (n.artist if n and getattr(n, "artist", "") else "")
        if not value:
            return Result(False, "Şu an çalan şarkının sanatçısını bilmiyorum; adını söyler misiniz?")
    if not value:
        return Result(False, "Hangi türü açmayayım? Örneğin arabesk ya da rap.")
    b = blocks()
    key = "artists" if kind == "artist" else "words"
    if value not in b[key]:
        b[key].append(value)
    BLOCKS.parent.mkdir(exist_ok=True)
    BLOCKS.write_text(json.dumps(b, ensure_ascii=False, indent=1), "utf-8")
    return Result(True, f"Tamam, {value} {'sanatçısını' if kind == 'artist' else 'türünü'} bir daha önermeyeceğim.")


def _default_mood(hour: int) -> str:
    return ("sabah enerjik türkçe" if 6 <= hour < 12 else "türkçe pop hit" if 12 <= hour < 18
            else "akşam sakin türkçe" if 18 <= hour < 23 else "gece sakin akustik")


def _religious_audio(*parts: str) -> bool:
    from textutil import fold

    words = set(fold(" ".join(parts)).split())
    return bool(words & {"ilahi", "ilahisi", "ilahiler", "ilahileri", "ilahilerden",
                         "ezan", "vaaz", "hutbe", "mevlit", "mevlid", "tilavet", "nasheed"})


CHROME_HISTORY = Path(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\History"))
_YTM_SUFFIX = re.compile(r"\s*[|-]\s*YouTube Music\s*$")


def listened(n: int = 40, days: int = 60) -> list[dict]:
    """Kullanıcının YT Music'te kendi dinlediği son parçalar (Chrome geçmişinden, en yeni önce)."""
    import shutil
    import sqlite3
    import tempfile
    if not CHROME_HISTORY.exists():
        return []
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "h.db"
        try:
            shutil.copy2(CHROME_HISTORY, copy)
            db = sqlite3.connect(copy)
            since = (time.time() + 11644473600 - days * 86400) * 1_000_000
            rows = db.execute("select u.url, u.title from urls u join visits v on v.url = u.id "
                              "where u.url like 'https://music.youtube.com/watch?v=%' and v.visit_time > ? "
                              "group by u.id order by max(v.visit_time) desc limit ?", (since, n * 2)).fetchall()
            db.close()
        except (OSError, sqlite3.Error):
            return []
    out, ids = [], set()
    for url, title in rows:
        vid = re.search(r"[?&]v=([\w-]{6,})", url)
        title = _YTM_SUFFIX.sub("", title or "").strip()
        if vid and title and title != "YouTube Music" and vid[1] not in ids:
            ids.add(vid[1])
            out.append({"videoId": vid[1], "title": title, "artist": ""})
    return out[:n]


def suggest(mood: str = "", hour: int | None = None) -> dict | None:
    """Gerçek bir şarkı seç (LLM uydurur, ölçüldü: 0/15). Ruh hali yoksa kullanıcının YT Music'te son dinlediklerinden;
    o yoksa beğenilenin radyosundan, o da yoksa ruh haline/saate uyan çalma listesinden. Son 50 parça tekrar edilmez."""
    import random
    seen = {h["videoId"] for h in history(50)} | {h["videoId"] for h in history(500) if h.get("liked") is False}
    liked = [h for h in history(500) if h.get("liked")]
    allow_religious = _religious_audio(mood)

    def eligible(track: dict) -> bool:
        if _blocked(track["title"], track["artist"]):
            return False
        return allow_religious or not _religious_audio(track["title"], track["artist"])

    if not mood:
        mine = {h["videoId"] for h in history(500) if not h.get("liked")}    # Mira'nın kendi seçtikleri değil
        own = [t for t in listened() if t["videoId"] not in mine and eligible(t)]
        if own:
            return random.choice(own[:20])

    pool: list[dict] = []
    if liked and not mood:
        seed = random.choice(liked)["videoId"]
        pool = [t for r in _api().get_watch_playlist(videoId=seed, limit=25)["tracks"][1:]
                if (t := _track(r)) and eligible(t)]
    if not pool:
        q = f"{mood} şarkılar" if mood else _default_mood(time.localtime().tm_hour if hour is None else hour)
        lists = [r for r in _api().search(q, limit=10)
                 if r.get("resultType") == "playlist" and r.get("browseId")
                 and (allow_religious or not _religious_audio(r.get("title") or ""))]
        for pl in lists[:2]:
            pool += [t for r in _api().get_playlist(pl["browseId"], limit=60)["tracks"]
                     if (t := _track(r)) and eligible(t)]
    fresh = [t for t in pool if t["videoId"] not in seen]
    return random.choice(fresh or pool) if pool else None


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def play(query: str) -> Result:
    try:
        hit = search(query)
    except Exception as e:                       # ağ yok vb.
        return Result(False, "Şarkıyı arayamadım, internet bağlantısı yok gibi.", str(e))
    if not hit:
        return Result(False, f"{query} için bir şarkı bulamadım.")
    return play_track(hit)


def play_suggestion(mood: str = "") -> Result:
    try:
        hit = suggest(mood)
    except Exception as e:
        return Result(False, "Şarkı seçemedim, internet bağlantısı yok gibi.", str(e))
    if not hit:
        return Result(False, "Uygun bir şarkı bulamadım.")
    return play_track(hit)


def same_title(a: str, b: str) -> bool:
    """"Son Kale (feat. Defkhan ve Kurşun)" ile medya oturumundaki "Son Kale" aynı parçadır."""
    x, y = (_norm(re.sub(r"[(\[].*?[)\]]", "", s)) for s in (a, b))
    x, y = x or _norm(a), y or _norm(b)
    return bool(x and y) and (x[:12] in y or y[:12] in x)


def play_track(hit: dict) -> Result:
    """Parçayı YT Music uygulamasında aç; herhangi bir medya oturumunda çaldığını görünce başarılı say."""
    _launch(f"https://music.youtube.com/watch?v={hit['videoId']}")
    name = f"{hit['artist']} - {hit['title']}" if hit.get("artist") else hit["title"]
    end = time.monotonic() + 15
    while time.monotonic() < end:                # sayfa açılıp çalmaya başlayana kadar
        time.sleep(0.5)
        try:
            found = any(s.playing and same_title(hit["title"], s.title) for s in media.sessions())
        except Exception:
            found = False
        if found:
            remember(hit)
            return Result(True, f"Çalıyor: {name}.")
    remember(hit)                                # doğrulanmasa da açıldı: "son dinlediklerin" sayılmasın
    return Result(False, f"{hit['title']} YT Music'te açıldı ama çaldığını doğrulayamadım.",
                  "medya oturumu doğrulanmadı")


def play_previous() -> Result:
    """"Az önceki şarkıyı aç": şu an çalan değilse son çalınanı, çalıyorsa ondan öncekini."""
    h = [x for x in history(20) if x.get("liked") is not False]
    if not h:
        return Result(False, "Daha önce çaldığım bir şarkı yok.")
    n = media.now_playing()
    playing = n and n.playing and same_title(h[-1]["title"], n.title)
    if playing and len(h) < 2:
        return Result(False, "Çalan şarkıdan önce bir şarkı yok.")
    return play_track(h[-2] if playing else h[-1])


def open_app() -> Result:
    _launch()
    return Result(True, "YT Music açılıyor.")


def feedback(liked: bool) -> Result:
    """Çalan parçayı beğenildi/beğenilmedi olarak geçmişe yaz; beğenilmediyse geç."""
    n = media.now_playing()
    if not n or not n.title:
        return Result(False, "Şu an çalan bir şarkı yok.")
    h = history(500)
    key = _norm(n.title)[:12]
    entry = next((e for e in reversed(h) if key and key in _norm(e["title"])), None)
    if entry is None:
        entry = {"videoId": "", "title": n.title, "artist": n.artist, "t": int(time.time())}
        h.append(entry)
    entry["liked"] = liked
    HISTORY.parent.mkdir(exist_ok=True)
    HISTORY.write_text(json.dumps(h, ensure_ascii=False, indent=0), "utf-8")
    if liked:
        return Result(True, f"Not ettim, {n.title} beğendiklerinize eklendi.")
    media.skip("next")
    return Result(True, "Tamam, bunu bir daha açmam.")


def history(n: int = 50) -> list[dict]:
    if not HISTORY.exists():
        return []
    return json.loads(HISTORY.read_text("utf-8"))[-n:]


def remember(hit: dict, liked: bool | None = None) -> None:
    HISTORY.parent.mkdir(exist_ok=True)
    h = history(500)
    h.append({**hit, "t": int(time.time()), "liked": liked})
    HISTORY.write_text(json.dumps(h, ensure_ascii=False, indent=0), "utf-8")
