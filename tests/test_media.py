from __future__ import annotations

import json
from pathlib import Path

import pytest

from rf_engine.media import (
    STANDARD_RATES,
    LiveNotSupported,
    PlaylistNotSupported,
    nearest_standard_rate,
    parse_ffprobe,
    parse_video_info,
)

FIXTURES = Path(__file__).parent / "fixtures"
BASE = {"id": "x1", "title": "T", "webpage_url": "https://example.com/v"}


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_youtube_info():
    i = parse_video_info(load("ytdlp_youtube.json"))
    assert i.extractor == "youtube" and i.has_video
    assert i.heights == sorted(set(i.heights), reverse=True)
    assert i.heights == [1080, 720, 480, 360, 144]
    assert i.id == "dQw4w9WgXcQ" and i.duration == 212.0


def test_audio_only_source_has_no_video():
    i = parse_video_info(load("ytdlp_audio_only.json"))
    assert i.has_video is False and i.heights == [] and i.thumbnail is None


def test_live_and_upcoming_rejected():
    for status in ("is_live", "is_upcoming"):
        with pytest.raises(LiveNotSupported):
            parse_video_info({**BASE, "live_status": status})


def test_live_fixture_and_is_live_flag_rejected():
    with pytest.raises(LiveNotSupported):
        parse_video_info(load("ytdlp_live.json"))
    with pytest.raises(LiveNotSupported):
        parse_video_info({**BASE, "is_live": True})


def test_optional_fields_default_to_none():
    i = parse_video_info(BASE)
    assert (i.uploader, i.upload_date, i.duration, i.thumbnail) == (None, None, None, None)
    assert i.heights == []


def test_format_without_height_or_vcodec_still_counts_as_video():
    i = parse_video_info({**BASE, "formats": [{"format_id": "a", "vcodec": "avc1"}]})
    assert i.has_video is True and i.heights == []
    i = parse_video_info({**BASE, "formats": [{"format_id": "b", "height": 720}]})
    assert i.has_video is True and i.heights == [720]


def test_empty_formats_fall_back_to_top_level():
    assert parse_video_info({**BASE, "vcodec": "none"}).has_video is False
    i = parse_video_info({**BASE, "vcodec": "h264", "height": 480})
    assert i.has_video is True and i.heights == [480]


@pytest.mark.parametrize("missing", ["id", "title", "webpage_url"])
def test_required_fields(missing):
    data = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(ValueError):
        parse_video_info(data)


def test_ffprobe_vfr_detected():
    p = parse_ffprobe(load("ffprobe_vfr.json"))
    assert p.is_cfr is False and p.vcodec == "h264" and p.duration == 12.48


def test_ffprobe_cfr_h264():
    p = parse_ffprobe(load("ffprobe_cfr_h264.json"))
    assert p.vcodec == "h264" and p.acodec == "aac"
    assert p.fps == pytest.approx(29.97, abs=0.001) and p.is_cfr is True
    assert p.sample_rate == 44100 and (p.width, p.height) == (1280, 720)


def test_ffprobe_audio_only():
    audio = {"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100"}
    p = parse_ffprobe({"streams": [audio], "format": {}})
    assert p.vcodec is None and p.fps is None and p.is_cfr is False and p.duration is None


def test_nearest_standard_rate():
    assert nearest_standard_rate(29.97002997) == 29.97
    assert nearest_standard_rate(24.5) == 24.0
    assert nearest_standard_rate(59.0) == 59.94
    assert 25.0 in STANDARD_RATES


def test_ffprobe_attached_picture_is_not_video():
    cover = {
        "codec_type": "video",
        "codec_name": "mjpeg",
        "width": 500,
        "height": 500,
        "r_frame_rate": "90000/1",
        "avg_frame_rate": "0/0",
        "disposition": {"attached_pic": 1},
    }
    audio = {"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100"}
    p = parse_ffprobe({"streams": [audio, cover], "format": {"duration": "5.0"}})
    assert p.vcodec is None and p.fps is None and p.is_cfr is False
    assert p.acodec == "mp3" and p.sample_rate == 44100 and p.duration == 5.0


def test_ffprobe_missing_average_rate():
    def probe(avg, raw):
        v = {"codec_type": "video", "codec_name": "h264", "avg_frame_rate": avg,
             "r_frame_rate": raw}
        return parse_ffprobe({"streams": [v]})

    p = probe("0/0", "25/1")
    assert p.fps == 25.0 and p.is_cfr is False
    p = probe("0/0", "90000/1")
    assert p.fps is None and p.is_cfr is False


@pytest.mark.parametrize(
    "extra",
    [
        {"_type": "playlist"},
        {"_type": "multi_video"},
        {"entries": []},
        {"_type": "playlist", "entries": [{"id": "a", "title": "A", "url": "https://x/a"}]},
    ],
)
def test_channel_and_playlist_results_rejected(extra):
    with pytest.raises(PlaylistNotSupported):
        parse_video_info({**BASE, **extra})


def test_plain_video_type_accepted():
    assert parse_video_info({**BASE, "_type": "video"}).id == "x1"


def test_widths_and_site_tier_names_recorded_per_height():
    data = {"id": "x", "title": "Wide", "webpage_url": "https://x", "formats": [
        {"vcodec": "avc1", "width": 3840, "height": 1920, "format_note": "2160p"},
        {"vcodec": "vp9", "width": 1920, "height": 960, "format_note": "1080p60 HDR"},
        {"vcodec": "avc1", "width": 1900, "height": 960, "format_note": "1080p"},
        {"vcodec": "avc1", "width": 640, "height": 320},
        {"vcodec": "none", "acodec": "mp4a", "format_note": "medium"},
    ]}
    info = parse_video_info(data)
    assert info.heights == [1920, 960, 320]
    assert info.widths == {1920: 3840, 960: 1920, 320: 640}
    assert info.tiers == {1920: 2160, 960: 1080}
