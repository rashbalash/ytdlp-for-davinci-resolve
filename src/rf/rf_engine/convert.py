"""Resolve-safe conversion planning, ffmpeg arguments and size estimates."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rf_engine.config import ToolPaths
from rf_engine.media import MediaProbe, nearest_standard_rate
from rf_engine.presets import JobSpec, Preset

DEFAULT_FPS = 30.0

_RATE_STRINGS = {23.976: "24000/1001", 29.97: "30000/1001", 59.94: "60000/1001"}

_EVEN_SCALE = "scale=trunc(iw/2)*2:trunc(ih/2)*2"

_VIDEO_ARGS = {
    "copy": ["-c:v", "copy"],
    "h264": ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p"],
    "prores": [
        "-c:v", "prores_ks", "-profile:v", "2", "-vendor", "apl0", "-pix_fmt", "yuv422p10le",
    ],
    "dnxhr": ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"],
}

_AUDIO_ARGS = {
    "copy": ["-c:a", "copy"],
    "aac": ["-c:a", "aac", "-b:a", "320k", "-ar", "48000"],
    "pcm24": ["-c:a", "pcm_s24le", "-ar", "48000"],
    "mp3": ["-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000"],
}

# Approximate bitrates in bits/second at 1920x1080, 30 fps.
_BITRATES_1080P30 = {"prores": 147_000_000, "dnxhr": 145_000_000}


@dataclass(frozen=True)
class ConversionPlan:
    video: str | None  # "copy" | "h264" | "prores" | "dnxhr" | None (audio only)
    audio: str  # "copy" | "aac" | "pcm24" | "mp3"
    fps: float | None
    ext: str


_WAV_PLAN = ConversionPlan(None, "pcm24", None, "wav")


def _target_fps(probe: MediaProbe) -> float:
    return nearest_standard_rate(probe.fps) if probe.fps else DEFAULT_FPS


def plan_conversion(
    spec: JobSpec, probe: MediaProbe, src_ext: str = ".mp4"
) -> ConversionPlan | None:
    """Return the conversion needed, or None when the file is already final."""
    if spec.preset is Preset.AUDIO:
        if spec.audio_format == "mp3":
            return ConversionPlan(None, "mp3", None, "mp3")
        return _WAV_PLAN
    if probe.vcodec is None:
        return _WAV_PLAN
    if spec.preset is Preset.BEST:
        return ConversionPlan(spec.best_codec, "pcm24", _target_fps(probe), "mov")
    if probe.vcodec == "h264" and probe.is_cfr:
        if probe.acodec == "aac" and probe.sample_rate == 48000:
            if src_ext.lower() != ".mp4":
                return ConversionPlan("copy", "copy", None, "mp4")  # remux only
            return None
        return ConversionPlan("copy", "aac", None, "mp4")
    return ConversionPlan("h264", "aac", _target_fps(probe), "mp4")


def _rate_string(fps: float) -> str:
    for value, text in _RATE_STRINGS.items():
        if abs(fps - value) < 1e-6:
            return text
    return str(int(round(fps)))


def ffmpeg_args(plan: ConversionPlan, src: Path, dst: Path, tools: ToolPaths) -> list[str]:
    args = [str(tools.ffmpeg), "-hide_banner", "-nostdin", "-y", "-i", str(src)]
    if plan.video is None:
        args += ["-vn", "-map", "0:a:0"]
    else:
        args += ["-map", "0:v:0", "-map", "0:a:0?", *_VIDEO_ARGS[plan.video]]
        if plan.video != "copy":
            args += ["-vf", _EVEN_SCALE]  # encoders need even dimensions
        if plan.fps is not None:
            args += ["-r", _rate_string(plan.fps), "-fps_mode", "cfr"]
    args += _AUDIO_ARGS[plan.audio]
    if plan.ext == "mp4":
        args += ["-movflags", "+faststart"]
    args += ["-progress", "pipe:1", "-nostats", str(dst)]
    return args


def estimate_size_bytes(codec: str, width: int, height: int, fps: float, duration: float) -> int:
    try:
        rate = _BITRATES_1080P30[codec]
    except KeyError:
        raise ValueError(f"unknown codec: {codec!r}") from None
    bits = rate * width * height * fps * duration / (1920 * 1080 * 30)
    return int(round(bits / 8))


def estimate_for_quality(codec: str, quality: int, duration: float) -> int:
    """Estimate for a 16:9 source of the given height at 30 fps."""
    return estimate_size_bytes(codec, round(quality * 16 / 9), quality, 30, duration)


def ffprobe_args(path: Path, tools: ToolPaths) -> list[str]:
    return [
        str(tools.ffprobe), "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ]
