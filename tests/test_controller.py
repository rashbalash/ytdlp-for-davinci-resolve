from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fakes import (
    FakeFolder,
    FakeMediaPool,
    FakeMediaPoolItem,
    FakeProject,
    FakeResolve,
    FakeTimeline,
)
from rf_engine.config import default_best_codec
from rf_engine.errors import ErrorKind, UserError
from rf_engine.jobs import Job, JobState
from rf_engine.media import VideoInfo
from rf_engine.presets import NOTE_NO_H264, JobSpec, Preset
from rf_engine.settings import Settings, load_settings, save_settings
from rf_engine.tools import ToolInstallError, ToolSpec
from rf_engine.uninstall import UninstallResult
from rf_resolve.bins import MISSING_BIN_NOTICE
from rf_resolve.timeline import NO_TIMELINE
from rf_ui import bin_picker, tools_flow
from rf_ui import controller as ctl_mod
from rf_ui.controller import NOTE_QUALITY_LOWERED, WindowController
from rf_ui.importer import METADATA_FAILED
from rf_ui.services import AppPaths, Services
from rf_ui.view_model import PLAYLIST_NOTICE, PLAYLIST_ONLY_MESSAGE, TIME_RANGE_DISABLED_TOOLTIP

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
URL = "https://www.youtube.com/watch?v=abc"
URL2 = "https://www.youtube.com/watch?v=def"
TOOLS = ("yt-dlp", "ffmpeg", "ffprobe", "deno")


def vinfo(vid="abc", title="Clip", qualities=(1080, 720), duration=120.0, has_video=True):
    return VideoInfo(vid, "youtube", title, "Chan", "20260101", duration,
                     f"https://www.youtube.com/watch?v={vid}", "https://i.ytimg.com/t.jpg",
                     list(qualities), has_video)


class FakeView:
    def __init__(self, log):
        self.log = log
        self.statuses: list[str] = []
        self.status = ""
        self.progress = None
        self.ready = None
        self.cancel_enabled = False
        self.preview = None
        self.thumbnail = "unset"
        self.queue: list[tuple[str, str]] = []
        self.qualities = None
        self.time_range = None
        self.size_hint = None
        self.audio_controls = None
        self.bins = None
        self.update_link = None
        self.clipboard: list[str] = []
        self.clipboard_ok = True
        self.settings_applied = None
        self.preset = None
        self.retry_visible = False

    def apply_settings(self, s, qualities, quality):
        self.settings_applied = (s.preset, s.audio_format, s.add_to_timeline)
        self.qualities = (qualities, quality)

    def set_ready(self, ready):
        self.ready = ready

    def set_status(self, text):
        if text != self.status:
            self.statuses.append(text)
        self.status = text

    def flush(self):
        self.log.append(("flush", self.status))

    def set_progress(self, fraction):
        self.progress = fraction

    def set_cancel_enabled(self, enabled):
        self.cancel_enabled = enabled

    def set_preview(self, title, line):
        self.preview = (title, line)

    def set_thumbnail(self, path):
        self.thumbnail = path

    def set_queue(self, rows):
        self.queue = rows

    def set_qualities(self, options, selected, labels=None):
        self.qualities = (options, selected)
        self.quality_labels = labels

    def set_time_range(self, enabled, tooltip, in_text, out_text):
        self.time_range = (enabled, tooltip, in_text, out_text)

    def set_size_hint(self, text):
        self.size_hint = text

    def set_preset_controls(self, audio):
        self.audio_controls = audio

    def set_preset(self, value):
        self.preset = value

    def set_retry_visible(self, visible):
        self.retry_visible = visible

    def set_bins(self, root, selected):
        self.bins = (root, selected)

    def show_update_link(self, url):
        self.update_link = url

    def copy_to_clipboard(self, text):
        self.clipboard.append(text)
        return self.clipboard_ok


class FakeRunner:
    def __init__(self, log, tools, download_dir, index, pattern):
        self.log = log
        self.tools = tools
        self.download_dir = download_dir
        self.pattern = pattern
        self._jobs: list[Job] = []
        self.fetches: list[Job] = []

    @property
    def jobs(self):
        return list(self._jobs)

    def add(self, spec, info=None):
        job = Job(spec, info)
        self._jobs.append(job)
        return job

    def fetch_info(self, url):
        job = Job(JobSpec(url, Preset.VIDEO, 0, "", None, ""), state=JobState.FETCHING)
        self.fetches.append(job)
        return job

    def tick(self):
        return []

    def cancel_current(self):
        self.log.append("cancel_current")
        for j in self._jobs:
            if j.state in (JobState.DOWNLOADING, JobState.CONVERTING, JobState.FETCHING):
                j.state = JobState.CANCELLED

    def cancel_pending(self):
        self.log.append("cancel_pending")
        pending = [j for j in self._jobs if j.state is JobState.QUEUED]
        for j in pending:
            j.state = JobState.CANCELLED
        return pending

    def mark_imported(self, job):
        if job.state is JobState.IMPORT_READY:
            job.state = JobState.DONE

    def retry(self, job):
        """Like JobRunner.retry: only this runner's failed/cancelled jobs are re-queued."""
        self.log.append("retry")
        if job in self._jobs and job.state in (JobState.FAILED, JobState.CANCELLED):
            job.state, job.error, job.output = JobState.QUEUED, None, None

    def cancel_fetch(self):
        self.log.append("cancel_fetch")
        for j in self.fetches:
            if j.state in (JobState.QUEUED, JobState.FETCHING):
                j.state = JobState.CANCELLED

    def shutdown(self):
        """Like JobRunner.shutdown: running and waiting work ends up CANCELLED."""
        self.log.append("shutdown")
        live = (JobState.QUEUED, JobState.FETCHING, JobState.DOWNLOADING, JobState.CONVERTING)
        for j in self._jobs + self.fetches:
            if j.state in live:
                j.state = JobState.CANCELLED


