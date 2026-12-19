"""Pure, UI-toolkit-free logic behind the YT-DLP Downloader window."""

from __future__ import annotations

import re
import weakref
from urllib.parse import parse_qs, urlsplit

from rf_engine import config
from rf_engine.convert import estimate_for_quality
from rf_engine.filenames import sanitize
from rf_engine.jobs import Job, JobState
from rf_engine.media import VideoInfo
from rf_engine.presets import Preset, effective_preset

TIME_RANGE_DISABLED_TOOLTIP = "Time range works with one link at a time."
PLAYLIST_NOTICE = "Playlist link: only the linked video will be downloaded."
PLAYLIST_ONLY_MESSAGE = (
    "Playlist pages aren't supported yet. Open one video and copy its link instead."
)
DEFAULT_QUALITIES = [1080, 720, 480, 360]

PATTERN_ERROR = (
    "File names can only use {title}, {id}, {uploader} and {date} (plus your own text), "
    "and must not be empty."
)
_PATTERN_FIELD = re.compile(r"\{(?:title|id|uploader|date)\}")

DISCLAIMER = (
    "Not affiliated with Blackmagic Design or YouTube. Only download content you own or have "
    "permission to use; respect copyright and the platform's terms."
)

_ACTIVE_VERBS = {
    JobState.FETCHING: "Fetching",
    JobState.DOWNLOADING: "Downloading",
    JobState.CONVERTING: "Converting",
}


def parse_urls(text: str) -> list[str]:
    """http(s) links in whitespace-separated text, de-duplicated in order."""
    seen: dict[str, None] = {}
    for token in text.split():
        if token.lower().startswith(("http://", "https://")):
            seen.setdefault(token)
    return list(seen)


def quality_options(infos: list[VideoInfo]) -> list[int]:
    heights = {h for info in infos for h in info.heights}
    return sorted(heights, reverse=True) if heights else list(DEFAULT_QUALITIES)


# Landscape widths of the standard tiers, for sites that don't name their formats.
_TIER_BY_WIDTH = {256: 144, 426: 240, 640: 360, 854: 480, 1280: 720, 1920: 1080,
                  2560: 1440, 3840: 2160, 7680: 4320}
_TIER_NAMES = {2160: "4K", 4320: "8K"}


def _width(height: int, infos: list[VideoInfo]) -> int | None:
    return next((i.widths[height] for i in infos if height in i.widths), None)


def _tier(height: int, infos: list[VideoInfo]) -> int:
    """The everyday name of a frame height: 960 on a 2:1 1920×960 video is "1080p"."""
    named = next((i.tiers[height] for i in infos if height in i.tiers), None)
    if named is not None:
        return named
    width = _width(height, infos)
    if width is None:
        return height
    if width >= height and width in _TIER_BY_WIDTH:
        return _TIER_BY_WIDTH[width]
    return min(width, height)


def tier_name(height: int, infos: list[VideoInfo]) -> str:
    tier = _tier(height, infos)
    return _TIER_NAMES.get(tier, f"{tier}p")


def quality_label(height: int, infos: list[VideoInfo]) -> str:
    """Menu text for a quality: "4K · 3840×1920", or "720p" when the size is unknown."""
    name = tier_name(height, infos)
    width = _width(height, infos)
    return f"{name} · {width}×{height}" if width else name


def quality_labels(options: list[int], infos: list[VideoInfo]) -> list[str]:
    return [quality_label(h, infos) for h in options]


def default_quality(options: list[int], saved: int) -> int:
    fitting = [o for o in options if o <= saved]
    return max(fitting) if fitting else min(options)


def time_range_enabled(link_count: int) -> bool:
    return link_count == 1


def status_line(jobs: list[Job]) -> str:
    for position, job in enumerate(jobs, start=1):
        verb = _ACTIVE_VERBS.get(job.state)
        if verb is not None:
            return f"{verb} {position} of {len(jobs)} · {round(job.fraction * 100)}%"
    queued = sum(1 for j in jobs if j.state is JobState.QUEUED)
    if queued:
        return f"Waiting · {queued} queued"
    if not jobs:
        return "Ready"
    done = sum(1 for j in jobs if j.state in (JobState.DONE, JobState.IMPORT_READY))
    failed = sum(1 for j in jobs if j.state is JobState.FAILED)
    cancelled = sum(1 for j in jobs if j.state is JobState.CANCELLED)
    text = f"Finished · {done} done, {failed} failed"
    if cancelled:
        text += f", {cancelled} cancelled"
    return text


