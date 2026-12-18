"""Pure, UI-toolkit-free logic behind the Resolve Fetch window."""

from __future__ import annotations

from rf_engine.convert import estimate_for_quality
from rf_engine.jobs import Job, JobState
from rf_engine.media import VideoInfo
from rf_engine.presets import Preset

TIME_RANGE_DISABLED_TOOLTIP = "Time range works with one link at a time."
DEFAULT_QUALITIES = [1080, 720, 480, 360]

_ACTIVE_VERBS = {
    JobState.FETCHING: "Fetching",
    JobState.DOWNLOADING: "Downloading",
    JobState.CONVERTING: "Converting",
}


def parse_urls(text: str) -> list[str]:
    """http(s) links in whitespace-separated text, de-duplicated in order."""
    seen: dict[str, None] = {}
    for token in text.split():
        if token.lower().startswith(("http://", "https://")):
            seen.setdefault(token)
    return list(seen)


def quality_options(infos: list[VideoInfo]) -> list[int]:
    heights = {h for info in infos for h in info.heights}
    return sorted(heights, reverse=True) if heights else list(DEFAULT_QUALITIES)


def default_quality(options: list[int], saved: int) -> int:
    fitting = [o for o in options if o <= saved]
    return max(fitting) if fitting else min(options)


def time_range_enabled(link_count: int) -> bool:
    return link_count == 1


def status_line(jobs: list[Job]) -> str:
    for position, job in enumerate(jobs, start=1):
        verb = _ACTIVE_VERBS.get(job.state)
        if verb is not None:
            return f"{verb} {position} of {len(jobs)} · {round(job.fraction * 100)}%"
    queued = sum(1 for j in jobs if j.state is JobState.QUEUED)
    if queued:
        return f"Waiting · {queued} queued"
    if not jobs:
        return "Ready"
    done = sum(1 for j in jobs if j.state in (JobState.DONE, JobState.IMPORT_READY))
    failed = sum(1 for j in jobs if j.state is JobState.FAILED)
    cancelled = sum(1 for j in jobs if j.state is JobState.CANCELLED)
    text = f"Finished · {done} done, {failed} failed"
    if cancelled:
        text += f", {cancelled} cancelled"
    return text


def size_hint(preset: Preset, codec: str, info: VideoInfo | None, quality: int) -> str | None:
    if preset is not Preset.BEST or not info or not info.duration:
        return None
    size = estimate_for_quality(codec, quality, info.duration)
    return f"About {size / 1e9:.1f} GB after conversion"


def _clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def info_line(info: VideoInfo) -> str:
    parts: list[str] = []
    if info.uploader:
        parts.append(info.uploader)
    if info.duration is not None:
        parts.append(_clock(info.duration))
    if info.heights:
        parts.append(f"up to {max(info.heights)}p")
    elif not info.has_video:
        parts.append("audio only")
    return " · ".join(parts)


class ProgressSmoother:
    """Keeps a job's displayed progress from going backwards within a phase.

    yt-dlp restarts 0..1 for the audio stream after the video stream; a new phase
    (state or message change) starts again from the job's own fraction.
    """

    def __init__(self) -> None:
        self._seen: dict[int, tuple[JobState, str, float]] = {}

    def display(self, job: Job) -> float:
        key = id(job)
        previous = self._seen.get(key)
        value = job.fraction
        if previous is not None and previous[:2] == (job.state, job.message):
            value = max(value, previous[2])
        self._seen[key] = (job.state, job.message, value)
        return value
