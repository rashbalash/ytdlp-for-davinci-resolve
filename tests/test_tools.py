from __future__ import annotations

import hashlib
import io
import os
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from urllib.error import URLError

import pytest

from rf_engine import tools
from rf_engine.config import ToolPaths
from rf_engine.tools import (
    ToolInstallError,
    ToolSpec,
    check_tools,
    cleanup_tmp,
    install_tool,
    load_manifest,
    needs_update,
    parse_sha256sums,
    recorded_versions,
    tool_paths,
    update_ytdlp_args,
    verify_sha256,
)

URL = "https://example.invalid/pkg/tool.bin"


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, with_length: bool = True):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))} if with_length else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def fake(payload: bytes | dict[str, bytes], with_length: bool = True):
    calls: list[str] = []

    def fetch(req, timeout=None):
        assert timeout == 30
        assert req.get_header("User-agent", "").startswith("YtdlpForResolve/")
        calls.append(req.full_url)
        data = payload[req.full_url] if isinstance(payload, dict) else payload
        return FakeResponse(data, with_length)

    fetch.calls = calls
    return fetch


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def spec(**kw) -> ToolSpec:
    base = dict(
        name="deno",
        version="1",
        url=URL,
        sha256=None,
        sha256_url=None,
        archive="none",
        member="deno",
        filename="deno",
    )
    base.update(kw)
    return ToolSpec(**base)


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _fresh_cache():
    tools._DOWNLOADS.clear()
    yield
    tools._DOWNLOADS.clear()


_REAL_RUN_QUIET = tools.run_quiet


@pytest.fixture(autouse=True)
def _fake_binaries_run(monkeypatch):
    # Test payloads are not real executables; on a real Mac the post-install
    # "does it run" check would execute them. Tests that care pass run= explicitly.
    monkeypatch.setattr(tools, "run_quiet", lambda args: 0)


def test_install_runs_mac_check_with_default_runner_on_darwin(tmp_path, monkeypatch):
    monkeypatch.setattr(tools.sys, "platform", "darwin")
    calls = []
    monkeypatch.setattr(tools, "run_quiet", lambda args: calls.append(args) or 0)
    install_tool(spec(sha256=sha(b"p")), tmp_path, lambda f: None, fetch=fake(b"p"))
    assert calls and calls[0][0].endswith(".out")


def test_manifest_has_all_tools_for_each_platform():
    for key in ("win-x64", "mac-arm64", "mac-x64"):
        assert {t.name for t in load_manifest(key)} == {"yt-dlp", "ffmpeg", "ffprobe", "deno"}
        assert all(t.sha256 or t.sha256_url for t in load_manifest(key))


def test_manifest_filenames_match_tool_paths_and_urls_are_https():
    for key, suffix in (("win-x64", ".exe"), ("mac-arm64", ""), ("mac-x64", "")):
        by_name = {t.name: t.filename for t in load_manifest(key)}
        assert by_name == {n: n + suffix for n in ("yt-dlp", "ffmpeg", "ffprobe", "deno")}
        for t in load_manifest(key):
            assert t.url.startswith("https://")
            assert t.archive in ("none", "zip", "tar.xz")
            assert t.sha256 is None or len(t.sha256) == 64


def test_manifest_ffmpeg_and_ffprobe_share_windows_archive():
    specs = {t.name: t for t in load_manifest("win-x64")}
    assert specs["ffmpeg"].url == specs["ffprobe"].url
    assert specs["ffmpeg"].sha256 == specs["ffprobe"].sha256