def playlist_kind(url: str) -> str | None:
    """'video' for a video link inside a playlist, 'playlist' for a playlist page, else None."""
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    if parts.path.rstrip("/").endswith("/playlist"):
        return "playlist"
    if "list" in query:
        return "video"
    return None


def validate_pattern(pattern: str) -> str | None:
    """PATTERN_ERROR unless pattern uses only known placeholders and renders to a name."""
    text = pattern.strip()
    literal = _PATTERN_FIELD.sub("", text)
    if not text or "{" in literal or "}" in literal:
        return PATTERN_ERROR
    sample = _PATTERN_FIELD.sub("x", text)
    if sanitize(sample) == "download" and sample.strip().lower() != "download":
        return PATTERN_ERROR  # sanitising leaves nothing (e.g. only slashes or dots)
    return None


def text_bar(fraction: float, width: int = 20) -> str:
    filled = round(max(0.0, min(1.0, fraction)) * width)
    return "█" * filled + "▒" * (width - filled)


_ROW_STATES = {
    JobState.QUEUED: "Queued",
    JobState.FETCHING: "Fetching info",
    JobState.IMPORT_READY: "Importing",
    JobState.DONE: "Done",
    JobState.CANCELLED: "Cancelled",
}


def job_row(job: Job, note: str | None, fraction: float) -> tuple[str, str]:
    """(title, status) for a queue row; note (e.g. an import result) replaces "Done"."""
    title = job.info.title if job.info else job.spec.url
    if job.state is JobState.FAILED:
        status = job.error.message if job.error else "Failed"
    elif job.state in (JobState.DOWNLOADING, JobState.CONVERTING):
        status = f"{_ACTIVE_VERBS[job.state]} {round(fraction * 100)}%"
    elif job.state is JobState.DONE and note:
        status = note
    else:
        status = _ROW_STATES[job.state]
    return title, status


def size_hint(preset: Preset, codec: str, info: VideoInfo | None, quality: int) -> str | None:
    """Estimated size when the download will be converted for Best quality, else None."""
    if not info or not info.duration:
        return None
    if effective_preset(preset, quality, info.has_video)[0] is not Preset.BEST:
        return None
    height = min(quality, max(info.heights)) if info.heights else quality
    size = estimate_for_quality(codec, height, info.duration)
    return f"About {size / 1e9:.1f} GB after conversion"


def _clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def info_line(info: VideoInfo) -> str:
    parts: list[str] = []
    if info.uploader:
        parts.append(info.uploader)
    if info.duration is not None:
        parts.append(_clock(info.duration))
    if info.heights:
        parts.append(f"up to {tier_name(max(info.heights), [info])}")
    elif not info.has_video:
        parts.append("audio only")
    return " · ".join(parts)


class ProgressSmoother:
    """Keeps a job's displayed progress from going backwards within a phase.

    yt-dlp restarts 0..1 for the audio stream after the video stream; a new phase
    (state or message change) starts again from the job's own fraction.
    """

    def __init__(self) -> None:
        # Keyed by the job itself (weakly), so a finished job's entry goes away with it and
        # a new job can never pick up an old one's progress through a reused id().
        self._seen: weakref.WeakKeyDictionary[Job, tuple[JobState, str, float]] = (
            weakref.WeakKeyDictionary()
        )

    def display(self, job: Job) -> float:
        previous = self._seen.get(job)
        value = job.fraction
        if previous is not None and previous[:2] == (job.state, job.message):
            value = max(value, previous[2])
        self._seen[job] = (job.state, job.message, value)
        return value


def about_text() -> str:
    return "\n".join([
        f"{config.APP_NAME} {config.VERSION}",
        f"Copyright 2026 {config.AUTHOR} · Apache License 2.0",
        "",
        "Uses yt-dlp (Unlicense; executables GPLv3+), FFmpeg (LGPL/GPL by build) and "
        "Deno (MIT). They are downloaded separately and keep their own licences.",
        "",
        DISCLAIMER,
        "",
        f"https://github.com/{config.GITHUB_REPO}",
    ])
