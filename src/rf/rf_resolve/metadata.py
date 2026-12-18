"""Source metadata written onto imported media pool items."""

from __future__ import annotations

from datetime import date

from rf_engine.media import VideoInfo


def _iso(upload_date: str) -> str:
    return f"{upload_date[0:4]}-{upload_date[4:6]}-{upload_date[6:8]}"


def source_metadata(info: VideoInfo, downloaded: date) -> dict[str, str]:
    parts = [f"Source: {info.webpage_url}"]
    if info.uploader:
        parts.append(info.uploader)
    if info.upload_date and len(info.upload_date) == 8:
        parts.append(f"uploaded {_iso(info.upload_date)}")
    parts.append(f"downloaded {downloaded.isoformat()}")
    md = {"Description": info.title, "Comments": " · ".join(parts)}
    if info.uploader:
        md["Keywords"] = info.uploader
    return md


def apply_metadata(item, md: dict[str, str]) -> bool:
    try:
        return bool(item.SetMetadata(md))
    except Exception:
        return False
