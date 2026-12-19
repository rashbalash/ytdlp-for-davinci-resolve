from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from rf_engine import config, uninstall

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


product_info = _load("product_info")
build = _load("build_windows_installer")


def test_product_info_matches_config():
    assert product_info.product_info() == {
        "app_name": config.APP_NAME,
        "app_id": config.APP_ID,
        "version": config.VERSION,
        "github_repo": config.GITHUB_REPO,
        "author": config.AUTHOR,
        "source_entry": "YT-DLP Downloader.py",
    }


@pytest.mark.parametrize(
    ("tag", "ok"),
    [
        ("v0.1.0", True),
        ("v0.1.0-rc1", True),
        ("v0.1.0-beta.2", True),
        ("v0.2.0", False),
        ("v0.1.0.1", False),
        ("0.1.0", False),
        ("v0.1.0-", False),
        ("v0.1.0rc1", False),
        ("vx", False),
        ("", False),
        ("refs/tags/v0.1.0", False),
    ],
)
def test_tag_matches_version(tag, ok):
    assert product_info.tag_matches_version(tag, "0.1.0") is ok


def test_check_tag_cli_exit_codes():
    def run(tag):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "product_info.py"), "--check-tag", tag],
            capture_output=True,
            text=True,
        ).returncode

    assert run(f"v{config.VERSION}") == 0
    assert run(f"v{config.VERSION}-rc1") == 0
    assert run("v99.0.0") == 1


