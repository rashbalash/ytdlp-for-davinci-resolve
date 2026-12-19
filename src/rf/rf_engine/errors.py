"""Map raw yt-dlp/ffmpeg output to plain-language errors."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ErrorKind(Enum):
    UPDATE_NEEDED = "update_needed"
    BOT_CHECK = "bot_check"
    UNAVAILABLE = "unavailable"
    AGE_RESTRICTED = "age_restricted"
    LOGIN_REQUIRED = "login_required"
    NETWORK = "network"
    DISK_FULL = "disk_full"
    UNSUPPORTED_URL = "unsupported_url"
    LIVE = "live"
    PLAYLIST = "playlist"
    TOOLS_MISSING = "tools_missing"
    GENERIC = "generic"


@dataclass(frozen=True)
class UserError:
    kind: ErrorKind
    message: str


MESSAGES: dict[ErrorKind, str] = {
    ErrorKind.UPDATE_NEEDED: "YouTube changed something — press Update yt-dlp and try again.",
    ErrorKind.BOT_CHECK: (
        "The site asked to confirm you're not a bot. Press Update yt-dlp; "
        "if it keeps happening, browser sign-in support is coming in a later version."
    ),
    ErrorKind.UNAVAILABLE: "This video is private, removed or unavailable.",
    ErrorKind.AGE_RESTRICTED: "Age-restricted (sign-in needed — coming in a later version).",
    ErrorKind.LOGIN_REQUIRED: "This site needs you to be signed in — coming in a later version.",
    ErrorKind.NETWORK: "No internet connection, or the site didn't respond.",
    ErrorKind.DISK_FULL: "Not enough disk space in the download folder.",
    ErrorKind.UNSUPPORTED_URL: "That link isn't supported.",
    ErrorKind.LIVE: "Live streams and premieres aren't supported yet.",
    ErrorKind.PLAYLIST: "This link is a channel or playlist — paste a link to a single video.",
    ErrorKind.TOOLS_MISSING: "Download tools are missing or broken — open Settings › Repair tools.",
    ErrorKind.GENERIC: "Download failed. Use Help › Copy diagnostics and report it.",
}

# Order matters: first match wins.
_RULES: tuple[tuple[ErrorKind, tuple[str, ...]], ...] = (
    (ErrorKind.BOT_CHECK, ("not a bot",)),
    (ErrorKind.AGE_RESTRICTED, ("confirm your age", "age-restricted", "age restricted")),
    (ErrorKind.LIVE, ("this live event", "is a live", "premieres in", "live event will begin")),
    (
        ErrorKind.UNAVAILABLE,
        ("private video", "video unavailable", "has been removed",
         "this video is unavailable", "video has been removed",
         "video is no longer available", "this video is private"),
    ),
    (
        ErrorKind.UPDATE_NEEDED,
        ("nsig extraction failed", "signature extraction failed",
         "http error 403", "requested format is not available"),
    ),
    (
        ErrorKind.LOGIN_REQUIRED,
        ("login required", "cookies", "log in to", "please sign in", "requires authentication"),
    ),
    (
        ErrorKind.NETWORK,
        ("getaddrinfo", "errno 11001", "timed out", "name or service not known",
         "temporary failure in name resolution", "connection refused",
         "network is unreachable"),
    ),
    (ErrorKind.DISK_FULL, ("errno 28", "no space left")),
    (ErrorKind.UNSUPPORTED_URL, ("unsupported url",)),
)


def map_error(output: str) -> UserError:
    """Classify tool output; ERROR: lines take precedence over other text."""
    error_lines = [ln for ln in output.splitlines() if ln.lstrip().startswith("ERROR:")]
    haystack = "\n".join(error_lines) if error_lines else output
    haystack = haystack.lower()
    for kind, needles in _RULES:
        if any(n in haystack for n in needles):
            return UserError(kind, MESSAGES[kind])
    return UserError(ErrorKind.GENERIC, MESSAGES[ErrorKind.GENERIC])
