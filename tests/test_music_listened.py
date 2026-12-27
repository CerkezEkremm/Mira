"""Müzik: öneri kullanıcının YT Music'te son dinlediklerinden; doğrulama tüm medya oturumlarında, YT Music bir kez açılır."""
import json
import sqlite3
import time

import pytest

from tools import Result, media, music


def _chrome(path, rows):
    db = sqlite3.connect(path)
    db.execute("create table urls (id integer primary key, url text, title text)")
    db.execute("create table visits (id integer primary key, url integer, visit_time integer)")
    for i, (url, title, ago) in enumerate(rows, 1):
        db.execute("insert into urls values (?, ?, ?)", (i, url, title))
        db.execute("insert into visits (url, visit_time) values (?, ?)",
                   (i, int((time.time() + 11644473600 - ago) * 1_000_000)))
    db.commit()
    db.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "CHROME_HISTORY", tmp_path / "History")
    monkeypatch.setattr(music, "HISTORY", tmp_path / "music_history.json")
    monkeypatch.setattr(music, "BLOCKS", tmp_path / "muzik_engel.json")
    monkeypatch.setattr(music, "_api", lambda: pytest.fail("kullanıcının geçmişi varken genel liste aranmamalı"))
    return tmp_path


def test_listened_newest_first_and_clean_titles(env):
    _chrome(env / "History", [
        ("https://music.youtube.com/watch?v=AAAAAAAAAAA", "Eski Şarkı | YouTube Music", 3600),
        ("https://music.youtube.com/watch?v=BBBBBBBBBBB&list=RDAMVM1", "Yeni Şarkı | YouTube Music", 60),
        ("https://music.youtube.com/watch?v=CCCCCCCCCCC", "Çok Eski | YouTube Music", 200 * 86400),
        ("https://music.youtube.com/explore", "YouTube Music", 10),
        ("https://www.youtube.com/watch?v=DDDDDDDDDDD", "Video - YouTube", 10)])
    assert [(t["videoId"], t["title"]) for t in music.listened()] == [
        ("BBBBBBBBBBB", "Yeni Şarkı"), ("AAAAAAAAAAA", "Eski Şarkı")]


def test_suggest_picks_own_listening_not_miras_picks(env):
    _chrome(env / "History", [
        ("https://music.youtube.com/watch?v=MIRAPICK001", "Son Kale | YouTube Music", 60),
        ("https://music.youtube.com/watch?v=USERSONG001", "Haydar Haydar | YouTube Music", 120)])
    (env / "music_history.json").write_text(json.dumps([{"videoId": "MIRAPICK001", "title": "Son Kale",
                                                         "artist": "", "t": 1, "liked": None}]), "utf-8")
    for _ in range(5):
        assert music.suggest()["videoId"] == "USERSONG001"


def test_no_history_file_is_empty(env):
    assert music.listened() == []


@pytest.mark.parametrize("a,b,same", [("Son Kale (feat. Defkhan ve Kurşun)", "Son Kale", True),
                                      ("Kupa Kızı Ve Sinek Valesi", "Kupa Kızı Ve Sinek Valesi", True),
                                      ("Kupa Kızı Ve Sinek Valesi", "Bambaşka Bir Şarkı", False),
                                      ("", "Son Kale", False)])
def test_same_title(a, b, same):
    assert music.same_title(a, b) is same


def test_verifies_in_any_session(env, monkeypatch):
    launched = []
    monkeypatch.setattr(music, "_launch", lambda url=None: launched.append(url))
    monkeypatch.setattr(media, "sessions", lambda: [media.NowPlaying("Başka", "", "spotify", False),
                                                    media.NowPlaying("Son Kale", "Defkhan", "chrome", True)])
    monkeypatch.setattr(time, "sleep", lambda s: None)
    r = music.play_track({"videoId": "qB8Ve2KbJng", "title": "Son Kale (feat. Defkhan ve Kurşun)", "artist": ""})
    assert r.ok and r.say == "Çalıyor: Son Kale (feat. Defkhan ve Kurşun)." and len(launched) == 1


def test_unverified_opens_app_once(env, monkeypatch):
    from assistant import Assistant
    launched = []
    monkeypatch.setattr(music, "_launch", lambda url=None: launched.append(url))
    monkeypatch.setattr(music, "suggest", lambda mood="": {"videoId": "x" * 11, "title": "Yar Gelsin", "artist": ""})
    monkeypatch.setattr(media, "sessions", lambda: [])
    clock = iter(range(0, 1000))
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    r = Assistant(None, lambda x: " ".join(x))._suggest_music("")
    assert not r.ok and len(launched) == 1 and "YT Music'te açıldı" in r.spoken
    assert music.history()[-1]["videoId"] == "x" * 11
