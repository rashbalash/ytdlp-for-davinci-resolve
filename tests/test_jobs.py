from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

from rf_engine import jobs
from rf_engine.config import ToolPaths
from rf_engine.convert import estimate_for_quality
from rf_engine.errors import ErrorKind
from rf_engine.jobs import (
    DownloadIndex,
    Job,
    JobRunner,
    JobState,
    cache_key,
    has_free_space,
)
from rf_engine.media import parse_video_info
from rf_engine.presets import NOTE_NO_H264, JobSpec, Preset

FIXTURES = Path(__file__).parent / "fixtures"
URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

video_spec = JobSpec(URL, Preset.VIDEO, 1080, "wav", None, "dnxhr")
best_spec = JobSpec(URL, Preset.BEST, 1080, "wav", None, "dnxhr")

GOOD_PROBE = {
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1920,
            "height": 1080,
            "r_frame_rate": "30/1",
            "avg_frame_rate": "30/1",
        },
        {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"},
    ],
    "format": {"duration": "212.0"},
}

SETTLED = {JobState.IMPORT_READY, JobState.DONE, JobState.FAILED, JobState.CANCELLED}


def info_data(**overrides) -> dict:
    data = json.loads((FIXTURES / "ytdlp_youtube.json").read_text(encoding="utf-8"))
    data.update(overrides)
    return data


class FakeProcess:
    """Mimics ManagedProcess: one scripted line per read_lines(); poll() None until drained."""

    def __init__(self, args, kind, lines, rc=0, on_start=None, missing=False):
        self.args = list(args)
        self.kind = kind
        self._script = list(lines)
        self._lines = list(lines)
        self.rc = rc
        self._on_start = on_start
        self._missing = missing
        self.started = False
        self.cancelled = False
        # eager_exit: like ManagedProcess once the child exited and the reader queued all
        # output: poll() reports the exit code while lines are still unread, and the next
        # read_lines() returns everything (the first read after start returns nothing).
        self.eager_exit = False
        self._reads = 0

    def start(self):
        if self._missing:
            raise FileNotFoundError(2, "No such file", self.args[0])
        self.started = True
        if self._on_start:
            self._on_start()

    def read_lines(self):
        if not self.started or self.cancelled or not self._lines:
            return []
        self._reads += 1
        if self.eager_exit:
            if self._reads == 1:
                return []
            lines, self._lines = self._lines, []
            return lines
        return [self._lines.pop(0)]

    def poll(self):
        if not self.started or self.cancelled:
            return None
        if self._lines and not self.eager_exit:
            return None
        return self.rc

    def cancel(self):
        self.cancelled = True

    def output_tail(self, n=200):
        return "\n".join(self._script[-n:])


class Fakes:
    """Process factory scripted by inspecting the command line."""

    def __init__(self, tools: ToolPaths):
        self.tools = tools
        self.procs: list[FakeProcess] = []
        self.info = info_data()
        self.info_lines: list[str] | None = None
        self.info_rc = 0
        self.probe = GOOD_PROBE
        self.download_ext = "mp4"
        self.download_fail: str | None = None
        self.download_progress = ["RFPROG 0 100 NA 5", "RFPROG 50 100 NA 2", "RFPROG 100 100 NA 0"]
        self.emit_rfpath = True
        self.download_rc = 0
        self.eager_exit = False
        self.convert_fail: str | None = None
        self.missing: set[str] = set()

    def __call__(self, args, cwd=None):
        exe = args[0]
        if exe == str(self.tools.ytdlp) and "-J" in args:
            proc = self._info(args)
        elif exe == str(self.tools.ytdlp):
            proc = self._download(args)
        elif exe == str(self.tools.ffprobe):
            proc = FakeProcess(args, "probe", json.dumps(self.probe, indent=2).splitlines())
        elif exe == str(self.tools.ffmpeg):
            proc = self._convert(args)
        else:  # pragma: no cover - test bug
            raise AssertionError(f"unexpected command {args}")
        proc._missing = proc.kind in self.missing
        proc.eager_exit = self.eager_exit
        self.procs.append(proc)
        return proc

    def _info(self, args):
        lines = self.info_lines if self.info_lines is not None else [json.dumps(self.info)]
        return FakeProcess(args, "info", ["WARNING: something harmless", *lines], rc=self.info_rc)

    def _download(self, args):
        template = args[args.index("-o") + 1]
        path = Path(template.replace("%(ext)s", self.download_ext))
        if self.download_fail is not None:
            return FakeProcess(args, "download", [self.download_fail], rc=1)
        return FakeProcess(
            args,
            "download",
            [*self.download_progress, *([f"RFPATH {path}"] if self.emit_rfpath else [])],
            rc=self.download_rc,
            on_start=lambda: path.write_bytes(b"media"),
        )

    def _convert(self, args):
        dst = Path(args[-1])
        if self.convert_fail is not None:
            return FakeProcess(args, "convert", ["out_time_us=0", self.convert_fail], rc=1)
        return FakeProcess(
            args,
            "convert",
            ["out_time_us=0", "out_time_us=106000000", "out_time_us=212000000", "progress=end"],
            on_start=lambda: dst.write_bytes(b"converted"),
        )

    def of(self, kind: str) -> list[FakeProcess]:
        return [p for p in self.procs if p.kind == kind]


