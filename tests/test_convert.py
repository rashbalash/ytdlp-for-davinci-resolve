from __future__ import annotations

from pathlib import Path

import pytest

from rf_engine.config import ToolPaths
from rf_engine.convert import (
    ConversionPlan,
    estimate_for_quality,
    estimate_size_bytes,
    ffmpeg_args,
    ffprobe_args,
    plan_conversion,
)
from rf_engine.media import MediaProbe
from rf_engine.presets import JobSpec, Preset

tools = ToolPaths(Path("yt-dlp"), Path("ffmpeg"), Path("ffprobe"), Path("deno"))
src = Path("in.mkv")
dst = Path("out.mp4")


def spec(preset, audio_format="wav", best_codec="prores"):
    return JobSpec("https://example.com/v", preset, 1080, audio_format, None, best_codec)


video_spec = spec(Preset.VIDEO)


def best_spec(codec):
    return spec(Preset.BEST, best_codec=codec)


def audio_spec(fmt):
    return spec(Preset.AUDIO, audio_format=fmt)


def probe(vcodec="h264", acodec="aac", fps=30.0, cfr=True, sr=48000):
    return MediaProbe(vcodec, acodec, 1920, 1080, fps, cfr, sr, 60.0)


p = probe()


def assert_seq(args, expected):
    it = iter(args)
    for item in expected:
        assert any(a == item for a in it), f"{item!r} missing or out of order in {args}"


def test_video_h264_aac48_cfr_needs_nothing():
    assert plan_conversion(video_spec, probe()) is None


def test_video_h264_cfr_aac44_resamples_audio_only():
    plan = plan_conversion(video_spec, probe(sr=44100))
    assert plan == ConversionPlan("copy", "aac", None, "mp4")


def test_video_h264_cfr_non_aac_audio_converted():
    plan = plan_conversion(video_spec, probe(acodec="opus"))
    assert plan == ConversionPlan("copy", "aac", None, "mp4")


def test_video_vfr_reencodes_to_standard_rate():
    assert plan_conversion(video_spec, probe(fps=29.96, cfr=False, sr=44100)) == ConversionPlan(
        "h264", "aac", 29.97, "mp4"
    )


def test_video_vp9_reencodes():
    plan = plan_conversion(video_spec, probe("vp9", "opus", 25.0, True, 48000))
    assert plan.video == "h264"


def test_video_without_video_stream_becomes_wav():
    plan = plan_conversion(video_spec, probe(vcodec=None))
    assert plan == ConversionPlan(None, "pcm24", None, "wav")


def test_video_unknown_fps_defaults_30():
    assert plan_conversion(video_spec, probe("vp9", fps=None)).fps == 30.0


def test_best_mac_prores():
    plan = plan_conversion(best_spec("prores"), probe("av1", "opus", 60.0, True, 48000))
    assert plan == ConversionPlan("prores", "pcm24", 60.0, "mov")


def test_best_win_dnxhr():
    assert plan_conversion(best_spec("dnxhr"), p).video == "dnxhr"


def test_best_audio_only_source_becomes_wav():
    assert plan_conversion(best_spec("prores"), probe(vcodec=None)) == ConversionPlan(
        None, "pcm24", None, "wav"
    )


def test_audio_wav():
    assert plan_conversion(audio_spec("wav"), p) == ConversionPlan(None, "pcm24", None, "wav")


def test_audio_mp3():
    assert plan_conversion(audio_spec("mp3"), p) == ConversionPlan(None, "mp3", None, "mp3")


def test_ffmpeg_args_h264():
    a = ffmpeg_args(ConversionPlan("h264", "aac", 29.97, "mp4"), src, dst, tools)
    assert a[:6] == ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", str(src)]
    assert_seq(a, ["-map", "0:v:0", "-map", "0:a:0?"])
    assert_seq(
        a,
        ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-r", "30000/1001", "-fps_mode", "cfr", "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
         "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(dst)],
    )
    assert a[-1] == str(dst) and "-progress" in a and "pipe:1" in a and "-y" in a


