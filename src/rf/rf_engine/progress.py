"""Parse progress and output-path lines from yt-dlp and ffmpeg."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_PROG_PREFIX = "RFPROG "
_PATH_PREFIX = "RFPATH "
_FFMPEG_KEY = "out_time_us="


@dataclass(frozen=True)
class Progress:
    phase: str
    fraction: float | None
    eta_s: int | None


def _num(token: str) -> float | None:
    try:
        value = float(token)
    except ValueError:
        return None
    # Reject nan/inf as well as non-numeric tokens such as "NA".
    return value if value == value and abs(value) != float("inf") else None


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def parse_ytdlp_line(line: str) -> Progress | None:
    """Parse `RFPROG <downloaded> <total> <estimate> <eta>`; None if not one."""
    if not line.startswith(_PROG_PREFIX):
        return None
    parts = line[len(_PROG_PREFIX):].split()
    if len(parts) != 4:
        return None
    downloaded, total, estimate, eta = (_num(p) for p in parts)
    fraction: float | None = None
    if downloaded is not None:
        if total is not None and total > 0:
            fraction = _clamp(downloaded / total)
        elif estimate is not None and estimate > 0:
            fraction = _clamp(downloaded / estimate)
    eta_s = int(eta) if eta is not None and eta >= 0 else None
    return Progress("download", fraction, eta_s)


def parse_ytdlp_path(line: str) -> Path | None:
    """Parse `RFPATH <absolute path>`; None if not one or the path is empty."""
    if not line.startswith(_PATH_PREFIX):
        return None
    path = line[len(_PATH_PREFIX):].rstrip("\r\n \t")
    return Path(path) if path else None


def parse_ffmpeg_line(line: str, duration: float | None) -> Progress | None:
    """Parse an ffmpeg `-progress` `out_time_us=` line against the known duration."""
    if duration is None or duration <= 0:
        return None
    line = line.strip()
    if not line.startswith(_FFMPEG_KEY):
        return None
    try:
        micros = int(line[len(_FFMPEG_KEY):])
    except ValueError:
        return None
    return Progress("convert", _clamp(micros / 1_000_000 / duration), None)
