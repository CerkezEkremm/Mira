import pytest

pytest.importorskip("win32gui")
from ui import splash
from ui.splash import FLY, HOLD, FADE_OUT, LIMIT, Splash


def make():
    t = [0.0]
    done = []
    s = Splash((100, 800), on_done=lambda: done.append(1), clock=lambda: t[0])
    return s, t, done


def test_icon_flies_from_click_to_center():
    s, t, _ = make()
    img, x, y = s.frame(0.0)
    assert abs(x + img.size[0] / 2 - 100) < 10 and abs(y + img.size[1] / 2 - 800) < 10
    img, x, y = s.frame(FLY - 0.001)
    assert abs(x + img.size[0] / 2 - s.target[0]) < 3 and abs(y + img.size[1] / 2 - s.target[1]) < 3
    s.close()


def test_panel_waits_for_real_steps_then_closes():
    s, t, _ = make()
    assert s.frame(FLY + 5)[1:] == (s.px, s.py)
    for name, _ in splash.STEPS[:-1]:
        s.step(name, True)
    assert s.frame(FLY + 30) is not None
    s.step("ses sentezi", False)
    assert s.steps["ses sentezi"][0] == "fail"
    s.step("ses sentezi", True)
    assert s.steps["ses sentezi"][0] == "fail"
    s.step("bilinmeyen", True)
    assert s.frame(FLY + 31) is not None
    assert s.frame(FLY + 31 + HOLD + FADE_OUT + 0.01) is None
    s.close()


def test_panel_gives_up_after_limit():
    s, t, _ = make()
    assert s.frame(LIMIT + 0.5) is not None
    assert s.frame(LIMIT + 0.5 + HOLD + FADE_OUT + 0.01) is None
    s.close()

def test_panel_does_not_wait_for_chat_model():
    s, t, _ = make()
    for name, _ in splash.STEPS:
        if name not in splash.BACKGROUND:
            s.step(name, True)
    assert s.frame(FLY + 2) is not None
    assert s.steps["sohbet modeli"][0] == "loading"
    assert s.frame(FLY + 2 + HOLD + FADE_OUT + 0.01) is None
    s.close()
