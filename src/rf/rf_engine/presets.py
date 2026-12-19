"""Download presets and yt-dlp argument building."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum

from rf_engine.config import ToolPaths
from rf_engine.media import VideoInfo

NOTE_NO_H264 = "YouTube has no H.264 above 1080p — switched to Best quality."
NOTE_NO_VIDEO = "This link has no video — downloading audio only."

PROGRESS_TEMPLATE = (
    "download:RFPROG %(progress.downloaded_bytes)s %(progress.total_bytes)s "
    "%(progress.total_bytes_estimate)s %(progress.eta)s"
)


class Preset(str, Enum):  # noqa: UP042 - StrEnum needs 3.11; 3.10 is best-effort
    VIDEO = "video"
    BEST = "best"
    AUDIO = "audio"


@dataclass(frozen=True)
class JobSpec:
    url: str
    preset: Preset
    quality: int
    audio_format: str
    section: tuple[float, float] | None
    best_codec: str


VIDEO_MAX_HEIGHT = 1080  # quality level (short side): no H.264 above 1080p on YouTube


def effective_preset(
    preset: Preset, quality: int, has_video: bool = True
) -> tuple[Preset, str | None]:
    """The preset a download will really use, and the note explaining a switch (or None).

    Shared by the engine (adjust_spec) and the window, so both always agree.
    """
    if not has_video and preset in (Preset.VIDEO, Preset.BEST):
        return Preset.AUDIO, NOTE_NO_VIDEO
    if preset is Preset.VIDEO and quality > VIDEO_MAX_HEIGHT:
        return Preset.BEST, NOTE_NO_H264
    return preset, None


def adjust_spec(spec: JobSpec, info: VideoInfo) -> tuple[JobSpec, list[str]]:
    preset, note = effective_preset(spec.preset, spec.quality, info.has_video)
    if note is None:
        return spec, []
    return replace(spec, preset=preset), [note]


def format_selector(spec: JobSpec) -> str:
    """Which streams to fetch; the quality cap itself is format_sort's job."""
    if spec.preset is Preset.VIDEO:
        return "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[vcodec^=avc1]/bv*+ba/b"
    if spec.preset is Preset.BEST:
        return "bv*[dynamic_range=SDR]+ba/bv*+ba/b"
    return "ba/b"


def format_sort(spec: JobSpec) -> str | None:
    """yt-dlp's res is a frame's short side, so this caps 1080p at 1920×1080 landscape and
    1080×1920 vertical alike (a height filter would cut a 1080p Short to 608×1080)."""
    return None if spec.preset is Preset.AUDIO else f"res:{spec.quality}"


def _num(x: float) -> str:
    return str(int(x)) if float(x) == int(x) else str(x)


def ytdlp_info_args(url: str, tools: ToolPaths) -> list[str]:
    # --flat-playlist: a channel or playlist page comes back at once as a list (which
    # parse_video_info refuses) instead of yt-dlp reading every video in it first.
    return [
        str(tools.ytdlp), "-J", "--no-playlist", "--flat-playlist",
        "--js-runtimes", f"deno:{tools.deno}", url,
    ]


# yt-dlp exits with this code once --max-downloads is reached (after a complete download).
MAX_DOWNLOADS_EXIT = 101


def ytdlp_download_args(spec: JobSpec, out_template: str, tools: ToolPaths) -> list[str]:
    args = [
        str(tools.ytdlp),
        "-o", out_template,
        "-f", format_selector(spec),
        *(["-S", sort] if (sort := format_sort(spec)) else []),
        "--no-playlist",
        "--max-downloads", "1",  # never more than one video, even if the link is a list
        "--newline",
        "--no-mtime",
        "--windows-filenames",
        "--ffmpeg-location", str(tools.ffmpeg.parent),
        "--js-runtimes", f"deno:{tools.deno}",
        "--progress-template", PROGRESS_TEMPLATE,
        "--progress",
        "--print", "after_move:RFPATH %(filepath)s",
    ]
    if spec.preset is Preset.VIDEO:
        args += ["--merge-output-format", "mp4"]
    elif spec.preset is Preset.BEST:
        args += ["--merge-output-format", "mkv"]
    if spec.section is not None:
        start, end = spec.section
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end <= start:
            raise ValueError(f"invalid section: {spec.section!r}")
        args += ["--download-sections", f"*{_num(start)}-{_num(end)}", "--force-keyframes-at-cuts"]
    args.append(spec.url)
    return args
