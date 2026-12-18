from __future__ import annotations

from datetime import date

from fakes import FakeMediaPoolItem
from rf_engine.media import VideoInfo
from rf_resolve.metadata import apply_metadata, source_metadata


def make_info(**kw):
    base = dict(
        id="abc", extractor="youtube", title="My Title", uploader="Chan",
        upload_date="20260102", duration=10.0, webpage_url="https://youtu.be/abc",
        thumbnail=None, heights=[1080], has_video=True,
    )
    base.update(kw)
    return VideoInfo(**base)


D = date(2026, 12, 18)


def test_source_metadata():
    md = source_metadata(make_info(), D)
    assert md["Comments"] == (
        "Source: https://youtu.be/abc · Chan · uploaded 2026-01-02 · downloaded 2026-12-18"
    )
    assert md["Description"] == "My Title" and md["Keywords"] == "Chan"


def test_source_metadata_without_uploader():
    md = source_metadata(make_info(uploader=None, upload_date=None, webpage_url="https://x"), D)
    assert md["Comments"] == "Source: https://x · downloaded 2026-12-18"
    assert "Keywords" in md and md["Keywords"] == ""


def test_source_metadata_date_only():
    md = source_metadata(make_info(uploader=None, webpage_url="https://x"), D)
    assert md["Comments"] == (
        "Source: https://x · uploaded 2026-01-02 · downloaded 2026-12-18"
    )


def test_apply_metadata_passes_result():
    item = FakeMediaPoolItem()
    assert apply_metadata(item, {"Description": "d"}) is True
    assert item.metadata == {"Description": "d"}
    assert apply_metadata(FakeMediaPoolItem(metadata_ok=False), {"a": "b"}) is False


def test_apply_metadata_never_raises():
    assert apply_metadata(FakeMediaPoolItem(raises=True), {"a": "b"}) is False
