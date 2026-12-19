from __future__ import annotations

import pytest

from rf_engine.errors import MESSAGES, ErrorKind, UserError, map_error


@pytest.mark.parametrize(
    "text,kind",
    [
        ("ERROR: [youtube] x: Sign in to confirm you’re not a bot", ErrorKind.BOT_CHECK),
        ("ERROR: [youtube] x: Sign in to confirm your age", ErrorKind.AGE_RESTRICTED),
        ("ERROR: [youtube] x: Private video", ErrorKind.UNAVAILABLE),
        ("ERROR: [youtube] x: Video unavailable", ErrorKind.UNAVAILABLE),
        ("ERROR: x: nsig extraction failed", ErrorKind.UPDATE_NEEDED),
        (
            "ERROR: unable to download video data: HTTP Error 403: Forbidden",
            ErrorKind.UPDATE_NEEDED,
        ),
        ("ERROR: [youtube] x: Requested format is not available", ErrorKind.UPDATE_NEEDED),
        ("ERROR: [instagram] x: login required", ErrorKind.LOGIN_REQUIRED),
        (
            "ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>",
            ErrorKind.NETWORK,
        ),
        ("OSError: [Errno 28] No space left on device", ErrorKind.DISK_FULL),
        ("ERROR: Unsupported URL: https://example.com", ErrorKind.UNSUPPORTED_URL),
        ("something odd", ErrorKind.GENERIC),
        ("", ErrorKind.GENERIC),
        (
            "ERROR: [youtube] x: This video is no longer available because the YouTube "
            "account associated with this video has been terminated.",
            ErrorKind.UNAVAILABLE,
        ),
        ("ERROR: [site] x: Please sign in to view this", ErrorKind.LOGIN_REQUIRED),
        ("ERROR: [site] x: cookies", ErrorKind.LOGIN_REQUIRED),
        ("ERROR: [youtube] x: This is a live stream", ErrorKind.LIVE),
        ("ERROR: [youtube] x: This video is private", ErrorKind.UNAVAILABLE),
        ("ERROR: x: signature extraction failed", ErrorKind.UPDATE_NEEDED),
        ("ERROR: x: timed out", ErrorKind.NETWORK),
        ("ERROR: [youtube] x: This live event will begin in 2 hours", ErrorKind.LIVE),
        ("ERROR: [youtube] x: Premieres in 3 days", ErrorKind.LIVE),
        ("ERROR: [youtube] x: This video is unavailable", ErrorKind.UNAVAILABLE),
        ("ERROR: [youtube] x: The connection timed out", ErrorKind.NETWORK),
    ],
)
def test_map_error(text, kind):
    assert map_error(text) == UserError(kind, MESSAGES[kind])


def test_error_lines_preferred_over_warnings():
    text = (
        "WARNING: [youtube] cookies are not supported here\n"
        "  ERROR: [youtube] x: Private video. Sign in if you've been granted access\n"
    )
    assert map_error(text).kind is ErrorKind.UNAVAILABLE


def test_whole_text_used_when_no_error_line():
    assert map_error("Traceback...\nOSError: [Errno 28] No space left").kind is ErrorKind.DISK_FULL


def test_every_kind_has_message():
    assert set(MESSAGES) == set(ErrorKind)


def test_playlist_message():
    assert MESSAGES[ErrorKind.PLAYLIST] == (
        "This link is a channel or playlist \u2014 paste a link to a single video."
    )
