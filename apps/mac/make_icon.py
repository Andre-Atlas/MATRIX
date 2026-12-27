"""Rebuilds Resources/MATRIX.icns and Resources/icon.png from Resources/icon.svg.

Only needed when the drawing changes: the results are in the repository, so building the app needs nothing extra.
Needs `rsvg-convert` (`apt install librsvg2-bin` or `brew install librsvg`).
"""

import struct
import subprocess
from pathlib import Path

RESOURCES = Path(__file__).parent / "Resources"
# The PNG entries of an .icns: type and side in pixels.
ENTRIES = (("icp4", 16), ("icp5", 32), ("ic07", 128), ("ic08", 256), ("ic09", 512), ("ic10", 1024),
           ("ic11", 32), ("ic12", 64), ("ic13", 256), ("ic14", 512))


def png(side: int) -> bytes:
    command = ["rsvg-convert", "-w", str(side), "-h", str(side), str(RESOURCES / "icon.svg")]
    return subprocess.run(command, check=True, capture_output=True).stdout


def main() -> None:
    chunks = b"".join(kind.encode() + struct.pack(">I", len(data) + 8) + data for kind, side in ENTRIES for data in [png(side)])
    (RESOURCES / "MATRIX.icns").write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)
    (RESOURCES / "icon.png").write_bytes(png(256))


if __name__ == "__main__":
    main()
