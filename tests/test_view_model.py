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
    quality_label,
    quality_labels,
    quality_options,
    size_hint,
    status_line,
    time_range_enabled,
)

S = JobState


def info(uploader=None, duration=None, heights=(), has_video=True, widths=None, tiers=None):
    return VideoInfo("id", "youtube", "T", uploader, None, duration, "https://x", None,
                     list(heights), has_video, widths or {}, tiers or {})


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


def test_size_hint_video_above_1080_is_estimated_as_best():
    best = size_hint(Preset.BEST, "prores", info(duration=600, heights=(2160,)), 2160)
    assert best is not None
    assert size_hint(Preset.VIDEO, "prores", info(duration=600, heights=(2160,)), 2160) == best


def test_size_hint_none_for_audio_only_source():
    assert size_hint(Preset.BEST, "prores", info(duration=600, has_video=False), 1080) is None


def test_size_hint_needs_info_and_duration():
    assert size_hint(Preset.BEST, "prores", None, 1080) is None
    assert size_hint(Preset.BEST, "prores", info(duration=None), 1080) is None


def test_info_line():
    line = info_line(info(uploader="Chan", duration=754, heights=[2160]))
    assert line == "Chan · 12:34 · up to 4K"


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


def test_smoother_new_job_does_not_inherit_progress_of_a_collected_one():
    spec = JobSpec("https://x", Preset.VIDEO, 1080, "", None, "")
    sm = ProgressSmoother()
    reused = 0
    for _ in range(50):
        old = Job(spec, state=S.DOWNLOADING, fraction=0.9, message="Downloading")
        assert sm.display(old) == 0.9
        old_id = id(old)
        del old
        # CPython usually hands the freed memory (and so the id) to the next Job.
        new = Job(spec, state=S.DOWNLOADING, fraction=0.1, message="Downloading")
        reused += id(new) == old_id
        assert sm.display(new) == 0.1
    assert reused  # the scenario was actually exercised


def test_text_bar():
    from rf_ui.view_model import text_bar

    assert text_bar(0.0, 10) == "▒" * 10
    assert text_bar(0.64, 10) == "██████▒▒▒▒"
    assert text_bar(1.0, 4) == "████"
    assert text_bar(1.7, 4) == "████" and text_bar(-1, 4) == "▒▒▒▒"


def test_playlist_kind():
    from rf_ui.view_model import playlist_kind

    assert playlist_kind("https://www.youtube.com/watch?v=abc&list=PL1") == "video"
    assert playlist_kind("https://www.youtube.com/playlist?list=PL1") == "playlist"
    assert playlist_kind("https://www.youtube.com/watch?v=abc") is None
    assert playlist_kind("https://vimeo.com/12345") is None


def test_job_row():
    from rf_engine.errors import ErrorKind, UserError
    from rf_ui.view_model import job_row

    j = job(S.DOWNLOADING, 0.5, "Downloading")
    assert job_row(j, None, 0.5) == ("https://x", "Downloading 50%")
    j.info = info()
    assert job_row(j, None, 0.5)[0] == "T"
    j.state = S.QUEUED
    assert job_row(j, None, 0.0)[1] == "Queued"
    j.state = S.CONVERTING
    assert job_row(j, None, 0.25)[1] == "Converting 25%"
    j.state = S.IMPORT_READY
    assert job_row(j, None, 1.0)[1] == "Importing"
    j.state = S.DONE
    assert job_row(j, None, 1.0)[1] == "Done"
    assert job_row(j, "Imported to Master", 1.0)[1] == "Imported to Master"
    j.state, j.error = S.FAILED, UserError(ErrorKind.NETWORK, "No internet")
    assert job_row(j, None, 0.0)[1] == "No internet"
    j.state = S.CANCELLED
    assert job_row(j, None, 0.0)[1] == "Cancelled"


def test_about_text_has_version_licence_credits_and_disclaimer():
    from rf_engine import config
    from rf_ui.view_model import about_text

    text = about_text()
    assert text.startswith(f"{config.APP_NAME} {config.VERSION}\n")
    assert f"Copyright 2026 {config.AUTHOR}" in text and "Apache License 2.0" in text
    for credit in ("yt-dlp (Unlicense; executables GPLv3+)", "FFmpeg (LGPL/GPL by build)",
                   "Deno (MIT)"):
        assert credit in text
    assert (
        "Not affiliated with Blackmagic Design or YouTube. Only download content you own or "
        "have permission to use; respect copyright and the platform's terms."
    ) in text
    assert f"https://github.com/{config.GITHUB_REPO}" in text


def test_validate_pattern():
    from rf_ui.view_model import PATTERN_ERROR, validate_pattern

    for good in ("{title} [{id}]", "{uploader} - {title}", "{date} {title}", "clip", "{id}"):
        assert validate_pattern(good) is None, good
    for bad in ("", "  ", "{foo}", "{title", "id}", "{{title}}", "{Title}", "///", "..."):
        assert validate_pattern(bad) == PATTERN_ERROR, bad


def test_quality_labels_use_the_sites_name_and_the_real_frame_size():
    wide = info(heights=[1920, 960, 214],
                widths={1920: 3840, 960: 1920, 214: 426},
                tiers={1920: 2160, 960: 1080, 214: 240})
    assert quality_labels([1920, 960, 214], [wide]) == [
        "4K · 3840×1920", "1080p · 1920×960", "240p · 426×214"]


def test_quality_label_without_site_names_infers_the_tier():
    landscape = info(heights=[1080, 960], widths={1080: 1920, 960: 1920})
    assert quality_label(1080, [landscape]) == "1080p · 1920×1080"
    assert quality_label(960, [landscape]) == "1080p · 1920×960"  # 2:1, named by width
    vertical = info(heights=[1920], widths={1920: 1080})
    assert quality_label(1920, [vertical]) == "1080p · 1080×1920"  # named by the short side
    odd = info(heights=[700], widths={700: 1000})
    assert quality_label(700, [odd]) == "700p · 1000×700"


def test_quality_label_before_any_fetch_is_plain():
    assert quality_labels([1080, 720], []) == ["1080p", "720p"]
    assert quality_label(4320, [info(heights=[4320], tiers={4320: 4320})]) == "8K"


def test_info_line_names_wide_videos_by_tier():
    wide = info(heights=[1920], widths={1920: 3840}, tiers={1920: 2160})
    assert info_line(wide) == "up to 4K"
