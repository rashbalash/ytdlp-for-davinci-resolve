"""Settings window (spec 5.8). Every change is saved at once through the controller."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable

from rf_engine.config import APP_NAME, default_best_codec

log = logging.getLogger("resolve_fetch")

CHANNELS = [("Stable", "stable"), ("Nightly", "nightly")]
CODECS = [("ProRes 422", "prores"), ("DNxHR HQ", "dnxhr")]
PATTERN_HINT = "Use {title}, {id}, {uploader} and {date}."
_LABEL_WIDTH = 150


def _row(ui, label: str, *widgets):
    return ui.HGroup({"Weight": 0}, [
        ui.Label({"Text": label, "MinimumSize": [_LABEL_WIDTH, 0]}), *widgets,
    ])


def _index(options: list[tuple[str, str]], value: str | None, default: str) -> int:
    values = [v for _, v in options]
    return values.index(value) if value in values else values.index(default)


class SettingsDialog:
    def __init__(self, ui, disp, fusion, controller, on_open_logs: Callable[[], None],
                 on_about: Callable[[], None], on_uninstall: Callable[[], None]) -> None:
        self.ui = ui
        self.disp = disp
        self.fusion = fusion
        self.controller = controller
        self._on_open_logs = on_open_logs
        self._on_about = on_about
        self._on_uninstall = on_uninstall
        self._win = None
        self._items: dict = {}
        self._muted = False

    def show(self) -> None:
        if self._win is None:
            self._build()
        self._load()
        self._win.Show()
        self._win.Raise()

    def hide(self) -> None:
        if self._win is not None:
            self._win.Hide()

    def _build(self) -> None:
        ui = self.ui
        win_id = f"RFSettings{uuid.uuid4().hex[:8]}"
        layout = ui.VGroup([
            _row(ui, "Download folder",
                 ui.LineEdit({"ID": "DownloadDir"}),
                 ui.Button({"ID": "Browse", "Text": "Browse…"})),
            _row(ui, "File name", ui.LineEdit({"ID": "Pattern"})),
            _row(ui, "", ui.Label({"Text": PATTERN_HINT, "WordWrap": True})),
            _row(ui, "", ui.CheckBox({"ID": "CheckUpdates",
                                      "Text": "Check for yt-dlp updates on launch"})),
            _row(ui, "yt-dlp channel", ui.ComboBox({"ID": "Channel"})),
            _row(ui, "Best quality format", ui.ComboBox({"ID": "Codec"})),
            ui.VGap(6),
            ui.HGroup({"Weight": 0}, [
                ui.Button({"ID": "Repair", "Text": "Repair tools"}),
                ui.Button({"ID": "Logs", "Text": "Open log folder"}),
                ui.Button({"ID": "About", "Text": "About…"}),
                ui.Button({"ID": "Uninstall", "Text": "Uninstall…"}),
            ]),
            ui.VGap(0, 1),
            ui.HGroup({"Weight": 0}, [
                ui.HGap(0, 1), ui.Button({"ID": "Close", "Text": "Close", "Default": True}),
            ]),
        ])
        win = self.disp.AddWindow(
            {"ID": win_id, "WindowTitle": f"{APP_NAME} Settings",
             "Geometry": [220, 220, 560, 300]},
            layout,
        )
        items = win.GetItems()
        for label, _ in CHANNELS:
            items["Channel"].AddItem(label)
        for label, _ in CODECS:
            items["Codec"].AddItem(label)
        self._win, self._items = win, items

        def setting(name: str, read: Callable[[], object]):
            def handler(ev=None) -> None:
                if not self._muted:
                    self.controller.update_setting(name, read())
            return handler

        win.On["DownloadDir"].TextChanged = setting("download_dir",
                                                    lambda: items["DownloadDir"].Text)
        win.On["Pattern"].TextChanged = setting("filename_pattern", lambda: items["Pattern"].Text)
        win.On["CheckUpdates"].Clicked = setting("check_updates_on_launch",
                                                 lambda: bool(items["CheckUpdates"].Checked))
        win.On["Channel"].CurrentIndexChanged = setting(
            "ytdlp_channel", lambda: CHANNELS[int(items["Channel"].CurrentIndex)][1])
        win.On["Codec"].CurrentIndexChanged = setting(
            "best_codec", lambda: CODECS[int(items["Codec"].CurrentIndex)][1])
        win.On["Browse"].Clicked = self._browse
        win.On["Repair"].Clicked = lambda ev: (self.hide(), self.controller.repair_tools())
        win.On["Logs"].Clicked = lambda ev: self._on_open_logs()
        win.On["About"].Clicked = lambda ev: self._on_about()
        win.On["Uninstall"].Clicked = lambda ev: self._on_uninstall()
        win.On["Close"].Clicked = lambda ev: self.hide()
        win.On[win_id].Close = lambda ev: self.hide()

    def _load(self) -> None:
        s = self.controller.settings
        items = self._items
        self._muted = True
        try:
            items["DownloadDir"].Text = s.download_dir or ""
            items["DownloadDir"].PlaceholderText = str(self.controller.paths.default_download_dir)
            items["Pattern"].Text = s.filename_pattern
            items["CheckUpdates"].Checked = bool(s.check_updates_on_launch)
            items["Channel"].CurrentIndex = _index(CHANNELS, s.ytdlp_channel, "stable")
            items["Codec"].CurrentIndex = _index(CODECS, s.best_codec, default_best_codec())
        finally:
            self._muted = False

    def _browse(self, ev=None) -> None:
        current = self._items["DownloadDir"].Text or str(
            self.controller.paths.default_download_dir)
        try:
            chosen = self.fusion.RequestDir(current)
        except Exception:  # noqa: BLE001 - folder picker unavailable: typing the path still works
            log.warning("Folder picker failed", exc_info=True)
            return
        if chosen:
            self._items["DownloadDir"].Text = str(chosen)  # TextChanged saves it
