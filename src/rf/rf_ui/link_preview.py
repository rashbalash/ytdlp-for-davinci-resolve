"""Fetch: read each pasted link's info (one at a time) and fill the preview area.

Shows title, info line, thumbnail and default Out time for a single link, the queue rows for
several, and keeps the quality list to what the videos offer. UI thread only.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from rf_engine.jobs import Job, JobState
from rf_engine.media import VideoInfo
from rf_engine.timecode import format_time
from rf_ui.view_model import (
    DEFAULT_QUALITIES,
    TIME_RANGE_DISABLED_TOOLTIP,
    default_quality,
    info_line,
    quality_labels,
    quality_options,
    time_range_enabled,
)

FETCH_FAILED = "Couldn't read that link."
CANCELLED = "Cancelled"


class LinkPreview:
    def __init__(self, host) -> None:
        """host provides: view, bg, services, tool_paths, settings, ensure_runner(),
        sync_preset()."""
        self.host = host
        self.links: list[str] = []
        self.infos: dict[str, VideoInfo] = {}
        self.errors: dict[str, str] = {}
        self.quality = default_quality(DEFAULT_QUALITIES, host.settings.quality)
        self._queue: list[str] = []
        self._job: Job | None = None
        self._thumb_dir = Path(tempfile.mkdtemp(prefix="ytdlp-for-resolve-"))

    @property
    def fetching(self) -> bool:
        job = self._job
        return job is not None and job.state in (JobState.QUEUED, JobState.FETCHING)

    def single_info(self) -> VideoInfo | None:
        return self.infos.get(self.links[0]) if len(self.links) == 1 else None

    def start(self, urls: list[str]) -> None:
        self.host.ensure_runner()  # may replace a stale runner (which calls cancel()) first
        view = self.host.view
        self.links, self.infos, self.errors = list(urls), {}, {}
        self._queue = list(urls)
        view.set_preview("", "")
        view.set_thumbnail(None)
        single = time_range_enabled(len(urls))
        view.set_time_range(single, "" if single else TIME_RANGE_DISABLED_TOOLTIP, None, None)
        self._next()

    def _next(self) -> None:
        self._job = None
        if not self._queue:
            return
        url = self._queue.pop(0)
        # No fetch is live here, so replacing a stale runner (the user changed the folder or
        # file name) leaves the remaining links queued: they continue on the new runner.
        runner = self.host.ensure_runner()
        self._job = runner.fetch_info(url)

    def check(self) -> str | None:
        """Advance after the current fetch finished; a message if a single link failed."""
        job = self._job
        if job is None or job.state in (JobState.QUEUED, JobState.FETCHING):
            return None
        url, message = job.spec.url, None
        if job.state is JobState.DONE and job.info is not None:
            self.infos[url] = job.info
            self._show()
        elif job.state is JobState.FAILED:
            self.errors[url] = job.error.message if job.error else FETCH_FAILED
            if len(self.links) == 1:
                message = self.errors[url]
        self._next()
        return message

    def quality_options(self) -> list[int]:
        """Heights the fetched links offer (the defaults before any fetch)."""
        return quality_options(self._infos())

    def quality_labels(self, options: list[int]) -> list[str]:
        return quality_labels(options, self._infos())

    def _infos(self) -> list[VideoInfo]:
        return [self.infos[u] for u in self.links if u in self.infos]

    def _show(self) -> None:
        host = self.host
        options = self.quality_options()
        self.quality = default_quality(options, host.settings.quality)
        host.view.set_qualities(options, self.quality, self.quality_labels(options))
        info = self.single_info()
        if info is not None:
            host.view.set_preview(info.title, info_line(info))
            out = format_time(info.duration) if info.duration else None
            host.view.set_time_range(True, "", "00:00:00", out)
            if info.thumbnail:
                url, ffmpeg = info.thumbnail, host.tool_paths.ffmpeg
                host.bg.run(lambda: host.services.fetch_thumbnail(url, self._thumb_dir, ffmpeg),
                            lambda path: self._on_thumbnail(info, path))
        host.sync_preset()

    def _on_thumbnail(self, info: VideoInfo, path: Path | None) -> None:
        if self.single_info() is info:  # ignore results for an older fetch
            self.host.view.set_thumbnail(path)

    def cancel(self) -> None:
        """The runner was shut down mid-fetch: the current and waiting links won't complete.

        With no fetch outstanding (e.g. while _next replaces a stale runner) nothing was
        interrupted, so waiting links are kept and continue on the new runner.
        """
        if self._job is None:
            return
        for url in [self._job.spec.url, *self._queue]:
            self.errors.setdefault(url, CANCELLED)
        self._job = None
        self._queue = []

    def status(self) -> str:
        n, left = len(self.links), len(self._queue)
        return "Fetching info…" if n == 1 else f"Fetching {n - left} of {n}…"

    def rows(self) -> list[tuple[str, str]]:
        if len(self.links) < 2:
            return []
        rows = []
        for url in self.links:
            info = self.infos.get(url)
            status = self.errors.get(url) or ("Ready" if info else "Fetching…")
            rows.append((info.title if info else url, status))
        return rows

    def close(self) -> None:
        shutil.rmtree(self._thumb_dir, ignore_errors=True)