def test_tool_paths_per_platform(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    p = tool_paths(tmp_path)
    assert (p.ytdlp, p.ffmpeg, p.ffprobe, p.deno) == tuple(
        tmp_path / n for n in ("yt-dlp.exe", "ffmpeg.exe", "ffprobe.exe", "deno.exe")
    )
    monkeypatch.setattr(sys, "platform", "darwin")
    p = tool_paths(tmp_path)
    assert (p.ytdlp, p.ffmpeg, p.ffprobe, p.deno) == tuple(
        tmp_path / n for n in ("yt-dlp", "ffmpeg", "ffprobe", "deno")
    )


def test_parse_sha256sums():
    assert parse_sha256sums("abc123  yt-dlp.exe\ndef  yt-dlp_macos\n", "yt-dlp_macos") == "def"


def test_parse_sha256sums_binary_marker_case_and_missing():
    text = "ABC123 *yt-dlp.exe\r\nDEF  other\r\n"
    assert parse_sha256sums(text, "yt-dlp.exe") == "abc123"
    assert parse_sha256sums(text, "nope") is None


def test_parse_sha256sums_single_hash_files():
    assert parse_sha256sums("AbCd  deno.zip\n", "deno.zip") == "abcd"
    assert parse_sha256sums("AbCd  whatever.zip\n", "deno.zip") is None
    assert parse_sha256sums("AbCd\n", "deno.zip") == "abcd"
    assert parse_sha256sums("", "deno.zip") is None


def test_verify_sha256(tmp_path):
    f = tmp_path / "f"
    f.write_bytes(b"hello")
    assert verify_sha256(f, sha(b"hello").upper())
    assert not verify_sha256(f, "0" * 64)


def test_install_rejects_bad_checksum(tmp_path):
    with pytest.raises(ToolInstallError):
        install_tool(spec(sha256="0" * 64), tmp_path, lambda f: None, fetch=fake(b"payload"))
    assert not any(tmp_path.iterdir())  # nothing left behind


def test_install_plain_binary_with_pinned_hash(tmp_path):
    install_tool(spec(sha256=sha(b"payload")), tmp_path, lambda f: None, fetch=fake(b"payload"))
    assert (tmp_path / "deno").read_bytes() == b"payload"


def test_install_uses_sha256_url(tmp_path):
    sums = f"{sha(b'payload')}  tool.bin\n{'1' * 64}  other\n".encode()
    f = fake({URL: b"payload", "https://example.invalid/SUMS": sums})
    install_tool(spec(sha256_url="https://example.invalid/SUMS"), tmp_path, lambda p: None, fetch=f)
    assert (tmp_path / "deno").read_bytes() == b"payload"
    assert "https://example.invalid/SUMS" in f.calls


def test_install_sha256_url_without_matching_entry_fails(tmp_path):
    f = fake(
        {
            URL: b"payload",
            "https://example.invalid/SUMS": f"{'1' * 64}  other\n{'2' * 64}  x\n".encode(),
        }
    )
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(sha256_url="https://example.invalid/SUMS"), tmp_path, lambda p: None, fetch=f
        )
    assert not any(tmp_path.iterdir())


def test_install_extracts_zip_member_and_marks_executable(tmp_path):
    data = make_zip({"readme.txt": b"hi", "bin/deno": b"BINARY"})
    install_tool(
        spec(archive="zip", sha256=sha(data), member="deno"),
        tmp_path,
        lambda f: None,
        fetch=fake(data),
    )
    assert (tmp_path / "deno").read_bytes() == b"BINARY"  # matched by basename
    if sys.platform != "win32":
        assert os.access(tmp_path / "deno", os.X_OK)


def test_install_zip_exact_member_preferred_over_basename(tmp_path):
    data = make_zip({"a/deno": b"WRONG", "deno": b"RIGHT"})
    install_tool(spec(archive="zip", sha256=sha(data)), tmp_path, lambda f: None, fetch=fake(data))
    assert (tmp_path / "deno").read_bytes() == b"RIGHT"


def test_install_zip_missing_member_fails_cleanly(tmp_path):
    data = make_zip({"other": b"x"})
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(archive="zip", sha256=sha(data)), tmp_path, lambda f: None, fetch=fake(data)
        )
    assert not (tmp_path / "deno").exists()


def test_install_zip_slip_member_never_escapes(tmp_path):
    target = tmp_path / "bin"
    target.mkdir()
    data = make_zip({"../../evil": b"EVIL"})
    install_tool(
        spec(archive="zip", sha256=sha(data), member="../../evil", filename="deno"),
        target,
        lambda f: None,
        fetch=fake(data),
    )
    assert (target / "deno").read_bytes() == b"EVIL"
    assert not (tmp_path.parent / "evil").exists() and not (tmp_path / "evil").exists()


