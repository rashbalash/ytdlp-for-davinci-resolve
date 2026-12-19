from __future__ import annotations

from fakes import (
    FakeFolder,
    FakeMediaPool,
    FakeMediaPoolItem,
    FakeProject,
    FakeTimeline,
    FakeTimelineItem,
)
from rf_resolve.timeline import place_at_playhead

FAIL = "Couldn't place the clip on the timeline — it's in the bin."
NO_TL = "No timeline is open — the clip was imported to the bin only."
REC = 86640  # 01:00:10:00 @ 24 fps
BUSY = FakeTimelineItem(REC - 10, REC + 10)


def pool():
    return FakeMediaPool(FakeFolder("Master"))


def run(tl, audio_only=False, duration=2.0):
    p = pool()
    p.timeline = tl
    item = FakeMediaPoolItem()
    msg = place_at_playhead(FakeProject(tl), p, item, duration, audio_only)
    return msg, p, item


def test_place_at_playhead_first_free_track():
    tl = FakeTimeline(video=[[BUSY], []], audio=[[BUSY], []])
    msg, p, item = run(tl)
    assert msg is None
    assert p.appended == [[{"mediaPoolItem": item, "trackIndex": 2, "recordFrame": REC}]]
    assert tl.add_track_calls == []


def test_place_uses_track_one_when_free_and_non_overlapping_edges():
    # items ending exactly at rec or starting exactly at rec+length do not overlap
    length = 48
    tl = FakeTimeline(video=[[FakeTimelineItem(0, REC), FakeTimelineItem(REC + length, REC + 99)]],
                      audio=[[]])
    msg, p, _ = run(tl, duration=2.0)
    assert msg is None and p.appended[0][0]["trackIndex"] == 1


def test_place_length_rounds_up():
    tl = FakeTimeline(video=[[FakeTimelineItem(REC + 48, REC + 60)]], audio=[[]], fps="24")
    # 2.01 s * 24 = 48.24 -> 49 frames, overlaps item starting at rec+48
    msg, p, _ = run(tl, duration=2.01)
    assert p.appended[0][0]["trackIndex"] == 2 and tl.add_track_calls == ["video", "audio"]


def test_place_adds_track_when_all_busy():
    tl = FakeTimeline(video=[[BUSY]], audio=[[BUSY]])
    msg, p, item = run(tl)
    assert msg is None
    assert sorted(tl.add_track_calls) == ["audio", "video"]
    assert p.appended[0][0]["trackIndex"] == 2
    assert tl.GetTrackCount("video") == 2 and tl.GetTrackCount("audio") == 2


def test_place_mismatched_track_counts():
    # V1 busy (1 video track); A1 busy, A2/A3 free -> index 2 needs only a new video track
    tl = FakeTimeline(video=[[BUSY]], audio=[[BUSY], [], []])
    msg, p, _ = run(tl)
    assert msg is None
    assert tl.add_track_calls == ["video"]
    assert p.appended[0][0]["trackIndex"] == 2


def test_place_add_track_failure_returns_message():
    tl = FakeTimeline(video=[[BUSY]], audio=[[BUSY]])
    tl.add_track_ok = False
    msg, p, _ = run(tl)
    assert msg == FAIL and p.appended == []


def test_place_logs_swallowed_exception(caplog):
    tl = FakeTimeline()
    tl.raise_on_timecode = True
    with caplog.at_level("ERROR", logger="ytdlp_for_resolve"):
        run(tl)
    assert any(r.name == "ytdlp_for_resolve" and r.exc_info for r in caplog.records)


def test_place_audio_only_ignores_video_tracks():
    tl = FakeTimeline(video=[[BUSY]], audio=[[BUSY], []])
    msg, p, item = run(tl, audio_only=True)
    assert msg is None
    expected = {"mediaPoolItem": item, "trackIndex": 2, "recordFrame": REC, "mediaType": 2}
    assert p.appended == [[expected]]
    assert tl.add_track_calls == []


def test_place_audio_only_adds_only_audio_track():
    tl = FakeTimeline(video=[[]], audio=[[BUSY]])
    msg, p, _ = run(tl, audio_only=True)
    assert tl.add_track_calls == ["audio"]
    assert p.appended[0][0]["trackIndex"] == 2


def test_place_without_timeline_returns_message():
    msg, p, _ = run(None)
    assert msg == NO_TL and p.appended == []


def test_place_drop_frame_and_string_rate():
    tl = FakeTimeline(timecode="00:01:00;02", fps="29.97", drop="1")
    msg, p, _ = run(tl)
    assert p.appended[0][0]["recordFrame"] == 1800


def test_place_empty_append_result_message():
    tl = FakeTimeline()
    p = pool()
    p.append_result = []
    assert place_at_playhead(FakeProject(tl), p, FakeMediaPoolItem(), 2.0, False) == FAIL


def test_place_api_exception_returns_message():
    tl = FakeTimeline()
    tl.raise_on_timecode = True
    msg, p, _ = run(tl)
    assert msg == FAIL
