"""Parsing and formatting of user-entered times and SMPTE timecodes."""

from __future__ import annotations

import re

_LAST_FIELD = r"\d+(?:\.\d+)?"
_TIME_FULL_RE = re.compile(
    rf"^(?:(?P<a>\d+):)?(?:(?P<b>\d+):)?(?P<last>{_LAST_FIELD})$", re.ASCII
)
_TC_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})[:;](\d{2})$", re.ASCII)


def parse_time(text: str) -> float:
    """Parse ``ss``, ``mm:ss`` or ``hh:mm:ss`` (last field may be fractional) to seconds."""
    m = _TIME_FULL_RE.match(text.strip())
    if not m:
        raise ValueError(f"Not a valid time: {text!r}")
    # Fields in order, first one unbounded, the rest must be < 60.
    fields = [g for g in (m.group("a"), m.group("b"), m.group("last")) if g is not None]
    seconds = 0.0
    for i, field in enumerate(fields):
        value = float(field)
        if i > 0 and value >= 60:
            raise ValueError(f"Minutes and seconds must be under 60: {text!r}")
        seconds = seconds * 60 + value
    return seconds


def format_time(seconds: float) -> str:
    total = int(max(seconds, 0))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def validate_range(start: float, end: float, duration: float | None) -> str | None:
    """Return a user-facing error message, or None if the range is valid."""
    if start < 0:
        return "In must be 0 or later."
    if end <= start:
        return "Out must be after In."
    if duration is not None and end > duration:
        return f"Out is past the end of the video ({format_time(duration)})."
    return None


def timecode_to_frame(tc: str, fps: float, drop_frame: bool) -> int:
    """Convert ``hh:mm:ss:ff`` / ``hh:mm:ss;ff`` to a zero-based frame count."""
    m = _TC_RE.match(tc.strip())
    if not m:
        raise ValueError(f"Not a valid timecode: {tc!r}")
    h, mi, s, f = (int(g) for g in m.groups())
    rate = round(fps)
    frames = (h * 3600 + mi * 60 + s) * rate + f
    if drop_frame and rate in (30, 60):
        drop = rate // 15  # 2 frames at 30, 4 at 60
        total_minutes = h * 60 + mi
        frames -= drop * (total_minutes - total_minutes // 10)
    return frames