class Env:
    def __init__(self, tmp_path: Path, settings: Settings | None = None, tool_state=None,
                 project: FakeProject | None = "default"):
        self.log: list = []
        self.paths = AppPaths(
            settings=tmp_path / "settings.json",
            tools_dir=tmp_path / "bin",
            logs_dir=tmp_path / "logs",
            index=tmp_path / "downloads.json",
            default_download_dir=tmp_path / "Videos",
        )
        if settings is not None:
            save_settings(settings, self.paths.settings)
        self.tool_state = dict(tool_state or dict.fromkeys(TOOLS, True))
        self.outdated: list[str] = []
        self.installed: list[str] = []
        self.install_error: Exception | None = None
        self.cleanups: list[Path] = []
        self.updates: list[str] = []
        self.update_result = (0, "yt-dlp is up to date")
        self.release = ("v9.9.9", "https://example.invalid/release")
        self.release_calls = 0
        self.uninstall_calls: list[bool] = []
        self.uninstaller: Path | None = None
        self.runners: list[FakeRunner] = []
        self.thumbs: list[str] = []
        if project == "default":
            self.downloads = FakeFolder("Downloads")
            self.footage = FakeFolder("Footage")
            self.root = FakeFolder("Master", [self.footage, self.downloads])
            self.pool = FakeMediaPool(self.root, current=self.footage)
            self.timeline = FakeTimeline()
            self.pool.timeline = self.timeline
            project = FakeProject(self.timeline, self.pool)
        self.project = project
        self.resolve = FakeResolve(project)
        self.view = FakeView(self.log)
        self.services = Services(
            check_tools=lambda paths: dict(self.tool_state),
            needs_update=lambda tools_dir, manifest: list(self.outdated),
            manifest=lambda: [ToolSpec(n, "1", f"https://x/{n}", "0" * 64, None, "none", n, n)
                              for n in TOOLS],
            install_tool=self._install,
            cleanup_tmp=lambda d: self.cleanups.append(d),
            update_ytdlp=self._update,
            latest_release=self._release,
            fetch_thumbnail=self._thumb,
            tool_versions=lambda paths: {"yt-dlp": "2026.12.01", "ffmpeg": "ffmpeg version 9.1",
                                         "ffprobe": "ffprobe version 9.1", "deno": "deno 2.9.9"},
            uninstall=self._uninstall,
            make_runner=self._make_runner,
            now=lambda: NOW,
            spawn=lambda fn: fn(),
        )

    def _install(self, spec, tools_dir, on_progress):
        on_progress(0.5)
        if self.install_error is not None:
            raise self.install_error
        self.installed.append(spec.name)
        self.tool_state[spec.name] = True
        on_progress(1.0)

    def _update(self, paths, channel):
        self.updates.append(channel)
        self.log.append("update_ytdlp")
        return self.update_result

    def _release(self, repo):
        self.release_calls += 1
        return self.release

    def _thumb(self, url, dest_dir, ffmpeg):
        self.thumbs.append(url)
        return dest_dir / "thumb.jpg"

    def _uninstall(self, remove_data):
        self.log.append("uninstall")
        self.uninstall_calls.append(remove_data)
        return UninstallResult([], self.uninstaller)

    def _make_runner(self, tools, download_dir, index, pattern):
        runner = FakeRunner(self.log, tools, download_dir, index, pattern)
        self.runners.append(runner)
        return runner

    def controller(self) -> WindowController:
        return WindowController(self.view, self.resolve, self.paths, self.services)

    def started(self) -> WindowController:
        c = self.controller()
        c.start()
        c.on_timer()
        return c


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path, Settings(check_updates_on_launch=False))


def import_ready(c, env, spec=None, info=None, notes=()):
    """Queue a download and push it straight to IMPORT_READY with an output file."""
    c.download(URL, False, "", "")
    job = env.runners[-1].jobs[-1]
    if spec is not None:
        job.spec = spec
    job.info = info or vinfo()
    job.notes = list(notes)
    job.output = env.paths.default_download_dir / "Clip [abc].mp4"
    job.state = JobState.IMPORT_READY
    return job


