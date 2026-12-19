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
_JOB_KILL_WAIT = 2.0
_READER_JOIN = 0.5

# Windows Job Object constants (winnt.h).
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100


def _kernel32():
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    return k32


def _kill_on_close_job(pid: int) -> int | None:
    """Put process pid (and so every process it starts) in a new Windows Job Object that
    kills them all when its last handle is closed: by us on cancel, or by Windows when
    Resolve exits for any reason. Returns the job handle, or None if that is not possible.
    """
    try:
        import ctypes
        from ctypes import wintypes

        class _IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class _BasicLimits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimits),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = _kernel32()
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        process = None
        try:
            ok = k32.SetInformationJobObject(
                job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits),
                ctypes.sizeof(limits))
            if ok:
                process = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
                ok = bool(process) and k32.AssignProcessToJobObject(job, process)
        finally:
            if process:
                k32.CloseHandle(process)
        if not ok:
            k32.CloseHandle(job)
            return None
        return job
    except Exception:  # noqa: BLE001 - containment is a safety net; taskkill remains
        return None


def _close_handle(handle: int) -> None:
    try:
        _kernel32().CloseHandle(handle)
    except Exception:  # noqa: BLE001 - nothing useful to do
        pass


class ManagedProcess:
    """A child process whose merged stdout+stderr is read by a background thread."""

    def __init__(self, args: list[str], cwd: Path | None = None,
                 contain_tree: bool = True) -> None:
        """contain_tree: on Windows, tie the child and everything it starts to a Job Object
        so they die with it (and with Resolve). Off only for processes that must be allowed
        to finish on their own, such as a yt-dlp self-update."""
        self._args = list(args)
        self._cwd = cwd
        self._contain_tree = contain_tree
        self._job: int | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._tail: deque[str] = deque(maxlen=_TAIL_LINES)
        self._tail_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._exit_seen: float | None = None

    @property
    def pid(self) -> int | None:
        return None if self._proc is None else self._proc.pid

    @property
    def contained(self) -> bool:
        """True while a Windows Job Object ties the process tree to this object."""
        return self._job is not None

    def _close_job(self) -> bool:
        """Close the job handle, which kills every process still in it; False if none."""
        job, self._job = self._job, None
        if job is None:
            return False
        _close_handle(job)
        return True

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
        if sys.platform == "win32" and self._contain_tree:
            self._job = _kill_on_close_job(self._proc.pid)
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
        self._close_job()  # done: also ends anything it left running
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
            if self._reader is not None:  # let it see EOF so poll() reports the exit at once
                self._reader.join(timeout=max(0.0, min(_READER_JOIN, deadline - time.monotonic())))
        except Exception:  # noqa: BLE001 - cancel must never raise
            pass
        finally:
            self._close_job()

    def _cancel_windows(self, proc: subprocess.Popen[bytes], deadline: float) -> None:
        if self._close_job():
            try:
                proc.wait(timeout=max(0.0, min(_JOB_KILL_WAIT, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                pass
            if proc.poll() is not None:
                return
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
