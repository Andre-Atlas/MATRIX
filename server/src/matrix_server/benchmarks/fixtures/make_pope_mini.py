"""Regenerates the `pope_mini` fixture (images + manifest) with the standard library only.

POPE-style object probing on synthetic images: each image holds ONE coloured shape on a white
background; each image yields a positive question (the shape that is there) and a negative one (a
shape that is not). The images are drawn here, so the fixture is original and has no licence or
download dependency. Run `python make_pope_mini.py` to rewrite the files; a test checks that the
committed files equal the output of this script.
"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

SIZE = 224
HERE = Path(__file__).resolve().parent / "pope_mini"
COLORS = {"red": (220, 30, 30), "green": (30, 160, 60), "blue": (30, 70, 220), "black": (20, 20, 20)}
SHAPES = ("circle", "square", "triangle")
# (colour, shape, absent shape asked in the negative question)
IMAGES = [
    ("red", "circle", "square"),
    ("blue", "square", "triangle"),
    ("green", "triangle", "circle"),
    ("black", "circle", "triangle"),
    ("red", "square", "circle"),
    ("blue", "triangle", "square"),
    ("green", "circle", "triangle"),
    ("black", "square", "circle"),
]


def _inside(shape: str, x: int, y: int) -> bool:
    c, r = SIZE // 2, SIZE // 3
    if shape == "circle":
        return (x - c) ** 2 + (y - c) ** 2 <= r * r
    if shape == "square":
        return abs(x - c) <= r and abs(y - c) <= r
    # triangle pointing up: apex at the top centre, base at the bottom
    top, bottom = c - r, c + r
    if not top <= y <= bottom:
        return False
    half = (y - top) * r / (bottom - top)
    return abs(x - c) <= half


def _png(rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)  # filter type 0 per scanline
    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def render(color: str, shape: str) -> bytes:
    fg, bg = bytes(COLORS[color]), b"\xff\xff\xff"
    rows = [b"".join(fg if _inside(shape, x, y) else bg for x in range(SIZE)) for y in range(SIZE)]
    return _png(rows)


def build() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    manifest: list[str] = []
    for color, shape, absent in IMAGES:
        name = f"{color}_{shape}.png"
        files[name] = render(color, shape)
        for asked, answer in ((shape, "yes"), (absent, "no")):
            manifest.append(
                json.dumps(
                    {"image": name, "question": f"Is there a {asked} in the image?", "answer": answer},
                    sort_keys=True,
                )
            )
    files["manifest.jsonl"] = ("\n".join(manifest) + "\n").encode()
    return files


if __name__ == "__main__":
    HERE.mkdir(parents=True, exist_ok=True)
    for fname, data in build().items():
        (HERE / fname).write_bytes(data)
    print(f"wrote {len(build())} files to {HERE}")