# --- start-up and tools set-up --------------------------------------------------------


def test_start_with_tools_ok_is_ready_with_defaults(env):
    c = env.started()
    assert env.view.ready is True
    assert env.view.settings_applied == ("video", "wav", False)
    assert env.view.qualities == ([1080, 720, 480, 360], 1080)
    assert env.view.status == "Ready"
    assert env.installed == []
    root, selected = env.view.bins
    assert root.name == "Master" and selected == ("Master", "Footage")
    assert c.tools_ready


def test_missing_tools_run_set_up_then_ready(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False),
              tool_state={"yt-dlp": True, "ffmpeg": False, "ffprobe": False, "deno": True})
    c = env.controller()
    c.start()
    assert env.view.ready is False
    c.on_timer()
    assert env.installed == ["ffmpeg", "ffprobe"]
    assert env.cleanups == [env.paths.tools_dir]
    assert any(s.startswith("Setting up") and "ffmpeg (1 of 2)" in s for s in env.view.statuses)
    assert env.view.ready is True and env.view.status == "Ready"


def test_outdated_tools_are_reinstalled_at_start(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False))
    env.outdated = ["ffmpeg", "ffprobe"]
    c = env.started()
    assert env.installed == ["ffmpeg", "ffprobe"]
    assert env.view.ready is True and c.tools_ready


def test_failed_reinstall_of_working_outdated_tools_still_gets_ready(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False))
    env.outdated = ["deno"]
    env.install_error = ToolInstallError("offline")
    c = env.started()
    assert env.view.ready is True and c.tools_ready  # the old deno still runs


def test_set_up_failure_is_reported_and_cleans_up(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False),
              tool_state={"yt-dlp": False, "ffmpeg": True, "ffprobe": True, "deno": True})
    env.install_error = ToolInstallError("The yt-dlp download failed its checksum.")
    c = env.started()
    assert env.view.ready is False
    assert env.view.status.startswith(tools_flow.STATUS_SETUP_FAILED)
    assert "checksum" in env.view.status
    assert env.cleanups == [env.paths.tools_dir]
    assert not c.tools_ready


def test_actions_refused_until_tools_ready(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False))
    c = env.controller()
    c.start()  # check result not drained yet
    c.download(URL, False, "", "")
    assert ctl_mod.STATUS_NOT_READY in env.view.status
    assert env.runners == []


# --- import pipeline ------------------------------------------------------------------


def test_import_ready_job_is_imported_tagged_placed_and_marked(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, add_to_timeline=True,
                                 bin_path=["Master", "Downloads"]))
    c = env.started()
    job = import_ready(c, env)
    c.on_timer()
    folder, paths = env.pool.imported[-1]
    assert folder is env.downloads and paths == [str(job.output)]
    item = env.pool.import_result[0]
    assert item.metadata["Description"] == "Clip"
    assert "Source: https://www.youtube.com/watch?v=abc" in item.metadata["Comments"]
    assert env.pool.appended and env.pool.appended[-1][0]["mediaPoolItem"] is item
    assert env.pool.current is env.footage  # user's bin restored
    assert job.state is JobState.DONE
    assert c.row_note(job) == "Imported to Master › Downloads"


def test_import_notes_and_timeline_message_show_in_status_and_row(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, add_to_timeline=True))
    env.project.timeline = None
    c = env.started()
    job = import_ready(c, env, notes=[NOTE_NO_H264])
    c.on_timer()
    assert NOTE_NO_H264 in env.view.status and NO_TIMELINE in env.view.status
    assert NO_TIMELINE in c.row_note(job)
    assert job.state is JobState.DONE


def test_import_failure_is_reported_and_not_retried(env):
    env.pool.import_result = []
    c = env.started()
    job = import_ready(c, env)
    c.on_timer()
    c.on_timer()
    assert len(env.pool.imported) == 1
    assert "couldn't import" in env.view.status.lower()
    assert job.state is JobState.DONE


def test_import_exception_never_escapes_timer(env):
    env.pool.import_error = RuntimeError("resolve exploded")
    c = env.started()
    import_ready(c, env)
    c.on_timer()
    assert "couldn't import" in env.view.status.lower()


def test_metadata_failure_is_a_note(env):
    env.pool.import_result = [FakeMediaPoolItem(metadata_ok=False)]
    c = env.started()
    import_ready(c, env)
    c.on_timer()
    assert METADATA_FAILED in env.view.status


def test_no_project_open_keeps_file_and_says_so(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False), project=None)
    c = env.started()
    assert env.view.bins == (None, None)
    job = import_ready(c, env)
    c.on_timer()
    assert "No project is open" in env.view.status
    assert job.state is JobState.DONE


