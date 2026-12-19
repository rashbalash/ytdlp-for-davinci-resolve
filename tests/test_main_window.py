"""Smoke tests of the UIManager glue (main window, settings, dialogs) against a fake UIManager."""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
from pathlib import Path

import pytest

from fake_uimanager import CHOSEN_DIR, FakeBmd, FakeFusion
from fakes import FakeFolder, FakeMediaPool, FakeProject, FakeResolve, FakeTimeline
from rf_engine.config import APP_NAME
from rf_engine.jobs import Job, JobState
from rf_engine.settings import load_settings
from rf_ui import controller as controller_mod
from rf_ui import main_window, settings_dialog
from rf_ui.services import AppPaths, Services

ROOT = Path(__file__).resolve().parents[1]
URL = "https://www.youtube.com/watch?v=abc"
MEDIA_DIR = os.path.abspath(os.sep + "Media")  # absolute on Windows and POSIX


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

    def cancel_pending(self):
        pending = [j for j in self.jobs if j.state is JobState.QUEUED]
        for job in pending:
            job.state = JobState.CANCELLED
        return pending

    def mark_imported(self, job):
        job.state = JobState.DONE

    def retry(self, job):
        job.state = JobState.QUEUED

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
        needs_update=lambda tools_dir, manifest: [],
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


def test_link_box_accepts_paste_before_tools_are_ready(app):
    def script(disp, win, items, fusion):
        assert items["Status"].Text == "Checking download tools…"
        assert items["Urls"].Enabled is True  # paste works while set-up runs
        assert items["Fetch"].Enabled is False and items["Download"].Enabled is False
        tick(disp)
        assert items["Fetch"].Enabled is True
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)


def test_first_ticks_are_logged(app, caplog):
    def script(disp, win, items, fusion):
        tick(disp)
        win.On.fire(main_window.WINDOW_ID, "Close")

    with caplog.at_level(logging.INFO, logger="ytdlp_for_resolve"):
        run_window(app, script)
    assert "Timer tick 1" in caplog.text
    assert "Tool check reached the window" in caplog.text


def test_tick_yields_to_workers_only_while_work_is_in_flight(app, monkeypatch):
    sleeps = []
    monkeypatch.setattr(main_window.time, "sleep", sleeps.append)
    busy = {"value": True}
    monkeypatch.setattr(main_window.WindowController, "needs_worker_time",
                        lambda self: busy["value"])

    def script(disp, win, items, fusion):
        tick(disp)
        assert sleeps == [main_window.WORKER_YIELD]
        busy["value"] = False
        tick(disp)
        assert sleeps == [main_window.WORKER_YIELD]
        win.On.fire(main_window.WINDOW_ID, "Close")

    monkeypatch.setattr(main_window, "_start_watchdog", lambda state, ctl: None)
    run_window(app, script)


def test_showing_or_hiding_widgets_relayouts_the_window():
    from tests.fake_uimanager import FakeUI
    ui = FakeUI()
    items = {name: ui.Label({"ID": name, "Hidden": True})
             for name in ("SizeHint", "InLabel", "In", "OutLabel", "Out", "Retry",
                          "UpdateLink", "Queue")}
    items["Queue"] = ui.Tree({"ID": "Queue", "Hidden": True})
    calls = []
    view = main_window.UIView(ui, None, items, lambda: calls.append(1))
    view.set_size_hint("About 1 GB")
    assert items["SizeHint"].Hidden is False and len(calls) == 1
    view.set_size_hint("About 2 GB")  # already shown: no re-layout
    assert len(calls) == 1
    view.show_range_fields(True)
    assert items["In"].Hidden is False and len(calls) == 2
    view.set_size_hint(None)
    assert items["SizeHint"].Hidden is True and len(calls) == 3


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
    logger = logging.getLogger("ytdlp_for_resolve")
    assert not [h for h in logger.handlers if getattr(h, "baseFilename", "").startswith(
        str(app["paths"].logs_dir))]
    assert (app["paths"].logs_dir / "ytdlp-for-resolve.log").read_text(encoding="utf-8")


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


