"""Window behaviour without UIManager: the window maps widgets and events onto this class.

Everything here runs on Resolve's UI thread (event and timer callbacks). Slow work goes to
Background workers, whose results come back through on_timer().
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from datetime import date
from pathlib import Path

from rf_engine import tools
from rf_engine.config import APP_NAME, VERSION, default_best_codec
from rf_engine.jobs import DownloadIndex, Job, JobState
from rf_engine.presets import VIDEO_MAX_HEIGHT, JobSpec, Preset, effective_preset
from rf_engine.settings import Settings, load_settings, save_settings
from rf_engine.timecode import parse_time, validate_range
from rf_ui import bin_picker, diagnostics
from rf_ui.background import Background
from rf_ui.importer import BIN_SEPARATOR, import_job
from rf_ui.link_preview import LinkPreview
from rf_ui.services import AppPaths, Services
from rf_ui.tools_flow import STATUS_BUSY_SETUP, ToolsFlow
from rf_ui.view_model import (
    DEFAULT_QUALITIES,
    PLAYLIST_NOTICE,
    PLAYLIST_ONLY_MESSAGE,
    ProgressSmoother,
    default_quality,
    job_row,
    parse_urls,
    playlist_kind,
    size_hint,
    status_line,
    validate_pattern,
)

log = logging.getLogger("ytdlp_for_resolve")

STATUS_READY = "Ready"
STATUS_NOT_READY = "Still setting up — try again in a moment."
STATUS_CANCELLING = "Cancelling…"
STATUS_PASTE = "Paste a link first."
STATUS_BAD_TIME = "Use ss, mm:ss or hh:mm:ss for In and Out."
STATUS_BUSY_UPDATE = "Wait for the downloads to finish (or cancel them) before updating yt-dlp."
NOTE_QUALITY_LOWERED = "Quality lowered to 1080p — YouTube has no H.264 above 1080p."
UNINSTALLED = (
    f"{APP_NAME} was removed. Your downloaded media was kept. "
    "Restart DaVinci Resolve to update the Scripts menu."
)
UNINSTALLER_STARTED = (
    f"{APP_NAME}'s uninstaller is finishing the removal. Your downloaded media was kept. "
    "Restart DaVinci Resolve to update the Scripts menu."
)
UNINSTALL_FAILED = "Couldn't remove everything: {error}. Close Resolve and try again."
FOLDER_ERROR = "Use a full folder path (or choose one with Browse…)."
DIAGNOSTICS_COPIED = "Diagnostics copied to the clipboard (also saved to {path})."
DIAGNOSTICS_SAVED = "Diagnostics saved to {path}."

_ACTIVE = (JobState.FETCHING, JobState.DOWNLOADING, JobState.CONVERTING)
_PENDING = (JobState.QUEUED, *_ACTIVE, JobState.IMPORT_READY)
_RETRYABLE = (JobState.FAILED, JobState.CANCELLED)
_DIALOG_SETTINGS = {
    "download_dir", "filename_pattern", "check_updates_on_launch", "ytdlp_channel", "best_codec",
}


class WindowController:
    def __init__(self, view, resolve, paths: AppPaths | None = None,
                 services: Services | None = None) -> None:
        self.view = view
        self.resolve = resolve
        self.paths = paths or AppPaths.default()
        self.services = services or Services()
        self.settings: Settings = load_settings(self.paths.settings)
        self.tool_paths = tools.tool_paths(self.paths.tools_dir)
        self.bg = Background(self.services.spawn)
        self.stop = threading.Event()
        self.tools = ToolsFlow(self)
        self._runner = None
        self._runner_stale = False
        self._smoother = ProgressSmoother()
        self._notice: str | None = None
        self.preview = LinkPreview(self)
        self._batch: list[Job] = []
        self._batch_key: tuple | None = None  # what the batch was asked for (see download)
        self._batch_runner = None  # the runner the batch's jobs belong to
        self._notes: dict[Job, str] = {}
        self._closed = False

    @property
    def tools_ready(self) -> bool:
        return self.tools.ready

    # --- start-up, tools and updates (see ToolsFlow) --------------------------------------

    def start(self) -> None:
        self.view.apply_settings(self.settings, list(DEFAULT_QUALITIES), self.preview.quality)
        self.view.set_preset_controls(self._preset() is Preset.AUDIO)
        self.view.set_time_range(True, "", None, None)
        self.view.set_ready(False)
        self.render()
        self.tools.check()

    def on_tools_ready(self) -> None:
        self.refresh_bins()

    def repair_tools(self) -> None:
        if self.tools.busy:
            self.notify(STATUS_BUSY_SETUP)
            return
        self._shutdown_runner()
        self._runner = None
        self.tools.install(self.tools.all_names())

    def update_ytdlp(self) -> None:
        if not self.tools.ready or self.tools.busy:
            self.notify(STATUS_BUSY_SETUP if self.tools.busy else STATUS_NOT_READY)
        elif self._busy():
            self.notify(STATUS_BUSY_UPDATE)
        else:
            self.tools.update_ytdlp(manual=True)

    # --- links, fetch and download --------------------------------------------------------

    def _accept_links(self, text: str) -> list[str] | None:
        if not self.tools.ready:
            self.notify(STATUS_NOT_READY)
            return None
        urls = parse_urls(text)
        notices = []
        if any(playlist_kind(u) == "playlist" for u in urls):
            notices.append(PLAYLIST_ONLY_MESSAGE)
            urls = [u for u in urls if playlist_kind(u) != "playlist"]
        elif not urls:
            notices.append(STATUS_PASTE)
        if any(playlist_kind(u) == "video" for u in urls):
            notices.append(PLAYLIST_NOTICE)
        self._notice = " ".join(notices) or None
        if not urls:
            self.render()
        return urls or None

    def fetch(self, text: str) -> None:
        urls = self._accept_links(text)
        if urls is None:
            return
        self.preview.start(urls)
        self.render()

    def download(self, text: str, range_on: bool, in_text: str, out_text: str) -> None:
        urls = self._accept_links(text)
        if urls is None:
            return
        section = None
        if range_on and len(urls) == 1:
            section = self._section(urls[0], in_text, out_text)
            if section is None:
                self.render()
                return
        codec = self.settings.best_codec or default_best_codec()
        key = (tuple(urls), self._preset(), self.preview.quality, self.settings.audio_format,
               section, codec)
        if not self._busy() and key == self._batch_key and self._retryable():
            self.retry_failed()  # same links and choices again: only redo what didn't finish
            return
        runner = self.ensure_runner()
        if self._busy():
            self._batch_key = None  # a mixed batch is never matched again
        else:
            self._batch, self._notes, self._batch_key = [], {}, key
            self._batch_runner = runner
        for url in urls:
            spec = JobSpec(url, self._preset(), self.preview.quality,
                           self.settings.audio_format, section, codec)
            self._batch.append(runner.add(spec, self.preview.infos.get(url)))
        self.render()

    def _retryable(self) -> list[Job]:
        return [j for j in self._batch if j.state in _RETRYABLE]

    def retry_failed(self) -> None:
        """Re-queue the batch's failed and cancelled links; finished ones are left alone."""
        if not self.tools.ready:
            self.notify(STATUS_NOT_READY)
            return
        if not self._retryable():
            return
        runner = self.ensure_runner()
        for position, job in enumerate(self._batch):
            if job.state not in _RETRYABLE:
                continue
            self._notes.pop(job, None)
            if runner is self._batch_runner:
                runner.retry(job)  # in place: same job, same row
            else:  # the runner was replaced (new folder or file name, repair)
                self._batch[position] = runner.add(job.spec, job.info)
        self._batch_runner = runner
        self._notice = None
        self.render()

    def _section(self, url: str, in_text: str, out_text: str) -> tuple[float, float] | None:
        try:
            start, end = parse_time(in_text), parse_time(out_text)
        except ValueError:
            self._notice = STATUS_BAD_TIME
            return None
        info = self.preview.infos.get(url)
        problem = validate_range(start, end, info.duration if info else None)
        if problem:
            self._notice = problem
            return None
        return start, end

    def cancel(self) -> None:
        """Cancel the downloads and any running Fetch (its links show as cancelled)."""
        fetching = self.preview.fetching
        if not self._busy() and not fetching:
            return
        self._show_now(STATUS_CANCELLING)
        if self._runner is not None:
            self._runner.cancel_pending()
            self._runner.cancel_current()
            if fetching:
                self._runner.cancel_fetch()
        if fetching:
            self.preview.cancel()
        self.render()

    # --- timer and import -----------------------------------------------------------------

    def on_timer(self) -> None:
        """Called every 200 ms on the UI thread."""
        try:
            self.bg.drain()
            if self._runner is not None and not self.tools.updating:
                self._runner.tick()
                problem = self.preview.check()
                if problem:
                    self._notice = problem
                self._import_ready_jobs()
            self.render()
        except Exception:  # noqa: BLE001 - the timer must keep running
            log.exception("Timer callback failed")

    def _import_ready_jobs(self) -> None:
        for job in self._batch:
            if job.state is not JobState.IMPORT_READY:
                continue
            try:
                result = import_job(bin_picker.current_project(self.resolve), job,
                                    self.settings.bin_path, self.settings.add_to_timeline,
                                    date.today())
            finally:
                self._runner.mark_imported(job)  # never retried every tick
            done = ""
            if result.imported and result.bin_path:
                done = f"Imported to {BIN_SEPARATOR.join(result.bin_path)}"
            self._notes[job] = " ".join(filter(None, [done, *result.messages]))
            if result.messages:
                self._notice = " ".join(result.messages)
            if result.imported:
                self.refresh_bins(show_notice=False)

    def row_note(self, job: Job) -> str | None:
        return self._notes.get(job)

    # --- bins -----------------------------------------------------------------------------

    def refresh_bins(self, show_notice: bool = True) -> None:
        tree, selected, notice = bin_picker.read_bins(self.resolve, self.settings.bin_path)
        self.view.set_bins(tree, selected.path if selected else None)
        if notice and show_notice:
            self._notice = notice
        self.render()

    def window_activated(self) -> None:
        self.refresh_bins()

    def select_bin(self, path: tuple[str, ...]) -> None:
        self.settings.bin_path = list(path)
        self.save_settings()

    def new_bin(self, name: str) -> None:
        path, problem = bin_picker.add_bin(self.resolve, self.settings.bin_path, name)
        if problem:
            self.notify(problem)
            return
        self.select_bin(path)
        self.refresh_bins()

    # --- settings -------------------------------------------------------------------------

    def _preset(self) -> Preset:
        try:
            return Preset(self.settings.preset)
        except ValueError:
            return Preset.VIDEO

    def set_preset(self, value: str) -> None:
        preset = Preset(value)
        self.settings.preset = preset.value
        if preset is Preset.VIDEO and self.preview.quality > VIDEO_MAX_HEIGHT:
            # Video means H.264 up to 1080p: lower the quality rather than bounce back to Best.
            options = self.preview.quality_options()
            quality = default_quality(options, VIDEO_MAX_HEIGHT)
            self.preview.quality = self.settings.quality = quality
            self.view.set_qualities(options, quality, self.preview.quality_labels(options))
            self._notice = NOTE_QUALITY_LOWERED  # replaces the stale "switched to Best" note
            self.render()
        self.save_settings()
        self.view.set_preset_controls(preset is Preset.AUDIO)
        self.sync_preset()

    def set_quality(self, height: int) -> None:
        self.preview.quality = self.settings.quality = int(height)
        self.save_settings()
        self.sync_preset()

    def sync_preset(self) -> None:
        """Show the preset a download will really use (Video above 1080p becomes Best) at
        once, with the reason, then refresh the size estimate."""
        preset, note = effective_preset(self._preset(), self.preview.quality)
        if preset is not self._preset():
            self.settings.preset = preset.value
            self.save_settings()
            self.view.set_preset(preset.value)
            self.view.set_preset_controls(preset is Preset.AUDIO)
            self._notice = note
            self.render()
        self.update_size_hint()

    def set_audio_format(self, value: str) -> None:
        self.settings.audio_format = value
        self.save_settings()

    def set_add_to_timeline(self, on: bool) -> None:
        self.settings.add_to_timeline = bool(on)
        self.save_settings()

    def update_setting(self, name: str, value) -> str | None:
        """Save a Settings dialog field; returns a problem (and saves nothing) if invalid."""
        if name not in _DIALOG_SETTINGS:
            raise KeyError(name)
        if name == "download_dir":
            value = str(value).strip() or None
            if value is not None:
                folder = Path(os.path.expanduser(value))
                if not folder.is_absolute():
                    return FOLDER_ERROR
                value = str(folder)
        elif name == "filename_pattern":
            value = str(value).strip()
            problem = validate_pattern(value)
            if problem:
                return problem
        setattr(self.settings, name, value)
        if name in ("download_dir", "filename_pattern"):
            self._runner_stale = True
        self.save_settings()
        self.update_size_hint()
        return None

    def save_settings(self) -> None:
        try:
            save_settings(self.settings, self.paths.settings)
        except OSError:
            log.warning("Couldn't save settings to %s", self.paths.settings, exc_info=True)

    def update_size_hint(self) -> None:
        codec = self.settings.best_codec or default_best_codec()
        self.view.set_size_hint(size_hint(self._preset(), codec, self.preview.single_info(),
                                          self.preview.quality))

    # --- runner ---------------------------------------------------------------------------

    def ensure_runner(self):
        if self._runner is not None and self._runner_stale and not self._busy():
            self._shutdown_runner()
            self._runner = None
        if self._runner is None:
            folder = self.settings.download_dir
            download_dir = Path(folder) if folder else self.paths.default_download_dir
            self._runner = self.services.make_runner(
                self.tool_paths, download_dir, DownloadIndex.load(self.paths.index),
                self.settings.filename_pattern)
            self._runner_stale = False
        return self._runner

    def _active_job(self) -> Job | None:
        return next((j for j in self._batch if j.state in _ACTIVE), None)

    def _busy(self) -> bool:
        return any(j.state in _PENDING for j in self._batch)

    def needs_worker_time(self) -> bool:
        """True while worker threads (set-up, fetches, downloads) are doing work."""
        return self.bg.busy or self._busy() or self.preview.fetching

    def _shutdown_runner(self) -> None:
        """Stop the runner's processes; the preview's pending fetches end as cancelled."""
        if self._runner is None:
            return
        if self._busy() or self.preview.fetching:
            self._show_now(STATUS_CANCELLING)
        self._runner.shutdown()
        self.preview.cancel()

    # --- help, close, uninstall ---------------------------------------------------------

    def copy_diagnostics(self) -> None:
        self.bg.run(lambda: self.services.tool_versions(self.tool_paths), self._on_versions)

    def _on_versions(self, versions: dict[str, str]) -> None:
        text, path = diagnostics.save_report(self.resolve, VERSION, versions, self.paths.logs_dir)
        copied = self.view.copy_to_clipboard(text)
        self.notify((DIAGNOSTICS_COPIED if copied else DIAGNOSTICS_SAVED).format(path=path))

    def close(self) -> None:
        """Window is closing: stop workers, kill child processes, remove partial files.

        Runs once; later calls (and close_at_exit) do nothing."""
        if self._closed:
            return
        self._closed = True
        self.stop.set()
        self._shutdown_runner()
        self.preview.close()

    def close_at_exit(self) -> None:
        """Python is exiting (e.g. Resolve quit with the window open): like close() but
        without touching the window, which may already be gone. Runs once."""
        if self._closed:
            return
        self._closed = True
        self.stop.set()
        if self._runner is not None:
            self._runner.shutdown()
        self.preview.close()

    def uninstall(self, remove_data: bool, close_log: Callable[[], None]) -> str | None:
        """Order matters: stop processes, release the log file, then remove files.

        Refused (None, nothing done) while tools are being installed or yt-dlp updates: the
        worker could re-create app data, or hold yt-dlp open so removal fails part-way.
        """
        if self.tools.busy:
            self.notify(STATUS_BUSY_SETUP)
            return None
        self.close()
        close_log()
        try:
            result = self.services.uninstall(remove_data)
        except OSError as exc:
            return UNINSTALL_FAILED.format(error=exc)
        return UNINSTALLER_STARTED if getattr(result, "uninstaller", None) else UNINSTALLED

    # --- status ---------------------------------------------------------------------------

    def notify(self, message: str) -> None:
        self._notice = message
        self.render()

    def _show_now(self, text: str) -> None:
        """Show text and repaint before a call that may block (cancelling waits up to ~5 s)."""
        self.view.set_status(text)
        self.view.flush()

    def render(self) -> None:
        text, progress = self._status()
        if self._notice:
            text = f"{text}\n{self._notice}"
        self.view.set_status(text)
        self.view.set_progress(progress)
        self.view.set_cancel_enabled(self._busy() or self.preview.fetching)
        self.view.set_retry_visible(bool(self._retryable()))
        self.view.set_queue(self._rows())

    def _status(self) -> tuple[str, float | None]:
        flow = self.tools.status()
        if flow is not None:
            return flow
        active = self._active_job()
        if active is not None or (self._busy() and not self.preview.fetching):
            progress = self._smoother.display(active) if active is not None else None
            return status_line(self._batch), progress
        if self.preview.fetching:
            return self.preview.status(), None
        return (status_line(self._batch) if self._batch else STATUS_READY), None

    def _rows(self) -> list[tuple[str, str]]:
        if len(self._batch) > 1:
            return [job_row(j, self._notes.get(j), j.fraction) for j in self._batch]
        return self.preview.rows()
