"""Remove the installed add-on (and optionally its tools and settings)."""

from __future__ import annotations

import shutil
from pathlib import Path

from rf_engine import config

ENTRY_SCRIPT = f"{config.APP_NAME}.py"


class UninstallError(OSError):
    """Removal failed partway; ``removed`` lists what was removed before ``error``."""

    def __init__(self, path: Path, removed: list[Path], error: OSError) -> None:
        super().__init__(f"Could not remove {path}: {error}")
        self.path = path
        self.removed = removed
        self.error = error


def uninstall(remove_data: bool) -> list[Path]:
    """Remove the Utility entry script and the app folder; with remove_data all app data.

    Missing paths are skipped. Returns the paths that were removed; raises UninstallError
    (carrying the paths removed so far) if a removal fails.
    """
    targets = [config.scripts_utility_dir() / ENTRY_SCRIPT, config.app_lib_dir()]
    if remove_data:
        targets.append(config.app_data_dir())
    removed: list[Path] = []
    for path in targets:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.exists() or path.is_symlink():
                path.unlink()
            else:
                continue
        except OSError as exc:
            raise UninstallError(path, list(removed), exc) from exc
        removed.append(path)
    return removed
