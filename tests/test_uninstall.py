from __future__ import annotations

import shutil

import pytest

from rf_engine import config
from rf_engine import uninstall as uninstall_module
from rf_engine.uninstall import (
    INNO_UNINSTALLER,
    UninstallError,
    UninstallResult,
    uninstall,
    windows_uninstaller,
)


def _install(tmp_path, monkeypatch):
    utility = tmp_path / "Scripts" / "Utility"
    data = tmp_path / "YtdlpForResolve"
    monkeypatch.setattr(config, "scripts_utility_dir", lambda: utility)
    monkeypatch.setattr(config, "app_data_dir", lambda: data)
    utility.mkdir(parents=True)
    entry = utility / "YT-DLP Downloader.py"
    entry.write_text("# entry", encoding="utf-8")
    other = utility / "Someone Else.py"
    other.write_text("# not ours", encoding="utf-8")
    (data / "app" / "rf_engine").mkdir(parents=True)
    (data / "app" / "rf_engine" / "jobs.py").write_text("", encoding="utf-8")
    (data / "bin").mkdir()
    (data / "bin" / "yt-dlp.exe").write_bytes(b"x")
    (data / "settings.json").write_text("{}", encoding="utf-8")
    return entry, other, data


def test_uninstall_removes_entry_and_app(tmp_path, monkeypatch):
    entry, other, data = _install(tmp_path, monkeypatch)
    removed = uninstall(remove_data=False).removed
    assert removed == [entry, data / "app"]
    assert not entry.exists() and not (data / "app").exists()
    assert other.exists()  # other Utility scripts are untouched
    assert (data / "bin" / "yt-dlp.exe").exists() and (data / "settings.json").exists()
    assert uninstall(remove_data=False).removed == []  # missing paths are skipped

    assert uninstall(remove_data=True) == UninstallResult([data])
    assert not data.exists() and other.exists()


def test_uninstall_with_data_removes_everything(tmp_path, monkeypatch):
    entry, other, data = _install(tmp_path, monkeypatch)
    assert uninstall(remove_data=True) == UninstallResult([entry, data / "app", data])
    assert not entry.exists() and not data.exists() and other.exists()


def test_uninstall_with_nothing_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "scripts_utility_dir", lambda: tmp_path / "none")
    monkeypatch.setattr(config, "app_data_dir", lambda: tmp_path / "nothing")
    assert uninstall(remove_data=True) == UninstallResult([])


def test_uninstall_failure_reports_what_was_removed(tmp_path, monkeypatch):
    entry, other, data = _install(tmp_path, monkeypatch)
    real_rmtree = shutil.rmtree

    def rmtree(path, *args, **kwargs):
        if path == data:
            raise PermissionError("in use")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(uninstall_module.shutil, "rmtree", rmtree)
    with pytest.raises(UninstallError) as info:
        uninstall(remove_data=True)
    assert info.value.removed == [entry, data / "app"]
    assert isinstance(info.value.error, PermissionError)
    assert info.value.__cause__ is info.value.error
    assert str(data) in str(info.value)


# --- Windows installer installs: hand over to Inno Setup's uninstaller ------------------


def test_windows_uninstaller_decision(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    assert windows_uninstaller(app, is_windows=True) is None  # manual-zip install
    (app / INNO_UNINSTALLER).write_bytes(b"MZ")
    assert windows_uninstaller(app, is_windows=True) == app / "unins000.exe"
    assert windows_uninstaller(app, is_windows=False) is None
    assert windows_uninstaller(tmp_path / "missing", is_windows=True) is None


def _inno_install(tmp_path, monkeypatch):
    entry, other, data = _install(tmp_path, monkeypatch)
    (data / "app" / INNO_UNINSTALLER).write_bytes(b"MZ")
    (data / "logs").mkdir()
    (data / "logs" / "ytdlp-for-resolve.log").write_text("x", encoding="utf-8")
    monkeypatch.setattr(uninstall_module, "_is_windows", lambda: True)
    return entry, data


def test_inno_install_launches_its_uninstaller_and_leaves_files_to_it(tmp_path, monkeypatch):
    entry, data = _inno_install(tmp_path, monkeypatch)
    launched = []
    result = uninstall(remove_data=False, launch=launched.append)
    exe = data / "app" / "unins000.exe"
    assert launched == [[str(exe), "/SILENT"]]
    assert result == UninstallResult([], exe)
    assert entry.exists() and exe.exists()  # the uninstaller removes these (and its entry)
    assert (data / "bin").exists() and (data / "settings.json").exists()


def test_inno_install_with_data_removes_data_first_but_not_the_app(tmp_path, monkeypatch):
    entry, data = _inno_install(tmp_path, monkeypatch)
    order = []
    real_rmtree = shutil.rmtree

    def rmtree(path, *args, **kwargs):
        order.append(path)
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(uninstall_module.shutil, "rmtree", rmtree)
    result = uninstall(remove_data=True, launch=lambda args: order.append("launch"))
    assert order[-1] == "launch"
    assert sorted(p.name for p in result.removed) == ["bin", "logs", "settings.json"]
    assert [p.name for p in data.iterdir()] == ["app"]
    assert (data / "app" / "unins000.exe").exists() and entry.exists()


def test_inno_data_removal_failure_does_not_launch(tmp_path, monkeypatch):
    _entry, data = _inno_install(tmp_path, monkeypatch)

    def rmtree(path, *args, **kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr(uninstall_module.shutil, "rmtree", rmtree)
    launched = []
    with pytest.raises(UninstallError):
        uninstall(remove_data=True, launch=launched.append)
    assert launched == []


def test_launch_detached_breaks_away_and_falls_back(monkeypatch):
    calls = []

    class Popen:
        def __init__(self, args, **kwargs):
            calls.append((args, kwargs["creationflags"]))
            if len(calls) == 1:
                raise PermissionError("job does not allow breakaway")

    monkeypatch.setattr(uninstall_module.subprocess, "Popen", Popen)
    uninstall_module.launch_detached(["C:/x/unins000.exe", "/SILENT"])
    assert [a for a, _ in calls] == [["C:/x/unins000.exe", "/SILENT"]] * 2
    first, second = calls[0][1], calls[1][1]
    assert first & uninstall_module.CREATE_BREAKAWAY_FROM_JOB
    assert not second & uninstall_module.CREATE_BREAKAWAY_FROM_JOB
    assert second & uninstall_module.CREATE_NO_WINDOW
