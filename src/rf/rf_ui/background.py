"""Worker-thread plumbing and the slow jobs that run there (never on Resolve's UI thread).

Workers never touch Resolve or widgets: they post callbacks to a queue that the window's
200 ms timer drains on the UI thread.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.request import Request, urlopen

from rf_engine.config import APP_ID, VERSION, ToolPaths
from rf_engine.process import ManagedProcess, ProcessFactory
from rf_engine.tools import ToolInstallError, ToolSpec, run_quiet, update_ytdlp_args

log = logging.getLogger("ytdlp_for_resolve")

UPDATE_TIMEOUT = 300.0
THUMB_TIMEOUT = 10
THUMB_MAX_BYTES = 5 * 1024 * 1024
_POLL = 0.2
_IMAGE_MAGIC = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}


def start_daemon_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="rf-worker", daemon=True).start()


class Background:
    """Runs callables off the UI thread; their results come back through drain()."""

    def __init__(self, spawn: Callable[[Callable[[], None]], None] = start_daemon_thread):
        self._spawn = spawn
        self._results: queue.Queue[tuple[Callable, tuple]] = queue.Queue()
        self._lock = threading.Lock()
        self._in_flight = 0

    @property
    def busy(self) -> bool:
        """True while any run() task is still working."""
        with self._lock:
            return self._in_flight > 0

    def run(
        self,
        work: Callable[[], object],
        on_done: Callable[[object], None],
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        def task() -> None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001 - reported on the UI thread
                log.exception("Background task failed")
                if on_error is not None:
                    self._results.put((on_error, (exc,)))
                return
            finally:
                with self._lock:
                    self._in_flight -= 1
            self._results.put((on_done, (result,)))

        with self._lock:
            self._in_flight += 1
        try:
            self._spawn(task)
        except BaseException:
            with self._lock:
                self._in_flight -= 1
            raise

    def post(self, callback: Callable, *args: object) -> None:
        """Schedule callback(*args) on the UI thread (safe to call from any thread)."""
        self._results.put((callback, args))

    def drain(self) -> None:
        while True:
            try:
                callback, args = self._results.get_nowait()
            except queue.Empty:
                return
            try:
                callback(*args)
            except Exception:  # noqa: BLE001 - one bad callback must not stop the rest
                log.exception("UI callback failed")


def install_tools(
    specs: list[ToolSpec],
    tools_dir: Path,
    install: Callable[..., None],
    cleanup: Callable[[Path], None],
    report: Callable[[str, float], None],
    stop: threading.Event,
) -> list[str]:
    """Install specs one by one; return error messages. Always cleans the temp folder."""
    errors: list[str] = []
    try:
        for number, spec in enumerate(specs, start=1):
            if stop.is_set():
                break
            label = f"Setting up · downloading {spec.name} ({number} of {len(specs)})"
            report(label, 0.0)
            try:
                install(spec, tools_dir, lambda f, label=label: report(label, f))
            except ToolInstallError as exc:
                log.warning("Installing %s failed: %s", spec.name, exc)
                errors.append(str(exc))
            except Exception as exc:  # noqa: BLE001 - keep going with the other tools
                log.exception("Installing %s failed", spec.name)
                errors.append(f"Installing {spec.name} failed: {exc}")
    finally:
        cleanup(tools_dir)
    return errors


def run_tool(
    args: list[str],
    timeout: float = UPDATE_TIMEOUT,
    factory: ProcessFactory = ManagedProcess,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, str]:
    """Run a tool to completion in this (worker) thread; (exit code, last output lines)."""
    proc = factory(args, None)
    try:
        proc.start()
    except OSError as exc:
        return 1, str(exc)
    deadline = clock() + timeout
    while True:
        proc.read_lines()  # keep the reader queue from growing
        rc = proc.poll()
        if rc is not None:
            return rc, proc.output_tail(20)
        if clock() > deadline:
            proc.cancel()
            return 1, f"{Path(args[0]).name} timed out"
        sleep(_POLL)


def _uncontained(args: list[str], cwd: Path | None) -> ManagedProcess:
    return ManagedProcess(args, cwd, contain_tree=False)


def update_ytdlp(paths: ToolPaths, channel: str) -> tuple[int, str]:
    # Not tied to the window: an update already running may finish even if Resolve quits,
    # so the yt-dlp binary is never left half-replaced.
    return run_tool(update_ytdlp_args(paths, channel), factory=_uncontained)


def _image_suffix(data: bytes) -> str | None:
    for magic, suffix in _IMAGE_MAGIC.items():
        if data.startswith(magic):
            return suffix
    return None


def fetch_thumbnail(
    url: str,
    dest_dir: Path,
    ffmpeg: Path,
    fetch: Callable = urlopen,
    run: Callable[[list[str]], int] = run_quiet,
) -> Path | None:
    """Download a thumbnail as PNG/JPEG (converting e.g. WebP with ffmpeg); None on failure."""
    if not url.lower().startswith(("https://", "http://")):
        return None
    try:
        request = Request(url, headers={"User-Agent": f"{APP_ID}/{VERSION}"})
        with fetch(request, timeout=THUMB_TIMEOUT) as response:
            data = response.read(THUMB_MAX_BYTES + 1)
        if not data or len(data) > THUMB_MAX_BYTES:
            return None
        dest_dir.mkdir(parents=True, exist_ok=True)
        stem = uuid.uuid4().hex
        suffix = _image_suffix(data)
        if suffix is not None:
            path = dest_dir / f"{stem}{suffix}"
            path.write_bytes(data)
            return path
        src = dest_dir / f"{stem}.src"
        src.write_bytes(data)
        out = dest_dir / f"{stem}.png"
        args = [str(ffmpeg), "-y", "-loglevel", "error", "-i", str(src),
                "-frames:v", "1", "-vf", "scale=320:-2", str(out)]
        ok = run(args) == 0 and out.is_file()
        src.unlink(missing_ok=True)
        return out if ok else None
    except Exception:  # noqa: BLE001 - a missing thumbnail is never an error
        log.info("Thumbnail unavailable for %s", url, exc_info=True)
        return None
