"""Small UIManager windows: message, New Bin, Help, About and the uninstall confirmation.

Windows are non-blocking and created once per session, then reused (hidden/shown). IDs carry
a per-session suffix so a window left over from an earlier run can never be picked up.
Default widget styling only.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from pathlib import Path

from rf_engine.config import APP_NAME
from rf_ui.view_model import about_text

log = logging.getLogger("ytdlp_for_resolve")

ASSETS = Path(__file__).resolve().parents[1] / "assets"
ICON = ASSETS / "icon.png"
PLACEHOLDER = ASSETS / "placeholder.png"
UNINSTALL_QUESTION = f"Remove {APP_NAME} from DaVinci Resolve?"
REMOVE_DATA_LABEL = "Also remove downloaded tools and settings"


def guarded(fn: Callable) -> Callable:
    """Wrap a UIManager event handler: it must never raise into Resolve (errors are logged)."""
    def handler(ev=None) -> None:
        try:
            fn(ev)
        except Exception:  # noqa: BLE001
            log.exception("Event handler failed")
    return handler


def _ok_row(ui, buttons):
    return ui.HGroup({"Weight": 0}, [ui.HGap(0, 1), *buttons])


class Dialogs:
    def __init__(self, ui, disp) -> None:
        self.ui = ui
        self.disp = disp
        self._suffix = uuid.uuid4().hex[:8]
        self._windows: dict[str, tuple[object, dict]] = {}
        self._callbacks: dict[str, Callable] = {}

    def _get(self, name: str, title: str, size: tuple[int, int], build):
        """(window, items) for name, building it (and its handlers) on first use."""
        if name not in self._windows:
            win_id = f"RF{name}{self._suffix}"
            win = self.disp.AddWindow(
                {"ID": win_id, "WindowTitle": title, "Geometry": [260, 260, *size]},
                build(self.ui),
            )
            win.On[win_id].Close = guarded(lambda ev: win.Hide())
            self._windows[name] = (win, win.GetItems())
            self._wire(name, win, win_id)
        return self._windows[name]

    def _wire(self, name: str, win, win_id: str) -> None:
        @guarded
        def hide(ev=None) -> None:
            win.Hide()

        def call(key: str, *, close: bool = True):
            @guarded
            def handler(ev=None) -> None:
                if close:
                    win.Hide()
                callback = self._callbacks.get(key)
                if callback is not None:
                    callback()
            return handler

        if name == "Message":  # closing with the title-bar button counts as OK
            win.On["OK"].Clicked = call("message")
            win.On[win_id].Close = call("message")
        elif name == "NewBin":
            win.On["Create"].Clicked = call("new_bin")
            win.On["Name"].ReturnPressed = call("new_bin")
            win.On["Cancel"].Clicked = hide
        elif name == "Uninstall":
            win.On["Uninstall"].Clicked = call("uninstall")
            win.On["Cancel"].Clicked = hide
        elif name == "Help":
            win.On["Diagnostics"].Clicked = call("diagnostics")
            win.On["Logs"].Clicked = call("logs")
            win.On["About"].Clicked = call("about")
            win.On["Close"].Clicked = hide
        elif name == "About":
            win.On["OK"].Clicked = hide

    @staticmethod
    def _present(win) -> None:
        win.Show()
        win.Raise()

    def hide_all(self) -> None:
        for win, _ in self._windows.values():
            win.Hide()

    # --- windows ------------------------------------------------------------------------

    def message(self, title: str, text: str, on_close: Callable[[], None] | None = None) -> None:
        win, items = self._get("Message", title, (420, 150), lambda ui: ui.VGroup([
            ui.Label({"ID": "Text", "WordWrap": True}),
            _ok_row(ui, [ui.Button({"ID": "OK", "Text": "OK", "Default": True})]),
        ]))
        win.WindowTitle = title
        items["Text"].Text = text
        self._callbacks["message"] = on_close
        self._present(win)

    def new_bin(self, parent_label: str, on_ok: Callable[[str], None]) -> None:
        win, items = self._get("NewBin", "New Bin", (360, 130), lambda ui: ui.VGroup([
            ui.Label({"ID": "Parent", "WordWrap": True}),
            ui.LineEdit({"ID": "Name", "PlaceholderText": "Bin name"}),
            _ok_row(ui, [ui.Button({"ID": "Cancel", "Text": "Cancel"}),
                         ui.Button({"ID": "Create", "Text": "Create", "Default": True})]),
        ]))
        items["Parent"].Text = f"New bin inside {parent_label}"
        items["Name"].Text = ""
        self._callbacks["new_bin"] = lambda: on_ok(items["Name"].Text)
        self._present(win)
        items["Name"].SetFocus()

    def about(self) -> None:
        win, _ = self._get("About", f"About {APP_NAME}", (480, 300), lambda ui: ui.VGroup([
            ui.HGroup([
                ui.Button({"ID": "Logo", "Flat": True, "Icon": ui.Icon({"File": str(ICON)}),
                           "IconSize": [48, 48], "MinimumSize": [56, 56],
                           "MaximumSize": [56, 56]}),
                ui.Label({"ID": "Text", "Text": about_text(), "WordWrap": True,
                          "OpenExternalLinks": True}),
            ]),
            _ok_row(ui, [ui.Button({"ID": "OK", "Text": "OK", "Default": True})]),
        ]))
        self._present(win)

    def help(self, on_diagnostics: Callable[[], None], on_open_logs: Callable[[], None]) -> None:
        win, _ = self._get("Help", "Help", (260, 170), lambda ui: ui.VGroup([
            ui.Button({"ID": "Diagnostics", "Text": "Copy diagnostics"}),
            ui.Button({"ID": "Logs", "Text": "Open log folder"}),
            ui.Button({"ID": "About", "Text": "About…"}),
            _ok_row(ui, [ui.Button({"ID": "Close", "Text": "Close"})]),
        ]))
        self._callbacks.update(diagnostics=on_diagnostics, logs=on_open_logs, about=self.about)
        self._present(win)

    def confirm_uninstall(self, on_confirm: Callable[[bool], None]) -> None:
        title = f"Uninstall {APP_NAME}"
        win, items = self._get("Uninstall", title, (400, 140), lambda ui: ui.VGroup([
            ui.Label({"Text": UNINSTALL_QUESTION, "WordWrap": True}),
            ui.CheckBox({"ID": "RemoveData", "Text": REMOVE_DATA_LABEL}),
            _ok_row(ui, [ui.Button({"ID": "Cancel", "Text": "Cancel", "Default": True}),
                         ui.Button({"ID": "Uninstall", "Text": "Uninstall"})]),
        ]))
        items["RemoveData"].Checked = False
        self._callbacks["uninstall"] = lambda: on_confirm(bool(items["RemoveData"].Checked))
        self._present(win)
