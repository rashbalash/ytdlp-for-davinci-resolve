"""Non-blocking child processes. Nothing here blocks the caller except cancel()."""

from __future__ import annotations

import codecs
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
_DRAIN_CAP = 2.0
_LINE_SPLIT = re.compile(r"\r\n|\r|\n")


class ManagedProcess:
    """A child process whose merged stdout+stderr is read by a background thread."""

    def __init__(self, args: list[str], cwd: Path | None = None) -> None:
        self._args = list(args)
        self._cwd = cwd
        self._proc: subprocess.Popen[bytes] | None = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._tail: deque[str] = deque(maxlen=_TAIL_LINES)
        self._tail_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._exit_seen: float | None = None

    @property
    def pid(self) -> int | None:
        return None if self._proc is None else self._proc.pid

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

    def _emit(self, line: str) -> None:
        with self._tail_lock:
            self._tail.append(line)
        self._queue.put(line)

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        stream = self._proc.stdout
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        buf = ""
        skip_lf = False  # previous chunk ended with "\r"; swallow a leading "\n"
        try:
            while True:
                chunk = stream.read1(65536)  # type: ignore[attr-defined]
                if not chunk:
                    break
                text = decoder.decode(chunk)
                if skip_lf and text:
                    if text.startswith("\n"):
                        text = text[1:]
                    skip_lf = False
                if not text:
                    continue
                parts = _LINE_SPLIT.split(buf + text)
                buf = parts.pop()
                for line in parts:
                    self._emit(line)
                skip_lf = text.endswith("\r")
            buf += decoder.decode(b"", final=True)
            if buf:
                self._emit(buf)
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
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
        """Exit code, or None while running or while output is still being drained.

        After the process exits the reader gets up to 2 s to finish, so a caller that
        stops at the first non-None poll() has seen all output (an orphaned grandchild
        holding the pipe open cannot pin this forever).
        """
        if self._proc is None:
            return None
        rc = self._proc.poll()
        if rc is None:
            return None
        if self._reader is not None and self._reader.is_alive():
            now = time.monotonic()
            if self._exit_seen is None:
                self._exit_seen = now
            if now - self._exit_seen < _DRAIN_CAP:
                return None
        return rc

    def output_tail(self, n: int = 200) -> str:
        if n <= 0:
            return ""
        with self._tail_lock:
            return "\n".join(list(self._tail)[-n:])

    def cancel(self) -> None:
        """Kill the whole process tree and wait up to 5 s. Never raises."""
        try:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                return
            deadline = time.monotonic() + _CANCEL_WAIT
            if sys.platform == "win32":
                self._cancel_windows(proc, deadline)
            else:
                self._cancel_posix(proc, deadline)
        except Exception:  # noqa: BLE001 - cancel must never raise
            pass

    @staticmethod
    def _cancel_windows(proc: subprocess.Popen[bytes], deadline: float) -> None:
        taskkill = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe"
        )
        try:
            subprocess.run(
                [taskkill, "/T", "/F", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=max(0.1, min(3.0, deadline - time.monotonic())),
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            proc.wait(timeout=max(0.0, min(1.5, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            pass
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass

    @staticmethod
    def _cancel_posix(proc: subprocess.Popen[bytes], deadline: float) -> None:
        def killpg(sig: int) -> None:
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass

        killpg(signal.SIGTERM)
        term_end = min(deadline, time.monotonic() + _POSIX_TERM_WAIT)
        while time.monotonic() < term_end and proc.poll() is None:
            time.sleep(0.05)
        killpg(signal.SIGKILL)  # also takes stragglers in the group
        try:
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass


ProcessFactory = Callable[[list[str], Path | None], ManagedProcess]