def test_retry_failed_button_appears_and_requeues(app):
    def script(disp, win, items, fusion):
        tick(disp)
        assert items["Retry"].Hidden is True and items["Retry"].Text == "Retry failed"
        items["Urls"].Text = URL
        win.On.fire("Download", "Clicked")
        job = app["runners"][0].jobs[0]
        job.state = JobState.FAILED
        tick(disp)
        assert items["Retry"].Hidden is False and items["Retry"].Enabled is True
        win.On.fire("Retry", "Clicked")
        assert job.state is JobState.QUEUED and items["Retry"].Hidden is True
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)


class FakeAtexit:
    def __init__(self):
        self.registered = []
        self.unregistered = []

    def register(self, fn):
        self.registered.append(fn)
        return fn

    def unregister(self, fn):
        self.unregistered.append(fn)


def test_interpreter_exit_stops_downloads_once_without_touching_the_window(app, monkeypatch):
    fake = FakeAtexit()
    monkeypatch.setattr(main_window, "atexit", fake)

    def script(disp, win, items, fusion):
        tick(disp)
        assert len(fake.registered) == 1
        items["Urls"].Text = URL
        win.On.fire("Download", "Clicked")
        app["runners"][0].jobs[0].state = JobState.DOWNLOADING
        tick(disp)
        status = items["Status"].Text
        fake.registered[0]()  # Resolve quits: Python runs the atexit handlers
        fake.registered[0]()
        assert app["runners"][0].shutdowns == 1
        assert items["Status"].Text == status  # no window calls at interpreter exit
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    assert app["runners"][0].shutdowns == 1  # closing afterwards does not repeat it
    assert fake.unregistered == fake.registered


def test_window_close_unregisters_the_exit_handler(app, monkeypatch):
    fake = FakeAtexit()
    monkeypatch.setattr(main_window, "atexit", fake)

    def script(disp, win, items, fusion):
        tick(disp)
        items["Urls"].Text = URL
        win.On.fire("Download", "Clicked")
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    assert len(fake.registered) == 1 and fake.unregistered == fake.registered
    assert app["runners"][0].shutdowns == 1


def test_settings_and_dialog_handlers_never_raise_into_resolve(app, caplog):
    def script(disp, win, items, fusion):
        tick(disp)
        ctl = seen_ctl[0]

        def boom(*args, **kwargs):
            raise RuntimeError("handler bug")

        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        ctl.update_setting = boom
        ctl.repair_tools = boom
        settings.On.fire("Channel", "CurrentIndexChanged")  # must not raise
        settings.On.fire("CheckUpdates", "Clicked")
        settings.On.fire("Repair", "Clicked")
        settings.GetItems()["DownloadDir"].Text = "x"
        settings.On.fire("DownloadDir", "EditingFinished")
        ctl.new_bin = boom
        win.On.fire("NewBin", "Clicked")
        new_bin = disp.windows[-1]
        new_bin.On.fire("Create", "Clicked")
        new_bin.On.fire("Name", "ReturnPressed")
        win.On.fire(main_window.WINDOW_ID, "Close")

    seen_ctl = []
    real = main_window.WindowController

    def capture(*args, **kwargs):
        seen_ctl.append(real(*args, **kwargs))
        return seen_ctl[-1]

    import unittest.mock as mock

    with caplog.at_level(logging.ERROR, logger="ytdlp_for_resolve"):
        with mock.patch.object(main_window, "WindowController", capture):
            seen = run_window(app, script)
    assert seen["disp"].exited
    assert caplog.text.count("handler bug") >= 5


