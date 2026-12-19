"""Smoke tests of the UIManager glue (main window, settings, dialogs) against a fake UIManager."""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

import pytest

from fake_uimanager import FakeBmd, FakeFusion
from fakes import FakeFolder, FakeMediaPool, FakeProject, FakeResolve, FakeTimeline
from rf_engine.config import APP_NAME
from rf_engine.jobs import Job, JobState
from rf_engine.settings import load_settings
from rf_ui import controller as controller_mod
from rf_ui import main_window
from rf_ui.services import AppPaths, Services

ROOT = Path(__file__).resolve().parents[1]
URL = "https://www.youtube.com/watch?v=abc"


class Runner:
    def __init__(self, *args):
        self.jobs: list[Job] = []
        self.shutdowns = 0

    def add(self, spec, info=None):
        job = Job(spec, info)
        self.jobs.append(job)
        return job

    def fetch_info(self, url):
        raise AssertionError("not used")

    def tick(self):
        return []

    def cancel_current(self):
        pass

    def mark_imported(self, job):
        job.state = JobState.DONE

    def shutdown(self):
        self.shutdowns += 1


@pytest.fixture
def app(tmp_path, monkeypatch):
    paths = AppPaths(tmp_path / "settings.json", tmp_path / "bin", tmp_path / "logs",
                     tmp_path / "downloads.json", tmp_path / "Videos")
    runners: list[Runner] = []

    def make_runner(*args):
        runners.append(Runner(*args))
        return runners[-1]

    services = Services(
        check_tools=lambda p: dict.fromkeys(("yt-dlp", "ffmpeg", "ffprobe", "deno"), True),
        update_ytdlp=lambda p, c: (0, "up to date"),
        latest_release=lambda repo: None,
        make_runner=make_runner,
        spawn=lambda fn: fn(),
    )
    monkeypatch.setattr(main_window.AppPaths, "default", classmethod(lambda cls: paths))
    monkeypatch.setattr(controller_mod, "Services", lambda: services)
    monkeypatch.setattr(main_window, "_MIN_TICK_GAP", -1.0)
    footage = FakeFolder("Footage")
    root = FakeFolder("Master", [footage])
    pool = FakeMediaPool(root, current=footage)
    resolve = FakeResolve(FakeProject(FakeTimeline(), pool))
    return {"paths": paths, "resolve": resolve, "runners": runners, "root": root}


def run_window(app, script):
    fusion = FakeFusion()
    seen = {}

    def loop(disp):
        win = disp.windows[0]
        seen.update(disp=disp, win=win, items=win.GetItems())
        script(disp, win, win.GetItems(), fusion)

    bmd = FakeBmd(loop)
    main_window.run(app["resolve"], fusion, bmd)
    return seen


def tick(disp):
    disp.On.fire(main_window.TIMER_ID, "Timeout")


def test_window_opens_ready_with_native_defaults_and_closes_cleanly(app):
    def script(disp, win, items, fusion):
        tick(disp)
        assert win.props["WindowTitle"] == APP_NAME
        assert items["Status"].Text == "Ready"
        assert items["Preset"].combo_items == ["Video (Resolve-ready)", "Best quality", "Audio"]
        assert items["Quality"].combo_items == ["1080p", "720p", "480p", "360p"]
        assert items["Audio"].combo_items == ["WAV", "MP3"]
        assert items["Audio"].Enabled is False and items["Quality"].Enabled is True
        assert items["TimeRange"].Checked is False and items["In"].Hidden is True
        assert items["AddToTimeline"].Checked is False
        assert items["Download"].props["Default"] is True
        assert items["Queue"].Hidden is True
        master = items["Bins"].top_items[0]
        assert master.Text[0] == "Master" and master.children[0].Selected is True
        for widget in win.walk():  # default styling only
            assert not {"StyleSheet", "Font", "BackgroundColor"} & set(widget.props)
        win.On.fire(main_window.WINDOW_ID, "Close")

    seen = run_window(app, script)
    assert seen["disp"].exited
    logger = logging.getLogger("resolve_fetch")
    assert not [h for h in logger.handlers if getattr(h, "baseFilename", "").startswith(
        str(app["paths"].logs_dir))]
    assert (app["paths"].logs_dir / "resolve-fetch.log").read_text(encoding="utf-8")


def test_events_drive_the_controller(app):
    def script(disp, win, items, fusion):
        tick(disp)
        items["Preset"].CurrentIndex = 2
        win.On.fire("Preset", "CurrentIndexChanged")
        assert items["Audio"].Enabled is True and items["Quality"].Enabled is False
        items["TimeRange"].Checked = True
        win.On.fire("TimeRange", "Clicked")
        assert items["In"].Hidden is False
        footage = items["Bins"].top_items[0].children[0]
        win.On.fire("Bins", "ItemClicked", {"item": footage, "column": 0})
        items["TimeRange"].Checked = False
        items["Urls"].Text = f"{URL} https://www.youtube.com/watch?v=def"
        win.On.fire("Download", "Clicked")
        tick(disp)
        assert items["Queue"].Hidden is False
        assert [i.Text[1] for i in items["Queue"].top_items] == ["Queued", "Queued"]
        assert items["Cancel"].Enabled is True
        win.On.fire("Cancel", "Clicked")
        assert items["Cancel"].Enabled is False
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    saved = load_settings(app["paths"].settings)
    assert saved.preset == "audio" and saved.bin_path == ["Master", "Footage"]
    assert app["runners"][0].shutdowns == 1


