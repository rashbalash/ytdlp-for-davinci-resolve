from __future__ import annotations

import io
import logging
import threading
from pathlib import Path

import pytest

from rf_engine.config import ToolPaths
from rf_engine.tools import ToolInstallError, ToolSpec
from rf_ui import background, diagnostics
from rf_ui.background import Background, fetch_thumbnail, install_tools, run_tool

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
WEBP = b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 20


def spec(name):
    return ToolSpec(name, "1", f"https://x/{name}", "0" * 64, None, "none", name, name)


# --- Background -------------------------------------------------------------------------


def test_background_results_arrive_only_on_drain():
    bg = Background(spawn=lambda fn: fn())
    got = []
    bg.run(lambda: 42, got.append)
    assert got == []
    bg.drain()
    assert got == [42]


def test_background_errors_go_to_on_error_and_bad_callbacks_do_not_stop_drain():
    bg = Background(spawn=lambda fn: fn())
    errors, got = [], []
    bg.run(lambda: 1 / 0, got.append, errors.append)
    bg.post(lambda: 1 / 0)
    bg.post(got.append, "after")
    bg.drain()
    assert isinstance(errors[0], ZeroDivisionError) and got == ["after"]


def test_background_is_busy_only_while_a_task_runs():
    bg = Background()
    release, finished = threading.Event(), threading.Event()
    bg.run(lambda: release.wait(5), lambda r: finished.set())
    assert bg.busy
    release.set()
    for _ in range(500):
        if not bg.busy:
            break
        threading.Event().wait(0.01)
    assert not bg.busy
    bg.drain()
    assert finished.is_set()


def test_background_not_busy_after_a_failed_task():
    bg = Background(spawn=lambda fn: fn())
    bg.run(lambda: 1 / 0, lambda r: None, lambda e: None)
    assert not bg.busy


def test_background_runs_in_a_daemon_thread():
    bg = Background()
    done = threading.Event()
    seen = []
    bg.run(lambda: (seen.append(threading.current_thread().daemon), done.set()), lambda r: None)
    assert done.wait(5) and seen == [True]


# --- tool set-up ------------------------------------------------------------------------


def test_install_tools_reports_collects_errors_and_always_cleans(tmp_path):
    reports, cleaned = [], []

    def install(s, tools_dir, on_progress):
        on_progress(0.5)
        if s.name == "ffmpeg":
            raise ToolInstallError("checksum failed")

    errors = install_tools([spec("yt-dlp"), spec("ffmpeg")], tmp_path, install, cleaned.append,
                           lambda label, f: reports.append((label, f)), threading.Event())
    assert errors == ["checksum failed"]
    assert cleaned == [tmp_path]
    assert ("Setting up · downloading yt-dlp (1 of 2)", 0.5) in reports
    assert ("Setting up · downloading ffmpeg (2 of 2)", 0.0) in reports


def test_install_tools_stops_when_asked(tmp_path):
    stop = threading.Event()
    stop.set()
    installed = []
    install_tools([spec("deno")], tmp_path, lambda *a: installed.append(a), lambda d: None,
                  lambda *a: None, stop)
    assert installed == []


# --- run_tool ---------------------------------------------------------------------------


class ScriptedProcess:
    def __init__(self, polls, missing=False):
        self.polls = list(polls)
        self.missing = missing
        self.cancelled = False

    def start(self):
        if self.missing:
            raise FileNotFoundError("nope")

    def read_lines(self):
        return []

    def poll(self):
        return self.polls.pop(0) if self.polls else None

    def cancel(self):
        self.cancelled = True

    def output_tail(self, n=200):
        return "Updated yt-dlp to stable@2026.12.10"


def test_run_tool_waits_for_exit():
    proc = ScriptedProcess([None, None, 0])
    rc, out = run_tool(["yt-dlp"], factory=lambda a, c: proc, sleep=lambda s: None)
    assert (rc, out) == (0, "Updated yt-dlp to stable@2026.12.10")


def test_run_tool_times_out_and_cancels():
    proc = ScriptedProcess([])
    clock = iter([0.0, 1.0, 400.0])
    rc, out = run_tool(["C:/t/yt-dlp.exe"], timeout=300, factory=lambda a, c: proc,
                       sleep=lambda s: None, clock=lambda: next(clock))
    assert rc == 1 and "timed out" in out and proc.cancelled


def test_run_tool_missing_binary():
    rc, out = run_tool(["yt-dlp"], factory=lambda a, c: ScriptedProcess([], missing=True))
    assert rc == 1 and "nope" in out


