"""Dev-only: wrap src/rf/assets/icon.png in installer/windows/icon.ico (PNG-embedded, Vista+).

    python installer/windows/make_icon.py

Stdlib only. Re-run if the PNG changes; the .ico is committed so building needs no Python step.
"""

from __future__ import annotations

import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
PNG = HERE.parents[1] / "src" / "rf" / "assets" / "icon.png"
ICO = HERE / "icon.ico"


def png_to_ico(png: bytes) -> bytes:
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    width, height = struct.unpack(">II", png[16:24])
    if width > 256 or height > 256:
        raise ValueError("icon must be at most 256x256")
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack(
        "<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(png), len(header) + 16
    )
    return header + entry + png


if __name__ == "__main__":
    ICO.write_bytes(png_to_ico(PNG.read_bytes()))
    print(f"Wrote {ICO}")