def test_product_info_cli_prints_json():
    out = subprocess.run(
        [sys.executable, "-I", str(SCRIPTS / "product_info.py")],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert json.loads(out)["app_id"] == config.APP_ID


def test_iscc_args_defines_and_script():
    info = {
        "app_name": "Foo Bar",
        "app_id": "FooBar",
        "version": "1.2.3",
        "github_repo": "me/foo",
        "author": "Me",
    }
    iss = Path("x/installer.iss")
    args = build.iscc_args(info, iss, Path("out"), iscc="ISCC.exe")
    assert args[0] == "ISCC.exe"
    assert "/DAppName=Foo Bar" in args
    assert "/DAppId=FooBar" in args
    assert "/DAppVersion=1.2.3" in args
    assert "/DAppPublisher=Me" in args
    assert "/DAppURL=https://github.com/me/foo" in args
    assert "/O" + str(Path("out")) in args
    assert "/FFooBar-Setup-1.2.3" in args
    assert args[-1] == str(iss)


def test_installer_name():
    assert build.installer_name({"app_id": "A", "version": "2.0"}) == "A-Setup-2.0.exe"


def test_iss_has_no_hardcoded_name_and_fixed_guid():
    text = (ROOT / "installer" / "windows" / "YtdlpForResolve.iss").read_text(encoding="utf-8-sig")
    assert "#ifndef AppName" in text
    assert "#define AppGuid" in text
    assert "{#AppName}" in text
    assert "PrivilegesRequired=lowest" in text
    assert "AppId={{{#AppGuid}}" in text
    assert "FinishedLabel=" in text
    line = re.search(r"^FinishedLabelNoIcons=(.*)$", text, re.M).group(1)
    assert line == re.search(r"^FinishedLabel=(.*)$", text, re.M).group(1)
    assert "Workspace \u203a Scripts \u203a {#AppName}." in line


def test_iss_entry_source_exists():
    iss = ROOT / "installer" / "windows"
    text = (iss / "YtdlpForResolve.iss").read_text(encoding="utf-8-sig")
    rel = re.search(r'#define EntrySource "(.*)"', text).group(1)
    assert (iss / Path(*rel.split("\\"))).is_file()


def test_entry_script_constants_match_config():
    text = (ROOT / "src" / "YT-DLP Downloader.py").read_text(encoding="utf-8")
    name = re.search(r'^APP_NAME = "(.*?)"', text, re.M).group(1)
    app_id = re.search(r'^APP_ID = "(.*?)"', text, re.M).group(1)
    assert (name, app_id) == (config.APP_NAME, config.APP_ID)


def test_dev_install_destination_matches_uninstall():
    dev_install = _load("dev_install")
    assert dev_install.entry_dest_name() == uninstall.ENTRY_SCRIPT


def test_find_iscc_falls_back_to_program_files(tmp_path, monkeypatch):
    monkeypatch.setattr(build.shutil, "which", lambda _name: None)
    exe = tmp_path / "Inno Setup 6" / "ISCC.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    assert build.find_iscc({"ProgramFiles": str(tmp_path)}) == str(exe)
    assert build.find_iscc({"ProgramFiles(x86)": str(tmp_path / "none")}) is None


def test_find_iscc_x86_program_files(tmp_path, monkeypatch):
    monkeypatch.setattr(build.shutil, "which", lambda _name: None)
    exe = tmp_path / "Inno Setup 6" / "ISCC.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    env = {"ProgramFiles(x86)": str(tmp_path), "ProgramFiles": str(tmp_path / "none")}
    assert build.find_iscc(env) == str(exe)


mac = _load("mac_pkg_info")
manual_zip = _load("build_manual_zip")

INFO = {
    "app_name": "Foo Bar",
    "app_id": "FooBar",
    "version": "1.2.3",
    "github_repo": "Some_User/foo",
    "author": "Me",
}


def test_owner_slug():
    assert mac.owner_slug("Some_User/foo") == "Some-User"
    assert mac.owner_slug("<>/x") == "placeholder"
    assert mac.owner_slug("/x") == "placeholder"
    assert mac.owner_slug("octo-cat/x") == "octo-cat"


def test_pkg_identifiers_and_names():
    assert mac.pkg_identifiers(INFO) == {
        "script": "io.github.Some-User.foobar.script",
        "app": "io.github.Some-User.foobar.app",
    }
    assert mac.pkg_file_name(INFO) == "FooBar-1.2.3.pkg"
    assert mac.entry_dest_name(INFO) == "Foo Bar.py"


def test_install_locations():
    loc = mac.install_locations(INFO)
    assert loc["app"] == "/Library/Application Support/FooBar/app"
    assert loc["script"].endswith("/DaVinci Resolve/Fusion/Scripts/Utility")
    assert loc["script"].startswith("/Library/Application Support/Blackmagic Design/")


def test_pkg_install_locations_resolve_to_runtime_dirs_on_mac(tmp_path, monkeypatch):
    """In the home domain the Installer roots these under ~; they must equal what the code reads."""
    monkeypatch.setattr(config, "_is_windows", lambda: False)
    monkeypatch.setattr(config, "_is_mac", lambda: True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    loc = mac.install_locations(product_info.product_info())
    assert tmp_path / loc["script"].lstrip("/") == config.scripts_utility_dir()
    assert tmp_path / loc["app"].lstrip("/") == config.app_lib_dir()


def test_entry_dest_name_agrees_across_tools():
    real = product_info.product_info()
    dev_install = _load("dev_install")
    assert mac.entry_dest_name(real) == uninstall.ENTRY_SCRIPT == dev_install.entry_dest_name()


def test_iss_entry_source_basename_matches_product_info():
    text = (ROOT / "installer" / "windows" / "YtdlpForResolve.iss").read_text(encoding="utf-8-sig")
    rel = re.search(r'#define EntrySource "(.*)"', text).group(1)
    assert rel.split("\\")[-1] == product_info.product_info()["source_entry"]
    assert (ROOT / "src" / product_info.SOURCE_ENTRY).is_file()


def test_distribution_rendering():
    template = (ROOT / "installer" / "macos" / "distribution.xml").read_text(encoding="utf-8")
    assert '<domains enable_localSystem="false" enable_currentUserHome="true"' in template
    assert '<options customize="never" require-scripts="false"' in template
    assert 'hostArchitectures="arm64,x86_64"' in template
    assert 'enable_anywhere="false"' in template
    info = {**INFO, "app_name": 'Foo & "Bar"'}
    text = mac.render_distribution(info, template)
    assert "<title>Foo &amp; \"Bar\"</title>" in text
    for ident in mac.pkg_identifiers(info).values():
        assert f'<pkg-ref id="{ident}" version="1.2.3">' in text
    assert "@" not in text
    assert ">script.pkg</pkg-ref>" in text
    assert ">app.pkg</pkg-ref>" in text
    import xml.etree.ElementTree as ET

    assert ET.fromstring(text.split("?>", 1)[1]).find("title").text == 'Foo & "Bar"'


def test_mac_pkg_info_cli():
    def run(*args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "mac_pkg_info.py"), *args],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    assert run("--field", "pkg_name") == f"{config.APP_ID}-{config.VERSION}.pkg"
    assert json.loads(run())["entry_dest_name"] == f"{config.APP_NAME}.py"


def test_build_pkg_script_has_no_hardcoded_product():
    text = (ROOT / "installer" / "macos" / "build_pkg.sh").read_text(encoding="utf-8")
    assert "set -euo pipefail" in text
    assert "trap" in text
    assert config.APP_ID not in text
    assert "YT-DLP Downloader" not in text
    assert "notarytool log" in text and "--timestamp" in text


def test_manual_zip_contents(tmp_path):
    info = product_info.product_info()
    target = manual_zip.build_zip(info, ROOT, tmp_path)
    assert target.name == f"{config.APP_ID}-manual-{config.VERSION}.zip"
    import zipfile

    with zipfile.ZipFile(target) as zf:
        names = zf.namelist()
        assert f"{config.APP_NAME}.py" in names
        for lic in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "INSTALL.txt"):
            assert lic in names
        assert "rf/rf_engine/config.py" in names
        assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]
        install = zf.read("INSTALL.txt").decode("utf-8")
    assert "%APPDATA%" in install and "%LOCALAPPDATA%" in install
    assert f"~/Library/Application Support/{config.APP_ID}/app/" in install
    assert "Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/" in install


