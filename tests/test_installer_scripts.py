from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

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
    }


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
    text = (ROOT / "installer" / "windows" / "ResolveFetch.iss").read_text(encoding="utf-8-sig")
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
    text = (iss / "ResolveFetch.iss").read_text(encoding="utf-8-sig")
    rel = re.search(r'#define EntrySource "(.*)"', text).group(1)
    assert (iss / Path(*rel.split("\\"))).is_file()


def test_entry_script_constants_match_config():
    text = (ROOT / "src" / "Resolve Fetch.py").read_text(encoding="utf-8")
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
