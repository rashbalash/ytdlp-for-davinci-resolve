"""Tool self-check, first-run set-up / repair, and the yt-dlp and add-on update checks.

Runs on the UI thread; downloads, installs and updates go to Background workers. The host is
the WindowController (see the members used in __init__'s docstring).
"""

from __future__ import annotations

import logging

from rf_engine import config, updates
from rf_engine.config import GITHUB_REPO, VERSION
from rf_ui import background

log = logging.getLogger("ytdlp_for_resolve")

STATUS_CHECKING = "Checking download tools…"
STATUS_SETUP_FAILED = (
    "Set-up didn't finish. Check your internet connection, then use Settings › Repair tools."
)
STATUS_UNSUPPORTED = "This computer isn't supported (Windows x64 or macOS only)."
STATUS_UPDATING = "Updating yt-dlp…"
STATUS_BUSY_SETUP = "Wait for the current update or set-up to finish."
UPDATE_FAILED = "Couldn't update yt-dlp: {detail}"
TOOL_DOES_NOT_RUN = "A tool doesn't run after installing."


class ToolsFlow:
    def __init__(self, host) -> None:
        """host provides: services, paths, tool_paths, settings, view, bg, stop,
        save_settings(), render(), notify(text) and on_tools_ready()."""
        self.host = host
        self.ready = False
        self.updating = False
        self._setup: tuple[str, float] | None = None
        self._failed: str | None = None

    @property
    def busy(self) -> bool:
        return self._setup is not None or self.updating

    def status(self) -> tuple[str, float | None] | None:
        """(text, progress) while this flow owns the status line, else None."""
        if self._setup is not None:
            label, fraction = self._setup
            return f"{label} · {round(fraction * 100)}%", fraction
        if self._failed is not None:
            return self._failed, None
        if not self.ready:
            return STATUS_CHECKING, None
        if self.updating:
            return STATUS_UPDATING, None
        return None

    # --- check and set-up ---------------------------------------------------------------

    def check(self) -> None:
        h = self.host

        def work() -> tuple[dict[str, bool], list[str]]:  # worker thread
            state, outdated = h.services.check_tools(h.tool_paths), self._outdated()
            log.info("Tool check: %s, outdated: %s", state, outdated)
            return state, outdated

        h.bg.run(work, self._on_checked, lambda exc: self._fail(str(exc)))

    def _outdated(self) -> list[str]:
        """Installed tools older (or newer) than this version's manifest pins (worker thread)."""
        h = self.host
        try:
            return h.services.needs_update(h.paths.tools_dir, h.services.manifest())
        except config.UnsupportedPlatform:
            return []

    def _on_checked(self, result: tuple[dict[str, bool], list[str]]) -> None:
        state, outdated = result
        names = [name for name, ok in state.items() if not ok or name in outdated]
        log.info("Tool check reached the window; to install: %s", names or "nothing")
        if names:
            self.install(names)
        else:
            self._done()

    def all_names(self) -> list[str]:
        try:
            return [spec.name for spec in self.host.services.manifest()]
        except config.UnsupportedPlatform:
            return []

    def install(self, names: list[str]) -> None:
        h = self.host
        try:
            specs = [s for s in h.services.manifest() if s.name in names]
        except config.UnsupportedPlatform:
            self._fail(STATUS_UNSUPPORTED, plain=True)
            return
        self.ready = False
        self._failed = None
        self._setup = ("Setting up…", 0.0)
        h.view.set_ready(False)
        h.render()
        last = {"fraction": -1.0}

        def report(label: str, fraction: float) -> None:  # worker thread
            if fraction in (0.0, 1.0) or fraction - last["fraction"] >= 0.01:
                last["fraction"] = fraction
                h.bg.post(self._on_progress, label, fraction)

        def work() -> tuple[list[str], dict[str, bool]]:
            errors = background.install_tools(specs, h.paths.tools_dir, h.services.install_tool,
                                              h.services.cleanup_tmp, report, h.stop)
            return errors, h.services.check_tools(h.tool_paths)

        h.bg.run(work, self._on_installed, lambda exc: self._fail(str(exc)))

    def _on_progress(self, label: str, fraction: float) -> None:
        if self._setup is not None:
            self._setup = (label, fraction)
            self.host.render()

    def _on_installed(self, result: tuple[list[str], dict[str, bool]]) -> None:
        errors, state = result
        if all(state.values()):
            self._done()
        else:
            self._fail(errors[0] if errors else TOOL_DOES_NOT_RUN)

    def _fail(self, detail: str, plain: bool = False) -> None:
        self._setup = None
        self._failed = detail if plain else f"{STATUS_SETUP_FAILED}\n{detail}"
        self.host.view.set_ready(False)
        self.host.render()

    def _done(self) -> None:
        self._setup = None
        self._failed = None
        self.ready = True
        self.host.view.set_ready(True)
        self.host.on_tools_ready()
        self._maybe_check_updates()
        self.host.render()

    # --- updates ------------------------------------------------------------------------

    def _maybe_check_updates(self) -> None:
        h = self.host
        s = h.settings
        if not s.check_updates_on_launch:
            return
        if not updates.should_check(s.last_ytdlp_check, h.services.now()):
            return
        self.update_ytdlp(manual=False)
        h.bg.run(lambda: h.services.latest_release(GITHUB_REPO), self._on_release)

    def _on_release(self, release: tuple[str, str] | None) -> None:
        if release is not None and updates.is_newer(release[0], VERSION):
            self.host.view.show_update_link(release[1])

    def update_ytdlp(self, manual: bool) -> None:
        h = self.host
        self.updating = True
        h.render()
        channel = h.settings.ytdlp_channel
        h.bg.run(lambda: h.services.update_ytdlp(h.tool_paths, channel),
                 lambda result: self._on_updated(result, manual),
                 lambda exc: self._on_updated((1, str(exc)), manual))

    def _on_updated(self, result: tuple[int, str], manual: bool) -> None:
        h = self.host
        self.updating = False
        rc, output = result
        lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
        last = lines[-1] if lines else ""
        if rc == 0:
            h.settings.last_ytdlp_check = h.services.now().isoformat()
            h.save_settings()
            if manual:
                h.notify(last or "yt-dlp is up to date.")
        else:
            log.warning("yt-dlp update failed (%s): %s", rc, output)
            if manual:
                h.notify(UPDATE_FAILED.format(detail=last or f"exit code {rc}"))
        h.render()
