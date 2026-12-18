from __future__ import annotations

from rf_engine.jobs import Job, JobState
from rf_engine.media import VideoInfo
from rf_engine.presets import JobSpec, Preset
from rf_ui.view_model import (
    TIME_RANGE_DISABLED_TOOLTIP,
    ProgressSmoother,
    default_quality,
    info_line,
    parse_urls,
    quality_options,
    size_hint,
    status_line,
    time_range_enabled,
)

S = JobState


def info(uploader=None, duration=None, heights=(), has_video=True):
    return VideoInfo("id", "youtube", "T", uploader, None, duration, "https://x", None,
                     list(heights), has_video)


def job(state=S.QUEUED, fraction=0.0, message=""):
    spec = JobSpec("https://x", Preset.VIDEO, 1080, "", None, "")
    return Job(spec, state=state, fraction=fraction, message=message)


def test_parse_urls():
    assert parse_urls("https://a  https://b\nnot-a-url https://a") == ["https://a", "https://b"]


def test_parse_urls_http_and_case():
    assert parse_urls("http://a HTTPS://b ftp://c") == ["http://a", "HTTPS://b"]


def test_quality_union():
    infos = [info(heights=[1080, 720]), info(heights=[2160, 720])]
    assert quality_options(infos) == [2160, 1080, 720]


def test_quality_empty_fallback():
    assert quality_options([]) == [1080, 720, 480, 360]
    assert quality_options([info(heights=[])]) == [1080, 720, 480, 360]


def test_default_quality():
    assert default_quality([2160, 1440, 720], 1080) == 720
    assert default_quality([480, 360], 1080) == 480


def test_time_range_single_link_only():
    assert time_range_enabled(1) and not time_range_enabled(2) and not time_range_enabled(0)
    assert TIME_RANGE_DISABLED_TOOLTIP == "Time range works with one link at a time."


def test_status_line_downloading():
    assert status_line([job(S.DOWNLOADING, 0.64), job(S.QUEUED)]) == "Downloading 1 of 2 · 64%"


def test_status_line_converting():
    assert status_line([job(S.DONE), job(S.CONVERTING, 0.3)]) == "Converting 2 of 2 · 30%"


def test_status_line_fetching():
    assert status_line([job(S.FETCHING, 0.0)]) == "Fetching 1 of 1 · 0%"


def test_status_line_waiting():
    assert status_line([job(S.DONE), job(S.QUEUED), job(S.QUEUED)]) == "Waiting · 2 queued"


def test_status_line_idle():
    assert status_line([]) == "Ready"


def test_status_line_all_done():
    assert status_line([job(S.DONE), job(S.FAILED)]) == "Finished · 1 done, 1 failed"


def test_status_line_cancelled_and_import_ready():
    jobs = [job(S.IMPORT_READY), job(S.DONE), job(S.CANCELLED)]
    assert status_line(jobs) == "Finished · 2 done, 0 failed, 1 cancelled"


def test_size_hint_best_only():
    hint = size_hint(Preset.BEST, "prores", info(duration=600), 1080)
    assert hint == "About 11.0 GB after conversion"
    assert size_hint(Preset.VIDEO, "prores", info(duration=600), 1080) is None


def test_size_hint_needs_info_and_duration():
    assert size_hint(Preset.BEST, "prores", None, 1080) is None
    assert size_hint(Preset.BEST, "prores", info(duration=None), 1080) is None


def test_info_line():
    line = info_line(info(uploader="Chan", duration=754, heights=[2160]))
    assert line == "Chan · 12:34 · up to 2160p"


def test_info_line_hours_and_omissions():
    assert info_line(info(duration=3661, heights=[720])) == "1:01:01 · up to 720p"
    assert info_line(info(uploader="A", has_video=False)) == "A · audio only"
    assert info_line(info()) == ""


def test_smoother_monotonic_within_phase():
    sm, j = ProgressSmoother(), job(S.DOWNLOADING, 0.2, "Downloading")
    out = [sm.display(j)]
    for f in (0.9, 0.1):
        j.fraction = f
        out.append(sm.display(j))
    assert out == [0.2, 0.9, 0.9]
    j.state, j.message, j.fraction = S.CONVERTING, "Converting", 0.1
    assert sm.display(j) == 0.1


def test_smoother_tracks_jobs_independently():
    sm = ProgressSmoother()
    a, b = job(S.DOWNLOADING, 0.8, "Downloading"), job(S.DOWNLOADING, 0.1, "Downloading")
    assert sm.display(a) == 0.8 and sm.display(b) == 0.1