def test_audio_job_is_placed_on_audio_tracks_only(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, add_to_timeline=True))
    c = env.started()
    spec = JobSpec(URL, Preset.AUDIO, 1080, "wav", None, "dnxhr")
    import_ready(c, env, spec=spec)
    c.on_timer()
    assert env.pool.appended[-1][0]["mediaType"] == 2


def test_audio_output_is_placed_on_audio_tracks_even_if_video_was_asked(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, add_to_timeline=True))
    c = env.started()
    job = import_ready(c, env, spec=JobSpec(URL, Preset.VIDEO, 1080, "wav", None, "dnxhr"))
    job.output = env.paths.default_download_dir / "Clip [abc].wav"
    c.on_timer()
    assert env.pool.appended[-1][0]["mediaType"] == 2


def test_video_output_is_placed_on_video_and_audio(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, add_to_timeline=True))
    c = env.started()
    import_ready(c, env)
    c.on_timer()
    assert "mediaType" not in env.pool.appended[-1][0]


# --- bins -----------------------------------------------------------------------------


def test_saved_bin_missing_shows_fallback_notice_and_imports_to_current(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, bin_path=["Master", "Gone"]))
    c = env.started()
    assert MISSING_BIN_NOTICE in env.view.status
    assert env.view.bins[1] == ("Master", "Footage")
    import_ready(c, env)
    c.on_timer()
    assert env.pool.imported[-1][0] is env.footage
    assert load_settings(env.paths.settings).bin_path == ["Master", "Gone"]  # kept for later


def test_bins_refresh_on_window_activation(env):
    c = env.started()
    env.root.subfolders.append(FakeFolder("New"))
    c.window_activated()
    names = [child.name for child in env.view.bins[0].children]
    assert names == ["Footage", "Downloads", "New"]


def test_select_bin_is_saved(env):
    c = env.started()
    c.select_bin(("Master", "Downloads"))
    assert load_settings(env.paths.settings).bin_path == ["Master", "Downloads"]


def test_new_bin_created_under_selected_and_selected(env):
    c = env.started()
    c.select_bin(("Master", "Downloads"))
    c.new_bin("  Clips ")
    assert [f.GetName() for f in env.downloads.subfolders] == ["Clips"]
    assert load_settings(env.paths.settings).bin_path == ["Master", "Downloads", "Clips"]
    assert env.view.bins[1] == ("Master", "Downloads", "Clips")


def test_new_bin_needs_a_name(env):
    c = env.started()
    c.new_bin("   ")
    assert bin_picker.STATUS_BIN_NAME in env.view.status
    assert env.pool.add_calls == 0


# --- settings -------------------------------------------------------------------------


def test_every_setting_change_is_saved(env):
    c = env.started()
    c.set_preset("audio")
    assert env.view.audio_controls is True
    c.set_audio_format("mp3")
    c.set_quality(720)
    c.set_add_to_timeline(True)
    c.update_setting("ytdlp_channel", "nightly")
    c.update_setting("best_codec", "prores")
    c.update_setting("check_updates_on_launch", False)
    c.update_setting("download_dir", "  ")
    assert c.update_setting("filename_pattern", " {uploader} - {title} ") is None
    s = load_settings(env.paths.settings)
    assert (s.preset, s.audio_format, s.quality, s.add_to_timeline) == ("audio", "mp3", 720, True)
    assert (s.ytdlp_channel, s.best_codec) == ("nightly", "prores")
    assert s.check_updates_on_launch is False
    assert s.download_dir is None and s.filename_pattern == "{uploader} - {title}"


