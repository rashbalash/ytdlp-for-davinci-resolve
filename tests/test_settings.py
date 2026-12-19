import json

import pytest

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



def load_from(tmp_path, data) -> Settings:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_settings(path)


@pytest.mark.parametrize(
    ("data", "field", "expected"),
    [
        ({"quality": None}, "quality", 1080),
        ({"quality": "1080"}, "quality", 1080),
        ({"quality": "720"}, "quality", 720),
        ({"quality": 1440.0}, "quality", 1440),
        ({"quality": "big"}, "quality", 1080),
        ({"quality": True}, "quality", 1080),
        ({"quality": -5}, "quality", 1080),
        ({"preset": "nope"}, "preset", "video"),
        ({"preset": None}, "preset", "video"),
        ({"preset": "best"}, "preset", "best"),
        ({"audio_format": "flac"}, "audio_format", "wav"),
        ({"audio_format": "mp3"}, "audio_format", "mp3"),
        ({"ytdlp_channel": "master"}, "ytdlp_channel", "stable"),
        ({"ytdlp_channel": "nightly"}, "ytdlp_channel", "nightly"),
        ({"best_codec": "h265"}, "best_codec", None),
        ({"best_codec": "dnxhr"}, "best_codec", "dnxhr"),
        ({"bin_path": "Master"}, "bin_path", None),
        ({"bin_path": ["Master", 3]}, "bin_path", None),
        ({"bin_path": ["Master", "Clips"]}, "bin_path", ["Master", "Clips"]),
        ({"bin_path": []}, "bin_path", None),
        ({"add_to_timeline": "yes"}, "add_to_timeline", False),
        ({"add_to_timeline": True}, "add_to_timeline", True),
        ({"check_updates_on_launch": None}, "check_updates_on_launch", True),
        ({"check_updates_on_launch": 0}, "check_updates_on_launch", True),
        ({"download_dir": 5}, "download_dir", None),
        ({"download_dir": "D:/Media"}, "download_dir", "D:/Media"),
        ({"filename_pattern": ""}, "filename_pattern", "{title} [{id}]"),
        ({"filename_pattern": None}, "filename_pattern", "{title} [{id}]"),
        ({"filename_pattern": "{id}"}, "filename_pattern", "{id}"),
        ({"last_ytdlp_check": 12}, "last_ytdlp_check", None),
    ],
)
def test_each_field_is_validated_on_load(tmp_path, data, field, expected):
    s = load_from(tmp_path, data)
    assert getattr(s, field) == expected


def test_one_bad_field_keeps_the_good_ones(tmp_path):
    s = load_from(tmp_path, {"quality": None, "preset": "audio", "audio_format": "mp3"})
    assert (s.quality, s.preset, s.audio_format) == (1080, "audio", "mp3")


def test_every_field_survives_a_roundtrip(tmp_path):
    s = Settings(preset="best", quality=2160, audio_format="mp3", bin_path=["A"],
                 add_to_timeline=True, download_dir="D:/M", filename_pattern="{id}",
                 check_updates_on_launch=False, ytdlp_channel="nightly", best_codec="prores",
                 last_ytdlp_check="2026-12-18T12:00:00+00:00")
    assert all(getattr(s, f) != getattr(Settings(), f) for f in vars(s))  # nothing default
    save_settings(s, tmp_path / "settings.json")
    assert load_settings(tmp_path / "settings.json") == s
