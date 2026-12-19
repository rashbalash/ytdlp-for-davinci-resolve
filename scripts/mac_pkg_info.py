"""Values and distribution XML for the macOS .pkg, derived from product_info (nothing hard-coded).

    python scripts/mac_pkg_info.py                      # all values as JSON
    python scripts/mac_pkg_info.py --field pkg_name     # one value, plain text
    python scripts/mac_pkg_info.py --distribution OUT   # render installer/macos/distribution.xml
    python scripts/mac_pkg_info.py --preinstall OUT     # render installer/macos/app-preinstall.sh

installer/macos/build_pkg.sh reads these so it only orchestrates pkgbuild/productbuild.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from product_info import ROOT, product_info

DISTRIBUTION_TEMPLATE = ROOT / "installer" / "macos" / "distribution.xml"
PREINSTALL_TEMPLATE = ROOT / "installer" / "macos" / "app-preinstall.sh"
_SAFE_SHELL_PATH = re.compile(r"^[A-Za-z0-9 ._/-]+$")
SCRIPT_PKG_FILE = "script.pkg"
APP_PKG_FILE = "app.pkg"
# Paths are written as for the system domain; in the current-user-home domain the Installer
# resolves them under the user's home directory (see the Task 14 report / manual checklist).
SCRIPTS_UTILITY_LOCATION = (
    "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
)


def owner_slug(github_repo: str) -> str:
    """GitHub owner part of 'owner/repo', reduced to [A-Za-z0-9-]; placeholder if unusable."""
    owner = github_repo.split("/", 1)[0]
    if owner.startswith("<"):
        return "placeholder"
    slug = re.sub(r"[^A-Za-z0-9-]+", "-", owner).strip("-")
    return slug or "placeholder"


def pkg_identifiers(info: dict[str, str]) -> dict[str, str]:
    base = f"io.github.{owner_slug(info['github_repo'])}.{info['app_id'].lower()}"
    return {"script": f"{base}.script", "app": f"{base}.app"}


def pkg_file_name(info: dict[str, str]) -> str:
    return f"{info['app_id']}-{info['version']}.pkg"


def entry_dest_name(info: dict[str, str]) -> str:
    """Installed entry-script name (same rule as dev_install / rf_engine.uninstall)."""
    return f"{info['app_name']}.py"


def install_locations(info: dict[str, str]) -> dict[str, str]:
    return {
        "script": SCRIPTS_UTILITY_LOCATION,
        "app": f"/Library/Application Support/{info['app_id']}/app",
    }


def render_distribution(info: dict[str, str], template: str) -> str:
    ids = pkg_identifiers(info)
    values = {
        "@TITLE@": escape(info["app_name"]),
        "@VERSION_ATTR@": quoteattr(info["version"]),
        "@SCRIPT_ID_ATTR@": quoteattr(ids["script"]),
        "@APP_ID_ATTR@": quoteattr(ids["app"]),
        "@SCRIPT_PKG@": SCRIPT_PKG_FILE,
        "@APP_PKG@": APP_PKG_FILE,
    }
    for key, value in values.items():
        template = template.replace(key, value)
    return template


def render_preinstall(info: dict[str, str], template: str) -> str:
    """The app component's preinstall script, removing the old app folder under $HOME."""
    app_dir = install_locations(info)["app"].lstrip("/")
    if not _SAFE_SHELL_PATH.match(app_dir) or ".." in app_dir:
        raise ValueError(f"unsafe app folder for a shell script: {app_dir!r}")
    return template.replace("@APP_DIR@", app_dir)


def pkg_values(info: dict[str, str]) -> dict[str, str]:
    ids, loc = pkg_identifiers(info), install_locations(info)
    return {
        "pkg_name": pkg_file_name(info),
        "entry_dest_name": entry_dest_name(info),
        "script_identifier": ids["script"],
        "app_identifier": ids["app"],
        "script_location": loc["script"],
        "app_location": loc["app"],
        "script_pkg_file": SCRIPT_PKG_FILE,
        "app_pkg_file": APP_PKG_FILE,
        "version": info["version"],
        "app_id": info["app_id"],
        "source_entry": info["source_entry"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--field", help="print one value as plain text")
    parser.add_argument("--distribution", metavar="OUT", help="write the rendered distribution XML")
    parser.add_argument("--preinstall", metavar="OUT", help="write the app preinstall script")
    args = parser.parse_args(argv)
    info = product_info()
    values = pkg_values(info)
    if args.distribution:
        text = render_distribution(info, DISTRIBUTION_TEMPLATE.read_text(encoding="utf-8"))
        Path(args.distribution).write_text(text, encoding="utf-8")
    elif args.preinstall:
        text = render_preinstall(info, PREINSTALL_TEMPLATE.read_text(encoding="utf-8"))
        out = Path(args.preinstall)
        out.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))  # LF: it is run by sh
        out.chmod(0o755)
    elif args.field:
        if args.field not in values:
            print(f"unknown field {args.field!r}; one of {', '.join(values)}", file=sys.stderr)
            return 2
        print(values[args.field])
    else:
        print(json.dumps(values))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
