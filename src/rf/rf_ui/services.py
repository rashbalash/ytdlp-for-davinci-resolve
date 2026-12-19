"""App paths and the side-effecting services the window uses (all replaceable in tests)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rf_engine import config, tools, updates
from rf_engine.config import ToolPaths
from rf_engine.jobs import JobRunner
from rf_engine.uninstall import UninstallResult
from rf_engine.uninstall import uninstall as uninstall_addon
from rf_ui import background, diagnostics


@dataclass(frozen=True)
class AppPaths:
    settings: Path
    tools_dir: Path
    logs_dir: Path
    index: Path
    default_download_dir: Path

    @classmethod
    def default(cls) -> AppPaths:
        return cls(config.settings_path(), config.tools_dir(), config.logs_dir(),
                   config.index_path(), config.default_download_dir())


def _manifest() -> list[tools.ToolSpec]:
    return tools.load_manifest(config.platform_key())


def _now() -> datetime:
    return datetime.now(timezone.utc)  # noqa: UP017 - datetime.UTC needs 3.11; 3.10 best-effort


@dataclass
class Services:
    check_tools: Callable[[ToolPaths], dict[str, bool]] = tools.check_tools
    needs_update: Callable[[Path, list[tools.ToolSpec]], list[str]] = tools.needs_update
    manifest: Callable[[], list[tools.ToolSpec]] = _manifest
    install_tool: Callable[..., None] = tools.install_tool
    cleanup_tmp: Callable[[Path], None] = tools.cleanup_tmp
    update_ytdlp: Callable[[ToolPaths, str], tuple[int, str]] = background.update_ytdlp
    latest_release: Callable[[str], tuple[str, str] | None] = updates.latest_release
    fetch_thumbnail: Callable[[str, Path, Path], Path | None] = background.fetch_thumbnail
    tool_versions: Callable[[ToolPaths], dict[str, str]] = diagnostics.tool_versions
    uninstall: Callable[[bool], UninstallResult] = uninstall_addon
    make_runner: Callable[..., Any] = JobRunner
    now: Callable[[], datetime] = field(default=_now)
    spawn: Callable[[Callable[[], None]], None] = background.start_daemon_thread