def test_update_ytdlp_runs_uncontained_so_its_self_update_can_finish(monkeypatch):
    made = []

    def fake_run_tool(args, factory=None, **kwargs):
        made.append(factory(args, None))
        return 0, "ok"

    monkeypatch.setattr(background, "run_tool", fake_run_tool)
    paths = ToolPaths(Path("y"), Path("f"), Path("p"), Path("d"))
    assert background.update_ytdlp(paths, "stable") == (0, "ok")
    assert made[0]._contain_tree is False


# --- thumbnails -------------------------------------------------------------------------


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_thumbnail_png_saved_as_is(tmp_path):
    path = fetch_thumbnail("https://i.ytimg.com/t.png", tmp_path, Path("ffmpeg"),
                           fetch=lambda req, timeout: Response(PNG))
    assert path.suffix == ".png" and path.read_bytes() == PNG


def test_thumbnail_webp_converted_with_ffmpeg(tmp_path):
    calls = []

    def run(args):
        calls.append(args)
        Path(args[-1]).write_bytes(PNG)
        return 0

    path = fetch_thumbnail("https://i.ytimg.com/t.webp", tmp_path, Path("ffmpeg"),
                           fetch=lambda req, timeout: Response(WEBP), run=run)
    assert path.suffix == ".png" and calls[0][0] == "ffmpeg" and isinstance(calls[0], list)
    assert not list(tmp_path.glob("*.src"))


def test_thumbnail_failures_return_none(tmp_path):
    def boom(req, timeout):
        raise OSError("offline")

    assert fetch_thumbnail("https://x/t.jpg", tmp_path, Path("ffmpeg"), fetch=boom) is None
    assert fetch_thumbnail("file:///etc/passwd", tmp_path, Path("ffmpeg")) is None
    assert fetch_thumbnail("https://x/t.webp", tmp_path, Path("ffmpeg"),
                           fetch=lambda r, timeout: Response(WEBP), run=lambda a: 1) is None
    big = b"\xff\xd8\xff" + b"\0" * background.THUMB_MAX_BYTES
    assert fetch_thumbnail("https://x/t.jpg", tmp_path, Path("ffmpeg"),
                           fetch=lambda r, timeout: Response(big)) is None


# --- diagnostics ------------------------------------------------------------------------


def test_logging_rotates_and_tears_down(tmp_path):
    handler = diagnostics.setup_logging(tmp_path / "logs")
    try:
        assert handler.maxBytes == 1_000_000 and handler.backupCount == 3
        logging.getLogger("ytdlp_for_resolve").warning("hello log")
        text = (tmp_path / "logs" / "ytdlp-for-resolve.log").read_text(encoding="utf-8")
        assert "hello log" in text
        again = diagnostics.setup_logging(tmp_path / "logs")  # second window: no duplicates
        assert handler not in logging.getLogger("ytdlp_for_resolve").handlers
        handler = again
    finally:
        diagnostics.teardown_logging(handler)
    assert handler not in logging.getLogger("ytdlp_for_resolve").handlers
    (tmp_path / "logs" / "ytdlp-for-resolve.log").unlink()  # closed, so deletable on Windows


def test_log_tail(tmp_path):
    log = tmp_path / "a.log"
    log.write_text("".join(f"{i}\n" for i in range(10)), encoding="utf-8")
    assert diagnostics.log_tail(log, 3) == "7\n8\n9"
    assert diagnostics.log_tail(tmp_path / "missing.log") == "(no log yet)"


def test_tool_versions(tmp_path):
    (tmp_path / "yt-dlp").write_text("x")
    (tmp_path / "ffmpeg").write_text("x")
    paths = ToolPaths(tmp_path / "yt-dlp", tmp_path / "ffmpeg", tmp_path / "ffprobe",
                      tmp_path / "deno")
    calls = []
    versions = diagnostics.tool_versions(paths, capture=lambda a: calls.append(a) or "v1")
    assert versions == {"yt-dlp": "v1", "ffmpeg": "v1", "ffprobe": "missing", "deno": "missing"}
    assert calls[1][1] == "-version"


def test_build_report():
    text = diagnostics.build_report("0.1.0", "Studio 21", {"yt-dlp": "2026.1"}, "tail")
    assert text.startswith("YT-DLP Downloader 0.1.0\nResolve: Studio 21\nyt-dlp: 2026.1\nOS: ")
    assert text.endswith("--- last 200 log lines ---\ntail\n")


def test_open_folder_on_mac_waits_for_open(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(diagnostics.sys, "platform", "darwin")
    monkeypatch.setattr(diagnostics.subprocess, "run", lambda args, **kw: calls.append((args, kw)))
    monkeypatch.setattr(diagnostics.subprocess, "Popen", lambda *a, **k: pytest.fail("Popen"))
    diagnostics.open_folder(tmp_path / "logs")
    assert calls[0][0] == ["open", str(tmp_path / "logs")] and calls[0][1]["timeout"] == 10
    assert (tmp_path / "logs").is_dir()
