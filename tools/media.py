"""Medya kontrolü: Windows medya tuşları + çalan parçayı Windows medya oturumundan geri okuma."""
from __future__ import annotations

import asyncio
import ctypes
import time
from dataclasses import dataclass

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as _Mgr,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as _Status,
)

from tools import Result

_u32 = ctypes.windll.user32
VK = {"playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2}


@dataclass
class NowPlaying:
    title: str
    artist: str
    app: str
    playing: bool
    pos: float | None = None
    dur: float | None = None


def _secs(v) -> float | None:
    if v is None:
        return None
    if hasattr(v, "total_seconds"):
        return v.total_seconds()
    if hasattr(v, "duration"):
        return v.duration / 1e7
    return float(v) / 1e7


def timeline(tl, playing: bool, now: float | None = None) -> tuple[float | None, float | None]:
    """(konum, süre) sn; çalıyorsa son güncellemeden beri geçen süre eklenir."""
    try:
        start, end, pos = _secs(tl.start_time) or 0.0, _secs(tl.end_time), _secs(tl.position)
    except Exception:
        return None, None
    if not end or end - start <= 0 or pos is None:
        return None, None
    dur = end - start
    pos -= start
    upd = getattr(tl, "last_updated_time", None)
    if playing and upd is not None and hasattr(upd, "timestamp"):
        pos += max(0.0, (now if now is not None else time.time()) - upd.timestamp())
    return round(min(max(pos, 0.0), dur), 1), round(dur, 1)


async def _now() -> NowPlaying | None:
    mgr = await _Mgr.request_async()
    s = mgr.get_current_session()
    if s is None:
        return None
    props = await s.try_get_media_properties_async()
    playing = s.get_playback_info().playback_status == _Status.PLAYING
    try:
        pos, dur = timeline(s.get_timeline_properties(), playing)
    except Exception:
        pos, dur = None, None
    return NowPlaying(props.title or "", props.artist or "", s.source_app_user_model_id or "", playing, pos, dur)


def now_playing() -> NowPlaying | None:
    return asyncio.run(_now())


async def _all() -> list[NowPlaying]:
    mgr = await _Mgr.request_async()
    out = []
    for s in mgr.get_sessions():
        props = await s.try_get_media_properties_async()
        out.append(NowPlaying(props.title or "", props.artist or "", s.source_app_user_model_id or "",
                              s.get_playback_info().playback_status == _Status.PLAYING))
    return out


def sessions() -> list[NowPlaying]:
    """Tüm medya oturumları (geçerli olan başka bir uygulama olsa da YT Music görülsün)."""
    return asyncio.run(_all())


def _key(vk: int) -> None:
    _u32.keybd_event(vk, 0, 0, 0)
    _u32.keybd_event(vk, 0, 2, 0)


def _wait(pred, timeout: float = 2.5) -> NowPlaying | None:
    end = time.monotonic() + timeout
    np_ = None
    while time.monotonic() < end:
        np_ = now_playing()
        if np_ and pred(np_):
            return np_
        time.sleep(0.2)
    return None


def _desc(n: NowPlaying) -> str:
    return f"{n.artist} - {n.title}" if n.artist else n.title


async def _set_playback(playing: bool, wait_s: float = 2.5) -> Result:
    manager = await _Mgr.request_async()
    session = manager.get_current_session()
    if session is None:
        return Result(False, "Bir medya oturumu bulamadım.")
    target = _Status.PLAYING if playing else _Status.PAUSED
    if session.get_playback_info().playback_status == target:
        return Result(True, "Zaten çalıyor." if playing else "Zaten duraklatılmış.")
    request = session.try_play_async if playing else session.try_pause_async
    try:
        if not await asyncio.wait_for(request(), timeout=wait_s):
            return Result(False, "Medya oturumu komutu kabul etmedi.")
    except TimeoutError:
        return Result(False, "Medya komutunun sonucunu doğrulayamadım.")
    end = time.monotonic() + wait_s
    while True:
        if session.get_playback_info().playback_status == target:
            return Result(True, "Oynatma devam ediyor." if playing else "Duraklattım.")
        remaining = end - time.monotonic()
        if remaining <= 0:
            return Result(False, "Medya komutunu verdim ama sonucu doğrulayamadım.")
        await asyncio.sleep(min(0.2, remaining))


def pause() -> Result:
    return asyncio.run(_set_playback(False))


def resume() -> Result:
    return asyncio.run(_set_playback(True))


def skip(direction: str) -> Result:
    n = now_playing()
    if not n:
        return Result(False, "Çalan bir şey yok.")
    old = (n.title, n.artist)
    _key(VK["next" if direction == "next" else "prev"])
    n2 = _wait(lambda x: (x.title, x.artist) != old)
    return Result(True, f"Şimdi çalıyor: {_desc(n2)}.") if n2 else Result(False, "Parça değişmedi.")


def what_is_playing() -> Result:
    n = now_playing()
    if not n or not n.title:
        return Result(False, "Şu an bir şey çalmıyor.")
    return Result(True, f"{_desc(n)} {'çalıyor' if n.playing else 'duraklatılmış'}.")