def test_download_folder_expands_home_and_refuses_relative_paths(env, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    c = env.started()
    assert c.update_setting("download_dir", "~/Media") is None
    assert c.settings.download_dir == str(tmp_path / "Media")
    for bad in ("Media", "./Media", "../x"):
        assert c.update_setting("download_dir", bad) == ctl_mod.FOLDER_ERROR, bad
    assert load_settings(env.paths.settings).download_dir == str(tmp_path / "Media")
    assert c.update_setting("download_dir", "   ") is None
    assert c.settings.download_dir is None


def test_unknown_setting_rejected(env):
    c = env.started()
    with pytest.raises(KeyError):
        c.update_setting("last_ytdlp_check", "x")


def test_download_folder_change_applies_to_next_batch(env, tmp_path):
    c = env.started()
    c.download(URL, False, "", "")
    assert env.runners[0].download_dir == env.paths.default_download_dir
    c.update_setting("download_dir", str(tmp_path / "Media"))
    env.runners[0].jobs[0].state = JobState.DONE
    c.download(URL2, False, "", "")
    assert env.runners[-1].download_dir == tmp_path / "Media"
    assert "shutdown" in env.log  # the idle old runner was cleaned up


# --- fetch and download ---------------------------------------------------------------


def test_fetch_single_link_fills_preview_qualities_thumbnail_and_range(env):
    c = env.started()
    c.fetch(URL)
    fetch = env.runners[0].fetches[0]
    assert env.view.status == "Fetching info…"
    fetch.info, fetch.state = vinfo(qualities=(2160, 1080, 720)), JobState.DONE
    c.on_timer()
    assert env.view.thumbnail is None  # placeholder until the worker's result is drained
    c.on_timer()
    assert env.view.preview == ("Clip", "Chan · 2:00 · up to 4K")
    assert env.view.qualities == ([2160, 1080, 720], 1080)
    assert env.view.time_range == (True, "", "00:00:00", "00:02:00")
    assert env.thumbs == ["https://i.ytimg.com/t.jpg"]
    assert env.view.thumbnail.name == "thumb.jpg"
    assert env.view.status == "Ready"


def test_fetch_failure_shows_message(env):
    c = env.started()
    c.fetch(URL)
    fetch = env.runners[0].fetches[0]
    fetch.state, fetch.error = JobState.FAILED, UserError(ErrorKind.LIVE, "Live not yet.")
    c.on_timer()
    assert "Live not yet." in env.view.status


def test_fetch_several_links_queues_rows_and_disables_time_range(env):
    c = env.started()
    c.fetch(f"{URL}\n{URL2}")
    assert env.view.time_range[:2] == (False, TIME_RANGE_DISABLED_TOOLTIP)
    first = env.runners[0].fetches[0]
    assert first.spec.url == URL and len(env.runners[0].fetches) == 1  # one at a time
    first.info, first.state = vinfo(qualities=(720,)), JobState.DONE
    c.on_timer()
    second = env.runners[0].fetches[1]
    assert second.spec.url == URL2
    second.info, second.state = vinfo("def", "Other", qualities=(1440,)), JobState.DONE
    c.on_timer()
    assert env.view.queue == [("Clip", "Ready"), ("Other", "Ready")]
    assert env.view.qualities == ([1440, 720], 720)


def test_playlist_links(env):
    c = env.started()
    c.fetch(URL + "&list=PL1")
    assert PLAYLIST_NOTICE in env.view.status
    c.fetch("https://www.youtube.com/playlist?list=PL1")
    assert PLAYLIST_ONLY_MESSAGE in env.view.status
    assert len(env.runners[0].fetches) == 1


def test_download_uses_settings_and_fetched_info(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, preset="best", quality=1440,
                                 audio_format="mp3"))
    c = env.started()
    c.fetch(URL)
    fetch = env.runners[0].fetches[0]
    fetch.info, fetch.state = vinfo(qualities=(2160, 1440)), JobState.DONE
    c.on_timer()
    c.download(URL, True, "0:10", "1:00")
    job = env.runners[0].jobs[0]
    assert job.info is fetch.info
    assert job.spec == JobSpec(URL, Preset.BEST, 1440, "mp3", (10.0, 60.0), default_best_codec())


def test_download_rejects_bad_time_range(env):
    c = env.started()
    c.fetch(URL)
    fetch = env.runners[0].fetches[0]
    fetch.info, fetch.state = vinfo(duration=30.0), JobState.DONE
    c.on_timer()
    c.download(URL, True, "0:10", "1:00")
    assert "past the end" in env.view.status
    c.download(URL, True, "abc", "1:00")
    assert ctl_mod.STATUS_BAD_TIME in env.view.status
    assert env.runners[0].jobs == []


def test_download_needs_a_link(env):
    c = env.started()
    c.download("   ", False, "", "")
    assert ctl_mod.STATUS_PASTE in env.view.status


def test_status_and_progress_while_downloading(env):
    c = env.started()
    c.download(f"{URL} {URL2}", False, "", "")
    first, second = env.runners[0].jobs
    first.state, first.fraction, first.message = JobState.DOWNLOADING, 0.64, "Downloading"
    c.on_timer()
    assert env.view.status == "Downloading 1 of 2 · 64%"
    assert env.view.progress == 0.64 and env.view.cancel_enabled
    assert env.view.queue == [(URL, "Downloading 64%"), (URL2, "Queued")]


def test_cancel_shows_cancelling_first_then_cancels_batch(env):
    c = env.started()
    c.download(f"{URL} {URL2}", False, "", "")
    first, second = env.runners[0].jobs
    first.state = JobState.DOWNLOADING
    c.on_timer()
    c.cancel()
    assert env.log.index(("flush", ctl_mod.STATUS_CANCELLING)) < env.log.index("cancel_current")
    assert first.state is JobState.CANCELLED and second.state is JobState.CANCELLED
    assert not env.view.cancel_enabled


# --- updates --------------------------------------------------------------------------


def test_update_check_runs_when_due_and_stamps_time(tmp_path):
    env = Env(tmp_path, Settings(ytdlp_channel="nightly"))
    env.started()
    assert env.updates == ["nightly"] and env.release_calls == 1
    assert env.view.update_link == "https://example.invalid/release"
    assert load_settings(env.paths.settings).last_ytdlp_check == NOW.isoformat()


def test_update_check_skipped_when_checked_recently(tmp_path):
    recent = (NOW - timedelta(hours=2)).isoformat()
    env = Env(tmp_path, Settings(last_ytdlp_check=recent))
    env.started()
    assert env.updates == [] and env.release_calls == 0


