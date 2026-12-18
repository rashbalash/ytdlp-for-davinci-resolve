"""Remove the installed add-on (and optionally its tools and settings)."""

from __future__ import annotations

import shutil
from pathlib import Path

from rf_engine import config

ENTRY_SCRIPT = f"{config.APP_NAME}.py"


def uninstall(remove_data: bool) -> list[Path]:
    """Remove the Utility entry script and the app folder; with remove_data all app data.

    Missing paths are skipped. Returns the paths that were removed.
    """
    targets = [config.scripts_utility_dir() / ENTRY_SCRIPT, config.app_lib_dir()]
    if remove_data:
        targets.append(config.app_data_dir())
    removed: list[Path] = []
    for path in targets:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
        else:
            continue
        removed.append(path)
    return removed
