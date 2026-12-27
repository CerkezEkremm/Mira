import pytest

import config


def test_save_keeps_comments(tmp_path):
    p = tmp_path / "s.toml"
    p.write_text('[ui]\naddress = "patron"   # hitap\nask_more = true\n[tts]\npocket_voice = "female_1"  # ses\n',
                 encoding="utf-8")
    changed = config.save_values({"ui.address": "efendim", "ui.ask_more": False, "tts.pocket_voice": "female_2"}, p)
    s = p.read_text(encoding="utf-8")
    assert changed == ["ui.address", "ui.ask_more", "tts.pocket_voice"]
    assert 'address = "efendim"   # hitap' in s and "ask_more = false" in s and 'pocket_voice = "female_2"  # ses' in s
    assert config.load(p)["ui"]["address"] == "efendim"


def test_only_allowed_keys(tmp_path):
    p = tmp_path / "s.toml"
    p.write_text('[llm]\nmodel = "x"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        config.save_values({"llm.model": "y"}, p)


def test_real_settings_have_all_editable_keys():
    s = config.load()
    for section, key in config.EDITABLE:
        assert key in s[section], (section, key)