def make_tools(tmp_path: Path) -> ToolPaths:
    b = tmp_path / "bin"
    return ToolPaths(b / "yt-dlp", b / "ffmpeg", b / "ffprobe", b / "deno")


def runner(tmp_path: Path, fakes: Fakes | None = None) -> JobRunner:
    tools = make_tools(tmp_path)
    fakes = fakes or Fakes(tools)
    index = DownloadIndex.load(tmp_path / "index.json")
    r = JobRunner(tools, tmp_path, index, "{title} [{id}]", process_factory=fakes)
    r.fakes = fakes  # type: ignore[attr-defined]
    return r


def run_until_settled(r: JobRunner, max_ticks: int = 500) -> list[tuple]:
    """Tick until every queued job settled; return (job, state, fraction, message) per change."""
    history = []
    for _ in range(max_ticks):
        history += [(j, j.state, j.fraction, j.message) for j in r.tick()]
        if all(j.state in SETTLED for j in r.jobs):
            return history
    raise AssertionError("jobs did not settle")


def advance_until(r: JobRunner, job: Job, state: JobState, max_ticks: int = 500) -> None:
    for _ in range(max_ticks):
        if job.state is state:
            return
        r.tick()
    raise AssertionError(f"job never reached {state}, stuck at {job.state}")


def seed_index(tmp_path: Path, key: str, path: Path) -> None:
    index = DownloadIndex.load(tmp_path / "index.json")
    index.record(key, path)
    index.save()


def partial_files(tmp_path: Path) -> list[Path]:
    return list((tmp_path / ".partial").rglob("*"))


def info_for(**overrides):
    return parse_video_info(info_data(**overrides))


# --- pipeline ---------------------------------------------------------------


def test_video_job_happy_path(tmp_path):
    r = runner(tmp_path)
    job = r.add(video_spec)
    states = {state for _, state, _, _ in run_until_settled(r)}
    assert job.state is JobState.IMPORT_READY and job.output.parent == tmp_path
    assert job.output.suffix == ".mp4"
    assert job.output.name == "Sample Clip [dQw4w9WgXcQ].mp4" and job.output.is_file()
    assert not (tmp_path / ".partial").exists() or not any((tmp_path / ".partial").iterdir())
    assert {JobState.FETCHING, JobState.DOWNLOADING, JobState.IMPORT_READY} <= states
    assert job.info is not None and job.info.id == "dQw4w9WgXcQ"
    assert r.fakes.of("convert") == []  # h264/aac 48 kHz CFR mp4 needs no conversion
    assert DownloadIndex.load(tmp_path / "index.json").lookup(cache_key(video_spec, job.info)) == (
        job.output
    )


def test_add_with_info_skips_fetching(tmp_path):
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY
    assert r.fakes.of("info") == []


def test_jobs_run_one_at_a_time(tmp_path):
    r = runner(tmp_path)
    first = r.add(video_spec, info_for(id="aaa"))
    second = r.add(video_spec, info_for(id="bbb"))
    advance_until(r, first, JobState.DOWNLOADING)
    for _ in range(3):
        r.tick()
        assert second.state is JobState.QUEUED
    assert len(r.fakes.of("download")) == 1
    run_until_settled(r)
    assert first.state is second.state is JobState.IMPORT_READY
    assert first.output != second.output
    assert len(r.fakes.of("download")) == 2


def test_progress_fraction_updates(tmp_path):
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    history = run_until_settled(r)
    seen = [f for j, state, f, _ in history if j is job and state is JobState.DOWNLOADING]
    assert seen == [0.0, 0.5, 1.0]
    assert job.message == ""


