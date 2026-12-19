"""Sequential download pipeline: yt-dlp -> ffprobe -> ffmpeg, advanced by a non-blocking tick()."""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from rf_engine.config import ToolPaths
from rf_engine.convert import (
    ConversionPlan,
    estimate_for_quality,
    ffmpeg_args,
    ffprobe_args,
    plan_conversion,
)
from rf_engine.errors import MESSAGES, ErrorKind, UserError, map_error
from rf_engine.filenames import render_name, unique_path
from rf_engine.media import (
    LiveNotSupported,
    PlaylistNotSupported,
    VideoInfo,
    parse_ffprobe,
    parse_video_info,
)
from rf_engine.presets import (
    MAX_DOWNLOADS_EXIT,
    JobSpec,
    Preset,
    adjust_spec,
    ytdlp_download_args,
    ytdlp_info_args,
)
from rf_engine.process import ManagedProcess, ProcessFactory
from rf_engine.progress import parse_ffmpeg_line, parse_ytdlp_line, parse_ytdlp_path

log = logging.getLogger("ytdlp_for_resolve")

PARTIAL_DIRNAME = ".partial"
MSG_FETCHING = "Fetching info"
MSG_DOWNLOADING = "Downloading"
MSG_CONVERTING = "Converting"
MSG_CACHED = "Already downloaded"

_TAIL_LINES = 200
_DISK_MARGIN = 1.1
_STALE_PARTIAL_S = 24 * 3600
_INCOMPLETE_SUFFIXES = (".part", ".ytdl", ".temp")


class JobState(Enum):
    QUEUED = "queued"
    FETCHING = "fetching"
    DOWNLOADING = "downloading"
    CONVERTING = "converting"
    IMPORT_READY = "import_ready"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(eq=False)  # jobs are compared by identity
class Job:
    spec: JobSpec
    info: VideoInfo | None = None
    state: JobState = JobState.QUEUED
    fraction: float = 0.0  # progress of the current phase (see message), 0..1
    message: str = ""
    output: Path | None = None
    notes: list[str] = field(default_factory=list)
    error: UserError | None = None


