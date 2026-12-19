"""YT-DLP Downloader: entry point shown as Workspace › Scripts › YT-DLP Downloader.

Runs inside DaVinci Resolve Studio.

This file lives in Fusion/Scripts/Utility. The add-on's code lives in the per-user app folder
(installed layout) or, for development, in a sibling "rf" folder; this script puts it on
sys.path and opens the window. It must not import rf_engine before that, so the app-folder
rule from rf_engine.config is repeated here.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "YT-DLP Downloader"  # keep in sync with rf_engine.config.APP_NAME
APP_ID = "YtdlpForResolve"  # keep in sync with rf_engine.config.APP_ID
INSTALL_ERROR = "YT-DLP Downloader isn't installed correctly. Please run the installer again."
UNEXPECTED_ERROR = "YT-DLP Downloader hit an unexpected error. See the log folder for details."
OUTSIDE_RESOLVE = (
    "YT-DLP Downloader runs inside DaVinci Resolve Studio. "
    "Open it from Workspace › Scripts › YT-DLP Downloader."
)
_PACKAGES = ("rf_engine", "rf_resolve", "rf_ui")
_TEST_MODULE_NAME = "ytdlp_for_resolve_entry"  # tests import this file under this name


def app_lib_dir() -> Path | None:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / APP_ID / "app"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_ID / "app"
    return None


def find_library(script_path: str | None) -> Path | None:
    """The installed app folder, else a sibling "rf" folder (development checkout)."""
    candidates = [app_lib_dir()]
    if script_path:
        candidates.append(Path(script_path).resolve().parent / "rf")
    for folder in candidates:
        if folder is not None and (folder / "rf_ui" / "main_window.py").is_file():
            return folder
    return None


def _forget_loaded_modules() -> None:
    """Resolve may keep Python alive between runs; load the add-on's current code each time."""
    for name in list(sys.modules):
        if name.split(".")[0] in _PACKAGES:
            del sys.modules[name]


def show_message(fusion, bmd, text: str) -> None:
    try:
        ui = fusion.UIManager
        disp = bmd.UIDispatcher(ui)
        win_id = "YtdlpForResolveInstallError"
        win = disp.AddWindow(
            {"ID": win_id, "WindowTitle": APP_NAME, "Geometry": [200, 200, 420, 120]},
            ui.VGroup([
                ui.Label({"Text": text, "WordWrap": True}),
                ui.HGroup({"Weight": 0}, [
                    ui.HGap(0, 1), ui.Button({"ID": "OK", "Text": "OK", "Default": True}),
                ]),
            ]),
        )

        def close(ev=None) -> None:
            disp.ExitLoop()

        win.On["OK"].Clicked = close
        win.On[win_id].Close = close
        win.Show()
        disp.RunLoop()
        win.Hide()
    except Exception:  # noqa: BLE001 - last resort: the Resolve console
        print(text)


def _report_failure() -> None:
    """Log the current exception if the add-on's log is still open, else print it."""
    import logging
    import traceback

    logger = logging.getLogger("ytdlp_for_resolve")
    if logger.handlers:
        logger.exception("%s stopped with an error", APP_NAME)
    else:
        traceback.print_exc()


def main(resolve, fusion, bmd, script_path: str | None) -> bool:
    """Open the window; False (after telling the user why) if it can't."""
    if resolve is None or bmd is None:
        print(OUTSIDE_RESOLVE)
        return False
    if fusion is None:
        fusion = resolve.Fusion()
    library = find_library(script_path)
    try:
        if library is None:
            raise ImportError("add-on folder not found")
        if str(library) not in sys.path:
            sys.path.insert(0, str(library))
        _forget_loaded_modules()
        from rf_ui import main_window
    except ImportError as exc:
        print(f"{INSTALL_ERROR} ({exc})")
        show_message(fusion, bmd, INSTALL_ERROR)
        return False
    try:
        main_window.run(resolve, fusion, bmd)
    except Exception:  # noqa: BLE001 - tell the user instead of failing silently
        _report_failure()
        show_message(fusion, bmd, UNEXPECTED_ERROR)
        return False
    return True


if __name__ != _TEST_MODULE_NAME:
    main(
        globals().get("resolve"),
        globals().get("fusion"),
        globals().get("bmd"),
        globals().get("__file__"),
    )