def test_install_rejects_filename_with_path_parts(tmp_path):
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(filename="../deno", sha256=sha(b"p")), tmp_path, lambda f: None, fetch=fake(b"p")
        )


def test_install_extracts_tar_xz(tmp_path):
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tf:
        info = tarfile.TarInfo("pkg/bin/ffmpeg")
        info.size = 3
        tf.addfile(info, io.BytesIO(b"abc"))
    data = buf.getvalue()
    s = spec(name="ffmpeg", filename="ffmpeg", member="ffmpeg", archive="tar.xz", sha256=sha(data))
    install_tool(s, tmp_path, lambda f: None, fetch=fake(data))
    assert (tmp_path / "ffmpeg").read_bytes() == b"abc"


def test_install_reports_progress(tmp_path):
    payload = os.urandom(300_000)
    seen: list[float] = []
    install_tool(spec(sha256=sha(payload)), tmp_path, seen.append, fetch=fake(payload))
    assert seen[-1] == 1.0
    assert seen == sorted(seen) and len(set(seen)) == len(seen) and len(seen) > 2
    assert all(0 <= f <= 1 for f in seen)


def test_install_progress_without_content_length_stays_below_one_until_done(tmp_path):
    payload = os.urandom(600_000)
    seen: list[float] = []
    install_tool(
        spec(sha256=sha(payload)), tmp_path, seen.append, fetch=fake(payload, with_length=False)
    )
    assert seen[-1] == 1.0
    assert all(f < 1.0 for f in seen[:-1])
    assert seen == sorted(seen)


def test_install_shares_downloaded_archive_between_specs(tmp_path):
    data = make_zip({"bin/ffmpeg": b"F", "bin/ffprobe": b"P"})
    f = fake(data)
    common = dict(archive="zip", sha256=sha(data))
    install_tool(
        spec(name="ffmpeg", filename="ffmpeg", member="ffmpeg", **common),
        tmp_path,
        lambda p: None,
        fetch=f,
    )
    install_tool(
        spec(name="ffprobe", filename="ffprobe", member="ffprobe", **common),
        tmp_path,
        lambda p: None,
        fetch=f,
    )
    assert len(f.calls) == 1
    assert (tmp_path / "ffmpeg").read_bytes() == b"F"
    assert (tmp_path / "ffprobe").read_bytes() == b"P"


def test_install_redownloads_when_cached_archive_removed(tmp_path):
    data = make_zip({"deno": b"D"})
    f = fake(data)
    s = spec(archive="zip", sha256=sha(data))
    install_tool(s, tmp_path, lambda p: None, fetch=f)
    cleanup_tmp(tmp_path)
    install_tool(s, tmp_path, lambda p: None, fetch=f)
    assert len(f.calls) == 2


def test_cleanup_tmp_removes_tmp_dir(tmp_path):
    data = make_zip({"deno": b"D"})
    install_tool(spec(archive="zip", sha256=sha(data)), tmp_path, lambda p: None, fetch=fake(data))
    assert (tmp_path / ".tmp").exists()
    cleanup_tmp(tmp_path)
    assert not (tmp_path / ".tmp").exists()
    assert (tmp_path / "deno").exists()
    cleanup_tmp(tmp_path)  # idempotent


def test_install_network_error_becomes_tool_install_error(tmp_path):
    def raising(req, timeout=None):
        raise URLError("offline")

    with pytest.raises(ToolInstallError):
        install_tool(spec(sha256="0" * 64), tmp_path, lambda p: None, fetch=raising)
    assert not any(tmp_path.iterdir())