def test_settings_dialog_saves_and_help_copies_diagnostics(app):
    def script(disp, win, items, fusion):
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        s_items = settings.GetItems()
        assert s_items["Channel"].combo_items == ["Stable", "Nightly"]
        s_items["Channel"].CurrentIndex = 1
        settings.On.fire("Channel", "CurrentIndexChanged")
        settings.On.fire("Browse", "Clicked")
        settings.On.fire("DownloadDir", "TextChanged")
        win.On.fire("Help", "Clicked")
        help_win = disp.windows[-1]
        help_win.On.fire("Diagnostics", "Clicked")
        tick(disp)
        assert fusion.clipboard and "Resolve Fetch" in fusion.clipboard[-1]
        assert "copied" in items["Status"].Text
        help_win.On.fire("About", "Clicked")
        about = disp.windows[-1]
        assert "Not affiliated with Blackmagic Design" in about.GetItems()["Text"].Text
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    saved = load_settings(app["paths"].settings)
    assert saved.ytdlp_channel == "nightly" and saved.download_dir == "C:/Chosen"


def test_uninstall_flow_closes_log_before_removing(app, monkeypatch):
    order = []
    real_teardown = main_window.diagnostics.teardown_logging

    def teardown(handler):
        order.append("close_log")
        real_teardown(handler)

    monkeypatch.setattr(main_window.diagnostics, "teardown_logging", teardown)

    def fake_uninstall(remove_data):
        order.append(("uninstall", remove_data))
        return []

    def script(disp, win, items, fusion):
        controller_mod.Services().uninstall = fake_uninstall  # the window's services object
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        settings.On.fire("Uninstall", "Clicked")
        confirm = disp.windows[-1]
        confirm.GetItems()["RemoveData"].Checked = True
        confirm.On.fire("Uninstall", "Clicked")
        message = disp.windows[-1]
        assert "was removed" in message.GetItems()["Text"].Text
        message.On.fire("OK", "Clicked")

    seen = run_window(app, script)
    assert order == ["close_log", ("uninstall", True)]
    assert seen["disp"].exited


# --- entry script ----------------------------------------------------------------------


def load_entry():
    spec = importlib.util.spec_from_file_location("resolve_fetch_entry",
                                                  ROOT / "src" / "Resolve Fetch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_entry_outside_resolve_prints_a_clear_message(capsys):
    entry = load_entry()
    assert entry.main(None, None, None, None) is False
    assert "runs inside DaVinci Resolve Studio" in capsys.readouterr().out


def test_entry_app_folder_rule_matches_config(monkeypatch, tmp_path):
    from rf_engine import config

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    entry = load_entry()
    assert entry.app_lib_dir() == config.app_lib_dir()
    assert entry.APP_ID == config.APP_ID and entry.APP_NAME == config.APP_NAME


def test_entry_prefers_installed_folder_then_dev_sibling(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    entry = load_entry()
    dev_script = ROOT / "src" / "Resolve Fetch.py"
    assert entry.find_library(str(dev_script)) == ROOT / "src" / "rf"
    installed = entry.app_lib_dir() / "rf_ui"
    installed.mkdir(parents=True)
    (installed / "main_window.py").write_text("")
    assert entry.find_library(str(dev_script)) == entry.app_lib_dir()
    assert entry.find_library(None) == entry.app_lib_dir()


def test_entry_import_failure_shows_install_message(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    entry = load_entry()
    fusion = FakeFusion()
    shown = []

    def script(disp):
        win = disp.windows[0]
        shown.append(next(w.Text for w in win.walk() if w.kind == "Label"))
        win.On.fire("OK", "Clicked")

    bmd = FakeBmd(script)
    assert entry.main(object(), fusion, bmd, str(tmp_path / "Resolve Fetch.py")) is False
    assert shown == ["Resolve Fetch isn't installed correctly. Please run the installer again."]
    assert bmd.dispatchers[0].exited


def test_entry_runs_the_window(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    entry = load_entry()
    monkeypatch.setattr(entry, "_forget_loaded_modules", lambda: None)  # keep test modules
    monkeypatch.setattr(sys, "path", list(sys.path))
    calls = []
    monkeypatch.setattr(main_window, "run", lambda *args: calls.append(args))
    resolve, fusion, bmd = object(), object(), object()
    assert entry.main(resolve, fusion, bmd, str(ROOT / "src" / "Resolve Fetch.py")) is True
    assert calls == [(resolve, fusion, bmd)]
    assert str(ROOT / "src" / "rf") in sys.path


# --- dev installer ---------------------------------------------------------------------


def test_dev_install_copies_installed_layout(tmp_path):
    script = ROOT / "scripts" / "dev_install.py"
    spec = importlib.util.spec_from_file_location("dev_install", script)
    dev_install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dev_install)
    utility, lib = tmp_path / "Utility", tmp_path / "app"
    (lib / "stale").mkdir(parents=True)
    written = dev_install.install(ROOT, utility, lib)
    assert written == [utility / "Resolve Fetch.py", lib]
    assert (lib / "rf_ui" / "main_window.py").is_file()
    assert (lib / "assets" / "placeholder.png").is_file()
    assert (lib / "NOTICE").is_file() and not (lib / "stale").exists()
    assert not list(lib.rglob("__pycache__"))
