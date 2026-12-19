"""Constants and platform paths. The only place placeholders live."""

from __future__ import annotations

import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "YT-DLP Downloader"
APP_ID = "YtdlpForResolve"
AUTHOR = "Rashad Balashov"
GITHUB_REPO = "rashbalash/ytdlp-for-davinci-resolve"
VERSION = "0.1.0"


class UnsupportedPlatform(RuntimeError):
    """Raised on platforms other than Windows x64 and macOS."""


@dataclass(frozen=True)
class ToolPaths:
    ytdlp: Path
    ffmpeg: Path
    ffprobe: Path
    deno: Path


def _is_windows() -> bool:
    return sys.platform == "win32"


def _is_mac() -> bool:
    return sys.platform == "darwin"


def platform_key() -> str:
    machine = platform.machine().lower()
    if _is_windows() and machine in ("amd64", "x86_64"):
        return "win-x64"
    if _is_mac():
        if machine in ("arm64", "aarch64"):
            return "mac-arm64"
        if machine in ("x86_64", "amd64"):
            return "mac-x64"
    raise UnsupportedPlatform(f"Unsupported platform: {sys.platform} {platform.machine()}")


def app_data_dir() -> Path:
    if _is_windows():
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / APP_ID
    if _is_mac():
        return Path.home() / "Library" / "Application Support" / APP_ID
    raise UnsupportedPlatform(f"Unsupported platform: {sys.platform}")


def tools_dir() -> Path:
    return app_data_dir() / "bin"


def logs_dir() -> Path:
    return app_data_dir() / "logs"


def app_lib_dir() -> Path:
    return app_data_dir() / "app"


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def index_path() -> Path:
    return app_data_dir() / "downloads.json"


def default_download_dir() -> Path:
    if _is_mac():
        return Path.home() / "Movies" / APP_NAME
    return Path.home() / "Videos" / APP_NAME


def scripts_utility_dir() -> Path:
    if _is_windows():
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
        return (
            root
            / "Blackmagic Design"
            / "DaVinci Resolve"
            / "Support"
            / "Fusion"
            / "Scripts"
            / "Utility"
        )
    if _is_mac():
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "Blackmagic Design"
            / "DaVinci Resolve"
            / "Fusion"
            / "Scripts"
            / "Utility"
        )
    raise UnsupportedPlatform(f"Unsupported platform: {sys.platform}")


def default_best_codec() -> str:
    return "prores" if _is_mac() else "dnxhr"