def test_settings_dialog_saves_and_help_copies_diagnostics(app):
    def script(disp, win, items, fusion):
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        s_items = settings.GetItems()
        assert s_items["Channel"].combo_items == ["Stable", "Nightly"]
        s_items["Channel"].CurrentIndex = 1
        settings.On.fire("Channel", "CurrentIndexChanged")
        settings.On.fire("Browse", "Clicked")  # picker result is saved straight away
        s_items["Pattern"].Text = "{title} {nope}"
        settings.On.fire("Pattern", "EditingFinished")
        assert s_items["PatternError"].Hidden is False
        assert "{title}, {id}, {uploader} and {date}" in s_items["PatternError"].Text
        assert load_settings(app["paths"].settings).filename_pattern == "{title} [{id}]"
        s_items["Pattern"].Text = "{uploader} - {title}"
        settings.On.fire("Pattern", "EditingFinished")
        assert s_items["PatternError"].Hidden is True
        win.On.fire("Help", "Clicked")
        help_win = disp.windows[-1]
        help_win.On.fire("Diagnostics", "Clicked")
        tick(disp)
        assert fusion.clipboard and "YT-DLP Downloader" in fusion.clipboard[-1]
        assert "copied" in items["Status"].Text
        help_win.On.fire("About", "Clicked")
        about = disp.windows[-1]
        assert "Not affiliated with Blackmagic Design" in about.GetItems()["Text"].Text
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    saved = load_settings(app["paths"].settings)
    assert saved.ytdlp_channel == "nightly" and saved.download_dir == CHOSEN_DIR
    assert saved.filename_pattern == "{uploader} - {title}"


def test_settings_labels_form_one_fixed_column(app):
    def script(disp, win, items, fusion):
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        rows = [w for w in settings.walk() if w.kind == "HGroup"]
        labelled = [r.children[0] for r in rows
                    if r.children and r.children[0].kind == "Label"]
        assert {lbl.Text for lbl in labelled} >= {"Download folder", "File name",
                                                  "yt-dlp channel", "Best quality format"}
        for lbl in labelled:
            assert lbl.Weight == 0
            assert lbl.MinimumSize[0] == lbl.MaximumSize[0] == settings_dialog._LABEL_WIDTH
        # Rows with no label start with a gap, so a hidden error line takes no height.
        assert not any(w.kind == "Label" and not w.Text and "ID" not in w.props
                       for w in settings.walk())
        assert settings.GetItems()["Browse"].Weight == 0
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)


def test_typing_in_settings_saves_only_when_editing_finishes(app):
    def script(disp, win, items, fusion):
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        s_items = settings.GetItems()
        assert not hasattr(settings.On["DownloadDir"], "TextChanged")
        s_items["DownloadDir"].Text = MEDIA_DIR
        assert load_settings(app["paths"].settings).download_dir is None
        settings.On.fire("Close", "Clicked")  # closing the dialog commits the field
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    assert load_settings(app["paths"].settings).download_dir == MEDIA_DIR


def test_relative_download_folder_is_refused_inline(app):
    def script(disp, win, items, fusion):
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        s_items = settings.GetItems()
        assert s_items["FolderError"].Hidden is True
        s_items["DownloadDir"].Text = MEDIA_DIR
        settings.On.fire("DownloadDir", "EditingFinished")
        s_items["DownloadDir"].Text = "relative/folder"
        settings.On.fire("DownloadDir", "EditingFinished")
        assert s_items["FolderError"].Hidden is False
        assert ("RecalcLayout", ()) in settings.calls
        assert s_items["FolderError"].Text == controller_mod.FOLDER_ERROR
        assert load_settings(app["paths"].settings).download_dir == MEDIA_DIR
        s_items["DownloadDir"].Text = ""
        settings.On.fire("DownloadDir", "EditingFinished")
        assert s_items["FolderError"].Hidden is True
        win.On.fire(main_window.WINDOW_ID, "Close")

    run_window(app, script)
    assert load_settings(app["paths"].settings).download_dir is None


