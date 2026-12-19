"""The "Import to bin" picker: current project's Media Pool tree, selection and New Bin.

UI thread only. Methods return a message for the user (or None) instead of showing it.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from rf_resolve.bins import BinNode, bin_tree, create_bin, find_bin, resolve_target_bin

log = logging.getLogger("ytdlp_for_resolve")

STATUS_BIN_NAME = "Type a name for the new bin."
STATUS_NO_PROJECT = "Open a project first."
CREATE_FAILED = "Couldn't create the bin: {error}"


def current_project(resolve):
    try:
        return resolve.GetProjectManager().GetCurrentProject()
    except Exception:  # noqa: BLE001 - treated as "no project"
        log.exception("Couldn't get the current project")
        return None


def current_media_pool(resolve):
    project = current_project(resolve)
    return project.GetMediaPool() if project else None


def read_bins(resolve, saved: Sequence[str] | None) -> tuple[BinNode | None, BinNode | None,
                                                             str | None]:
    """(tree, selected bin, notice); (None, None, None) without a project or on errors."""
    try:
        media_pool = current_media_pool(resolve)
        if media_pool is None:
            return None, None, None
        tree = bin_tree(media_pool)
        selected, notice = resolve_target_bin(media_pool, saved)
    except Exception:  # noqa: BLE001
        log.exception("Reading the Media Pool failed")
        return None, None, None
    return tree, selected, notice


def add_bin(resolve, saved: Sequence[str] | None,
            name: str) -> tuple[tuple[str, ...] | None, str | None]:
    """Create name under the saved bin (or the current one): (new path, problem)."""
    name = name.strip()
    if not name:
        return None, STATUS_BIN_NAME
    media_pool = current_media_pool(resolve)
    if media_pool is None:
        return None, STATUS_NO_PROJECT
    try:
        parent = find_bin(bin_tree(media_pool), saved) if saved else None
        if parent is None:
            parent, _ = resolve_target_bin(media_pool, None)
        return create_bin(media_pool, parent, name).path, None
    except Exception as exc:  # noqa: BLE001
        log.exception("Creating bin %r failed", name)
        return None, CREATE_FAILED.format(error=exc)
