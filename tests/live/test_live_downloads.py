"""Opt-in end-to-end downloads with the real tools. These download real media.

Run with ``RF_LIVE=1 pytest tests/live -v``. Optional environment:
- ``RF_LIVE_URL``: video to download (default: Big Buck Bunny on the Blender channel, CC BY).
- ``RF_LIVE_TOOLS_DIR``: reuse tools already installed there instead of downloading them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rf_engine.config import ToolPaths, default_best_codec, platform_key
from rf_engine.convert import ffprobe_args
from rf_engine.jobs import DownloadIndex, Job, JobRunner, JobState
from rf_engine.media import MediaProbe, parse_ffprobe
from rf_engine.presets import JobSpec, Preset
from rf_engine.tools import check_tools, install_tool, load_manifest, tool_paths

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RF_LIVE") != "1", reason="live download tests; set RF_LIVE=1 to run"
    ),
]

URL = os.environ.get("RF_LIVE_URL", "https://www.youtube.com/watch?v=aqz-KE-bpKQ")
TIMEOUT_S = 1800
SETTLED = {JobState.IMPORT_READY, JobState.DONE, JobState.FAILED, JobState.CANCELLED}
BEST_VCODEC = {"prores": "prores", "dnxhr": "dnxhd"}  # our codec name -> ffprobe codec_name
# Best quality at 1080p is ~150 Mbit/s, so it runs on a 20-second range to bound disk use.
BEST_SECTION = (60.0, 80.0)


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> ToolPaths:
    configured = os.environ.get("RF_LIVE_TOOLS_DIR")
    tools_dir = Path(configured) if configured else tmp_path_factory.mktemp("bin")
    paths = tool_paths(tools_dir)
    if not all(check_tools(paths).values()):
        for spec in load_manifest(platform_key()):
            install_tool(spec, tools_dir, on_progress=lambda fraction: None)
    return paths


def run_job(tools: ToolPaths, tmp_path: Path, spec: JobSpec) -> Job:
    index = DownloadIndex.load(tmp_path / "downloads.json")
    runner = JobRunner(tools, tmp_path / "out", index, "{title} [{id}]")
    job = runner.add(spec)
    deadline = time.monotonic() + TIMEOUT_S
    try:
        while job.state not in SETTLED:
            if time.monotonic() > deadline:
                pytest.fail(f"job still {job.state} after {TIMEOUT_S} s")
            runner.tick()
            time.sleep(0.2)
    finally:
        runner.shutdown()
    assert job.state is JobState.IMPORT_READY, job.error
    assert job.output is not None and job.output.is_file()
    return job


def probe(tools: ToolPaths, path: Path) -> MediaProbe:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    result = subprocess.run(
        ffprobe_args(path, tools), capture_output=True, check=True, creationflags=flags
    )
    return parse_ffprobe(json.loads(result.stdout))


def spec(preset: Preset, quality: int = 1080, audio: str = "wav", section=None) -> JobSpec:
    return JobSpec(URL, preset, quality, audio, section, default_best_codec())


def test_video_720p(tools, tmp_path):
    job = run_job(tools, tmp_path, spec(Preset.VIDEO, 720))
    p = probe(tools, job.output)
    assert job.output.suffix == ".mp4"
    assert (p.vcodec, p.acodec) == ("h264", "aac") and p.height <= 720
    assert p.is_cfr and p.sample_rate == 48000


def test_best_1080p(tools, tmp_path):
    job = run_job(tools, tmp_path, spec(Preset.BEST, 1080, section=BEST_SECTION))
    p = probe(tools, job.output)
    assert job.output.suffix == ".mov"
    assert p.vcodec == BEST_VCODEC[default_best_codec()] and p.acodec == "pcm_s24le"
    assert p.height <= 1080 and p.is_cfr and p.sample_rate == 48000


@pytest.mark.parametrize(
    ("audio", "suffix", "acodec"), [("wav", ".wav", "pcm_s24le"), ("mp3", ".mp3", "mp3")]
)
def test_audio(tools, tmp_path, audio, suffix, acodec):
    job = run_job(tools, tmp_path, spec(Preset.AUDIO, audio=audio))
    p = probe(tools, job.output)
    assert job.output.suffix == suffix
    assert p.vcodec is None and p.acodec == acodec and p.sample_rate == 48000


def test_ten_second_range(tools, tmp_path):
    job = run_job(tools, tmp_path, spec(Preset.VIDEO, 720, section=(30.0, 40.0)))
    p = probe(tools, job.output)
    assert job.output.suffix == ".mp4" and p.vcodec == "h264"
    assert p.is_cfr and p.sample_rate == 48000
    assert p.duration is not None and abs(p.duration - 10.0) < 1.5
