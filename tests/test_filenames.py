from pathlib import Path

import pytest

from rf_engine.filenames import render_name, sanitize, unique_path
from rf_engine.media import VideoInfo


@pytest.fixture
def info():
    return VideoInfo(
        id="abc123",
        extractor="youtube",
        title="Title",
        uploader="Chan",
        upload_date="20240131",
        duration=200.0,
        webpage_url="https://example.com/v",
        thumbnail=None,
        qualities=[1080],
        has_video=True,
    )


def test_sanitize_strips_emoji_and_reserved():
    assert sanitize('My 🔥 video: "best" <1/2>?') == "My video best 1 2"


def test_sanitize_windows_reserved_name():
    assert sanitize("CON") == "CON_"
    assert sanitize("lpt3") == "lpt3_"
    assert sanitize("CONSOLE") == "CONSOLE"


def test_sanitize_trims_length_and_trailing_dots():
    assert len(sanitize("a" * 300)) == 120
    assert not sanitize("x. ").endswith((".", " "))
    assert sanitize("a" * 119 + " b") == "a" * 119


def test_sanitize_keeps_accented_letters():
    assert sanitize("Café Ñandú 東京") == "Café Ñandú 東京"


def test_sanitize_empty_falls_back():
    assert sanitize("") == "download"
    assert sanitize("🔥?") == "download"


def test_render_name_with_section(info):
    assert (
        render_name("{title} [{id}]", info, (90, 120)) == "Title [abc123] 00-01-30_00-02-00"
    )


def test_render_name_without_section(info):
    assert render_name("{title} [{id}]", info, None) == "Title [abc123]"


def test_render_name_uploader_date_and_unknown(info):
    assert render_name("{uploader} {date} {nope}", info, None) == "Chan 2024-01-31 {nope}"


def test_render_name_missing_values(info):
    bare = VideoInfo(**{**info.__dict__, "uploader": None, "upload_date": None})
    assert render_name("{uploader} - {title} {date}", bare, None) == "- Title"


def test_unique_path(tmp_path: Path):
    assert unique_path(tmp_path, "x", ".mp4") == tmp_path / "x.mp4"
    (tmp_path / "x.mp4").write_text("a")
    assert unique_path(tmp_path, "x", ".mp4") == tmp_path / "x (2).mp4"
    (tmp_path / "x (2).mp4").write_text("a")
    assert unique_path(tmp_path, "x", ".mp4") == tmp_path / "x (3).mp4"
    assert not (tmp_path / "x (3).mp4").exists()


def test_sanitize_dotted_reserved_names():
    assert sanitize("CON.txt") == "CON_.txt"
    assert sanitize("CON. Live") == "CON_. Live"


def test_sanitize_strips_emoji_remnants():
    assert sanitize("Love ❤️ it 👍🏽 ok 1️⃣ 🏳️‍🌈") == "Love it ok 1"


def test_sanitize_limits_utf8_bytes():
    out = sanitize("東" * 200)
    assert len(out.encode("utf-8")) <= 180
    assert out == "東" * 60


def test_sanitize_strips_leading_dots():
    assert sanitize(".hidden") == "hidden"