def test_uninstall_refused_while_updating_keeps_window_running(app):
    def script(disp, win, items, fusion):
        tick(disp)
        controller_mod.Services().uninstall = lambda remove_data: pytest.fail("removed")
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        settings.On.fire("Uninstall", "Clicked")
        confirm = disp.windows[-1]
        ctl = seen_ctl[0]
        ctl.tools.updating = True
        confirm.On.fire("Uninstall", "Clicked")
        assert "Wait for the current update" in items["Status"].Text
        assert not disp.exited
        ctl.tools.updating = False
        win.On.fire(main_window.WINDOW_ID, "Close")

    seen_ctl = []
    real = main_window.WindowController

    def capture(*args, **kwargs):
        seen_ctl.append(real(*args, **kwargs))
        return seen_ctl[-1]

    import unittest.mock as mock

    with mock.patch.object(main_window, "WindowController", capture):
        seen = run_window(app, script)
    assert seen["disp"].exited


def test_log_file_released_when_window_start_fails(app, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("start-up bug")

    monkeypatch.setattr(main_window, "WindowController", broken)
    with pytest.raises(RuntimeError):
        run_window(app, lambda *a: None)
    logger = logging.getLogger("ytdlp_for_resolve")
    assert not [h for h in logger.handlers if getattr(h, "baseFilename", "").startswith(
        str(app["paths"].logs_dir))]
    text = (app["paths"].logs_dir / "ytdlp-for-resolve.log").read_text(encoding="utf-8")
    assert "start-up bug" in text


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


def isolate_app_home(monkeypatch, root):
    """Point the per-user app folder at `root` on every platform (Windows and macOS rules)."""
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("USERPROFILE", str(root))


def load_entry():
    spec = importlib.util.spec_from_file_location("ytdlp_for_resolve_entry",
                                                  ROOT / "src" / "YT-DLP Downloader.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_entry_app_folder_stays_inside_the_isolated_home(monkeypatch, tmp_path, platform):
    monkeypatch.setattr(sys, "platform", platform)
    isolate_app_home(monkeypatch, tmp_path)
    assert tmp_path in load_entry().app_lib_dir().parents


def test_entry_outside_resolve_prints_a_clear_message(capsys):
    entry = load_entry()
    assert entry.main(None, None, None, None) is False
    assert "runs inside DaVinci Resolve Studio" in capsys.readouterr().out


def test_entry_app_folder_rule_matches_config(monkeypatch, tmp_path):
    from rf_engine import config

    isolate_app_home(monkeypatch, tmp_path)
    entry = load_entry()
    assert entry.app_lib_dir() == config.app_lib_dir()
    assert entry.APP_ID == config.APP_ID and entry.APP_NAME == config.APP_NAME


def test_entry_prefers_installed_folder_then_dev_sibling(monkeypatch, tmp_path):
    isolate_app_home(monkeypatch, tmp_path)
    entry = load_entry()
    dev_script = ROOT / "src" / "YT-DLP Downloader.py"
    assert entry.find_library(str(dev_script)) == ROOT / "src" / "rf"
    installed = entry.app_lib_dir() / "rf_ui"
    installed.mkdir(parents=True)
    (installed / "main_window.py").write_text("")
    assert entry.find_library(str(dev_script)) == entry.app_lib_dir()
    assert entry.find_library(None) == entry.app_lib_dir()


def test_entry_import_failure_shows_install_message(monkeypatch, tmp_path, capsys):
    isolate_app_home(monkeypatch, tmp_path)
    entry = load_entry()
    fusion = FakeFusion()
    shown = []

    def script(disp):
        win = disp.windows[0]
        shown.append(next(w.Text for w in win.walk() if w.kind == "Label"))
        win.On.fire("OK", "Clicked")

    bmd = FakeBmd(script)
    assert entry.main(object(), fusion, bmd, str(tmp_path / "YT-DLP Downloader.py")) is False
    assert shown == ["YT-DLP Downloader isn't installed correctly. Please run the installer again."]
    assert bmd.dispatchers[0].exited


def test_entry_runs_the_window(monkeypatch, tmp_path):
    isolate_app_home(monkeypatch, tmp_path)
    entry = load_entry()
    monkeypatch.setattr(entry, "_forget_loaded_modules", lambda: None)  # keep test modules
    monkeypatch.setattr(sys, "path", list(sys.path))
    calls = []
    monkeypatch.setattr(main_window, "run", lambda *args: calls.append(args))
    resolve, fusion, bmd = object(), object(), object()
    assert entry.main(resolve, fusion, bmd, str(ROOT / "src" / "YT-DLP Downloader.py")) is True
    assert calls == [(resolve, fusion, bmd)]
    assert str(ROOT / "src" / "rf") in sys.path


# --- dev installer ---------------------------------------------------------------------


def test_dev_install_copies_installed_layout(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))  # dev_install imports product_info
    script = ROOT / "scripts" / "dev_install.py"
    spec = importlib.util.spec_from_file_location("dev_install", script)
    dev_install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dev_install)
    utility, lib = tmp_path / "Utility", tmp_path / "app"
    (lib / "stale").mkdir(parents=True)
    written = dev_install.install(ROOT, utility, lib)
    assert written == [utility / "YT-DLP Downloader.py", lib]
    assert (lib / "rf_ui" / "main_window.py").is_file()
    assert (lib / "assets" / "placeholder.png").is_file()
    assert (lib / "NOTICE").is_file() and not (lib / "stale").exists()
    assert not list(lib.rglob("__pycache__"))