def test_iss_removes_the_empty_app_data_folder_after_uninstall():
    text = (ROOT / "installer" / "windows" / "YtdlpForResolve.iss").read_text(encoding="utf-8-sig")
    code = text.split("[Code]", 1)[1]
    assert "usPostUninstall" in code
    assert "RemoveDir(ExpandConstant('{localappdata}\\{#AppId}'))" in code
    # The window's Settings › Uninstall runs the uninstaller by this name with /SILENT.
    assert uninstall.INNO_UNINSTALLER == "unins000.exe"
    assert "DefaultDirName={localappdata}\\{#AppId}\\app" in text


# --- upgrades: no stale files from an older version ---------------------------------------


def test_iss_deletes_old_package_folders_before_installing():
    text = (ROOT / "installer" / "windows" / "YtdlpForResolve.iss").read_text(encoding="utf-8-sig")
    section = text.split("[InstallDelete]", 1)[1].split("\n[", 1)[0]
    entries = re.findall(r'^Type: \w+; Name: "(.+?)"', section, re.M)
    expected = sorted(p.name for p in (ROOT / "src" / "rf").iterdir()
                      if p.is_dir() and p.name != "__pycache__")
    assert sorted(entries) == ["{app}\\" + name for name in expected]
    # Only those folders: {app} itself holds the uninstaller, which must survive an upgrade.


def test_preinstall_rendering():
    template = (ROOT / "installer" / "macos" / "app-preinstall.sh").read_text(encoding="utf-8")
    text = mac.render_preinstall(INFO, template)
    assert '"$HOME/Library/Application Support/FooBar/app"' in text
    assert "@" not in text
    assert text.startswith("#!/bin/sh\n")
    with pytest.raises(ValueError):
        mac.render_preinstall({**INFO, "app_id": 'Foo"; rm -rf /'}, template)


def test_build_pkg_passes_the_preinstall_to_the_app_component():
    text = (ROOT / "installer" / "macos" / "build_pkg.sh").read_text(encoding="utf-8")
    assert "--preinstall" in text
    app_build = text.split("pkgbuild")[2]  # the second call builds the app component
    assert "--scripts" in app_build and '"$app_id"' in app_build


def test_mac_pkg_info_cli_writes_executable_preinstall(tmp_path):
    out = tmp_path / "scripts" / "preinstall"
    out.parent.mkdir()
    subprocess.run([sys.executable, str(SCRIPTS / "mac_pkg_info.py"), "--preinstall", str(out)],
                   check=True)
    text = out.read_bytes().decode("utf-8")
    assert f"Library/Application Support/{config.APP_ID}/app" in text
    assert "\r" not in text


SH = shutil.which("sh")


@pytest.mark.skipif(SH is None, reason="needs a POSIX sh")
def test_preinstall_removes_only_the_old_app_folder(tmp_path):
    template = (ROOT / "installer" / "macos" / "app-preinstall.sh").read_text(encoding="utf-8")
    script = tmp_path / "preinstall"
    script.write_bytes(mac.render_preinstall(INFO, template).encode("utf-8"))
    home = tmp_path / "home"
    data = home / "Library" / "Application Support" / "FooBar"
    (data / "app" / "rf_old").mkdir(parents=True)
    (data / "app" / "rf_old" / "gone.py").write_text("x", encoding="utf-8")
    (data / "bin").mkdir()
    (data / "settings.json").write_text("{}", encoding="utf-8")

    def run(env_home):
        env = {k: v for k, v in os.environ.items() if k != "HOME"}
        if env_home is not None:
            env["HOME"] = env_home
        return subprocess.run([SH, str(script), "pkg", "target", "/"], env=env).returncode

    assert run(None) == 0 and (data / "app").exists()  # no HOME: do nothing
    assert run("/") == 0 and (data / "app").exists()
    assert run(str(home)) == 0
    assert not (data / "app").exists()
    assert (data / "bin").exists() and (data / "settings.json").exists()
    assert run(str(home)) == 0  # fresh install: nothing to remove
