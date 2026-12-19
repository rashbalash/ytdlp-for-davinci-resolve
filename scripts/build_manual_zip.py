"""Build the manual-install zip: dist/<AppId>-manual-<version>.zip

    python scripts/build_manual_zip.py

Contains <AppName>.py (entry script), rf/ (the package), the licence files and INSTALL.txt.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from mac_pkg_info import SCRIPTS_UTILITY_LOCATION, entry_dest_name
from product_info import ROOT, product_info

SOURCE_ENTRY = "Resolve Fetch.py"
LICENCE_FILES = ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")


def zip_name(info: dict[str, str]) -> str:
    return f"{info['app_id']}-manual-{info['version']}.zip"


def install_text(info: dict[str, str]) -> str:
    entry, app_id, name = entry_dest_name(info), info["app_id"], info["app_name"]
    mac_utility = "~" + SCRIPTS_UTILITY_LOCATION
    return f"""{name} {info['version']}: manual install

Use this only if you cannot run the installer. Close DaVinci Resolve Studio first.
Both steps copy files for your user only; no administrator rights are needed.

Windows
  1. Copy "{entry}" to
       %APPDATA%\\Blackmagic Design\\DaVinci Resolve\\Support\\Fusion\\Scripts\\Utility\\
  2. Copy the CONTENTS of the "rf" folder (rf_engine, rf_resolve, rf_ui, assets) to
       %LOCALAPPDATA%\\{app_id}\\app\\
     Optionally copy LICENSE, NOTICE and THIRD_PARTY_NOTICES.md there too.

macOS
  1. Copy "{entry}" to
       {mac_utility}/
  2. Copy the CONTENTS of the "rf" folder (rf_engine, rf_resolve, rf_ui, assets) to
       ~/Library/Application Support/{app_id}/app/
     Optionally copy LICENSE, NOTICE and THIRD_PARTY_NOTICES.md there too.

Then start DaVinci Resolve Studio and choose Workspace > Scripts > {name}.
The first run downloads the tools it needs.
"""


def build_zip(info: dict[str, str], repo_root: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / zip_name(info)
    pkg = repo_root / "src" / "rf"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(repo_root / "src" / SOURCE_ENTRY, entry_dest_name(info))
        for path in sorted(pkg.rglob("*")):
            rel = path.relative_to(pkg)
            if path.is_file() and "__pycache__" not in rel.parts and path.suffix != ".pyc":
                zf.write(path, "rf/" + rel.as_posix())
        for name in LICENCE_FILES:
            zf.write(repo_root / name, name)
        zf.writestr("INSTALL.txt", install_text(info))
    return target


def main() -> int:
    print(f"Built {build_zip(product_info(), ROOT, ROOT / 'dist')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
