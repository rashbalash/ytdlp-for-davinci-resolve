import platform
import sys
from pathlib import Path

import pytest

from rf_engine import config


def _set_platform(monkeypatch, plat, machine):
    monkeypatch.setattr(sys, "platform", plat)
    monkeypatch.setattr(platform, "machine", lambda: machine)


def test_constants():
    assert config.APP_NAME == "YT-DLP Downloader"
    assert config.APP_ID == "YtdlpForResolve"
    assert config.VERSION == "0.1.0"


def test_platform_key_windows(monkeypatch):
    _set_platform(monkeypatch, "win32", "AMD64")
    assert config.platform_key() == "win-x64"


def test_platform_key_mac_arm(monkeypatch):
    _set_platform(monkeypatch, "darwin", "arm64")
    assert config.platform_key() == "mac-arm64"


def test_platform_key_mac_intel(monkeypatch):
    _set_platform(monkeypatch, "darwin", "x86_64")
    assert config.platform_key() == "mac-x64"


def test_platform_key_linux_raises(monkeypatch):
    _set_platform(monkeypatch, "linux", "x86_64")
    with pytest.raises(config.UnsupportedPlatform):
        config.platform_key()


def test_platform_key_windows_arm_raises(monkeypatch):
    _set_platform(monkeypatch, "win32", "ARM64")
    with pytest.raises(config.UnsupportedPlatform):
        config.platform_key()


def test_app_data_dir_windows(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "win32", "AMD64")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.app_data_dir() == tmp_path / "YtdlpForResolve"


def test_app_data_dir_mac(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "darwin", "arm64")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert (
        config.app_data_dir() == tmp_path / "Library" / "Application Support" / "YtdlpForResolve"
    )


def test_derived_paths(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "win32", "AMD64")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    base = tmp_path / "YtdlpForResolve"
    assert config.tools_dir() == base / "bin"
    assert config.logs_dir() == base / "logs"
    assert config.app_lib_dir() == base / "app"
    assert config.settings_path() == base / "settings.json"
    assert config.index_path() == base / "downloads.json"


def test_default_download_dir_mac(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "darwin", "arm64")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert config.default_download_dir() == tmp_path / "Movies" / "YT-DLP Downloader"


def test_default_download_dir_windows(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "win32", "AMD64")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert config.default_download_dir() == tmp_path / "Videos" / "YT-DLP Downloader"


def test_scripts_utility_dir_windows(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "win32", "AMD64")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert config.scripts_utility_dir() == (
        tmp_path
        / "Blackmagic Design"
        / "DaVinci Resolve"
        / "Support"
        / "Fusion"
        / "Scripts"
        / "Utility"
    )


def test_scripts_utility_dir_mac(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "darwin", "arm64")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert config.scripts_utility_dir() == (
        tmp_path
        / "Library"
        / "Application Support"
        / "Blackmagic Design"
        / "DaVinci Resolve"
        / "Fusion"
        / "Scripts"
        / "Utility"
    )


def test_default_best_codec(monkeypatch):
    _set_platform(monkeypatch, "darwin", "arm64")
    assert config.default_best_codec() == "prores"
    _set_platform(monkeypatch, "win32", "AMD64")
    assert config.default_best_codec() == "dnxhr"


def test_tool_paths_frozen(tmp_path):
    tp = config.ToolPaths(tmp_path / "a", tmp_path / "b", tmp_path / "c", tmp_path / "d")
    assert tp.ytdlp == tmp_path / "a"
    with pytest.raises(AttributeError):
        tp.ytdlp = tmp_path
