"""İki katmanlı dinleme: en yakın komuta düzeltme ve Vosk yedeğinin güvenlik kuralı."""
from unittest.mock import Mock

import numpy as np
import pytest

from audio.listen import CommandListener, number_words, phrases, snap
from commands import route


@pytest.mark.parametrize("heard,want", [("ajan motu", "agent_enter"), ("Sesi biraz a.", "volume_change"),
                                        ("Saat kaçı?", "time"), ("Bugün çok mutluyum.", "chat"),
                                        ("Mira nasılsın?", "chat"), ("Türkiye'nin başkenti neresi?", "chat")])
def test_snap_fixes_near_commands_only(heard, want):
    assert route(snap(heard)).name == want


def test_percent_sign_is_read_as_yuzde():
    assert route("Sesi %30").name == "volume_set"
    assert route("Sesi %10 azalt.").name == "volume_change"


def test_phrases_route_to_commands():
    bad = [p for p in phrases() if route(p).name in ("chat", "empty", "research")]
    assert not bad, bad[:5]
    assert number_words(75) == "yetmiş beş" and number_words(100) == "yüz"


def _listener(vosk_says: str) -> CommandListener:
    cl = CommandListener.__new__(CommandListener)
    cl.hits, cl.last_source = 0, ""
    cl.recognize = Mock(return_value=vosk_says)
    return cl


def test_whisper_command_wins_over_vosk():
    whisper = Mock(transcribe=Mock(return_value="Visual Studio Code'u aç."))
    cl = _listener("kod dört")                       # gerçek kayıtta görülen yanlış
    assert route(cl.transcribe(np.zeros(160, np.int16), whisper)).name == "app_open"
    cl.recognize.assert_not_called()


def test_vosk_used_when_whisper_fails():
    whisper = Mock(transcribe=Mock(return_value="Gece şınavcı."))
    cl = _listener("gece ışığını aç")
    assert cl.transcribe(np.zeros(160, np.int16), whisper) == "gece ışığını aç"
    assert cl.last_source == "komut"