def test_install_mac_retries_after_codesign(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    calls: list[list[str]] = []
    results = iter([1, 0, 0])  # --version fails, codesign ok, --version ok

    def run(args):
        calls.append(args)
        return next(results)

    install_tool(spec(sha256=sha(b"p")), tmp_path, lambda f: None, fetch=fake(b"p"), run=run)
    staged = calls[0][0]
    assert Path(staged).parent == tmp_path / ".tmp"  # checked before replacing into place
    assert calls == [
        [staged, "--version"],
        ["codesign", "--force", "-s", "-", staged],
        [staged, "--version"],
    ]
    assert (tmp_path / "deno").read_bytes() == b"p"


def test_install_mac_skips_codesign_when_binary_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    calls: list[list[str]] = []

    def run(args):
        calls.append(args)
        return 0

    install_tool(
        spec(name="ffmpeg", filename="ffmpeg", sha256=sha(b"p")),
        tmp_path,
        lambda f: None,
        fetch=fake(b"p"),
        run=run,
    )
    assert len(calls) == 1 and calls[0][1:] == ["-version"]


def test_install_mac_fails_if_still_broken_after_codesign(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(sha256=sha(b"p")), tmp_path, lambda f: None, fetch=fake(b"p"), run=lambda a: 1
        )


def test_install_does_not_run_binary_off_mac(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    def run(args):
        raise AssertionError("must not run")

    install_tool(spec(sha256=sha(b"p")), tmp_path, lambda f: None, fetch=fake(b"p"), run=run)


def _paths(tmp_path: Path, create: bool = True) -> ToolPaths:
    p = ToolPaths(tmp_path / "yt-dlp", tmp_path / "ffmpeg", tmp_path / "ffprobe", tmp_path / "deno")
    if create:
        for f in (p.ytdlp, p.ffmpeg, p.ffprobe, p.deno):
            f.write_bytes(b"x")
    return p


def test_check_tools_flags_broken(tmp_path):
    paths = _paths(tmp_path)
    result = check_tools(paths, run=lambda a: 1 if "ffmpeg" in a[0] else 0)
    assert result["ffmpeg"] is False
    assert result == {"yt-dlp": True, "ffmpeg": False, "ffprobe": True, "deno": True}


def test_check_tools_missing_file_is_false_without_running(tmp_path):
    paths = _paths(tmp_path, create=False)

    def run(args):
        raise AssertionError("must not run")

    assert check_tools(paths, run=run) == {
        "yt-dlp": False,
        "ffmpeg": False,
        "ffprobe": False,
        "deno": False,
    }


def test_check_tools_uses_correct_version_flags(tmp_path):
    seen = {}
    paths = _paths(tmp_path)
    check_tools(paths, run=lambda a: seen.setdefault(Path(a[0]).name, a[1:]) and 0)
    assert seen == {
        "yt-dlp": ["--version"],
        "ffmpeg": ["-version"],
        "ffprobe": ["-version"],
        "deno": ["--version"],
    }


def test_run_quiet_never_raises(tmp_path):
    assert _REAL_RUN_QUIET([str(tmp_path / "missing")]) != 0
    assert _REAL_RUN_QUIET([sys.executable, "-c", "pass"]) == 0
    assert _REAL_RUN_QUIET([sys.executable, "-c", "raise SystemExit(3)"]) == 3


def test_run_quiet_timeout_is_nonzero(monkeypatch):
    import subprocess

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("x", 15)

    monkeypatch.setattr(subprocess, "run", boom)
    assert _REAL_RUN_QUIET(["x"]) != 0


def test_update_args_channel(tmp_path):
    paths = _paths(tmp_path, create=False)
    assert update_ytdlp_args(paths, "nightly")[1:] == ["--update-to", "nightly"]
    assert update_ytdlp_args(paths, "stable") == [str(paths.ytdlp), "--update-to", "stable"]


def test_mac_broken_binary_never_replaces_working_one(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    (tmp_path / "deno").write_bytes(b"OLD")
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(sha256=sha(b"new")), tmp_path, lambda f: None, fetch=fake(b"new"), run=lambda a: 1
        )
    assert (tmp_path / "deno").read_bytes() == b"OLD"


def test_install_replace_failure_keeps_old_binary(tmp_path, monkeypatch):
    (tmp_path / "deno").write_bytes(b"OLD")

    def locked(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(ToolInstallError):
        install_tool(spec(sha256=sha(b"new")), tmp_path, lambda f: None, fetch=fake(b"new"))
    assert (tmp_path / "deno").read_bytes() == b"OLD"
    assert not list((tmp_path / ".tmp").glob("*.out")) if (tmp_path / ".tmp").exists() else True


def test_bad_hash_zip_never_reaches_extraction(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("extracted before verifying")

    monkeypatch.setattr(tools, "_extract", boom)
    data = make_zip({"deno": b"D"})
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(archive="zip", sha256="0" * 64), tmp_path, lambda f: None, fetch=fake(data)
        )
    assert not any(tmp_path.iterdir())


def test_ambiguous_basename_member_is_rejected(tmp_path):
    data = make_zip({"a/deno": b"1", "b/deno": b"2"})
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(archive="zip", sha256=sha(data)), tmp_path, lambda f: None, fetch=fake(data)
        )
    assert not (tmp_path / "deno").exists()


def test_corrupt_archives_become_tool_install_error(tmp_path):
    for archive in ("zip", "tar.xz"):
        data = b"this is not an archive at all"
        with pytest.raises(ToolInstallError):
            install_tool(
                spec(archive=archive, sha256=sha(data)), tmp_path, lambda f: None, fetch=fake(data)
            )


def test_extraction_runtime_errors_are_wrapped(tmp_path, monkeypatch):
    import lzma
    import zlib

    data = make_zip({"deno": b"D"})
    for exc in (
        RuntimeError("x"),
        NotImplementedError("x"),
        zlib.error("x"),
        lzma.LZMAError("x"),
        EOFError(),
    ):

        def boom(*a, _exc=exc, **k):
            raise _exc

        monkeypatch.setattr(tools, "_extract", boom)
        with pytest.raises(ToolInstallError):
            install_tool(
                spec(archive="zip", sha256=sha(data)), tmp_path, lambda f: None, fetch=fake(data)
            )


def test_tampered_cached_archive_is_redownloaded(tmp_path):
    data = make_zip({"deno": b"D"})
    f = fake(data)
    s = spec(archive="zip", sha256=sha(data))
    install_tool(s, tmp_path, lambda p: None, fetch=f)
    (cached,) = tools._DOWNLOADS.values()
    cached.write_bytes(b"tampered")
    install_tool(s, tmp_path, lambda p: None, fetch=f)
    assert len(f.calls) == 2
    assert (tmp_path / "deno").read_bytes() == b"D"


def test_http_client_errors_become_tool_install_error(tmp_path):
    import http.client

    def raising(req, timeout=None):
        raise http.client.IncompleteRead(b"")

    with pytest.raises(ToolInstallError):
        install_tool(spec(sha256="0" * 64), tmp_path, lambda p: None, fetch=raising)
    with pytest.raises(ToolInstallError):
        install_tool(
            spec(sha256_url="https://example.invalid/SUMS"), tmp_path, lambda p: None, fetch=raising
        )
    assert not any(tmp_path.iterdir())


def test_incomplete_read_mid_download_becomes_tool_install_error(tmp_path):
    import http.client

    class Broken(FakeResponse):
        def read(self, n=-1):
            raise http.client.IncompleteRead(b"x")

    with pytest.raises(ToolInstallError):
        install_tool(
            spec(sha256="0" * 64),
            tmp_path,
            lambda p: None,
            fetch=lambda r, timeout=None: Broken(b"abc"),
        )
    assert not any(tmp_path.iterdir())


YT = "https://github.com/yt-dlp/yt-dlp/releases"


def _ytdlp_spec():
    return spec(
        name="yt-dlp",
        filename="yt-dlp",
        url=f"{YT}/latest/download/yt-dlp_macos",
        sha256_url=f"{YT}/latest/download/SHA2-256SUMS",
    )


def test_ytdlp_latest_is_pinned_to_one_resolved_tag(tmp_path):
    payload = b"binary"
    api = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
    f = fake(
        {
            api: b'{"tag_name": "2026.12.01", "html_url": "https://x"}',
            f"{YT}/download/2026.12.01/yt-dlp_macos": payload,
            f"{YT}/download/2026.12.01/SHA2-256SUMS": f"{sha(payload)}  yt-dlp_macos\n".encode(),
        }
    )

    def fetch(req, timeout=None):
        return f(req, timeout=30)  # the fake asserts the transfer timeout

    install_tool(_ytdlp_spec(), tmp_path, lambda p: None, fetch=fetch)
    assert (tmp_path / "yt-dlp").read_bytes() == payload
    assert not any("/latest/download/" in u for u in f.calls)


def test_ytdlp_falls_back_to_latest_when_tag_unresolvable(tmp_path):
    payload = b"binary"
    f = fake(
        {
            f"{YT}/latest/download/yt-dlp_macos": payload,
            f"{YT}/latest/download/SHA2-256SUMS": f"{sha(payload)}  yt-dlp_macos\n".encode(),
        }
    )

    def fetch(req, timeout=None):
        if "api.github.com" in req.full_url:
            raise URLError("rate limited")
        return f(req, timeout=30)

    install_tool(_ytdlp_spec(), tmp_path, lambda p: None, fetch=fetch)
    assert (tmp_path / "yt-dlp").read_bytes() == payload


def test_manifest_mac_deno_hashes_are_pinned():
    for key in ("mac-arm64", "mac-x64"):
        (deno,) = [t for t in load_manifest(key) if t.name == "deno"]
        assert deno.sha256 and len(deno.sha256) == 64 and deno.sha256_url is None


# --- installed versions ---------------------------------------------------------------


def test_successful_install_records_the_manifest_version(tmp_path):
    install_tool(spec(version="2.9.9", sha256=sha(b"p")), tmp_path, lambda f: None,
                 fetch=fake(b"p"))
    install_tool(spec(name="ffmpeg", filename="ffmpeg", version="9.1", sha256=sha(b"p")),
                 tmp_path, lambda f: None, fetch=fake(b"p"))
    assert recorded_versions(tmp_path) == {"deno": "2.9.9", "ffmpeg": "9.1"}
    install_tool(spec(version="3.0.0", sha256=sha(b"p")), tmp_path, lambda f: None,
                 fetch=fake(b"p"))
    assert recorded_versions(tmp_path) == {"deno": "3.0.0", "ffmpeg": "9.1"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["deno", "ffmpeg", "versions.json"]


def test_failed_install_records_nothing(tmp_path):
    with pytest.raises(ToolInstallError):
        install_tool(spec(sha256="0" * 64), tmp_path, lambda f: None, fetch=fake(b"p"))
    assert recorded_versions(tmp_path) == {}


def test_ytdlp_records_the_manifest_version_not_the_tag(tmp_path):
    payload = b"binary"
    api = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
    f = fake({
        api: b'{"tag_name": "2026.12.01", "html_url": "https://x"}',
        f"{YT}/download/2026.12.01/yt-dlp_macos": payload,
        f"{YT}/download/2026.12.01/SHA2-256SUMS": f"{sha(payload)}  yt-dlp_macos\n".encode(),
    })
    install_tool(replace(_ytdlp_spec(), version="latest"), tmp_path, lambda p: None,
                 fetch=lambda req, timeout=None: f(req, timeout=30))
    assert recorded_versions(tmp_path) == {"yt-dlp": "latest"}


@pytest.mark.parametrize("content", ["{bad", "[1]", '{"deno": 5}'])
def test_recorded_versions_tolerates_a_bad_file(tmp_path, content):
    (tmp_path / "versions.json").write_text(content, encoding="utf-8")
    assert recorded_versions(tmp_path) == {}


def test_needs_update_compares_pinned_versions_and_skips_latest(tmp_path):
    manifest = [
        spec(name="yt-dlp", version="latest"),
        spec(name="ffmpeg", version="9.1"),
        spec(name="ffprobe", version="9.1"),
        spec(name="deno", version="2.9.9"),
    ]
    assert needs_update(tmp_path, manifest) == ["ffmpeg", "ffprobe", "deno"]  # no record
    (tmp_path / "versions.json").write_text(
        '{"yt-dlp": "2020.01.01", "ffmpeg": "9.1", "ffprobe": "8.0", "deno": "2.9.9"}',
        encoding="utf-8")
    assert needs_update(tmp_path, manifest) == ["ffprobe"]
