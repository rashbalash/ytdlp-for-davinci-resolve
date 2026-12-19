"""The YT-DLP Downloader window: UIManager widgets and events mapped onto WindowController.

Thin glue only; behaviour lives in rf_ui.controller. Default widget styling only (no custom
colours or fonts) so the window takes on Resolve's own look.
"""

from __future__ import annotations

import atexit
import html
import logging
import threading
import time

from rf_engine.config import APP_NAME
from rf_ui import diagnostics
from rf_ui.controller import WindowController
from rf_ui.dialogs import PLACEHOLDER, Dialogs, guarded
from rf_ui.importer import BIN_SEPARATOR
from rf_ui.main_layout import AUDIO_FORMATS, PRESETS, READY_WIDGETS, build_layout
from rf_ui.services import AppPaths
from rf_ui.settings_dialog import SettingsDialog
from rf_ui.view_model import text_bar

log = logging.getLogger("ytdlp_for_resolve")

WINDOW_ID = "YtdlpForResolveMain"
TIMER_ID = "YtdlpForResolveTick"
TICK_MS = 200
_MIN_TICK_GAP = 0.15  # ignore a duplicate delivery of the same timer event
_LOGGED_TICKS = 3  # log the first few ticks: proves the timer runs inside Resolve
WATCHDOG_SECONDS = 5.0
# Resolve keeps Python's GIL while its event loop waits, so worker threads only run while
# the UI thread is in Python. Each tick sleeps this long while work is in flight, which
# releases the GIL and lets downloads and set-up run at full speed.
WORKER_YIELD = 0.12


def _start_watchdog(state: dict, ctl) -> None:
    """Log, from a worker thread, whether the timer ticked and set-up finished.

    The line itself shows worker threads run inside Resolve; its contents show whether
    the timer delivers ticks.
    """
    def watch() -> None:
        time.sleep(WATCHDOG_SECONDS)
        if not state["closed"]:
            log.info("Watchdog after %.0f s: %d timer ticks, tools ready: %s",
                     WATCHDOG_SECONDS, state["ticks"], ctl.tools.ready)

    threading.Thread(target=watch, name="rf-watchdog", daemon=True).start()