def test_update_check_skipped_when_turned_off(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False))
    env.started()
    assert env.updates == [] and env.release_calls == 0


def test_no_update_link_when_release_not_newer(tmp_path):
    env = Env(tmp_path, Settings())
    env.release = ("v0.0.1", "https://example.invalid/old")
    env.started()
    assert env.view.update_link is None


def test_failed_update_does_not_stamp(tmp_path):
    env = Env(tmp_path, Settings())
    env.update_result = (1, "ERROR: no network")
    env.started()
    assert load_settings(env.paths.settings).last_ytdlp_check is None


def test_manual_update_reports_result(env):
    c = env.started()
    env.update_result = (0, "Updating to stable@2026.12.10\nUpdated yt-dlp to stable@2026.12.10")
    c.update_ytdlp()
    c.on_timer()
    assert "Updated yt-dlp to stable@2026.12.10" in env.view.status
    assert load_settings(env.paths.settings).last_ytdlp_check == NOW.isoformat()


def test_manual_update_refused_while_downloading(env):
    c = env.started()
    c.download(URL, False, "", "")
    env.runners[0].jobs[0].state = JobState.DOWNLOADING
    c.update_ytdlp()
    assert env.updates == []
    assert ctl_mod.STATUS_BUSY_UPDATE in env.view.status


# --- repair, close, uninstall, diagnostics ----------------------------------------------


def test_repair_stops_jobs_then_reinstalls_everything(env):
    c = env.started()
    c.download(URL, False, "", "")
    env.runners[0].jobs[0].state = JobState.DOWNLOADING
    c.repair_tools()
    assert env.log.index(("flush", ctl_mod.STATUS_CANCELLING)) < env.log.index("shutdown")
    c.on_timer()
    assert env.runners[0].jobs[0].state is JobState.CANCELLED
    assert not env.view.cancel_enabled
    assert env.view.status == "Finished · 0 done, 0 failed, 1 cancelled"
    assert env.installed == list(TOOLS)
    assert env.cleanups == [env.paths.tools_dir]
    assert env.view.ready is True
    c.download(URL2, False, "", "")
    assert len(env.runners) == 2  # fresh runner after repair


def test_close_shuts_runner_down(env):
    c = env.started()
    c.download(URL, False, "", "")
    env.runners[0].jobs[0].state = JobState.DOWNLOADING
    c.close()
    assert env.log.index(("flush", ctl_mod.STATUS_CANCELLING)) < env.log.index("shutdown")


def test_close_is_idempotent(env):
    c = env.started()
    c.download(URL, False, "", "")
    env.runners[0].jobs[0].state = JobState.DOWNLOADING
    c.close()
    c.close()
    c.close_at_exit()
    assert env.log.count("shutdown") == 1


def test_close_at_exit_stops_processes_without_window_calls(env):
    c = env.started()
    c.download(URL, False, "", "")
    env.runners[0].jobs[0].state = JobState.DOWNLOADING
    statuses = list(env.view.statuses)
    c.close_at_exit()
    assert env.log.count("shutdown") == 1 and c.stop.is_set()
    assert env.view.statuses == statuses and ("flush", ctl_mod.STATUS_CANCELLING) not in env.log
    c.close()
    assert env.log.count("shutdown") == 1


def test_close_without_runner_is_fine(env):
    c = env.started()
    c.close()
    assert "shutdown" not in env.log


def test_uninstall_shuts_down_and_closes_log_before_removing(env):
    c = env.started()
    c.download(URL, False, "", "")
    message = c.uninstall(True, lambda: env.log.append("close_log"))
    assert env.log[-3:] == ["shutdown", "close_log", "uninstall"]
    assert env.uninstall_calls == [True]
    assert message == ctl_mod.UNINSTALLED


def test_uninstall_handed_to_the_windows_uninstaller_says_so(env, tmp_path):
    env.uninstaller = tmp_path / "app" / "unins000.exe"
    c = env.started()
    message = c.uninstall(False, lambda: None)
    assert message == ctl_mod.UNINSTALLER_STARTED
    assert "media was kept" in message


def test_uninstall_error_is_reported(env):
    def boom(remove_data):
        raise OSError("in use")

    env.services.uninstall = boom
    c = env.started()
    message = c.uninstall(False, lambda: None)
    assert "in use" in message


def test_copy_diagnostics_copies_and_saves(env):
    env.paths.logs_dir.mkdir(parents=True)
    (env.paths.logs_dir / "ytdlp-for-resolve.log").write_text(
        "\n".join(f"line {i}" for i in range(300)), encoding="utf-8")
    c = env.started()
    c.copy_diagnostics()
    c.on_timer()
    text = env.view.clipboard[-1]
    assert "DaVinci Resolve Studio 21.2.1.0" in text
    assert "ffmpeg version 9.1" in text and "deno 2.9.9" in text
    assert "line 299" in text and "line 99" not in text
    saved = env.paths.logs_dir / "diagnostics.txt"
    assert saved.read_text(encoding="utf-8") == text
    assert "copied" in env.view.status.lower()