def test_entry_reports_unexpected_errors_from_the_window(monkeypatch, tmp_path):
    isolate_app_home(monkeypatch, tmp_path)
    entry = load_entry()
    monkeypatch.setattr(entry, "_forget_loaded_modules", lambda: None)
    monkeypatch.setattr(sys, "path", list(sys.path))

    def boom(*args):
        raise RuntimeError("window bug")

    monkeypatch.setattr(main_window, "run", boom)
    shown = []

    def script(disp):
        win = disp.windows[0]
        shown.append(next(w.Text for w in win.walk() if w.kind == "Label"))
        win.On.fire("OK", "Clicked")

    entry_path = str(ROOT / "src" / "YT-DLP Downloader.py")
    ok = entry.main(object(), FakeFusion(), FakeBmd(script), entry_path)
    assert ok is False
    assert shown == ["YT-DLP Downloader hit an unexpected error. See the log folder for details."]


def test_entry_unexpected_error_outside_uimanager_prints(monkeypatch, tmp_path, capsys):
    isolate_app_home(monkeypatch, tmp_path)
    entry = load_entry()
    monkeypatch.setattr(entry, "_forget_loaded_modules", lambda: None)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(main_window, "run", lambda *a: 1 / 0)
    entry_path = str(ROOT / "src" / "YT-DLP Downloader.py")
    assert entry.main(object(), object(), object(), entry_path) is False
    out = capsys.readouterr()
    assert "unexpected error" in out.out and "ZeroDivisionError" in out.err


def test_uninstall_hides_settings_before_removing(app, monkeypatch):
    order = []

    def script(disp, win, items, fusion):
        controller_mod.Services().uninstall = lambda remove_data: order.append("uninstall")
        tick(disp)
        win.On.fire("Settings", "Clicked")
        settings = disp.windows[-1]
        real_hide = settings.Hide
        settings.Hide = lambda: (order.append("settings_hidden"), real_hide())
        settings.On.fire("Uninstall", "Clicked")
        disp.windows[-1].On.fire("Uninstall", "Clicked")
        disp.windows[-1].On.fire("OK", "Clicked")

    run_window(app, script)
    assert order == ["settings_hidden", "uninstall"]
