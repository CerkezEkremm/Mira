import json

import commands
from audio.stt import pick_device
from commands import route
from tools import control_center, games, powerplan

LIST = """Existing Power Schemes (* Active)
Power Scheme GUID: 359abafb-dbb6-440a-bebd-98cd009fa620  (Nihai) *
Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Dengeli)
"""


def test_stt_falls_back_to_cpu_without_gpu():
    assert pick_device("cuda", "int8_float16", cuda=False) == ("cpu", "int8")
    assert pick_device("auto", "int8_float16", cuda=False) == ("cpu", "int8")
    assert pick_device("cuda", "int8_float16", cuda=True) == ("cuda", "int8_float16")
    assert pick_device("cpu", "int8", cuda=True) == ("cpu", "int8")


def _fake_powercfg(monkeypatch, listing):
    calls = []
    state = {"list": listing}

    def run(*args):
        calls.append(args)
        if args[0] == "/setactive":
            state["list"] = "\n".join(
                l.replace(" *", "") + (" *" if args[1] in l else "") for l in state["list"].splitlines())
        return state["list"]
    monkeypatch.setattr(powerplan, "_powercfg", run)
    return calls


def test_powerplan_switches_and_verifies(monkeypatch):
    calls = _fake_powercfg(monkeypatch, LIST)
    assert powerplan.current() == "turbo"
    r = powerplan.set_mode("dengeli")
    assert r.ok and ("/setactive", powerplan.BALANCED) in calls
    assert powerplan.current() == "dengeli"
    assert powerplan.set_mode("dengeli").say == "Dengeli mod zaten açık."


def test_powerplan_missing_plan_and_custom(monkeypatch):
    _fake_powercfg(monkeypatch, LIST)
    assert not powerplan.set_mode("ofis").ok
    assert not powerplan.set_mode("ozel").ok


def test_perf_uses_power_plan_without_control_center(monkeypatch):
    monkeypatch.setattr(control_center, "installed", lambda: False)
    _fake_powercfg(monkeypatch, LIST)
    r = commands.run(route("dengeli moda geç"))
    assert r.ok and "Dengeli" in r.say
    assert not commands.run(route("hız aşırtmayı aç")).ok


def test_perf_uses_control_center_when_installed(monkeypatch):
    from tools import Result
    monkeypatch.setattr(control_center, "installed", lambda: True)
    monkeypatch.setattr(control_center, "set_mode", lambda k: Result(True, f"cc {k}"))
    assert commands.run(route("turbo moda geç")).say == "cc turbo"


def test_store_prefix_is_not_part_of_game_name():
    assert route("Epic Games'ten Battlefield 6'yı başlat").args["name"] == "battlefield 6"
    assert route("Steam'den Warframe'i aç").args["name"].startswith("warframe")
    assert route("Steam'i aç").args["name"] == "steam"


def test_game_find():
    g = {"battlefield 6": games.Game("Battlefield 6", "origin2://x", "ea", "bf6.exe"),
         "counter strike 2": games.Game("Counter-Strike 2", "steam://rungameid/730", "steam"),
         "call of duty": games.Game("Call of Duty", "x.lnk", "masaüstü")}
    assert games.find("battlefield 6", g).name == "Battlefield 6"
    assert games.find("battlefield", g).name == "Battlefield 6"
    assert games.find("counter strike", g).name == "Counter-Strike 2"
    assert games.find("valorant", g) is None


def test_epic_and_steam_readers(tmp_path):
    man = tmp_path / "m"
    man.mkdir()
    (man / "a.item").write_text(json.dumps({"DisplayName": "Fortnite", "CatalogNamespace": "fn", "CatalogItemId": "id",
                                            "AppName": "Fortnite", "LaunchExecutable": "Bin/FortniteLauncher.exe"}),
                                encoding="utf-8")
    (man / "b.item").write_text(json.dumps({"DisplayName": "Yarım", "CatalogNamespace": "n", "CatalogItemId": "i",
                                            "AppName": "Y", "bIsIncompleteInstall": True}), encoding="utf-8")
    e = games.epic_games(man)
    assert [x.name for x in e] == ["Fortnite"]
    assert e[0].url.startswith("com.epicgames.launcher://apps/fn%3Aid%3AFortnite") and e[0].exe == "fortnitelauncher.exe"

    apps = tmp_path / "steam" / "steamapps"
    apps.mkdir(parents=True)
    (apps / "appmanifest_730.acf").write_text('"AppState"\n{\n\t"appid"\t\t"730"\n\t"name"\t\t"Counter-Strike 2"\n}',
                                              encoding="utf-8")
    s = games.steam_games(tmp_path / "steam")
    assert [(x.name, x.url) for x in s] == [("Counter-Strike 2", "steam://rungameid/730")]
