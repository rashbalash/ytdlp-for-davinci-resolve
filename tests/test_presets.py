from __future__ import annotations

import pytest

from rf_engine.config import ToolPaths
from rf_engine.media import VideoInfo
from rf_engine.presets import (
    NOTE_NO_H264,
    NOTE_NO_VIDEO,
    JobSpec,
    Preset,
    adjust_spec,
    effective_preset,
    format_selector,
    ytdlp_download_args,
    ytdlp_info_args,
)

URL = "https://www.youtube.com/watch?v=abc"


@pytest.fixture
def tools(tmp_path):
    b = tmp_path / "bin"
    return ToolPaths(b / "yt-dlp", b / "ffmpeg", b / "ffprobe", b / "deno")


def make_info(has_video=True):
    return VideoInfo("abc", "youtube", "T", None, None, 10.0, URL, None, [1080], has_video)


@pytest.fixture
def info():
    return make_info()


@pytest.fixture
def audio_info():
    return make_info(False)


def spec(preset, quality, section=None, url=URL):
    return JobSpec(url, preset, quality, "wav", section, "dnxhr")


def test_video_above_1080_switches_to_best(info):
    s, notes = adjust_spec(spec(Preset.VIDEO, 2160), info)
    assert s.preset is Preset.BEST
    assert notes == ["YouTube has no H.264 above 1080p — switched to Best quality."]


@pytest.mark.parametrize(
    ("preset", "quality", "has_video", "expected"),
    [
        (Preset.VIDEO, 1080, True, (Preset.VIDEO, None)),
        (Preset.VIDEO, 1440, True, (Preset.BEST, NOTE_NO_H264)),
        (Preset.VIDEO, 2160, True, (Preset.BEST, NOTE_NO_H264)),
        (Preset.BEST, 2160, True, (Preset.BEST, None)),
        (Preset.AUDIO, 2160, True, (Preset.AUDIO, None)),
        (Preset.VIDEO, 720, False, (Preset.AUDIO, NOTE_NO_VIDEO)),
        (Preset.BEST, 2160, False, (Preset.AUDIO, NOTE_NO_VIDEO)),
    ],
)
def test_effective_preset(preset, quality, has_video, expected):
    assert effective_preset(preset, quality, has_video) == expected


def test_effective_preset_defaults_to_has_video():
    assert effective_preset(Preset.VIDEO, 1440) == (Preset.BEST, NOTE_NO_H264)


def test_video_1080_unchanged(info):
    s0 = spec(Preset.VIDEO, 1080)
    assert adjust_spec(s0, info) == (s0, [])


def test_best_2160_unchanged(info):
    s0 = spec(Preset.BEST, 2160)
    assert adjust_spec(s0, info) == (s0, [])


@pytest.mark.parametrize(
    "section",
    [(float("nan"), 5), (0, float("inf")), (-1, 5), (10, 10), (10, 5)],
)
def test_invalid_section_raises(tools, section):
    with pytest.raises(ValueError):
        ytdlp_download_args(spec(Preset.VIDEO, 1080, section), "x", tools)


def test_audio_only_source_falls_back_to_audio(audio_info):
    for p in (Preset.VIDEO, Preset.BEST):
        s, notes = adjust_spec(spec(p, 2160), audio_info)
        assert s.preset is Preset.AUDIO
        assert notes == ["This link has no video — downloading audio only."]


def test_format_selector_video():
    assert format_selector(spec(Preset.VIDEO, 720)) == (
        "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[vcodec^=avc1]/bv*+ba/b"
    )


def test_format_selector_best_prefers_sdr():
    assert format_selector(spec(Preset.BEST, 2160)) == "bv*[dynamic_range=SDR]+ba/bv*+ba/b"


def test_quality_caps_the_short_side_so_vertical_video_keeps_full_size(tools):
    # yt-dlp's res is the short side: 1080 allows 1920x1080 and a 1080x1920 Short alike.
    for preset in (Preset.VIDEO, Preset.BEST):
        a = ytdlp_download_args(spec(preset, 1080), "x", tools)
        assert a[a.index("-S") + 1] == "res:1080"
        assert "height<=" not in a[a.index("-f") + 1]
    assert "-S" not in ytdlp_download_args(spec(Preset.AUDIO, 1080), "x", tools)


def test_format_selector_audio():
    assert format_selector(spec(Preset.AUDIO, 1080)) == "ba/b"


def test_download_args_core(tools):
    a = ytdlp_download_args(spec(Preset.VIDEO, 1080), "/out/x.%(ext)s", tools)
    assert a[0] == str(tools.ytdlp)
    for flag in ["--no-playlist", "--newline", "--no-mtime", "--windows-filenames"]:
        assert flag in a
    assert a[a.index("--max-downloads") + 1] == "1"
    assert a[a.index("-o") + 1] == "/out/x.%(ext)s"
    assert a[a.index("-f") + 1] == format_selector(spec(Preset.VIDEO, 1080))
    assert a[a.index("--ffmpeg-location") + 1] == str(tools.ffmpeg.parent)
    assert a[a.index("--js-runtimes") + 1] == f"deno:{tools.deno}"
    assert a[a.index("--merge-output-format") + 1] == "mp4"
    assert a[-1] == URL
    assert all(isinstance(x, str) for x in a)


def test_merge_format_best_and_audio(tools):
    best = ytdlp_download_args(spec(Preset.BEST, 1080), "x", tools)
    assert best[best.index("--merge-output-format") + 1] == "mkv"
    audio = ytdlp_download_args(spec(Preset.AUDIO, 1080), "x", tools)
    assert "--merge-output-format" not in audio
    assert audio[audio.index("-f") + 1] == "ba/b"


def test_section_args(tools):
    a = ytdlp_download_args(spec(Preset.VIDEO, 1080, (90, 120)), "x", tools)
    assert a[a.index("--download-sections") + 1] == "*90-120"
    assert "--force-keyframes-at-cuts" in a
    b = ytdlp_download_args(spec(Preset.VIDEO, 1080, (90.0, 120.5)), "x", tools)
    assert b[b.index("--download-sections") + 1] == "*90-120.5"
    assert "--download-sections" not in ytdlp_download_args(spec(Preset.VIDEO, 1080), "x", tools)


def test_progress_and_path_templates_present(tools):
    a = ytdlp_download_args(spec(Preset.VIDEO, 1080), "x", tools)
    assert "--progress" in a
    assert a[a.index("--progress-template") + 1] == (
        "download:RFPROG %(progress.downloaded_bytes)s %(progress.total_bytes)s "
        "%(progress.total_bytes_estimate)s %(progress.eta)s"
    )
    assert a[a.index("--print") + 1] == "after_move:RFPATH %(filepath)s"


def test_args_keep_unicode_paths_as_single_items(tmp_path, tools):
    out = str(tmp_path / "José Ñ" / "My clip.%(ext)s")
    assert out in ytdlp_download_args(spec(Preset.AUDIO, 1080), out, tools)


def test_info_args(tools):
    assert ytdlp_info_args(URL, tools)[1:] == [
        "-J", "--no-playlist", "--flat-playlist", "--js-runtimes", f"deno:{tools.deno}", URL,
    ]
    assert ytdlp_info_args(URL, tools)[0] == str(tools.ytdlp)
