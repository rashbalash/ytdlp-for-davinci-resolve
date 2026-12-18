from __future__ import annotations

from rf_engine import config
from rf_engine.uninstall import uninstall


def _install(tmp_path, monkeypatch):
    utility = tmp_path / "Scripts" / "Utility"
    data = tmp_path / "ResolveFetch"
    monkeypatch.setattr(config, "scripts_utility_dir", lambda: utility)
    monkeypatch.setattr(config, "app_data_dir", lambda: data)
    utility.mkdir(parents=True)
    entry = utility / "Resolve Fetch.py"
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
    removed = uninstall(remove_data=False)
    assert removed == [entry, data / "app"]
    assert not entry.exists() and not (data / "app").exists()
    assert other.exists()  # other Utility scripts are untouched
    assert (data / "bin" / "yt-dlp.exe").exists() and (data / "settings.json").exists()
    assert uninstall(remove_data=False) == []  # missing paths are skipped

    assert uninstall(remove_data=True) == [data]
    assert not data.exists() and other.exists()


def test_uninstall_with_data_removes_everything(tmp_path, monkeypatch):
    entry, other, data = _install(tmp_path, monkeypatch)
    assert uninstall(remove_data=True) == [entry, data / "app", data]
    assert not entry.exists() and not data.exists() and other.exists()


def test_uninstall_with_nothing_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "scripts_utility_dir", lambda: tmp_path / "none")
    monkeypatch.setattr(config, "app_data_dir", lambda: tmp_path / "nothing")
    assert uninstall(remove_data=True) == []
