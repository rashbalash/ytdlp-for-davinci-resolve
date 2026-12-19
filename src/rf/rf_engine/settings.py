"""User settings persisted as JSON."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass
class Settings:
    preset: str = "video"
    quality: int = 1080
    audio_format: str = "wav"
    bin_path: list[str] | None = None
    add_to_timeline: bool = False
    download_dir: str | None = None
    filename_pattern: str = "{title} [{id}]"
    check_updates_on_launch: bool = True
    ytdlp_channel: str = "stable"
    best_codec: str | None = None
    last_ytdlp_check: str | None = None


_CHOICES = {
    "preset": ("video", "best", "audio"),
    "audio_format": ("wav", "mp3"),
    "ytdlp_channel": ("stable", "nightly"),
    "best_codec": ("prores", "dnxhr"),
}
_BOOLS = ("add_to_timeline", "check_updates_on_launch")
_OPTIONAL_TEXT = ("download_dir", "last_ytdlp_check")


class _Invalid(Exception):
    pass


def _height(value: object) -> int:
    if isinstance(value, bool):
        raise _Invalid
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int) or value <= 0:
        raise _Invalid
    return value


def _coerce(name: str, value: object) -> object:
    """value made valid for field name; _Invalid if it cannot be (the default is used)."""
    if name == "quality":
        return _height(value)
    if name in _CHOICES:
        if value not in _CHOICES[name]:
            raise _Invalid
        return value
    if name in _BOOLS:
        if not isinstance(value, bool):
            raise _Invalid
        return value
    if name in _OPTIONAL_TEXT:
        if value is not None and not isinstance(value, str):
            raise _Invalid
        return value
    if name == "bin_path":
        if value is None:
            return None
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            raise _Invalid
        return list(value)
    if name == "filename_pattern":
        if not isinstance(value, str) or not value.strip():
            raise _Invalid
        return value
    raise _Invalid


def load_settings(path: Path) -> Settings:
    """Saved settings; a missing, corrupt or hand-edited file never fails: each field that
    is missing or invalid gets its default."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    values = {}
    for f in fields(Settings):
        if f.name not in data:
            continue
        try:
            values[f.name] = _coerce(f.name, data[f.name])
        except _Invalid:
            pass
    return Settings(**values)


def save_settings(s: Settings, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    os.replace(tmp, path)