class UIView:
    """Implements the controller's view interface on UIManager widgets."""

    def __init__(self, ui, fusion, items, relayout=lambda: None) -> None:
        self.ui = ui
        self.fusion = fusion
        self.items = items
        self._relayout = relayout
        self.muted = False
        self._audio = False
        self._ready = False
        self._range_allowed = True
        self._status = None
        self._retry_visible = False
        self._queue: list[tuple[str, str]] = []
        self._queue_items: list = []
        self.quality_options: list[int] = []
        queue = items["Queue"]
        queue.ColumnCount = 2
        header = queue.NewItem()
        header.Text[0] = "Link"
        header.Text[1] = "Status"
        queue.SetHeaderItem(header)

    def _set_hidden(self, changes: dict[str, bool]) -> None:
        """Show or hide widgets, then re-lay out the window: Resolve doesn't on its own, and
        a widget shown later is otherwise drawn over the top of the window."""
        changed = False
        for name, hidden in changes.items():
            widget = self.items[name]
            if bool(widget.Hidden) != hidden:
                widget.Hidden = hidden
                changed = True
        if changed:
            self._relayout()

    def _mute(self, fn) -> None:
        self.muted = True
        try:
            fn()
        finally:
            self.muted = False

    def apply_settings(self, s, qualities, quality) -> None:
        def apply() -> None:
            presets = [v for _, v in PRESETS]
            self.items["Preset"].CurrentIndex = (
                presets.index(s.preset) if s.preset in presets else 0)
            formats = [v for _, v in AUDIO_FORMATS]
            self.items["Audio"].CurrentIndex = (
                formats.index(s.audio_format) if s.audio_format in formats else 0)
            self.items["AddToTimeline"].Checked = bool(s.add_to_timeline)
        self._mute(apply)
        self.set_qualities(qualities, quality)

    def set_preset(self, value: str) -> None:
        presets = [v for _, v in PRESETS]
        if value in presets:
            self._mute(lambda: setattr(self.items["Preset"], "CurrentIndex", presets.index(value)))

    def set_ready(self, ready: bool) -> None:
        self._ready = ready
        for name in READY_WIDGETS:
            self.items[name].Enabled = ready
        self.items["TimeRange"].Enabled = ready and self._range_allowed
        self._apply_preset_enabled()

    def set_preset_controls(self, audio: bool) -> None:
        self._audio = audio
        self._apply_preset_enabled()

    def _apply_preset_enabled(self) -> None:
        self.items["Audio"].Enabled = self._ready and self._audio
        self.items["Quality"].Enabled = self._ready and not self._audio

    def set_status(self, text: str) -> None:
        if text != self._status:
            self._status = text
            self.items["Status"].Text = text

    def flush(self) -> None:
        self.items["Status"].Repaint()

    def set_progress(self, fraction) -> None:
        text = "" if fraction is None else text_bar(fraction)
        if self.items["Bar"].Text != text:
            self.items["Bar"].Text = text

    def set_cancel_enabled(self, enabled: bool) -> None:
        self.items["Cancel"].Enabled = enabled

    def set_retry_visible(self, visible: bool) -> None:
        if visible != self._retry_visible:  # called every tick: only touch it on a change
            self._retry_visible = visible
            self._set_hidden({"Retry": not visible})

    def set_preview(self, title: str, line: str) -> None:
        self.items["Title"].Text = title
        self.items["Info"].Text = line

    def set_thumbnail(self, path) -> None:
        self.items["Thumb"].Icon = self.ui.Icon({"File": str(path or PLACEHOLDER)})

    def set_queue(self, rows: list[tuple[str, str]]) -> None:
        if rows == self._queue:
            return
        tree = self.items["Queue"]
        if len(rows) != len(self._queue):
            tree.Clear()
            self._queue_items = []
            for _ in rows:
                item = tree.NewItem()
                tree.AddTopLevelItem(item)
                self._queue_items.append(item)
        for item, (title, status) in zip(self._queue_items, rows, strict=True):
            item.Text[0] = title
            item.Text[1] = status
        self._set_hidden({"Queue": len(rows) < 2})
        self._queue = list(rows)

    def set_qualities(self, options: list[int], selected: int,
                      labels: list[str] | None = None) -> None:
        def apply() -> None:
            combo = self.items["Quality"]
            combo.Clear()
            for label in labels or [f"{height}p" for height in options]:
                combo.AddItem(label)
            combo.CurrentIndex = options.index(selected) if selected in options else 0
        self.quality_options = list(options)
        self._mute(apply)

    def set_time_range(self, enabled: bool, tooltip: str, in_text, out_text) -> None:
        box = self.items["TimeRange"]
        self._range_allowed = enabled
        box.Enabled = enabled and self._ready
        box.ToolTip = tooltip
        if not enabled:
            self._mute(lambda: setattr(box, "Checked", False))
            self.show_range_fields(False)
        if in_text is not None:
            self.items["In"].Text = in_text
        if out_text is not None:
            self.items["Out"].Text = out_text

    def show_range_fields(self, shown: bool) -> None:
        self._set_hidden(dict.fromkeys(("InLabel", "In", "OutLabel", "Out"), not shown))

    def set_size_hint(self, text) -> None:
        self.items["SizeHint"].Text = text or ""
        self._set_hidden({"SizeHint": not text})

    def set_bins(self, root, selected) -> None:
        def build() -> None:
            tree = self.items["Bins"]
            tree.Clear()
            if root is None:
                return
            self._add_bin(tree, None, root, tuple(selected or ()))
        self._mute(build)

    def _add_bin(self, tree, parent, node, selected: tuple[str, ...]) -> None:
        item = tree.NewItem()
        item.Text[0] = node.name
        if parent is None:
            tree.AddTopLevelItem(item)
        else:
            parent.AddChild(item)
        for child in node.children:
            self._add_bin(tree, item, child, selected)
        on_path = selected[: len(node.path)] == node.path
        item.Expanded = on_path or parent is None
        if node.path == selected:
            item.Selected = True

    def show_update_link(self, url: str) -> None:
        link = self.items["UpdateLink"]
        link.Text = f'<a href="{html.escape(url, quote=True)}">Update available</a>'
        self._set_hidden({"UpdateLink": False})

    def copy_to_clipboard(self, text: str) -> bool:
        try:
            result = self.fusion.SetClipboard(text)
        except Exception:  # noqa: BLE001 - the diagnostics file is the fallback
            log.info("Clipboard unavailable", exc_info=True)
            return False
        if isinstance(result, (tuple, list)):
            result = result[0] if result else False
        return bool(result)


