from __future__ import annotations

from pathlib import Path

import pytest

from rf_engine.progress import Progress, parse_ffmpeg_line, parse_ytdlp_line, parse_ytdlp_path


def test_ytdlp_progress():
    assert parse_ytdlp_line("RFPROG 500 1000 NA 12") == Progress("download", 0.5, 12)


def test_ytdlp_progress_uses_estimate():
    assert parse_ytdlp_line("RFPROG 250 NA 1000 NA").fraction == 0.25


def test_ytdlp_other_line_ignored():
    assert parse_ytdlp_line("[youtube] abc: Downloading") is None


def test_ytdlp_float_fields_and_eta():
    p = parse_ytdlp_line("RFPROG 1048576.0 2097152.0 NA 7.0")
    assert p == Progress("download", 0.5, 7)


def test_ytdlp_no_totals_gives_none_fraction():
    assert parse_ytdlp_line("RFPROG 100 NA NA NA") == Progress("download", None, None)


def test_ytdlp_clamped():
    assert parse_ytdlp_line("RFPROG 2000 1000 NA NA").fraction == 1.0


@pytest.mark.parametrize(
    "line", ["RFPROG", "RFPROG 1 2 3", "RFPROG 1 2 3 4 5", "PROG 1 2 3 4", "", "RFPROGRESS 1 2 3 4"]
)
def test_ytdlp_malformed_returns_none(line):
    assert parse_ytdlp_line(line) is None


@pytest.mark.parametrize("line", ["RFPROG a b c d", "RFPROG NA NA NA NA"])
def test_ytdlp_unparseable_fields(line):
    assert parse_ytdlp_line(line) == Progress("download", None, None)


def test_ytdlp_zero_total_falls_back_to_estimate():
    assert parse_ytdlp_line("RFPROG 250 0 1000 NA").fraction == 0.25


def test_ytdlp_negative_eta_is_none():
    assert parse_ytdlp_line("RFPROG 500 1000 NA -5").eta_s is None


def test_ytdlp_path():
    assert parse_ytdlp_path("RFPATH C:\\x\\My clip.mp4") == Path("C:\\x\\My clip.mp4")


def test_ytdlp_path_strips_trailing_newline_only():
    assert parse_ytdlp_path("RFPATH /tmp/ég clip .mp4\r\n") == Path("/tmp/ég clip .mp4")


def test_ytdlp_path_other_or_empty():
    assert parse_ytdlp_path("RFPROG 1 2 3 4") is None
    assert parse_ytdlp_path("RFPATH ") is None
    assert parse_ytdlp_path("RFPATH") is None


def test_ffmpeg_progress():
    assert parse_ffmpeg_line("out_time_us=30000000", 60.0) == Progress("convert", 0.5, None)


def test_ffmpeg_progress_clamped():
    assert parse_ffmpeg_line("out_time_us=90000000", 60.0).fraction == 1.0


@pytest.mark.parametrize(
    "line,duration",
    [("out_time_us=N/A", 60.0), ("out_time_us=5", None), ("out_time_us=5", 0.0),
     ("out_time_us=5", -1.0), ("frame=10", 60.0), ("out_time_us=abc", 60.0)],
)
def test_ffmpeg_none_cases(line, duration):
    assert parse_ffmpeg_line(line, duration) is None
