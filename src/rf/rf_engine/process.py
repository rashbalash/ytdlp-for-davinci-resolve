"""Non-blocking child processes. Nothing here blocks the caller except cancel()."""

from __future__ import annotations

import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

_TAIL_LINES = 2000
_CANCEL_WAIT = 5.0
_POSIX_TERM_WAIT = 2.0
_LINE_SPLIT = re.compile(r"\r\n|\r|\n")


class ManagedProcess:
    """A child process whose merged stdout+stderr is read by a background thread."""

    def __init__(self, args: list[str], cwd: Path | None = None) -> None:
        self._args = list(args)
        self._cwd = cwd
        self._proc: subprocess.Popen[bytes] | None = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._tail: deque[str] = deque(maxlen=_TAIL_LINES)
        self._reader: threading.Thread | None = None

    def start(self) -> None:
        if self._proc is not None:
            raise RuntimeError("process already started")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            kwargs["start_new_session"] = True
        self._proc = subprocess.Popen(
            self._args,
            cwd=self._cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            **kwargs,  # type: ignore[arg-type]
        )
        self._reader = threading.Thread(
            target=self._read_loop, name="rf-process-reader", daemon=True
        )
        self._reader.start()

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            for raw in iter(self._proc.stdout.readline, b""):
                text = raw.decode("utf-8", errors="replace")
                parts = _LINE_SPLIT.split(text)
                if parts and parts[-1] == "":
                    parts.pop()  # trailing terminator
                for line in parts:
                    self._tail.append(line)
                    self._queue.put(line)
        except (OSError, ValueError):
            pass
        finally:
            try:
                self._proc.stdout.close()
            except OSError:
                pass

    def read_lines(self) -> list[str]:
        """Return all lines buffered so far (possibly none); never blocks."""
        lines: list[str] = []
        while True:
            try:
                lines.append(self._queue.get_nowait())
            except queue.Empty:
                return lines

    def poll(self) -> int | None:
        return None if self._proc is None else self._proc.poll()

    def output_tail(self, n: int = 200) -> str:
        if n <= 0:
            return ""
        return "\n".join(list(self._tail)[-n:])

    def cancel(self) -> None:
        """Kill the whole process tree and wait up to 5 s. Safe at any time."""
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if sys.platform == "win32":
                self._cancel_windows(proc)
            else:
                self._cancel_posix(proc)
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0 if proc.poll() is None else 0)
        except subprocess.TimeoutExpired:
            pass

    @staticmethod
    def _cancel_windows(proc: subprocess.Popen[bytes]) -> None:
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=_CANCEL_WAIT - 1,
            check=False,
        )
        try:
            proc.wait(timeout=_CANCEL_WAIT - 1)
        except subprocess.TimeoutExpired:
            proc.kill()

    @staticmethod
    def _cancel_posix(proc: subprocess.Popen[bytes]) -> None:
        def killpg(sig: int) -> None:
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass

        killpg(signal.SIGTERM)
        deadline = time.monotonic() + _POSIX_TERM_WAIT
        while time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.05)
        killpg(signal.SIGKILL)  # also reaps stragglers in the group
        try:
            proc.wait(timeout=_CANCEL_WAIT - _POSIX_TERM_WAIT)
        except subprocess.TimeoutExpired:
            pass


ProcessFactory = Callable[[list[str], Path | None], ManagedProcess]
