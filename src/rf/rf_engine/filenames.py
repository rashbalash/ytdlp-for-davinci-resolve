"""Safe, cross-platform output file names."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from rf_engine.media import VideoInfo
from rf_engine.timecode import format_time

_DROPPED_CATEGORIES = frozenset({"So", "Cs", "Co", "Cc", "Cf"})
_RESERVED_CHARS = '<>:"/\\|?*'
_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_PLACEHOLDER_RE = re.compile(r"\{(title|id|uploader|date)\}")


def sanitize(name: str, max_len: int = 120) -> str:
    cleaned = "".join(
        " " if ch in _RESERVED_CHARS else ch
        for ch in name
        if unicodedata.category(ch) not in _DROPPED_CATEGORIES
    )
    cleaned = " ".join(cleaned.split())[:max_len].rstrip(". ")
    if not cleaned:
        return "download"
    if cleaned.split(".")[0].rstrip().upper() in _RESERVED_NAMES:
        cleaned += "_"
    return cleaned


def render_name(
    pattern: str, info: VideoInfo, section: tuple[float, float] | None
) -> str:
    d = info.upload_date
    values = {
        "title": info.title,
        "id": info.id,
        "uploader": info.uploader or "",
        "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d and len(d) == 8 else "",
    }
    name = sanitize(_PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], pattern))
    if section is not None:
        start, end = (format_time(t).replace(":", "-") for t in section)
        name += f" {start}_{end}"
    return name


def unique_path(directory: Path, stem: str, ext: str) -> Path:
    """First non-existing ``stem.ext``, ``stem (2).ext``, ... in ``directory``."""
    candidate = directory / f"{stem}{ext}"
    n = 2
    while candidate.exists():
        candidate = directory / f"{stem} ({n}){ext}"
        n += 1
    return candidate