def _bin_path(item) -> tuple[str, ...]:
    names = []
    while item:
        names.append(item.Text[0])
        item = item.Parent()
    return tuple(reversed(names))


def _already_open(ui) -> bool:
    try:
        windows = ui.FindWindows(WINDOW_ID) or {}
        for win in windows.values():
            if not win.Hidden:
                win.Show()
                win.Raise()
                win.ActivateWindow()
                return True
    except Exception:  # noqa: BLE001 - only a nicety; open a new window instead
        log.debug("FindWindows failed", exc_info=True)
    return False


def run(resolve, fusion, bmd) -> None:
    """Open the window and run its event loop until it is closed."""
    ui = fusion.UIManager
    if _already_open(ui):
        return
    paths = AppPaths.default()
    log_state = {"handler": diagnostics.setup_logging(paths.logs_dir)}
    try:
        _run_window(resolve, fusion, bmd, ui, paths, log_state)
    except Exception:
        log.exception("%s stopped with an error", APP_NAME)
        raise
    finally:
        _close_log(log_state)  # always release the log file


def _close_log(log_state: dict) -> None:
    if log_state["handler"] is not None:
        diagnostics.teardown_logging(log_state["handler"])
        log_state["handler"] = None


def _run_window(resolve, fusion, bmd, ui, paths: AppPaths, log_state: dict) -> None:
    log.info("%s window opened", APP_NAME)
    disp = bmd.UIDispatcher(ui)
    win = disp.AddWindow(
        {"ID": WINDOW_ID, "WindowTitle": APP_NAME, "Geometry": [120, 120, 560, 780]},
        build_layout(ui),
    )
    items = win.GetItems()
    for label, _ in PRESETS:
        items["Preset"].AddItem(label)
    for label, _ in AUDIO_FORMATS:
        items["Audio"].AddItem(label)
    view = UIView(ui, fusion, items, win.RecalcLayout)
    ctl = WindowController(view, resolve, paths)
    dialogs = Dialogs(ui, disp)
    state = {"closed": False, "active": False, "last_tick": 0.0, "ticks": 0}
    timer = ui.Timer({"ID": TIMER_ID, "Interval": TICK_MS})

    def close_log() -> None:
        _close_log(log_state)

    def at_exit() -> None:
        """Resolve quit with the window open: kill downloads and conversions, remove
        partial files. No window calls: the UI may already be torn down."""
        try:
            ctl.close_at_exit()
        except Exception:  # noqa: BLE001 - nothing may escape interpreter shutdown
            log.exception("Shutting down at exit failed")

    atexit.register(at_exit)

    def finish() -> None:
        if state["closed"]:
            return
        state["closed"] = True
        atexit.unregister(at_exit)
        timer.Stop()
        ctl.close()
        dialogs.hide_all()
        settings.hide()
        log.info("%s window closed", APP_NAME)
        close_log()
        win.Hide()
        disp.ExitLoop()

    def open_logs() -> None:
        try:
            diagnostics.open_folder(paths.logs_dir)
        except OSError as exc:
            dialogs.message(APP_NAME, f"Couldn't open {paths.logs_dir}: {exc}")

    def uninstall_confirmed(remove_data: bool) -> None:
        settings.hide()  # commits pending fields now, so nothing re-creates app data later
        message = ctl.uninstall(remove_data, close_log)
        if message is None:  # refused (set-up or update running); the status line says why
            return
        state["closed"] = True
        atexit.unregister(at_exit)
        timer.Stop()
        dialogs.hide_all()
        win.Hide()
        dialogs.message(APP_NAME, message, on_close=disp.ExitLoop)

    settings = SettingsDialog(ui, disp, fusion, ctl, open_logs, dialogs.about,
                              lambda: dialogs.confirm_uninstall(uninstall_confirmed))

    def unless_muted(fn):
        return guarded(lambda ev: None if view.muted else fn(ev))

    def on_tick(ev=None) -> None:
        now = time.monotonic()
        if state["closed"] or now - state["last_tick"] < _MIN_TICK_GAP:
            return
        state["last_tick"] = now
        state["ticks"] += 1
        if state["ticks"] <= _LOGGED_TICKS:
            log.info("Timer tick %d", state["ticks"])
        ctl.on_timer()
        if ctl.needs_worker_time():
            time.sleep(WORKER_YIELD)
        active = bool(win.IsActiveWindow())
        if active and not state["active"]:
            ctl.window_activated()
        state["active"] = active

    def selected_bin_label() -> str:
        path = ctl.settings.bin_path
        return BIN_SEPARATOR.join(path) if path else "the current bin"

    def range_args() -> tuple[bool, str, str]:
        return bool(items["TimeRange"].Checked), items["In"].Text, items["Out"].Text

    on = win.On
    on[WINDOW_ID].Close = guarded(lambda ev: finish())
    on["Fetch"].Clicked = guarded(lambda ev: ctl.fetch(items["Urls"].Text))
    on["Urls"].ReturnPressed = guarded(lambda ev: ctl.fetch(items["Urls"].Text))
    on["Download"].Clicked = guarded(lambda ev: ctl.download(items["Urls"].Text, *range_args()))
    on["Cancel"].Clicked = guarded(lambda ev: ctl.cancel())
    on["Retry"].Clicked = guarded(lambda ev: ctl.retry_failed())
    on["Preset"].CurrentIndexChanged = unless_muted(
        lambda ev: ctl.set_preset(PRESETS[int(items["Preset"].CurrentIndex)][1]))
    on["Quality"].CurrentIndexChanged = unless_muted(
        lambda ev: ctl.set_quality(view.quality_options[int(items["Quality"].CurrentIndex)]))
    on["Audio"].CurrentIndexChanged = unless_muted(
        lambda ev: ctl.set_audio_format(AUDIO_FORMATS[int(items["Audio"].CurrentIndex)][1]))
    on["AddToTimeline"].Clicked = unless_muted(
        lambda ev: ctl.set_add_to_timeline(bool(items["AddToTimeline"].Checked)))
    on["TimeRange"].Clicked = unless_muted(
        lambda ev: view.show_range_fields(bool(items["TimeRange"].Checked)))
    on["Bins"].ItemClicked = unless_muted(lambda ev: ctl.select_bin(_bin_path(ev["item"])))
    on["RefreshBins"].Clicked = guarded(lambda ev: ctl.refresh_bins())
    on["NewBin"].Clicked = guarded(lambda ev: dialogs.new_bin(selected_bin_label(), ctl.new_bin))
    on["Settings"].Clicked = guarded(lambda ev: settings.show())
    on["UpdateYtdlp"].Clicked = guarded(lambda ev: ctl.update_ytdlp())
    on["Help"].Clicked = guarded(lambda ev: dialogs.help(ctl.copy_diagnostics, open_logs))

    # Register the timer's Timeout on every route Resolve might deliver it by (on_tick
    # ignores a duplicate delivery): by element ID on the dispatcher and the window, and
    # the dispatcher's catch-all Timeout.
    tick = guarded(lambda ev: on_tick(ev))
    disp.On[TIMER_ID].Timeout = tick
    on[TIMER_ID].Timeout = tick
    try:
        disp.On.Timeout = tick
    except Exception:  # noqa: BLE001 - optional route
        log.debug("No catch-all Timeout route", exc_info=True)

    view.set_progress(None)
    ctl.start()
    win.Show()
    timer.Start()
    _start_watchdog(state, ctl)
    try:
        disp.RunLoop()
    finally:
        if not state["closed"]:
            finish()
