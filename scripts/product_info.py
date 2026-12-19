"""Print the product's name, id, version, repo and author as JSON (read from rf_engine.config).

Release tooling (the installer build, CI) reads this so no name or version is hard-coded elsewhere.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
    }


if __name__ == "__main__":
    print(json.dumps(product_info()))
