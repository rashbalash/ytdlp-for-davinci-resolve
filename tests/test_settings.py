import json

from rf_engine.settings import Settings, load_settings, save_settings


def test_settings_defaults_when_missing(tmp_path):
    s = load_settings(tmp_path / "nope.json")
    assert (s.preset, s.quality, s.audio_format, s.add_to_timeline) == ("video", 1080, "wav", False)
    assert s.filename_pattern == "{title} [{id}]"
    assert s.check_updates_on_launch is True
    assert s.ytdlp_channel == "stable"


def test_settings_roundtrip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    s = Settings(preset="audio", quality=720, bin_path=["Downloads", "Clips"], best_codec="prores")
    save_settings(s, path)
    assert load_settings(path) == s
    assert not path.with_suffix(".tmp").exists()


def test_settings_corrupt_file_gives_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_settings(path) == Settings()


def test_settings_non_object_gives_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert load_settings(path) == Settings()


def test_settings_ignores_unknown_keys(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"preset": "audio", "bogus": 1}), encoding="utf-8")
    s = load_settings(path)
    assert s.preset == "audio"
    assert s.quality == 1080