def test_copy_diagnostics_falls_back_to_file_message(env):
    env.view.clipboard_ok = False
    c = env.started()
    c.copy_diagnostics()
    c.on_timer()
    assert str(env.paths.logs_dir / "diagnostics.txt") in env.view.status


def test_import_ready_without_output_is_reported_once(env):
    c = env.started()
    job = import_ready(c, env)
    job.output = None
    c.on_timer()
    c.on_timer()
    assert job.state is JobState.DONE and env.pool.imported == []
    assert "couldn't import" in env.view.status.lower()


def test_unexpected_import_error_still_marks_job(env, monkeypatch):
    def boom(*args):
        raise RuntimeError("bug")

    monkeypatch.setattr(ctl_mod, "import_job", boom)
    c = env.started()
    job = import_ready(c, env)
    c.on_timer()
    assert job.state is JobState.DONE


def test_invalid_file_name_pattern_is_refused_and_not_saved(env):
    c = env.started()
    for bad in ("", "   ", "{title} {foo}", "{title", "title}", "{{id}}", "///"):
        assert c.update_setting("filename_pattern", bad) is not None, bad
    assert load_settings(env.paths.settings).filename_pattern == "{title} [{id}]"
    assert c.settings.filename_pattern == "{title} [{id}]"


def test_uninstall_refused_while_set_up_or_update_runs(env):
    c = env.started()
    c.tools.updating = True
    assert c.uninstall(True, lambda: env.log.append("close_log")) is None
    assert not {"shutdown", "close_log", "uninstall"} & set(env.log)
    assert env.uninstall_calls == []
    assert tools_flow.STATUS_BUSY_SETUP in env.view.status


def test_cancel_uses_runner_cancel_pending(env):
    c = env.started()
    c.download(f"{URL} {URL2}", False, "", "")
    env.runners[0].jobs[0].state = JobState.DOWNLOADING
    c.cancel()
    assert env.log.index("cancel_pending") < env.log.index("cancel_current")


def test_repair_during_fetch_does_not_stick_on_fetching(env):
    c = env.started()
    c.fetch(URL)
    assert env.view.status == "Fetching info…"
    c.repair_tools()
    c.on_timer()
    assert env.runners[0].fetches[0].state is JobState.CANCELLED
    assert env.view.status == "Ready"


def test_stale_runner_replaced_during_fetch_says_cancelling_and_marks_rows(env, tmp_path):
    c = env.started()
    c.fetch(f"{URL} {URL2}")
    c.update_setting("download_dir", str(tmp_path / "Media"))
    c.download(URL, False, "", "")
    assert env.log.index(("flush", ctl_mod.STATUS_CANCELLING)) < env.log.index("shutdown")
    assert env.runners[0].fetches[0].state is JobState.CANCELLED
    assert env.view.queue == [(URL, "Cancelled"), (URL2, "Cancelled")]
    assert "Fetching" not in env.view.status
    assert env.runners[-1].download_dir == tmp_path / "Media"


def test_folder_change_between_link_fetches_continues_on_new_runner(env, tmp_path):
    c = env.started()
    c.fetch(f"{URL} {URL2}")
    first = env.runners[0].fetches[0]
    c.update_setting("download_dir", str(tmp_path / "Media"))
    first.info, first.state = vinfo(), JobState.DONE
    c.on_timer()  # next link starts on a fresh runner for the new folder
    assert len(env.runners) == 2 and env.runners[1].download_dir == tmp_path / "Media"
    second = env.runners[1].fetches[0]
    assert second.spec.url == URL2
    second.info, second.state = vinfo("def", "Other"), JobState.DONE
    c.on_timer()
    assert env.view.queue == [("Clip", "Ready"), ("Other", "Ready")]
    assert env.view.status == "Ready"


# --- Video above 1080p ------------------------------------------------------------------


def fetched(c, env, qualities=(2160, 1440, 1080, 720)):
    c.fetch(URL)
    fetch = env.runners[0].fetches[-1]
    fetch.info, fetch.state = vinfo(qualities=qualities, duration=600.0), JobState.DONE
    c.on_timer()
    return fetch


def test_choosing_above_1080_with_video_switches_to_best_at_once(env):
    c = env.started()
    fetched(c, env)
    assert c.settings.preset == "video" and env.view.size_hint is None
    c.set_quality(2160)
    assert env.view.preset == "best"
    assert NOTE_NO_H264 in env.view.status
    assert env.view.size_hint is not None and env.view.size_hint.endswith("after conversion")
    s = load_settings(env.paths.settings)
    assert (s.preset, s.quality) == ("best", 2160)
    c.download(URL, False, "", "")
    assert env.runners[0].jobs[0].spec.preset is Preset.BEST


