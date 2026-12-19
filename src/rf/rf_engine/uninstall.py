"""Remove the installed add-on (and optionally its tools and settings).

A Windows-installer install is handed to Inno Setup's own uninstaller, so Windows' list of
installed apps is cleaned up too; other installs (macOS, manual zip) are removed here.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rf_engine import config

ENTRY_SCRIPT = f"{config.APP_NAME}.py"
INNO_UNINSTALLER = "unins000.exe"  # Inno Setup writes its uninstaller into {app}
INNO_SILENT = "/SILENT"  # progress only: no confirmation and no "remove data?" question

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


class UninstallError(OSError):
    """Removal failed partway; ``removed`` lists what was removed before ``error``."""

    def __init__(self, path: Path, removed: list[Path], error: OSError) -> None:
        super().__init__(f"Could not remove {path}: {error}")
        self.path = path
        self.removed = removed
        self.error = error


@dataclass(frozen=True)
class UninstallResult:
    removed: list[Path]
    uninstaller: Path | None = None  # set when Windows' uninstaller was started to finish


def _is_windows() -> bool:
    return sys.platform == "win32"


def windows_uninstaller(app_dir: Path, is_windows: bool) -> Path | None:
    """Inno Setup's uninstaller when the add-on came from the Windows installer, else None."""
    if not is_windows:
        return None
    path = app_dir / INNO_UNINSTALLER
    return path if path.is_file() else None


def launch_detached(args: list[str]) -> None:
    """Start args so it keeps running after Resolve (and this window) close."""
    options = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:  # leave any job Resolve runs in, so closing Resolve cannot stop the uninstaller
        subprocess.Popen(args, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **options)
    except OSError:  # that job does not allow breaking away
        subprocess.Popen(args, creationflags=flags, **options)


def _remove(targets: list[Path]) -> list[Path]:
    """Remove targets in order, skipping missing ones; UninstallError on the first failure."""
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


def uninstall(
    remove_data: bool, launch: Callable[[list[str]], None] = launch_detached
) -> UninstallResult:
    """Remove the add-on; with remove_data also its tools, settings and logs.

    After the Windows installer, removal is left to its uninstaller (started silently, after
    removing the data here if asked; the app folder holding the uninstaller is left to it).
    Otherwise the Utility entry script and the app folder are removed here. Missing paths
    are skipped; raises UninstallError (carrying what was removed so far) if a removal fails.
    """
    app_dir = config.app_lib_dir()
    exe = windows_uninstaller(app_dir, _is_windows())
    if exe is not None:
        removed: list[Path] = []
        if remove_data:
            data = config.app_data_dir()
            removed = _remove(sorted(p for p in data.iterdir() if p != app_dir))
        launch([str(exe), INNO_SILENT])
        return UninstallResult(removed, exe)
    targets = [config.scripts_utility_dir() / ENTRY_SCRIPT, app_dir]
    if remove_data:
        targets.append(config.app_data_dir())
    return UninstallResult(_remove(targets))
