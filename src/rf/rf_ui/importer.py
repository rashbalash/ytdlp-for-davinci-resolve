"""Bring a finished download into Resolve: import, source metadata, optional playhead placement.

Call only on the UI thread (from the window's timer).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from rf_engine.jobs import Job
from rf_engine.presets import Preset
from rf_resolve.bins import import_file, resolve_target_bin
from rf_resolve.metadata import apply_metadata, source_metadata
from rf_resolve.timeline import PLACE_FAILED, place_at_playhead

log = logging.getLogger("ytdlp_for_resolve")

NO_OUTPUT = "Resolve couldn't import the download: the finished file is missing."
NO_PROJECT = "No project is open — {name} is saved in {folder}."
IMPORT_FAILED = "Resolve couldn't import {name} — it's saved in {folder}."
METADATA_FAILED = "Couldn't write the source details onto the clip."
BIN_SEPARATOR = " › "
# A file with one of these suffixes has no picture: it goes on audio tracks only.
AUDIO_SUFFIXES = frozenset({".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"})


@dataclass
class ImportResult:
    imported: bool
    messages: list[str] = field(default_factory=list)
    bin_path: tuple[str, ...] | None = None


def _duration(job: Job) -> float | None:
    if job.spec.section is not None:
        return job.spec.section[1] - job.spec.section[0]
    return job.info.duration if job.info else None


def import_job(
    project, job: Job, bin_path: Sequence[str] | None, add_to_timeline: bool, today: date
) -> ImportResult:
    """Never raises; messages hold notes, notices and problems for the user."""
    messages = list(job.notes)
    if job.output is None:
        return ImportResult(False, messages + [NO_OUTPUT])
    where = {"name": job.output.name, "folder": str(job.output.parent)}
    if project is None:
        return ImportResult(False, messages + [NO_PROJECT.format(**where)])
    try:
        media_pool = project.GetMediaPool()
        target, notice = resolve_target_bin(media_pool, bin_path)
        if notice:
            messages.append(notice)
        item = import_file(media_pool, target.folder, job.output)
    except Exception:
        log.exception("Importing %s failed", job.output)
        item, target = None, None
    if not item:
        return ImportResult(False, messages + [IMPORT_FAILED.format(**where)])
    if job.info is not None and not apply_metadata(item, source_metadata(job.info, today)):
        messages.append(METADATA_FAILED)
    if add_to_timeline:
        duration = _duration(job)
        if not duration:
            messages.append(PLACE_FAILED)
        else:
            audio_only = (job.spec.preset is Preset.AUDIO
                          or job.output.suffix.lower() in AUDIO_SUFFIXES)
            problem = place_at_playhead(project, media_pool, item, duration, audio_only)
            if problem:
                messages.append(problem)
    return ImportResult(True, messages, target.path)
