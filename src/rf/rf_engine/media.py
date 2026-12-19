"""Parsing of yt-dlp ``-J`` info and ffprobe JSON output."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STANDARD_RATES = (23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0)
_CFR_TOLERANCE = 0.01
_MAX_SANE_FPS = 240
# Landscape widths of the standard levels, for sites that don't name their formats.
_LEVEL_BY_WIDTH = {256: 144, 426: 240, 640: 360, 854: 480, 1280: 720, 1920: 1080,
                   2560: 1440, 3840: 2160, 7680: 4320}
_TIER_NOTE = re.compile(r"^(\d{3,4})p")  # YouTube's format_note: 1080p, 1080p60, 2160p HDR


class LiveNotSupported(Exception):
    """Raised for live or upcoming streams, which cannot be downloaded."""


class PlaylistNotSupported(Exception):
    """Raised when the link is a channel, playlist or other multi-video page."""


@dataclass(frozen=True)
class VideoInfo:
    id: str
    extractor: str
    title: str
    uploader: str | None
    upload_date: str | None
    duration: float | None
    webpage_url: str
    thumbnail: str | None
    # Quality levels offered, best first, named like YouTube: 1080 is "1080p" whatever the
    # shape, so a vertical 1080×1920 Short and a 2:1 1920×960 video are both 1080.
    qualities: list[int]
    has_video: bool
    # Per quality level: the frame a download at that level gets, as (width, height).
    frames: dict[int, tuple[int, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class MediaProbe:
    vcodec: str | None
    acodec: str | None
    width: int | None
    height: int | None
    fps: float | None
    is_cfr: bool
    sample_rate: int | None
    duration: float | None


def _better_frame(new: tuple[int, int], old: tuple[int, int] | None, level: int) -> bool:
    """Prefer the largest frame whose short side fits the level, as yt-dlp's res:<level>
    sort picks it (YouTube calls 608×1080 "480p", but 480p downloads get 480×854)."""
    if old is None:
        return True

    def rank(frame: tuple[int, int]) -> tuple[bool, int]:
        return min(frame) <= level, frame[0] * frame[1]

    return rank(new) > rank(old)


def quality_level(width: int | None, height: int, note: object = None) -> int:
    """The quality level of one format: the site's own name when it gives one ("1080p60"),
    else the standard level its width matches, else its short side."""
    named = _TIER_NOTE.match(str(note or ""))
    if named:
        return int(named.group(1))
    if width is None:
        return height
    if width >= height and width in _LEVEL_BY_WIDTH:
        return _LEVEL_BY_WIDTH[width]
    return min(width, height)


def parse_video_info(data: dict) -> VideoInfo:
    if data.get("_type") in ("playlist", "multi_video") or "entries" in data:
        raise PlaylistNotSupported(data.get("title") or data.get("webpage_url") or "playlist")
    if data.get("is_live") or data.get("live_status") in ("is_live", "is_upcoming"):
        raise LiveNotSupported(data.get("title") or "live stream")
    for key in ("id", "title", "webpage_url"):
        if not data.get(key):
            raise ValueError(f"yt-dlp info is missing required field: {key}")
    # Single-format extractors have no formats[]; treat the top-level data as one format.
    formats = data.get("formats") or [data]
    video_formats = [f for f in formats if f.get("vcodec") != "none"]
    qualities: set[int] = set()
    frames: dict[int, tuple[int, int]] = {}
    for f in video_formats:
        if not isinstance(f.get("height"), (int, float)):
            continue
        height = int(f["height"])
        width = int(f["width"]) if isinstance(f.get("width"), (int, float)) else None
        level = quality_level(width, height, f.get("format_note"))
        qualities.add(level)
        if width and _better_frame((width, height), frames.get(level), level):
            frames[level] = (width, height)
    duration = data.get("duration")
    return VideoInfo(
        id=str(data["id"]),
        extractor=str(data.get("extractor_key") or data.get("extractor") or "").lower(),
        title=data["title"],
        uploader=data.get("uploader"),
        upload_date=data.get("upload_date"),
        duration=float(duration) if duration is not None else None,
        webpage_url=data["webpage_url"],
        thumbnail=data.get("thumbnail"),
        qualities=sorted(qualities, reverse=True),
        has_video=bool(video_formats),
        frames=frames,
    )


def _rate(value: object) -> float | None:
    """Parse an ffprobe rational like '30000/1001'; None if absent or zero-denominator."""
    if not isinstance(value, str) or not value:
        return None
    try:
        num, _, den = value.partition("/")
        d = float(den) if den else 1.0
        return float(num) / d if d else None
    except ValueError:
        return None


def _num(value: object, cast: type[int] | type[float]) -> int | float | None:
    try:
        return cast(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_ffprobe(data: dict) -> MediaProbe:
    streams = data.get("streams") or []
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and (s.get("disposition") or {}).get("attached_pic") != 1
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps = None
    is_cfr = False
    if video:
        avg = _rate(video.get("avg_frame_rate"))
        raw = _rate(video.get("r_frame_rate"))
        if avg is not None and avg <= 0:
            avg = None
        if raw is not None and not 0 < raw <= _MAX_SANE_FPS:
            raw = None
        fps = round(avg if avg is not None else raw, 3) if (avg or raw) else None
        is_cfr = avg is not None and raw is not None and abs(raw - avg) <= _CFR_TOLERANCE
    return MediaProbe(
        vcodec=video.get("codec_name") if video else None,
        acodec=audio.get("codec_name") if audio else None,
        width=_num(video.get("width"), int) if video else None,
        height=_num(video.get("height"), int) if video else None,
        fps=fps,
        is_cfr=is_cfr,
        sample_rate=_num(audio.get("sample_rate"), int) if audio else None,
        duration=_num((data.get("format") or {}).get("duration"), float),
    )


def nearest_standard_rate(fps: float) -> float:
    return min(STANDARD_RATES, key=lambda r: abs(r - fps))