def test_ffmpeg_args_copy_video_has_no_rate():
    a = ffmpeg_args(ConversionPlan("copy", "aac", None, "mp4"), src, dst, tools)
    assert_seq(a, ["-c:v", "copy", "-c:a", "aac"])
    assert "-r" not in a and "-fps_mode" not in a


def test_ffmpeg_args_prores():
    a = ffmpeg_args(ConversionPlan("prores", "pcm24", 24.0, "mov"), src, Path("o.mov"), tools)
    assert_seq(a, ["-c:v", "prores_ks", "-profile:v", "2", "-vendor", "apl0",
                   "-pix_fmt", "yuv422p10le", "-r", "24", "-fps_mode", "cfr",
                   "-c:a", "pcm_s24le", "-ar", "48000"])
    assert "-movflags" not in a


def test_ffmpeg_args_dnxhr():
    a = ffmpeg_args(ConversionPlan("dnxhr", "pcm24", 23.976, "mov"), src, Path("o.mov"), tools)
    assert_seq(a, ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p",
                   "-r", "24000/1001"])


def test_ffmpeg_args_mp3():
    a = ffmpeg_args(ConversionPlan(None, "mp3", None, "mp3"), src, Path("o.mp3"), tools)
    assert_seq(a, ["-vn", "-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000"])
    assert "0:v:0" not in a and "-movflags" not in a


def test_ffmpeg_args_wav():
    a = ffmpeg_args(ConversionPlan(None, "pcm24", None, "wav"), src, Path("o.wav"), tools)
    assert_seq(a, ["-vn", "-map", "0:a:0", "-c:a", "pcm_s24le", "-ar", "48000"])


def test_ffprobe_args():
    assert ffprobe_args(src, tools) == [
        "ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(src)
    ]


def test_estimate_prores_1080p30_one_minute():
    assert estimate_size_bytes("prores", 1920, 1080, 30, 60) == 147_000_000 * 60 // 8


def test_estimate_scales_with_pixels_and_fps():
    assert estimate_size_bytes("dnxhr", 3840, 2160, 60, 60) == 145_000_000 * 4 * 2 * 60 // 8


def test_estimate_unknown_codec():
    with pytest.raises(ValueError):
        estimate_size_bytes("nope", 1920, 1080, 30, 60)


def test_estimate_for_quality():
    expect_1080 = estimate_size_bytes("prores", 1920, 1080, 30, 60)
    assert estimate_for_quality("prores", 1080, 60) == expect_1080
    expect_2160 = estimate_size_bytes("dnxhr", 3840, 2160, 30, 60)
    assert estimate_for_quality("dnxhr", 2160, 60) == expect_2160


EVEN = "scale=trunc(iw/2)*2:trunc(ih/2)*2"


@pytest.mark.parametrize("video", ["h264", "prores", "dnxhr"])
def test_ffmpeg_args_even_scale_on_reencode(video):
    a = ffmpeg_args(ConversionPlan(video, "aac", 30.0, "mp4"), src, dst, tools)
    assert a[a.index("-vf") + 1] == EVEN
    assert a.index("-vf") < a.index("-r")


@pytest.mark.parametrize(
    "plan",
    [ConversionPlan("copy", "aac", None, "mp4"), ConversionPlan(None, "pcm24", None, "wav"),
     ConversionPlan(None, "mp3", None, "mp3")],
)
def test_ffmpeg_args_no_scale_on_copy_or_audio(plan):
    assert "-vf" not in ffmpeg_args(plan, src, dst, tools)


def test_non_mp4_good_source_is_remuxed():
    plan = plan_conversion(video_spec, probe(), ".mkv")
    assert plan == ConversionPlan("copy", "copy", None, "mp4")


def test_mp4_extension_case_insensitive():
    assert plan_conversion(video_spec, probe(), ".MP4") is None
