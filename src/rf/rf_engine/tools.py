"""Download, verify, install and health-check the external tools.

Everything is checksum-verified before extraction; nothing here ships binaries.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import uuid
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from rf_engine.config import APP_ID, VERSION, ToolPaths
from rf_engine.updates import latest_release

MANIFEST_PATH = Path(__file__).with_name("tools_manifest.json")
TMP_DIRNAME = ".tmp"
VERSIONS_FILE = "versions.json"  # {tool name: manifest version} of what is installed
LATEST = "latest"  # manifest version of a tool that updates itself (yt-dlp)
CHUNK = 64 * 1024
READ_TIMEOUT = 30
VERSION_TIMEOUT = 15
_CREATE_NO_WINDOW = 0x08000000
_SUMS_LINE = re.compile(r"^([0-9a-fA-F]+)\s+\*?(.+?)\s*$")
_BARE_HASH = re.compile(r"^[0-9a-fA-F]+$")
_LATEST_RE = re.compile(r"^(https://github\.com/[^/]+/[^/]+)/releases/latest/download/")
_NET_ERRORS = (OSError, ValueError, http.client.HTTPException)
_UNPACK_ERRORS = (
    OSError,
    RuntimeError,
    NotImplementedError,
    EOFError,
    KeyError,
    zlib.error,
    lzma.LZMAError,
    zipfile.BadZipFile,
    tarfile.TarError,
)

# (url, expected sha256) -> verified archive still on disk in tools_dir/.tmp
_DOWNLOADS: dict[tuple[str, str], Path] = {}


class ToolInstallError(RuntimeError):
    """A tool could not be downloaded, verified or installed."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    version: str
    url: str
    sha256: str | None
    sha256_url: str | None
    archive: str  # "none" | "zip" | "tar.xz"
    member: str
    filename: str


def load_manifest(platform_key: str) -> list[ToolSpec]:
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return [
        ToolSpec(
            name=e["name"],
            version=e["version"],
            url=e["url"],
            sha256=e.get("sha256"),
            sha256_url=e.get("sha256_url"),
            archive=e["archive"],
            member=e["member"],
            filename=e["filename"],
        )
        for e in data[platform_key]
    ]


def tool_paths(tools_dir: Path) -> ToolPaths:
    ext = ".exe" if sys.platform == "win32" else ""
    return ToolPaths(
        ytdlp=tools_dir / f"yt-dlp{ext}",
        ffmpeg=tools_dir / f"ffmpeg{ext}",
        ffprobe=tools_dir / f"ffprobe{ext}",
        deno=tools_dir / f"deno{ext}",
    )


