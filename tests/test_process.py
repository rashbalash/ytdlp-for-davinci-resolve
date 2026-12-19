from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable

import pytest

from rf_engine import process
from rf_engine.process import ManagedProcess


def wait_until(cond: Callable[[], object], timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("condition not met in time")


def collect(p: ManagedProcess, timeout: float = 5.0) -> list[str]:
    """Poll like the UI timer does until the process exited and output drained."""
    lines: list[str] = []
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        lines += p.read_lines()
        if p.poll() is not None:
            lines += p.read_lines()
            return lines
        time.sleep(0.02)
    raise AssertionError("process did not exit")


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = ctypes.c_void_p
        handle = k32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # reap if it is our zombie child
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        pass
    return True


def force_kill(pid: int) -> None:
    import subprocess

    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def test_reads_lines_without_blocking():
    p = ManagedProcess(
        [sys.executable, "-c", "import time;print('a',flush=True);time.sleep(0.3);print('b')"]
    )
    p.start()
    t0 = time.monotonic()
    first = p.read_lines()
    assert time.monotonic() - t0 < 0.2
    assert first in ([], ["a"])
    assert first + collect(p) == ["a", "b"]
    assert p.poll() == 0


def test_all_lines_in_order_and_stderr_merged():
    code = "import sys;print('a',flush=True);print('b',file=sys.stderr,flush=True);print('c')"
    p = ManagedProcess([sys.executable, "-c", code])
    p.start()
    assert collect(p) == ["a", "b", "c"]
    assert p.poll() == 0


def test_lines_remain_after_exit():
    p = ManagedProcess([sys.executable, "-c", "print('x');print('y')"])
    p.start()
    wait_until(lambda: p.poll() is not None)
    assert p.read_lines() == ["x", "y"]
    assert p.read_lines() == []


def test_cancel_kills_child_tree(tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    code = (
        "import subprocess,sys,time;"
        "g=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"open({str(pidfile)!r},'w').write(str(g.pid));"
        "time.sleep(60)"
    )
    p = ManagedProcess([sys.executable, "-c", code])
    p.start()
    gpid = None
    try:
        wait_until(lambda: pidfile.exists() and pidfile.read_text().strip())
        gpid = int(pidfile.read_text())
        assert pid_alive(p.pid) and pid_alive(gpid)
        t0 = time.monotonic()
        p.cancel()
        assert time.monotonic() - t0 <= 5.5
        wait_until(lambda: not pid_alive(p.pid) and not pid_alive(gpid))
        assert p.poll() is not None
    finally:
        if p.pid is not None:
            force_kill(p.pid)
        if gpid is not None:
            force_kill(gpid)


def test_cancel_before_start_and_after_exit_is_noop():
    p = ManagedProcess([sys.executable, "-c", "pass"])
    p.cancel()
    p.start()
    collect(p)
    p.cancel()


def test_before_start_defaults():
    p = ManagedProcess([sys.executable, "-c", "pass"])
    assert p.read_lines() == []
    assert p.poll() is None
    assert p.output_tail() == ""


def test_start_twice_raises():
    p = ManagedProcess([sys.executable, "-c", "pass"])
    p.start()
    try:
        with pytest.raises(RuntimeError):
            p.start()
    finally:
        collect(p)


def test_missing_executable_raises(tmp_path):
    p = ManagedProcess([str(tmp_path / "nope-not-here.exe")])
    with pytest.raises(FileNotFoundError):
        p.start()


def test_unicode_and_space_args_roundtrip(tmp_path):
    arg = str(tmp_path / "José Ñ 🔥" / "a b.txt")
    p = ManagedProcess([sys.executable, "-c", "import sys;print(sys.argv[1])", arg])
    p.start()
    assert collect(p) == [arg]


def test_unicode_output_and_cwd(tmp_path):
    d = tmp_path / "wd dir"
    d.mkdir()
    code = "import os;print('é🔥 ' + os.path.basename(os.getcwd()))"
    p = ManagedProcess([sys.executable, "-c", code], cwd=d)
    p.start()
    assert collect(p) == ["é🔥 wd dir"]


def test_cr_progress_lines_are_split_and_stripped():
    code = "import sys;sys.stdout.buffer.write(b'a\\rb\\r\\nc\\n');sys.stdout.flush()"
    p = ManagedProcess([sys.executable, "-c", code])
    p.start()
    assert collect(p) == ["a", "b", "c"]


def test_output_tail_keeps_last_lines():
    p = ManagedProcess([sys.executable, "-c", "[print(i) for i in range(500)]"])
    p.start()
    collect(p)
    assert p.output_tail(10) == "\n".join(str(i) for i in range(490, 500))


def test_final_output_not_lost_after_poll_reports_exit():
    code = "print(('x'*99+'\\n')*3000, end='');print('LAST')"
    for _ in range(5):
        p = ManagedProcess([sys.executable, "-c", code])
        p.start()
        lines: list[str] = []
        end = time.monotonic() + 10
        while p.poll() is None:
            assert time.monotonic() < end
            lines += p.read_lines()
            time.sleep(0.005)
        lines += p.read_lines()
        assert lines[-1] == "LAST"
        assert len(lines) == 3001


def test_cr_only_lines_delivered_before_exit():
    code = (
        "import sys,time\n"
        "for i in range(5):\n"
        "    sys.stdout.buffer.write(b'frame=%d\\r' % i); sys.stdout.flush(); time.sleep(0.2)\n"
        "time.sleep(1)\n"
    )
    p = ManagedProcess([sys.executable, "-c", code])
    p.start()
    got: list[str] = []
    end = time.monotonic() + 5
    while not got and time.monotonic() < end:
        got += p.read_lines()
        time.sleep(0.02)
    assert got and got[0].startswith("frame=")
    assert p.poll() is None
    collect(p)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_cancel_kills_child_ignoring_sigterm():
    code = (
        "import signal,time;signal.signal(signal.SIGTERM, signal.SIG_IGN);"
        "print('up',flush=True);time.sleep(60)"
    )
    p = ManagedProcess([sys.executable, "-c", code])
    p.start()
    try:
        wait_until(lambda: p.read_lines() == ["up"])
        t0 = time.monotonic()
        p.cancel()
        assert time.monotonic() - t0 <= 5.5
        assert p.pid is not None and not pid_alive(p.pid)
    finally:
        if p.pid is not None:
            force_kill(p.pid)


# --- Windows Job Object: the child tree dies with its handle (and with Resolve) ---------

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Objects")


def _tree(tmp_path):
    """Start a child that starts a grandchild; (process, grandchild pid)."""
    pidfile = tmp_path / "grandchild.pid"
    code = (
        "import subprocess,sys,time;"
        "g=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"open({str(pidfile)!r},'w').write(str(g.pid));"
        "time.sleep(60)"
    )
    p = ManagedProcess([sys.executable, "-c", code])
    p.start()
    wait_until(lambda: pidfile.exists() and pidfile.read_text().strip())
    return p, int(pidfile.read_text())


@windows_only
def test_closing_the_job_handle_kills_child_and_grandchild(tmp_path):
    p, gpid = _tree(tmp_path)
    try:
        assert p.contained and pid_alive(p.pid) and pid_alive(gpid)
        p._close_job()
        wait_until(lambda: not pid_alive(p.pid) and not pid_alive(gpid))
        assert not p.contained
        wait_until(lambda: p.poll() is not None)
    finally:
        force_kill(p.pid)
        force_kill(gpid)


@windows_only
def test_cancel_uses_the_job_without_taskkill(tmp_path, monkeypatch):
    p, gpid = _tree(tmp_path)

    def no_taskkill(*args, **kwargs):
        raise AssertionError("taskkill should not be needed")

    monkeypatch.setattr(process.subprocess, "run", no_taskkill)
    try:
        p.cancel()
        wait_until(lambda: not pid_alive(p.pid) and not pid_alive(gpid))
        assert p.poll() is not None
    finally:
        monkeypatch.undo()
        force_kill(p.pid)
        force_kill(gpid)


@windows_only
def test_cancel_falls_back_to_taskkill_without_a_job(tmp_path, monkeypatch):
    monkeypatch.setattr(process, "_kill_on_close_job", lambda pid: None)
    p, gpid = _tree(tmp_path)
    try:
        assert not p.contained
        p.cancel()
        wait_until(lambda: not pid_alive(p.pid) and not pid_alive(gpid))
        assert p.poll() is not None
    finally:
        force_kill(p.pid)
        force_kill(gpid)


@windows_only
def test_job_released_once_the_process_has_exited():
    p = ManagedProcess([sys.executable, "-c", "print('hi')"])
    p.start()
    assert p.contained
    assert collect(p) == ["hi"]
    assert not p.contained


def test_uncontained_process_gets_no_job():
    p = ManagedProcess([sys.executable, "-c", "print('hi')"], contain_tree=False)
    p.start()
    assert not p.contained
    assert collect(p) == ["hi"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX: process groups instead of jobs")
def test_posix_never_uses_a_job():
    p = ManagedProcess([sys.executable, "-c", "print('hi')"])
    p.start()
    assert not p.contained
    assert collect(p) == ["hi"]
