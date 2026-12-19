"""Log file set-up, Help › Copy diagnostics and opening folders/links."""

from __future__ import annotations

import logging
import os
import platform
import subprocess
import sys
import webbrowser
from collections import deque
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rf_engine.config import APP_NAME, ToolPaths

LOGGER_NAME = "ytdlp_for_resolve"
LOG_NAME = "ytdlp-for-resolve.log"
DIAGNOSTICS_NAME = "diagnostics.txt"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
TAIL_LINES = 200
_VERSION_TIMEOUT = 15
_OPEN_TIMEOUT = 10
_CREATE_NO_WINDOW = 0x08000000


def setup_logging(logs_dir: Path) -> logging.Handler:
    """Attach a rotating file handler (1 MB × 3) to the add-on's logger."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    path = logs_dir / LOG_NAME
    logger = logging.getLogger(LOGGER_NAME)
    for old in list(logger.handlers):  # a previous window in this Python session
        if getattr(old, "baseFilename", None) == str(path):
            teardown_logging(old)
    handler = RotatingFileHandler(
        path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return handler


def teardown_logging(handler: logging.Handler) -> None:
    logging.getLogger(LOGGER_NAME).removeHandler(handler)
    handler.close()


def log_tail(path: Path, n: int = TAIL_LINES) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return "".join(deque(handle, maxlen=n)).rstrip("\n")
    except OSError:
        return "(no log yet)"


def _capture_first_line(args: list[str]) -> str:
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = _CREATE_NO_WINDOW
    try:
        done = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_VERSION_TIMEOUT,
            **kwargs,
        )
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return f"error: {exc}"
    text = (done.stdout or done.stderr).decode("utf-8", errors="replace").strip()
    first = text.splitlines()[0] if text else ""
    return first if done.returncode == 0 else f"error (exit {done.returncode}): {first}"


def tool_versions(
    paths: ToolPaths, capture: Callable[[list[str]], str] = _capture_first_line
) -> dict[str, str]:
    """First line of each tool's version output (runs processes: call from a worker)."""
    result: dict[str, str] = {}
    for name, path, flag in (
        ("yt-dlp", paths.ytdlp, "--version"),
        ("ffmpeg", paths.ffmpeg, "-version"),
        ("ffprobe", paths.ffprobe, "-version"),
        ("deno", paths.deno, "--version"),
    ):
        result[name] = capture([str(path), flag]) if path.is_file() else "missing"
    return result


def build_report(
    addon_version: str, resolve_version: str, versions: dict[str, str], tail: str
) -> str:
    lines = [
        f"{APP_NAME} {addon_version}",
        f"Resolve: {resolve_version}",
        *(f"{name}: {value}" for name, value in versions.items()),
        f"OS: {platform.platform()} ({platform.machine()})",
        f"Python: {sys.version.split()[0]}",
        "",
        f"--- last {TAIL_LINES} log lines ---",
        tail,
    ]
    return "\n".join(lines) + "\n"


def save_report(resolve, addon_version: str, versions: dict[str, str],
                logs_dir: Path) -> tuple[str, Path]:
    """Build the report (UI thread: asks Resolve its version) and write diagnostics.txt."""
    try:
        resolve_version = f"{resolve.GetProductName()} {resolve.GetVersionString()}"
    except Exception:  # noqa: BLE001
        resolve_version = "unknown"
    text = build_report(addon_version, resolve_version, versions,
                        log_tail(logs_dir / LOG_NAME))
    path = logs_dir / DIAGNOSTICS_NAME
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError:
        logging.getLogger(LOGGER_NAME).warning("Couldn't write %s", path, exc_info=True)
    return text, path


def open_folder(path: Path) -> None:
    """Show a folder in Explorer/Finder (created first if needed)."""
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606 - opens Explorer on a folder we own
        return
    try:  # `open` hands the folder to Finder and exits at once; wait so it is reaped
        subprocess.run(["open", str(path)], stdin=subprocess.DEVNULL, check=False,
                       timeout=_OPEN_TIMEOUT)
    except subprocess.SubprocessError as exc:
        raise OSError(f"open failed: {exc}") from exc


def open_link(url: str) -> None:
    if url.lower().startswith("https://"):
        webbrowser.open(url)
