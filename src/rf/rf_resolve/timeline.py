"""Placing an imported clip at the timeline playhead."""

from __future__ import annotations

import logging
import math

from rf_engine.timecode import timecode_to_frame

NO_TIMELINE = "No timeline is open — the clip was imported to the bin only."
PLACE_FAILED = "Couldn't place the clip on the timeline — it's in the bin."


def _is_free(timeline, kind: str, index: int, rec: int, length: int) -> bool:
    for it in timeline.GetItemListInTrack(kind, index) or []:
        if it.GetStart() < rec + length and it.GetEnd() > rec:
            return False
    return True


def _choose_track(timeline, rec: int, length: int, audio_only: bool) -> int:
    kinds = ["audio"] if audio_only else ["video", "audio"]
    counts = {k: timeline.GetTrackCount(k) for k in kinds}
    index = 1
    while not all(index > counts[k] or _is_free(timeline, k, index, rec, length) for k in kinds):
        index += 1
    for k in kinds:
        for _ in range(index - counts[k]):
            if not timeline.AddTrack(k):
                raise RuntimeError(f"Couldn't add a {k} track")
    return index


def place_at_playhead(project, media_pool, item, duration_s: float, audio_only: bool) -> str | None:
    """Return None when placed, else a message for the user."""
    timeline = project.GetCurrentTimeline()
    if not timeline:
        return NO_TIMELINE
    try:
        fps = float(timeline.GetSetting("timelineFrameRate"))
        drop = str(timeline.GetSetting("timelineDropFrameTimecode")) == "1"
        rec = timecode_to_frame(timeline.GetCurrentTimecode(), fps, drop)
        length = math.ceil(duration_s * fps)
        index = _choose_track(timeline, rec, length, audio_only)
        info = {"mediaPoolItem": item, "trackIndex": index, "recordFrame": rec}
        if audio_only:
            info["mediaType"] = 2
        placed = media_pool.AppendToTimeline([info])
    except Exception:
        logging.getLogger("ytdlp_for_resolve").exception("Placing the clip on the timeline failed")
        return PLACE_FAILED
    return None if placed else PLACE_FAILED