def test_conversion_progress_and_phase_messages(tmp_path):
    r = runner(tmp_path)
    r.fakes.probe = {**GOOD_PROBE, "streams": [{**GOOD_PROBE["streams"][0], "codec_name": "vp9"},
                                               GOOD_PROBE["streams"][1]]}
    job = r.add(video_spec, info_for())
    phases = [
        (state, message, fraction)
        for j, state, fraction, message in run_until_settled(r)
        if j is job and state in (JobState.DOWNLOADING, JobState.CONVERTING)
    ]
    converting = [p for p in phases if p[0] is JobState.CONVERTING]
    assert converting[0] == (JobState.CONVERTING, "Converting", 0.0)
    assert [p[2] for p in converting] == [0.0, 0.5, 1.0]
    assert all(p[1] == "Downloading" for p in phases if p[0] is JobState.DOWNLOADING)
    assert job.state is JobState.IMPORT_READY and job.output.suffix == ".mp4"
    assert "libx264" in r.fakes.of("convert")[0].args


def test_non_mp4_source_with_good_codecs_is_remuxed(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_ext = "mkv"
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY and job.output.suffix == ".mp4"
    (convert,) = r.fakes.of("convert")
    args = convert.args
    assert args[args.index("-c:v") + 1] == "copy" and args[args.index("-c:a") + 1] == "copy"
    assert Path(args[args.index("-i") + 1]).suffix == ".mkv"


def test_source_found_without_rfpath_line(tmp_path):
    r = runner(tmp_path)
    r.fakes.emit_rfpath = False
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY
    assert job.output.name == "Sample Clip [dQw4w9WgXcQ].mp4"


def test_cache_hit_skips_download(tmp_path):
    existing = tmp_path / "old.mp4"
    existing.write_bytes(b"x")
    seed_index(tmp_path, cache_key(video_spec, info_for()), existing)
    r = runner(tmp_path)
    job = r.add(video_spec)
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY and job.output == existing
    assert job.message == "Already downloaded"
    assert r.fakes.of("download") == [] and len(r.fakes.of("info")) == 1


def test_cache_entry_with_missing_file_redownloads(tmp_path):
    seed_index(tmp_path, cache_key(video_spec, info_for()), tmp_path / "gone.mp4")
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY and job.output != tmp_path / "gone.mp4"
    assert job.output.is_file() and len(r.fakes.of("download")) == 1


def test_failed_download_maps_error(tmp_path, caplog):
    r = runner(tmp_path)
    r.fakes.download_fail = "ERROR: [youtube] dQw4w9WgXcQ: Private video. Sign in if granted access"
    job = r.add(video_spec, info_for())
    with caplog.at_level(logging.WARNING, logger="ytdlp_for_resolve"):
        run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.UNAVAILABLE
    assert job.message == job.error.message
    assert not partial_files(tmp_path)
    assert "Private video" in caplog.text


def test_failed_fetch_maps_error(tmp_path):
    r = runner(tmp_path)
    r.fakes.info_lines = ["ERROR: Unsupported URL: https://example.com/x"]
    r.fakes.info_rc = 1
    job = r.add(video_spec)
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.UNSUPPORTED_URL


def test_bad_info_json_fails_generic(tmp_path):
    r = runner(tmp_path)
    r.fakes.info_lines = ["not json at all"]
    job = r.add(video_spec)
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.GENERIC


def test_live_link_fails_cleanly(tmp_path):
    r = runner(tmp_path)
    r.fakes.info = json.loads((FIXTURES / "ytdlp_live.json").read_text(encoding="utf-8"))
    job = r.add(video_spec)
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.LIVE
    assert r.fakes.of("download") == []


def test_channel_link_fails_with_playlist_message_before_download(tmp_path):
    r = runner(tmp_path)
    r.fakes.info = {
        "_type": "playlist", "id": "UC123", "title": "Some Channel - Videos",
        "webpage_url": "https://www.youtube.com/@chan/videos",
        "entries": [{"_type": "url", "id": "a", "url": "https://www.youtube.com/watch?v=a"}],
    }
    job = r.add(replace(video_spec, url="https://www.youtube.com/@chan/videos"))
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.PLAYLIST
    assert r.fakes.of("download") == []
    fetch = r.fetch_info("https://www.youtube.com/channel/UC123")
    for _ in range(10):
        r.tick()
    assert fetch.state is JobState.FAILED and fetch.error.kind is ErrorKind.PLAYLIST


def test_max_downloads_exit_101_with_rfpath_is_success(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_rc = 101
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY and job.output.is_file()


def test_exit_101_without_rfpath_fails(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_rc = 101
    r.fakes.emit_rfpath = False
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.FAILED


def test_other_nonzero_exit_with_rfpath_still_fails(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_rc = 1
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.FAILED


def test_missing_tool_maps_to_tools_missing(tmp_path):
    r = runner(tmp_path)
    r.fakes.missing = {"download"}
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.TOOLS_MISSING
    assert not partial_files(tmp_path)


def test_invalid_section_fails_generic(tmp_path):
    r = runner(tmp_path)
    job = r.add(replace(video_spec, section=(20.0, 10.0)), info_for())
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.GENERIC
    assert r.fakes.of("download") == []


def test_unexpected_exception_never_escapes_tick(tmp_path):
    def boom(args, cwd=None):
        raise RuntimeError("factory exploded")

    tools = make_tools(tmp_path)
    r = JobRunner(tools, tmp_path, DownloadIndex.load(tmp_path / "i.json"), "{id}",
                  process_factory=boom)
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.GENERIC


def test_cancel_marks_cancelled_and_cleans_partials(tmp_path):
    r = runner(tmp_path)
    first = r.add(video_spec, info_for(id="aaa"))
    second = r.add(video_spec, info_for(id="bbb"))
    advance_until(r, first, JobState.DOWNLOADING)
    assert partial_files(tmp_path)  # the fake wrote the media file into its partial dir
    r.cancel_current()
    assert first.state is JobState.CANCELLED
    assert r.fakes.of("download")[0].cancelled
    assert not partial_files(tmp_path)
    assert second.state is JobState.QUEUED
    run_until_settled(r)
    assert second.state is JobState.IMPORT_READY and first.state is JobState.CANCELLED


def test_retry_requeues_failed_job(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_fail = "ERROR: Private video"
    job = r.add(video_spec)
    run_until_settled(r)
    assert job.state is JobState.FAILED
    r.fakes.download_fail = None
    r.retry(job)
    assert job.state is JobState.QUEUED and job.error is None and job.fraction == 0.0
    assert job.info is not None
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY
    assert len(r.fakes.of("info")) == 1  # info kept across retry


def test_cancel_fetch_stops_only_the_info_fetch(tmp_path):
    r = runner(tmp_path)
    download = r.add(video_spec, info_for())
    advance_until(r, download, JobState.DOWNLOADING)
    fetch = r.fetch_info(URL)
    r.tick()
    assert fetch.state is JobState.FETCHING
    r.cancel_fetch()
    assert fetch.state is JobState.CANCELLED and r.fakes.of("info")[-1].cancelled
    assert download.state is JobState.DOWNLOADING
    r.cancel_fetch()  # nothing to cancel: no-op
    run_until_settled(r)
    assert download.state is JobState.IMPORT_READY and fetch.state is JobState.CANCELLED


def test_retry_ignores_jobs_that_did_not_fail(tmp_path):
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    r.retry(job)
    assert job.state is JobState.IMPORT_READY


def test_insufficient_space_fails_before_download(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "has_free_space", lambda d, n: False)
    r = runner(tmp_path)
    job = r.add(best_spec)
    run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.DISK_FULL
    assert len(r.fakes.of("download")) == 0


def test_disk_check_uses_section_length_and_skips_other_presets(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "has_free_space", lambda d, n: calls.append((d, n)) or True)
    r = runner(tmp_path)
    r.add(replace(best_spec, section=(10.0, 20.0)), info_for())
    r.add(video_spec, info_for(id="other"))
    run_until_settled(r)
    assert calls == [(tmp_path, estimate_for_quality("dnxhr", 1080, 10.0))]


def test_disk_check_uses_the_highest_height_the_video_offers(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "has_free_space", lambda d, n: calls.append(n) or True)
    r = runner(tmp_path)
    info = info_for()  # offers up to 1080p
    assert max(info.qualities) == 1080
    r.add(replace(best_spec, quality=2160), info)
    run_until_settled(r)
    assert calls == [estimate_for_quality("dnxhr", 1080, info.duration)]


def test_has_free_space(tmp_path):
    target = tmp_path / "new" / "dir"
    assert has_free_space(target, 1) and target.is_dir()
    assert not has_free_space(target, 10**18)


def test_shutdown_kills_running_process_and_cleans_partials(tmp_path):
    r = runner(tmp_path)
    job = r.add(video_spec)
    queued = r.add(video_spec, info_for(id="later"))
    advance_until(r, job, JobState.DOWNLOADING)
    fetch = r.fetch_info(URL)
    r.tick()
    assert fetch.state is JobState.FETCHING
    r.shutdown()
    fake_process = r.fakes.of("download")[0]
    assert fake_process.cancelled and not any((tmp_path / ".partial").rglob("*"))
    assert job.state is queued.state is fetch.state is JobState.CANCELLED
    assert r.fakes.of("info")[-1].cancelled


def test_shutdown_keeps_fresh_foreign_partials_and_removes_stale_ones(tmp_path):
    foreign = tmp_path / ".partial" / "other-instance"
    stale = tmp_path / ".partial" / "crashed-long-ago"
    for d in (foreign, stale):
        d.mkdir(parents=True)
        (d / "media.mp4.part").write_bytes(b"x")
    old = time.time() - 25 * 3600
    os.utime(stale, (old, old))
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    advance_until(r, job, JobState.DOWNLOADING)
    (own,) = {p.parent for p in partial_files(tmp_path) if p.is_file()} - {foreign, stale}
    r.shutdown()
    assert not own.exists() and not stale.exists()
    assert (foreign / "media.mp4.part").is_file()


def test_failed_partial_removal_is_logged(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(jobs.shutil, "rmtree", lambda path, ignore_errors=False: None)
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    advance_until(r, job, JobState.DOWNLOADING)
    with caplog.at_level(logging.WARNING, logger="ytdlp_for_resolve"):
        r.cancel_current()
    assert job.state is JobState.CANCELLED
    assert "Could not remove" in caplog.text


def test_exit_reported_before_output_is_read_still_succeeds(tmp_path):
    r = runner(tmp_path)
    r.fakes.eager_exit = True
    job = r.add(video_spec)  # needs the end of the -J JSON and the RFPATH line
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY and job.info is not None
    assert job.output.name == "Sample Clip [dQw4w9WgXcQ].mp4"


def test_ffmpeg_failure_fails_job_and_cleans_partials(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_ext = "mkv"
    r.fakes.convert_fail = "Error while decoding stream #0:0: Invalid data found"
    job = r.add(video_spec, info_for())
    states = {state for _, state, _, _ in run_until_settled(r)}
    assert JobState.CONVERTING in states
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.GENERIC
    assert not partial_files(tmp_path)


def test_cancel_during_conversion(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_ext = "mkv"
    job = r.add(video_spec, info_for())
    advance_until(r, job, JobState.CONVERTING)
    assert partial_files(tmp_path)
    r.cancel_current()
    assert job.state is JobState.CANCELLED and r.fakes.of("convert")[0].cancelled
    assert not partial_files(tmp_path)


def test_notes_from_adjust_spec_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "has_free_space", lambda d, n: True)
    r = runner(tmp_path)
    r.fakes.download_ext = "mkv"
    job = r.add(replace(video_spec, quality=2160))
    run_until_settled(r)
    assert NOTE_NO_H264 in job.notes
    assert job.spec.preset is Preset.BEST
    assert job.state is JobState.IMPORT_READY and job.output.suffix == ".mov"
    assert "dnxhd" in r.fakes.of("convert")[0].args


def test_mark_imported_sets_done(tmp_path):
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    r.mark_imported(job)
    assert job.state is JobState.QUEUED  # no-op unless IMPORT_READY
    run_until_settled(r)
    r.mark_imported(job)
    assert job.state is JobState.DONE


def test_output_name_collision_gets_suffix(tmp_path):
    (tmp_path / "Sample Clip [dQw4w9WgXcQ].mp4").write_bytes(b"someone else's")
    r = runner(tmp_path)
    job = r.add(video_spec, info_for())
    run_until_settled(r)
    assert job.output.name == "Sample Clip [dQw4w9WgXcQ] (2).mp4"


# --- fetch slot -------------------------------------------------------------


def test_fetch_info_sets_info_and_is_not_queued(tmp_path):
    r = runner(tmp_path)
    fetch = r.fetch_info(URL)
    assert fetch.state is JobState.QUEUED and fetch not in r.jobs
    changed = []
    for _ in range(10):
        changed += r.tick()
    assert fetch.state is JobState.DONE and fetch.info.title == "Sample Clip"
    assert fetch in changed and fetch not in r.jobs
    assert r.fakes.of("download") == []


def test_fetch_info_runs_while_download_in_progress(tmp_path):
    r = runner(tmp_path)
    r.fakes.download_progress = [f"RFPROG {i} 100 NA 1" for i in range(100)]
    job = r.add(video_spec, info_for())
    advance_until(r, job, JobState.DOWNLOADING)
    fetch = r.fetch_info(URL)
    for _ in range(10):
        r.tick()
    assert fetch.state is JobState.DONE and fetch.info is not None
    assert job.state is JobState.DOWNLOADING
    run_until_settled(r)
    assert job.state is JobState.IMPORT_READY


def test_fetch_info_replaces_pending_fetch(tmp_path):
    r = runner(tmp_path)
    old = r.fetch_info(URL)
    r.tick()
    new = r.fetch_info(URL)
    assert old.state is JobState.CANCELLED and r.fakes.of("info")[0].cancelled
    for _ in range(10):
        r.tick()
    assert new.state is JobState.DONE


def test_fetch_info_failures(tmp_path):
    r = runner(tmp_path)
    r.fakes.info = json.loads((FIXTURES / "ytdlp_live.json").read_text(encoding="utf-8"))
    live = r.fetch_info(URL)
    for _ in range(10):
        r.tick()
    assert live.state is JobState.FAILED and live.error.kind is ErrorKind.LIVE
    r.fakes.missing = {"info"}
    missing = r.fetch_info(URL)
    r.tick()
    assert missing.state is JobState.FAILED and missing.error.kind is ErrorKind.TOOLS_MISSING


# --- cache key and index ----------------------------------------------------


def test_cache_key_format():
    info = info_for()
    assert cache_key(video_spec, info) == "youtube:dQw4w9WgXcQ:video:1080:-:-:-"
    spec = replace(video_spec, preset=Preset.AUDIO, audio_format="mp3", section=(10.0, 20.5))
    assert cache_key(spec, info) == "youtube:dQw4w9WgXcQ:audio:-:mp3:10-20.5:-"
    spec = replace(best_spec, section=(0.0, 1234567.125))
    assert cache_key(spec, info) == "youtube:dQw4w9WgXcQ:best:1080:-:0-1234567.125:dnxhr"


def test_cache_key_ignores_settings_the_preset_does_not_use():
    info = info_for()
    audio = replace(video_spec, preset=Preset.AUDIO)
    assert cache_key(audio, info) == cache_key(replace(audio, quality=720), info)
    assert cache_key(audio, info) != cache_key(replace(audio, audio_format="mp3"), info)
    for spec in (video_spec, best_spec):
        assert cache_key(spec, info) == cache_key(replace(spec, audio_format="mp3"), info)
        assert cache_key(spec, info) != cache_key(replace(spec, quality=720), info)


def test_cache_key_distinguishes_best_codec():
    info = info_for()
    prores = cache_key(replace(best_spec, best_codec="prores"), info)
    dnxhr = cache_key(replace(best_spec, best_codec="dnxhr"), info)
    assert prores != dnxhr and prores.endswith(":prores")
    # best_codec only matters for the Best preset
    assert cache_key(replace(video_spec, best_codec="prores"), info) == cache_key(video_spec, info)


def test_index_roundtrip_and_lookup(tmp_path):
    path = tmp_path / "data" / "downloads.json"
    media = tmp_path / "a.mp4"
    media.write_bytes(b"x")
    index = DownloadIndex.load(path)
    assert index.lookup("k") is None
    index.record("k", media)
    index.record("gone", tmp_path / "missing.mp4")
    index.save()
    assert [p.name for p in path.parent.iterdir()] == ["downloads.json"]  # no tmp left
    loaded = DownloadIndex.load(path)
    assert loaded.lookup("k") == media
    assert loaded.lookup("gone") is None


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '{"k": 5}', "\xff\xfe"])
def test_index_tolerates_corrupt_file(tmp_path, content):
    path = tmp_path / "downloads.json"
    path.write_text(content, encoding="latin-1")
    assert DownloadIndex.load(path).lookup("k") is None


def test_cancel_pending_cancels_only_queued_jobs(tmp_path):
    r = runner(tmp_path)
    running = r.add(video_spec)
    later = r.add(video_spec, info_for(id="later"))
    advance_until(r, running, JobState.DOWNLOADING)
    assert r.cancel_pending() == [later]
    assert later.state is JobState.CANCELLED and running.state is JobState.DOWNLOADING
    assert r.cancel_pending() == []
    run_until_settled(r)
    assert later.state is JobState.CANCELLED  # never started
    assert len(r.fakes.of("download")) == 1