def test_fetch_with_saved_quality_above_1080_switches_video_to_best(tmp_path):
    env = Env(tmp_path, Settings(check_updates_on_launch=False, quality=1440))
    c = env.started()
    assert env.view.preset is None  # nothing above 1080 offered yet
    fetched(c, env)
    assert env.view.qualities == ([2160, 1440, 1080, 720], 1440)
    assert env.view.preset == "best" and NOTE_NO_H264 in env.view.status
    assert env.view.size_hint is not None


def test_picking_video_with_quality_above_1080_lowers_quality(env):
    c = env.started()
    fetched(c, env)
    c.set_preset("best")
    c.set_quality(2160)
    c.set_preset("video")
    assert c.settings.preset == "video" and env.view.preset != "best"
    assert env.view.qualities == ([2160, 1440, 1080, 720], 1080)
    assert c.settings.quality == 1080 and env.view.size_hint is None
    assert NOTE_QUALITY_LOWERED in env.view.status and NOTE_NO_H264 not in env.view.status


# --- retry failed and cancelling a fetch ------------------------------------------------

FIVE = [f"https://www.youtube.com/watch?v=v{i}" for i in range(5)]


def finish(env, job, name, failed=False):
    if failed:
        job.state = JobState.FAILED
        job.error = UserError(ErrorKind.NETWORK, "No internet connection.")
        return
    job.info = vinfo(name, name)
    job.output = env.paths.default_download_dir / f"{name}.mp4"
    job.state = JobState.IMPORT_READY


def five_link_batch_with_one_failure(env):
    c = env.started()
    c.download(" ".join(FIVE), False, "", "")
    jobs = env.runners[0].jobs
    for i, job in enumerate(jobs):
        finish(env, job, f"v{i}", failed=(i == 2))
    c.on_timer()
    assert len(env.pool.imported) == 4
    return c, jobs


def imported_paths(env):
    return [paths[0] for _, paths in env.pool.imported]


def test_retry_failed_reruns_only_the_failed_link(env):
    c, jobs = five_link_batch_with_one_failure(env)
    assert env.view.retry_visible is True
    assert "1 failed" in env.view.status
    c.retry_failed()
    assert [j.state for j in jobs] == [JobState.DONE] * 2 + [JobState.QUEUED] + [JobState.DONE] * 2
    assert env.runners[0].jobs == jobs and len(env.runners) == 1  # re-queued in place
    assert env.view.retry_visible is False
    finish(env, jobs[2], "v2")
    c.on_timer()
    c.on_timer()
    paths = imported_paths(env)
    assert len(paths) == 5 and len(set(paths)) == 5  # no duplicate imports
    assert env.view.status == "Finished · 5 done, 0 failed"


def test_download_with_same_links_requeues_only_failed_and_cancelled(env):
    c, jobs = five_link_batch_with_one_failure(env)
    jobs[4].state = JobState.CANCELLED
    c.download(" ".join(FIVE), False, "", "")
    assert env.runners[0].jobs == jobs
    assert [j.state for j in jobs].count(JobState.QUEUED) == 2
    assert jobs[2].state is JobState.QUEUED and jobs[4].state is JobState.QUEUED


def test_download_with_other_links_or_settings_starts_a_new_batch(env):
    c, jobs = five_link_batch_with_one_failure(env)
    c.set_quality(720)
    c.download(" ".join(FIVE), False, "", "")
    assert len(env.runners[0].jobs) == 10
    assert jobs[2].state is JobState.FAILED


def test_retry_after_runner_replaced_requeues_on_the_new_runner(env, tmp_path):
    c, jobs = five_link_batch_with_one_failure(env)
    c.update_setting("download_dir", str(tmp_path / "Media"))
    c.retry_failed()
    assert len(env.runners) == 2
    new = env.runners[1].jobs
    assert len(new) == 1 and new[0].spec == jobs[2].spec
    assert c._batch[2] is new[0] and c._batch[:2] == jobs[:2]
    finish(env, new[0], "v2")
    c.on_timer()
    assert len(set(imported_paths(env))) == 5


def test_retry_button_hidden_without_failures(env):
    c = env.started()
    c.download(URL, False, "", "")
    finish(env, env.runners[0].jobs[0], "abc")
    c.on_timer()
    assert env.view.retry_visible is False
    c.retry_failed()
    assert "retry" not in env.log


def test_cancel_is_enabled_while_fetching_and_stops_the_fetch(env):
    c = env.started()
    c.fetch(f"{URL} {URL2}")
    assert env.view.cancel_enabled is True
    c.cancel()
    assert env.log.index(("flush", ctl_mod.STATUS_CANCELLING)) < env.log.index("cancel_fetch")
    assert env.runners[0].fetches[0].state is JobState.CANCELLED
    assert env.view.queue == [(URL, "Cancelled"), (URL2, "Cancelled")]
    assert env.view.cancel_enabled is False
    assert env.view.status == "Ready"
    c.on_timer()
    assert len(env.runners[0].fetches) == 1  # the second link was never fetched