def _seconds(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def cache_key(spec: JobSpec, info: VideoInfo) -> str:
    section = f"{_seconds(spec.section[0])}-{_seconds(spec.section[1])}" if spec.section else "-"
    # Only what the preset uses: quality is ignored for Audio, the audio format for video.
    audio = spec.preset is Preset.AUDIO
    quality = "-" if audio else str(spec.quality)
    audio_format = spec.audio_format if audio else "-"
    codec = spec.best_codec if spec.preset is Preset.BEST else "-"
    return (
        f"{info.extractor}:{info.id}:{spec.preset.value}:{quality}:"
        f"{audio_format}:{section}:{codec}"
    )


class DownloadIndex:
    """Maps cache keys to finished files; persisted as a JSON object {key: path}."""

    def __init__(self, path: Path, entries: dict[str, str] | None = None) -> None:
        self.path = path
        self._entries: dict[str, str] = dict(entries or {})

    @classmethod
    def load(cls, path: Path) -> DownloadIndex:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        entries = {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
        return cls(path, entries)

    def lookup(self, key: str) -> Path | None:
        value = self._entries.get(key)
        if value is None:
            return None
        path = Path(value)
        return path if path.is_file() else None

    def record(self, key: str, path: Path) -> None:
        self._entries[key] = str(path)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self._entries, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


def has_free_space(directory: Path, required: int) -> bool:
    directory.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(directory).free >= required * _DISK_MARGIN


class _JobError(Exception):
    def __init__(self, kind: ErrorKind, detail: str = "", error: UserError | None = None):
        super().__init__(detail)
        self.error = error or UserError(kind, MESSAGES[kind])
        self.detail = detail


@dataclass(eq=False)
class _Run:
    """Working state of the job in a slot."""

    job: Job
    phase: str = ""  # "" (not started) | "info" | "download" | "probe" | "convert"
    proc: ManagedProcess | None = None
    lines: list[str] = field(default_factory=list)
    key: str = ""
    partial: Path | None = None
    src: Path | None = None
    plan: ConversionPlan | None = None
    dst: Path | None = None
    duration: float | None = None


def _section_length(spec: JobSpec) -> float | None:
    return spec.section[1] - spec.section[0] if spec.section else None


def _parse_json(lines: list[str]) -> dict:
    """The JSON object in merged tool output (which may also carry warning lines)."""
    text = "\n".join(lines)
    start, end = text.find("{"), text.rfind("}")
    candidates = [text[start : end + 1]] if 0 <= start < end else []
    candidates += [ln.strip() for ln in reversed(lines) if ln.strip().startswith("{")]
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise _JobError(ErrorKind.GENERIC, "no JSON object in tool output:\n" + text[-4000:])


def _remove_tree(path: Path) -> bool:
    """Remove a folder tree; log (not raise) if it could not be removed."""
    shutil.rmtree(path, ignore_errors=True)
    if path.exists():
        log.warning("Could not remove %s", path)
        return False
    return True


def _find_media(partial: Path) -> Path | None:
    files = [
        p
        for p in partial.iterdir()
        if p.is_file() and not p.name.lower().endswith(_INCOMPLETE_SUFFIXES)
    ]
    return files[0] if len(files) == 1 else None


def _is_file(path: Path | None) -> bool:
    return path is not None and path.is_file()


def _snapshot(job: Job) -> tuple[JobState, float, str]:
    return job.state, job.fraction, job.message


class JobRunner:
    """Runs download jobs one at a time, plus one independent info fetch.

    Nothing here blocks: tick() (called from the UI timer) only drains child output, checks
    for exit and starts the next step.
    """

    def __init__(
        self,
        tools: ToolPaths,
        download_dir: Path,
        index: DownloadIndex,
        filename_pattern: str,
        process_factory: ProcessFactory = ManagedProcess,
    ) -> None:
        self._tools = tools
        self._download_dir = download_dir
        self._index = index
        self._pattern = filename_pattern
        self._factory = process_factory
        self._jobs: list[Job] = []
        self._run: _Run | None = None  # download slot
        self._fetch: _Run | None = None  # info-fetch slot
        self._partials: set[Path] = set()  # partial dirs this runner created and still owns

    @property
    def jobs(self) -> list[Job]:
        return list(self._jobs)

    def add(self, spec: JobSpec, info: VideoInfo | None = None) -> Job:
        """Queue a download; with info given the FETCHING step is skipped."""
        job = Job(spec, info)
        self._jobs.append(job)
        return job

    def fetch_info(self, url: str) -> Job:
        """Fetch info for url in the fetch slot (not in jobs); replaces a pending fetch.

        Only the returned job's url, state, info and error are meaningful.
        """
        if self._fetch is not None:
            self._stop(self._fetch)
        spec = JobSpec(url, Preset.VIDEO, 0, "", None, "")
        job = Job(spec)
        self._fetch = _Run(job)
        return job

    def tick(self) -> list[Job]:
        """Advance both slots; return the jobs whose state, fraction or message changed."""
        watched = list(self._jobs)
        if self._fetch is not None:
            watched.append(self._fetch.job)
        before = [_snapshot(j) for j in watched]
        if self._fetch is not None:
            self._guarded(self._fetch, self._step_fetch)
        if self._run is None:
            job = next((j for j in self._jobs if j.state is JobState.QUEUED), None)
            if job is not None:
                self._run = _Run(job)
        if self._run is not None:
            self._guarded(self._run, self._step_download)
        return [j for j, old in zip(watched, before, strict=True) if _snapshot(j) != old]

    def cancel_current(self) -> None:
        if self._run is not None:
            self._stop(self._run)

    def cancel_fetch(self) -> None:
        """Stop the info fetch, if one is running (downloads are not affected)."""
        if self._fetch is not None:
            self._stop(self._fetch)

    def cancel_pending(self) -> list[Job]:
        """Cancel every job still waiting to start; return the jobs that changed."""
        pending = [j for j in self._jobs if j.state is JobState.QUEUED]
        for job in pending:
            job.state = JobState.CANCELLED
        return pending

    def retry(self, job: Job) -> None:
        if job in self._jobs and job.state in (JobState.FAILED, JobState.CANCELLED):
            job.state = JobState.QUEUED
            job.error = None
            job.output = None
            job.fraction = 0.0
            job.message = ""

    def mark_imported(self, job: Job) -> None:
        if job.state is JobState.IMPORT_READY:
            job.state = JobState.DONE

    def shutdown(self) -> None:
        """Kill running processes, cancel everything pending and remove partial files."""
        for run in (self._fetch, self._run):
            if run is not None:
                self._stop(run)
        for job in self._jobs:
            if job.state is JobState.QUEUED:
                job.state = JobState.CANCELLED
        for partial in list(self._partials):
            if _remove_tree(partial):
                self._partials.discard(partial)
        self._remove_stale_partials()

    def _remove_stale_partials(self) -> None:
        """Remove partial dirs left behind (e.g. by a crash) more than a day ago.

        Fresh ones may belong to another running instance using the same folder.
        """
        root = self._download_dir / PARTIAL_DIRNAME
        try:
            entries = list(root.iterdir())
        except OSError:
            return
        cutoff = time.time() - _STALE_PARTIAL_S
        for entry in entries:
            try:
                stale = entry.is_dir() and entry.stat().st_mtime < cutoff
            except OSError:
                continue
            if stale:
                _remove_tree(entry)
        try:
            root.rmdir()  # once empty
        except OSError:
            pass

    # --- slot plumbing ------------------------------------------------------

    def _guarded(self, run: _Run, step) -> None:
        try:
            step(run)
        except _JobError as exc:
            self._fail(run, exc.error, exc.detail)
        except Exception as exc:  # noqa: BLE001 - nothing may escape tick()
            log.exception("Unexpected error in job for %s", run.job.spec.url)
            self._fail(run, UserError(ErrorKind.GENERIC, MESSAGES[ErrorKind.GENERIC]), repr(exc))

    def _clear_slot(self, run: _Run) -> None:
        if self._run is run:
            self._run = None
        if self._fetch is run:
            self._fetch = None

    def _start(self, run: _Run, phase: str, args: list[str]) -> None:
        run.phase = phase
        run.lines = []
        run.proc = None
        proc = self._factory(args, None)
        try:
            proc.start()
        except OSError as exc:
            raise _JobError(ErrorKind.TOOLS_MISSING, f"{args[0]}: {exc}") from exc
        run.proc = proc

    def _pump(self, run: _Run) -> int | None:
        """Handle new output; the exit code once the process is done and drained."""
        assert run.proc is not None
        self._handle_lines(run, run.proc.read_lines())
        rc = run.proc.poll()
        if rc is None:
            return None
        self._handle_lines(run, run.proc.read_lines())
        if rc == MAX_DOWNLOADS_EXIT and run.phase == "download" and _is_file(run.src):
            return 0  # --max-downloads 1 reached after the one finished download
        if rc != 0:
            tail = run.proc.output_tail(_TAIL_LINES)
            raise _JobError(ErrorKind.GENERIC, tail, error=map_error(tail))
        return rc

    def _handle_lines(self, run: _Run, lines: list[str]) -> None:
        job = run.job
        for line in lines:
            if run.phase in ("info", "probe"):
                run.lines.append(line)
            elif run.phase == "download":
                progress = parse_ytdlp_line(line)
                if progress is not None and progress.fraction is not None:
                    job.fraction = progress.fraction
                path = parse_ytdlp_path(line)
                if path is not None:
                    run.src = path
            elif run.phase == "convert":
                progress = parse_ffmpeg_line(line, run.duration)
                if progress is not None and progress.fraction is not None:
                    job.fraction = progress.fraction

    def _fail(self, run: _Run, error: UserError, detail: str) -> None:
        job = run.job
        if run.proc is not None:
            run.proc.cancel()
        self._remove_partial(run)
        log.warning("Job failed (%s) for %s\n%s", error.kind.value, job.spec.url, detail)
        job.state = JobState.FAILED
        job.error = error
        job.message = error.message
        self._clear_slot(run)

    def _stop(self, run: _Run) -> None:
        if run.proc is not None:
            run.proc.cancel()
        self._remove_partial(run)
        run.job.state = JobState.CANCELLED
        run.job.message = ""
        self._clear_slot(run)

    def _remove_partial(self, run: _Run) -> None:
        if run.partial is None:
            return
        if _remove_tree(run.partial):
            self._partials.discard(run.partial)
        try:
            run.partial.parent.rmdir()  # .partial itself, once empty
        except OSError:
            pass

    def _parse_info(self, run: _Run) -> VideoInfo:
        data = _parse_json(run.lines)
        try:
            return parse_video_info(data)
        except LiveNotSupported as exc:
            raise _JobError(ErrorKind.LIVE, f"live stream: {exc}") from exc
        except PlaylistNotSupported as exc:
            raise _JobError(ErrorKind.PLAYLIST, f"channel or playlist: {exc}") from exc
        except ValueError as exc:
            raise _JobError(ErrorKind.GENERIC, str(exc)) from exc

    # --- fetch slot ---------------------------------------------------------

    def _step_fetch(self, run: _Run) -> None:
        job = run.job
        if run.phase == "":
            job.state = JobState.FETCHING
            job.message = MSG_FETCHING
            self._start(run, "info", ytdlp_info_args(job.spec.url, self._tools))
            return
        if self._pump(run) is None:
            return
        job.info = self._parse_info(run)
        job.state = JobState.DONE
        job.message = ""
        job.fraction = 1.0
        self._clear_slot(run)

    # --- download slot ------------------------------------------------------

    def _step_download(self, run: _Run) -> None:
        job = run.job
        if run.phase == "":
            if job.info is None:
                job.state = JobState.FETCHING
                job.message = MSG_FETCHING
                self._start(run, "info", ytdlp_info_args(job.spec.url, self._tools))
            else:
                self._after_info(run)
            return
        if self._pump(run) is None:
            return
        if run.phase == "info":
            job.info = self._parse_info(run)
            self._after_info(run)
        elif run.phase == "download":
            self._after_download(run)
        elif run.phase == "probe":
            self._after_probe(run)
        elif run.phase == "convert":
            self._after_convert(run)

    def _after_info(self, run: _Run) -> None:
        job = run.job
        assert job.info is not None
        spec, notes = adjust_spec(job.spec, job.info)
        job.spec = spec
        job.notes = list(notes)
        run.key = cache_key(spec, job.info)
        cached = self._index.lookup(run.key)
        if cached is not None:
            self._complete(run, cached, MSG_CACHED)
            return
        self._check_disk(spec, job.info)
        partial = self._download_dir / PARTIAL_DIRNAME / uuid.uuid4().hex
        try:
            args = ytdlp_download_args(spec, str(partial / "media.%(ext)s"), self._tools)
        except ValueError as exc:
            raise _JobError(ErrorKind.GENERIC, str(exc)) from exc
        partial.mkdir(parents=True, exist_ok=True)
        run.partial = partial
        self._partials.add(partial)
        job.state = JobState.DOWNLOADING
        job.message = MSG_DOWNLOADING
        job.fraction = 0.0
        self._start(run, "download", args)

    def _check_disk(self, spec: JobSpec, info: VideoInfo) -> None:
        if spec.preset is not Preset.BEST:
            return
        duration = _section_length(spec) or info.duration
        if not duration:
            return
        height = min(spec.quality, max(info.qualities)) if info.qualities else spec.quality
        required = estimate_for_quality(spec.best_codec, height, duration)
        if not has_free_space(self._download_dir, required):
            raise _JobError(ErrorKind.DISK_FULL, f"need about {required} bytes")

    def _after_download(self, run: _Run) -> None:
        assert run.partial is not None
        src = run.src if _is_file(run.src) else _find_media(run.partial)
        if src is None:
            raise _JobError(ErrorKind.GENERIC, f"no single media file in {run.partial}")
        run.src = src
        self._start(run, "probe", ffprobe_args(src, self._tools))

    def _after_probe(self, run: _Run) -> None:
        job = run.job
        assert run.src is not None and run.partial is not None and job.info is not None
        probe = parse_ffprobe(_parse_json(run.lines))
        plan = plan_conversion(job.spec, probe, run.src.suffix)
        if plan is None:
            self._finalize(run, run.src, run.src.suffix)
            return
        run.plan = plan
        run.dst = run.partial / f"converted.{plan.ext}"
        run.duration = _section_length(job.spec) or probe.duration or job.info.duration
        job.state = JobState.CONVERTING
        job.message = MSG_CONVERTING
        job.fraction = 0.0
        self._start(run, "convert", ffmpeg_args(plan, run.src, run.dst, self._tools))

    def _after_convert(self, run: _Run) -> None:
        assert run.dst is not None and run.plan is not None
        if not run.dst.is_file():
            raise _JobError(ErrorKind.GENERIC, f"ffmpeg did not write {run.dst}")
        self._finalize(run, run.dst, "." + run.plan.ext)

    def _finalize(self, run: _Run, path: Path, ext: str) -> None:
        job = run.job
        assert job.info is not None
        self._download_dir.mkdir(parents=True, exist_ok=True)
        stem = render_name(self._pattern, job.info, job.spec.section)
        final = unique_path(self._download_dir, stem, ext)
        shutil.move(str(path), str(final))
        self._index.record(run.key, final)
        try:
            self._index.save()
        except OSError:
            log.warning("Could not save the download index %s", self._index.path, exc_info=True)
        self._remove_partial(run)
        self._complete(run, final, "")

    def _complete(self, run: _Run, output: Path, message: str) -> None:
        job = run.job
        job.output = output
        job.state = JobState.IMPORT_READY
        job.fraction = 1.0
        job.message = message
        job.error = None
        self._clear_slot(run)
