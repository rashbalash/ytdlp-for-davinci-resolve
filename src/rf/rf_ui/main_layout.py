"""Widget tree of the main window (spec 5.2). Default UIManager styling only."""

from __future__ import annotations

from rf_ui.dialogs import PLACEHOLDER

PRESETS = [("Video (Resolve-ready)", "video"), ("Best quality", "best"), ("Audio", "audio")]
AUDIO_FORMATS = [("WAV", "wav"), ("MP3", "mp3")]
THUMB_SIZE = [128, 72]
_LABEL_WIDTH = 70
# The link box stays editable during set-up so links can be pasted early.
READY_WIDGETS = ("Fetch", "Preset", "TimeRange", "In", "Out", "Bins", "RefreshBins",
                 "NewBin", "AddToTimeline", "UpdateYtdlp", "Download", "Retry")


def _label(ui, text: str):
    return ui.Label({"Text": text, "MinimumSize": [_LABEL_WIDTH, 0], "Weight": 0})


def build_layout(ui):
    placeholder = ui.Icon({"File": str(PLACEHOLDER)})
    return ui.VGroup({"Spacing": 6}, [
        ui.HGroup({"Weight": 0}, [
            _label(ui, "URL(s)"),
            ui.LineEdit({"ID": "Urls", "PlaceholderText": "Paste one or more links…",
                         "ClearButtonEnabled": True}),
            ui.Button({"ID": "Fetch", "Text": "Fetch", "Weight": 0}),
        ]),
        ui.HGroup({"Weight": 0}, [
            ui.Button({"ID": "Thumb", "Flat": True, "Icon": placeholder, "IconSize": THUMB_SIZE,
                       "MinimumSize": [THUMB_SIZE[0] + 4, THUMB_SIZE[1] + 4],
                       "MaximumSize": [THUMB_SIZE[0] + 4, THUMB_SIZE[1] + 4], "Weight": 0}),
            ui.VGroup([
                ui.Label({"ID": "Title", "Text": "", "WordWrap": True}),
                ui.Label({"ID": "Info", "Text": ""}),
                ui.VGap(0, 1),
            ]),
        ]),
        ui.Tree({"ID": "Queue", "Hidden": True, "RootIsDecorated": False,
                 "MinimumSize": [0, 90]}),
        ui.HGroup({"Weight": 0}, [_label(ui, "Preset"), ui.ComboBox({"ID": "Preset"})]),
        ui.HGroup({"Weight": 0}, [
            _label(ui, "Quality"), ui.ComboBox({"ID": "Quality"}),
            ui.Label({"Text": "Audio as", "Weight": 0}), ui.ComboBox({"ID": "Audio"}),
        ]),
        ui.HGroup({"Weight": 0}, [
            ui.CheckBox({"ID": "TimeRange", "Text": "Time range", "Checked": False,
                         "MinimumSize": [_LABEL_WIDTH, 0], "Weight": 0}),
            ui.Label({"ID": "InLabel", "Text": "In", "Hidden": True, "Weight": 0}),
            ui.LineEdit({"ID": "In", "Text": "00:00:00", "Hidden": True}),
            ui.Label({"ID": "OutLabel", "Text": "Out", "Hidden": True, "Weight": 0}),
            ui.LineEdit({"ID": "Out", "Text": "00:00:00", "Hidden": True}),
            ui.HGap(0, 1),
        ]),
        ui.Label({"ID": "SizeHint", "Text": "", "Hidden": True, "Weight": 0}),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"Text": "Import to bin"}), ui.HGap(0, 1),
            ui.Button({"ID": "RefreshBins", "Text": "Refresh", "Weight": 0}),
            ui.Button({"ID": "NewBin", "Text": "+ New Bin", "Weight": 0}),
        ]),
        ui.Tree({"ID": "Bins", "HeaderHidden": True, "MinimumSize": [0, 120]}),
        ui.CheckBox({"ID": "AddToTimeline", "Text": "Add to timeline at playhead",
                     "Weight": 0}),
        ui.VGap(4),
        ui.HGroup({"Weight": 0}, [
            ui.Label({"ID": "Status", "Text": "", "WordWrap": True}),
            ui.Label({"ID": "Bar", "Text": "", "Weight": 0}),
            ui.Button({"ID": "Retry", "Text": "Retry failed", "Hidden": True, "Weight": 0}),
            ui.Button({"ID": "Cancel", "Text": "Cancel", "Enabled": False, "Weight": 0}),
        ]),
        ui.HGroup({"Weight": 0}, [
            ui.Button({"ID": "Settings", "Text": "Settings", "Weight": 0}),
            ui.Button({"ID": "UpdateYtdlp", "Text": "Update yt-dlp", "Weight": 0}),
            ui.Button({"ID": "Help", "Text": "Help", "Weight": 0}),
            ui.Label({"ID": "UpdateLink", "Text": "", "Hidden": True,
                      "OpenExternalLinks": True}),
            ui.HGap(0, 1),
            ui.Button({"ID": "Download", "Text": "Download", "Default": True, "Weight": 0}),
        ]),
    ])
