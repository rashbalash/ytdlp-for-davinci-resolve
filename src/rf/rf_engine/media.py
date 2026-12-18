"""Parsing of yt-dlp ``-J`` info and ffprobe JSON output."""

from __future__ import annotations

from dataclasses import dataclass

STANDARD_RATES = (23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0)
_CFR_TOLERANCE = 0.01


class LiveNotSupported(Exception):
    """Raised for live or upcoming streams, which cannot be downloaded."""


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
    heights: list[int]
    has_video: bool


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


def parse_video_info(data: dict) -> VideoInfo:
    if data.get("is_live") or data.get("live_status") in ("is_live", "is_upcoming"):
        raise LiveNotSupported(data.get("title") or "live stream")
    for key in ("id", "title", "webpage_url"):
        if not data.get(key):
            raise ValueError(f"yt-dlp info is missing required field: {key}")
    heights = {
        int(f["height"])
        for f in data.get("formats") or []
        if f.get("vcodec") not in (None, "none") and isinstance(f.get("height"), (int, float))
    }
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
        heights=sorted(heights, reverse=True),
        has_video=bool(heights),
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


def _int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_ffprobe(data: dict) -> MediaProbe:
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps = None
    is_cfr = False
    if video:
        avg = _rate(video.get("avg_frame_rate"))
        raw = _rate(video.get("r_frame_rate"))
        fps = round(avg or raw, 3) if (avg or raw) else None
        is_cfr = avg is not None and raw is not None and abs(raw - avg) <= _CFR_TOLERANCE
    return MediaProbe(
        vcodec=video.get("codec_name") if video else None,
        acodec=audio.get("codec_name") if audio else None,
        width=_int(video.get("width")) if video else None,
        height=_int(video.get("height")) if video else None,
        fps=fps,
        is_cfr=is_cfr,
        sample_rate=_int(audio.get("sample_rate")) if audio else None,
        duration=_float((data.get("format") or {}).get("duration")),
    )


def nearest_standard_rate(fps: float) -> float:
    return min(STANDARD_RATES, key=lambda r: abs(r - fps))
