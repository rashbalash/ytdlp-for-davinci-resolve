"""App update check against GitHub releases (stdlib only, never raises)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from urllib.request import Request, urlopen

from rf_engine.config import APP_ID, VERSION

_NUMERIC = re.compile(r"^\d+(\.\d+)*$")
CHECK_INTERVAL = timedelta(hours=24)


def _parse_version(tag: str) -> tuple[int, ...] | None:
    text = tag.strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    if not _NUMERIC.match(text):
        return None
    return tuple(int(part) for part in text.split("."))


def is_newer(latest_tag: str, current: str) -> bool:
    """True if latest_tag is a strictly newer numeric version than current."""
    latest, cur = _parse_version(latest_tag), _parse_version(current)
    if latest is None or cur is None:
        return False
    width = max(len(latest), len(cur))
    pad = lambda v: v + (0,) * (width - len(v))  # noqa: E731
    return pad(latest) > pad(cur)


def latest_release(repo: str, fetch: Callable = urlopen) -> tuple[str, str] | None:
    """Return (tag_name, html_url) of the latest release, or None on any failure."""
    request = Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={
            "User-Agent": f"{APP_ID}/{VERSION}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with fetch(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
        tag, url = data["tag_name"], data["html_url"]
    except Exception:  # contract: never raises  # noqa: BLE001
        return None
    if not isinstance(tag, str) or not isinstance(url, str):
        return None
    return tag, url


def should_check(last_iso: str | None, now: datetime) -> bool:
    """True when no valid previous check exists or 24 h or more have passed."""
    if not last_iso:
        return True
    try:
        last = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
    except ValueError:
        return True
    if last.tzinfo is None and now.tzinfo is not None:
        last = last.replace(tzinfo=now.tzinfo)
    elif last.tzinfo is not None and now.tzinfo is None:
        last = last.replace(tzinfo=None)
    elapsed = now - last
    return elapsed >= CHECK_INTERVAL or elapsed < timedelta(0)
