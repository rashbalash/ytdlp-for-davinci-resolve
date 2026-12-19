from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from urllib.error import URLError

from rf_engine.config import VERSION
from rf_engine.updates import is_newer, latest_release, should_check

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)  # noqa: UP017 (py3.10 compat)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def test_is_newer():
    assert (
        is_newer("v0.2.0", "0.1.9")
        and not is_newer("v0.1.0", "0.1.0")
        and is_newer("0.10.0", "0.9.0")
    )


def test_is_newer_pads_and_rejects_unparseable():
    assert is_newer("1.0.1", "1.0") and not is_newer("1.0.0", "1")
    assert not is_newer("nightly", "0.1.0")
    assert not is_newer("v2.0.0-beta", "0.1.0")
    assert not is_newer("1.0.0", "dev")


def test_should_check_once_per_day():
    def minus(**kw):
        return (NOW - timedelta(**kw)).isoformat()

    assert should_check(None, NOW)
    assert not should_check(minus(hours=3), NOW)
    assert should_check(minus(hours=25), NOW)
    assert should_check(minus(hours=24), NOW)


def test_should_check_handles_garbage_naive_and_z_suffix():
    assert should_check("not a date", NOW)
    assert not should_check("2026-12-18T10:00:00", NOW)  # naive treated as same zone
    assert not should_check("2026-12-18T10:00:00Z", NOW)
    assert should_check("2026-12-19T10:00:00+00:00", NOW)  # future timestamp -> recheck


def test_latest_release_parses_tag_and_url():
    seen = {}

    def fetch(req, timeout=None):
        seen["url"] = req.full_url
        seen["timeout"] = timeout
        seen["ua"] = req.get_header("User-agent")
        return FakeResponse(json.dumps({"tag_name": "v0.2.0", "html_url": "https://x/r"}).encode())

    assert latest_release("u/r", fetch=fetch) == ("v0.2.0", "https://x/r")
    assert seen["url"] == "https://api.github.com/repos/u/r/releases/latest"
    assert seen["timeout"] == 5
    assert seen["ua"] == f"YtdlpForResolve/{VERSION}"


def test_latest_release_handles_network_error():
    def raising(req, timeout=None):
        raise URLError("x")

    assert latest_release("u/r", fetch=raising) is None


def test_latest_release_handles_timeout_bad_json_and_missing_keys():
    def timeout(req, timeout=None):
        raise TimeoutError()

    assert latest_release("u/r", fetch=timeout) is None
    assert latest_release("u/r", fetch=lambda r, timeout=None: FakeResponse(b"<html>")) is None
    assert (
        latest_release("u/r", fetch=lambda r, timeout=None: FakeResponse(b'{"tag_name": "v1"}'))
        is None
    )
    assert latest_release("u/r", fetch=lambda r, timeout=None: FakeResponse(b"[1, 2]")) is None


def test_latest_release_handles_http_client_errors():
    import http.client

    def raising(req, timeout=None):
        raise http.client.IncompleteRead(b"")

    assert latest_release("u/r", fetch=raising) is None
