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


def load_settings(path: Path) -> Settings:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    known = {f.name for f in fields(Settings)}
    try:
        return Settings(**{k: v for k, v in data.items() if k in known})
    except TypeError:
        return Settings()


def save_settings(s: Settings, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    os.replace(tmp, path)