def parse_sha256sums(text: str, filename: str) -> str | None:
    """Find the lowercase hash for filename in a sha256sum-style listing.

    A single bare-hash line yields that hash; otherwise the entry's name must match.
    """
    entries: list[tuple[str, str | None]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = _SUMS_LINE.match(line)
        if match:
            entries.append((match.group(1).lower(), match.group(2)))
        elif _BARE_HASH.match(line):
            entries.append((line.lower(), None))
    for digest, name in entries:
        if name is not None and name.replace("\\", "/").rsplit("/", 1)[-1] == filename:
            return digest
    if len(entries) == 1 and entries[0][1] is None:
        return entries[0][0]
    return None


def verify_sha256(path: Path, expected: str) -> bool:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest() == expected.strip().lower()


def _request(url: str) -> Request:
    return Request(url, headers={"User-Agent": f"{APP_ID}/{VERSION}"})


def _url_basename(url: str) -> str:
    return urlsplit(url).path.rsplit("/", 1)[-1]


def _expected_hash(spec: ToolSpec, fetch: Callable) -> str:
    if spec.sha256:
        return spec.sha256.strip().lower()
    if not spec.sha256_url:
        raise ToolInstallError(f"No checksum is published for {spec.name}.")
    try:
        with fetch(_request(spec.sha256_url), timeout=READ_TIMEOUT) as response:
            text = response.read().decode("utf-8", errors="replace")
    except _NET_ERRORS as exc:
        raise ToolInstallError(f"Could not fetch the checksum for {spec.name}: {exc}") from exc
    digest = parse_sha256sums(text, _url_basename(spec.url))
    if digest is None:
        raise ToolInstallError(f"The checksum list has no entry for {_url_basename(spec.url)}.")
    return digest


def _download(url: str, dest: Path, fetch: Callable, on_progress: Callable[[float], None]) -> None:
    last = -1.0

    def report(fraction: float) -> None:
        nonlocal last
        fraction = max(0.0, min(fraction, 1.0))
        if fraction > last:
            last = fraction
            on_progress(fraction)

    with fetch(_request(url), timeout=READ_TIMEOUT) as response:
        try:
            total = int(response.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            total = 0
        done = 0
        with open(dest, "wb") as out:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if total > 0:
                    report(min(done / total, 0.99))
                else:  # unknown size: asymptotic estimate that never reaches 1
                    report(0.99 * done / (done + 8 * 1024 * 1024))
    on_progress(1.0)


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _rmdir_if_empty(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def _extract(archive: Path, spec: ToolSpec, out_path: Path) -> None:
    """Copy spec.member out of the archive into out_path (a fixed, safe path)."""
    if spec.archive == "zip":
        with zipfile.ZipFile(archive) as zf:
            names = [i.filename for i in zf.infolist() if not i.is_dir()]
            chosen = _pick_member(names, spec.member)
            with zf.open(chosen) as src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
    elif spec.archive == "tar.xz":
        with tarfile.open(archive, "r:xz") as tf:
            files = {m.name: m for m in tf.getmembers() if m.isfile()}
            member = files[_pick_member(list(files), spec.member)]
            src = tf.extractfile(member)
            if src is None:
                raise ToolInstallError(f"Could not read {spec.member} from the archive.")
            with src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
    else:
        raise ToolInstallError(f"Unknown archive type: {spec.archive}")


def _pick_member(names: list[str], member: str) -> str:
    if member in names:
        return member
    base = member.replace("\\", "/").rsplit("/", 1)[-1]
    matches = [n for n in names if n.replace("\\", "/").rsplit("/", 1)[-1] == base]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ToolInstallError(f"{member} is ambiguous in the downloaded archive.")
    raise ToolInstallError(f"{member} was not found in the downloaded archive.")


def _version_args(path: Path, spec_name: str) -> list[str]:
    flag = "-version" if spec_name in ("ffmpeg", "ffprobe") else "--version"
    return [str(path), flag]


def run_quiet(args: list[str]) -> int:
    """Run args with output discarded; exit code, or 1 on timeout/OS error."""
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = _CREATE_NO_WINDOW
    try:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=VERSION_TIMEOUT,
            **kwargs,
        ).returncode
    except (OSError, subprocess.SubprocessError, ValueError):
        return 1


def _pin_latest(spec: ToolSpec, fetch: Callable) -> ToolSpec:
    """Turn a GitHub releases/latest URL pair into one pinned to a single resolved tag.

    Avoids a mismatch if a release lands between the binary and checksum requests.
    Falls back to the unpinned spec if the tag cannot be resolved.
    """
    match = _LATEST_RE.match(spec.url)
    if not match:
        return spec
    repo = match.group(1).removeprefix("https://github.com/")
    release = latest_release(repo, fetch=fetch)
    if release is None:
        return spec
    base = f"{match.group(1)}/releases/download/{release[0]}/"
    return replace(
        spec,
        version=release[0],
        url=_LATEST_RE.sub(base, spec.url),
        sha256_url=_LATEST_RE.sub(base, spec.sha256_url) if spec.sha256_url else None,
    )


def install_tool(
    spec: ToolSpec,
    tools_dir: Path,
    on_progress: Callable[[float], None],
    fetch: Callable = urlopen,
    run: Callable[[list[str]], int] | None = None,
) -> None:
    """Download, verify (before extracting), extract and atomically install spec."""
    run = run or run_quiet  # resolved at call time so tests can stub run_quiet
    if spec.filename != Path(spec.filename).name or spec.filename in ("", ".", ".."):
        raise ToolInstallError(f"Unsafe file name: {spec.filename!r}")
    tmp_dir = tools_dir / TMP_DIRNAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    manifest_version = spec.version
    spec = _pin_latest(spec, fetch)
    dest = tools_dir / spec.filename
    staged: list[Path] = []
    try:
        expected = _expected_hash(spec, fetch)
        key = (spec.url, expected)
        cached = _DOWNLOADS.get(key)
        if cached is not None and cached.exists() and verify_sha256(cached, expected):
            download = cached
            on_progress(1.0)
        else:
            download = tmp_dir / f"{uuid.uuid4().hex}.download"
            staged.append(download)
            try:
                _download(spec.url, download, fetch, on_progress)
            except _NET_ERRORS as exc:
                raise ToolInstallError(f"Download of {spec.name} failed: {exc}") from exc
            if not verify_sha256(download, expected):
                raise ToolInstallError(
                    f"The {spec.name} download failed its checksum and was discarded."
                )
            _DOWNLOADS[key] = download
            staged.remove(download)  # keep verified archive for reuse; cleanup_tmp removes it
        out_path = tmp_dir / f"{uuid.uuid4().hex}.out"
        staged.append(out_path)
        if spec.archive == "none":
            shutil.copyfile(download, out_path)
        else:
            try:
                _extract(download, spec, out_path)
            except ToolInstallError:
                raise
            except _UNPACK_ERRORS as exc:
                raise ToolInstallError(f"Could not unpack {spec.name}: {exc}") from exc
        if sys.platform != "win32":
            os.chmod(out_path, 0o755)
        if sys.platform == "darwin":
            _ensure_runs_on_mac(spec, out_path, run)  # before it can replace a working binary
        try:
            os.replace(out_path, dest)
        except OSError as exc:
            raise ToolInstallError(f"Could not install {spec.name} (is it in use?): {exc}") from exc
        staged.remove(out_path)
        _record_version(tools_dir, spec.name, manifest_version)
        if spec.archive == "none":
            _DOWNLOADS.pop(key, None)
            _safe_unlink(download)
    finally:
        for leftover in staged:
            _safe_unlink(leftover)
        _rmdir_if_empty(tmp_dir)


def _ensure_runs_on_mac(spec: ToolSpec, dest: Path, run: Callable[[list[str]], int]) -> None:
    args = _version_args(dest, spec.name)
    if run(args) == 0:
        return
    run(["codesign", "--force", "-s", "-", str(dest)])
    if run(args) != 0:
        raise ToolInstallError(f"{spec.name} does not run on this Mac.")


def recorded_versions(tools_dir: Path) -> dict[str, str]:
    """Manifest versions of the installed tools; {} if the record is missing or unreadable."""
    try:
        data = json.loads((tools_dir / VERSIONS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


def _record_version(tools_dir: Path, name: str, version: str) -> None:
    versions = recorded_versions(tools_dir)
    versions[name] = version
    path = tools_dir / VERSIONS_FILE
    tmp = path.with_name(f"{VERSIONS_FILE}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(versions, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:  # the tool itself is installed; it is just reinstalled next time
        _safe_unlink(tmp)


def needs_update(tools_dir: Path, manifest: list[ToolSpec]) -> list[str]:
    """Names of tools whose installed version is not the manifest's pinned one (or unknown).

    Tools pinned to "latest" are skipped: yt-dlp updates itself.
    """
    installed = recorded_versions(tools_dir)
    return [s.name for s in manifest if s.version != LATEST and installed.get(s.name) != s.version]


def cleanup_tmp(tools_dir: Path) -> None:
    """Remove downloaded archives and partial files."""
    tmp_dir = tools_dir / TMP_DIRNAME
    shutil.rmtree(tmp_dir, ignore_errors=True)
    for key in [k for k, p in _DOWNLOADS.items() if tmp_dir in p.parents]:
        del _DOWNLOADS[key]


def check_tools(paths: ToolPaths, run: Callable[[list[str]], int] = run_quiet) -> dict[str, bool]:
    """Report which tools exist and run; missing files are False without running."""
    result: dict[str, bool] = {}
    for name, path in (
        ("yt-dlp", paths.ytdlp),
        ("ffmpeg", paths.ffmpeg),
        ("ffprobe", paths.ffprobe),
        ("deno", paths.deno),
    ):
        result[name] = path.is_file() and run(_version_args(path, name)) == 0
    return result


def update_ytdlp_args(paths: ToolPaths, channel: str) -> list[str]:
    return [str(paths.ytdlp), "--update-to", channel]
