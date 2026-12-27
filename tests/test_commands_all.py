"""100 test cümlesinin tamamı için beklenen niyet (gerileme testi). Sıra: benchmarks/stt_sentences_tr.txt."""
from pathlib import Path

import pytest

from commands import route

EXPECTED = """
volume_set volume_change mute unmute volume_set volume_change volume_get volume_set volume_set volume_change
volume_set mute unsupported volume_change volume_change app_open app_open app_open app_open app_open
app_open app_open app_open app_open app_open app_close app_close app_close app_close app_close
app_open app_open app_open folder_open folder_open cpu memory battery battery gpu
disk top_memory internet uptime temp window window show_desktop show_desktop window
window screenshot brightness_set brightness_change night_light media_pause media_resume media_next media_prev media_pause
time date date timer_set reminder_set timers_cancel alarm_set stopwatch timers_list stopwatch
lock power power power power radio radio airplane dnd dangerous
chat chat fun chat chat chat weather chat chat convert
stop stop stop repeat withdraw chat chat chat unsupported quit
""".split()

SENTENCES = [s for s in (Path(__file__).resolve().parents[1] / "benchmarks" / "stt_sentences_tr.txt")
             .read_text("utf-8-sig").splitlines() if s.strip()]


def test_lengths_match():
    assert len(SENTENCES) == len(EXPECTED) == 100


@pytest.mark.parametrize("i", range(100))
def test_sentence(i):
    assert route(SENTENCES[i]).name == EXPECTED[i], f"{i + 1}: {SENTENCES[i]!r} → {route(SENTENCES[i])}"
