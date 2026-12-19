"""Print the product's name, id, version, repo and author as JSON (read from rf_engine.config).

Release tooling (the installer build, CI) reads this so no name or version is hard-coded elsewhere.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ENTRY = "YT-DLP Downloader.py"  # repo file name; installed as <APP_NAME>.py


def product_info() -> dict[str, str]:
    sys.path.insert(0, str(ROOT / "src" / "rf"))
    try:
        from rf_engine import config
    finally:
        sys.path.pop(0)
    return {
        "app_name": config.APP_NAME,
        "app_id": config.APP_ID,
        "version": config.VERSION,
        "github_repo": config.GITHUB_REPO,
        "author": config.AUTHOR,
        "source_entry": SOURCE_ENTRY,
    }


def tag_matches_version(tag: str, version: str) -> bool:
    """True if a release tag is 'v<version>' optionally followed by a '-suffix' (e.g. -rc1)."""
    match = re.fullmatch(r"v(\d+(?:\.\d+)*)(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?", tag)
    return bool(match) and match.group(1) == version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check-tag", metavar="TAG", help="exit 1 unless TAG matches the version")
    parser.add_argument("--field", help="print one field as plain text")
    args = parser.parse_args(argv)
    info = product_info()
    if args.check_tag is not None:
        if tag_matches_version(args.check_tag, info["version"]):
            return 0
        print(
            f"Tag {args.check_tag!r} does not match version {info['version']!r} "
            "(expected v<version> or v<version>-<suffix>).",
            file=sys.stderr,
        )
        return 1
    if args.field:
        print(info[args.field])
    else:
        print(json.dumps(info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
