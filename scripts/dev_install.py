"""Developer helper: copy this checkout into the installed layout, as the installers do.

    python scripts/dev_install.py            # install for the current user
    python scripts/dev_install.py --dry-run  # only print where files would go

Entry script -> <Resolve Scripts>/Utility/<APP_NAME>.py; src/rf -> <app data>/app (replaced).
Restart Resolve (or reopen Workspace › Scripts) afterwards.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ENTRY = "Resolve Fetch.py"  # file name in the repo; installed as "<APP_NAME>.py"
LICENCE_FILES = ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")


def entry_dest_name() -> str:
    """Installed entry-script name; follows config.APP_NAME (same rule as rf_engine.uninstall)."""
    if str(ROOT / "src" / "rf") not in sys.path:
        sys.path.insert(0, str(ROOT / "src" / "rf"))
    from rf_engine import config

    return f"{config.APP_NAME}.py"


def install(repo_root: Path, utility_dir: Path, lib_dir: Path) -> list[Path]:
    """Copy the entry script and the rf package (+ licence files); return what was written."""
    src = repo_root / "src"
    utility_dir.mkdir(parents=True, exist_ok=True)
    entry = utility_dir / entry_dest_name()
    shutil.copy2(src / SOURCE_ENTRY, entry)
    if lib_dir.exists():
        shutil.rmtree(lib_dir)
    shutil.copytree(src / "rf", lib_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in LICENCE_FILES:
        if (repo_root / name).is_file():
            shutil.copy2(repo_root / name, lib_dir / name)
    return [entry, lib_dir]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print targets only")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / "src" / "rf"))
    from rf_engine import config

    utility_dir, lib_dir = config.scripts_utility_dir(), config.app_lib_dir()
    if args.dry_run:
        print(f"Would copy {ROOT / 'src' / SOURCE_ENTRY} -> {utility_dir / entry_dest_name()}")
        print(f"Would replace {lib_dir} with {ROOT / 'src' / 'rf'}")
        return 0
    for path in install(ROOT, utility_dir, lib_dir):
        print(f"Installed {path}")
    print(f"Open DaVinci Resolve Studio and choose Workspace › Scripts › {config.APP_NAME}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
