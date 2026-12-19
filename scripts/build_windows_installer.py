"""Build the Windows installer with Inno Setup 6.3+ (ISCC).

    python scripts/build_windows_installer.py [--iscc PATH]

Name, id, version, publisher and URL come from scripts/product_info.py and are passed to
installer/windows/YtdlpForResolve.iss as /D defines. Output: dist/<AppId>-Setup-<version>.exe
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from product_info import ROOT, product_info

ISS = ROOT / "installer" / "windows" / "YtdlpForResolve.iss"
DIST = ROOT / "dist"


def installer_name(info: dict[str, str]) -> str:
    return f"{info['app_id']}-Setup-{info['version']}.exe"


def iscc_args(info: dict[str, str], iss: Path, out_dir: Path, iscc: str = "ISCC.exe") -> list[str]:
    base = f"{info['app_id']}-Setup-{info['version']}"
    return [
        iscc,
        f"/DAppName={info['app_name']}",
        f"/DAppId={info['app_id']}",
        f"/DAppVersion={info['version']}",
        f"/DAppPublisher={info['author']}",
        f"/DAppURL=https://github.com/{info['github_repo']}",
        f"/O{out_dir}",
        f"/F{base}",
        str(iss),
    ]


def find_iscc(env: dict[str, str] | None = None) -> str | None:
    """ISCC on PATH, else the default Inno Setup 6.3+ install folders."""
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    env = os.environ if env is None else env
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = env.get(var)
        if base:
            candidate = Path(base) / "Inno Setup 6" / "ISCC.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--iscc", help="path to ISCC.exe (default: found on PATH)")
    args = parser.parse_args(argv)
    iscc = args.iscc or find_iscc()
    if not iscc:
        print("ISCC.exe (Inno Setup 6.3+) not found; install it or pass --iscc.", file=sys.stderr)
        return 2
    info = product_info()
    DIST.mkdir(exist_ok=True)
    result = subprocess.run(iscc_args(info, ISS, DIST, iscc))
    if result.returncode == 0:
        print(f"Built {DIST / installer_name(info)}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
