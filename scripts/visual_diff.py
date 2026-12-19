#!/usr/bin/env python3
"""Compare two folders of screenshots of the same screens (base branch and pull request).

For each PNG present in either folder, reports the share of pixels that changed and the box
around them, and writes a side-by-side image (base | head | head with changes in red) for every
screen that changed. The report goes to stdout, to the job summary and to one CI annotation.
Differences never fail the job: the point is to show them, so a person decides.

Usage:
    uv run --with pillow --with numpy python scripts/visual_diff.py BASE_DIR HEAD_DIR OUT_DIR
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops

# A channel must move by more than this (0-255) for the pixel to count as changed. It keeps
# anti-aliasing noise out without hiding a real color change.
THRESHOLD = 16


def compare(base: Path, head: Path, out: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    out.mkdir(parents=True, exist_ok=True)
    names = sorted({p.name for p in base.glob("*.png")} | {p.name for p in head.glob("*.png")})
    for name in names:
        pa, pb = base / name, head / name
        if not pa.exists() or not pb.exists():
            rows.append((name, "only in " + ("base" if pa.exists() else "head")))
            continue
        a = Image.open(pa).convert("RGB")
        b = Image.open(pb).convert("RGB")
        w, h = max(a.width, b.width), max(a.height, b.height)
        a2 = Image.new("RGB", (w, h))
        a2.paste(a)
        b2 = Image.new("RGB", (w, h))
        b2.paste(b)
        changed = np.asarray(ImageChops.difference(a2, b2)).max(axis=2) > THRESHOLD
        share = float(changed.mean()) * 100
        size = "" if a.size == b.size else f", size {a.width}x{a.height} -> {b.width}x{b.height}"
        if not changed.any():
            rows.append((name, f"identical{size}"))
            continue
        ys, xs = np.nonzero(changed)
        box = f"x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()}"
        rows.append((name, f"{share:.3f}% of pixels changed ({box}){size}"))
        mask = Image.fromarray((changed * 255).astype("uint8"))
        marked = b2.copy()
        marked.paste(Image.new("RGB", (w, h), (255, 0, 0)), (0, 0), mask)
        side = Image.new("RGB", (w * 3, h))
        side.paste(a2, (0, 0))
        side.paste(b2, (w, 0))
        side.paste(marked, (2 * w, 0))
        side.save(out / name.replace(".png", "-diff.png"))
    return rows


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    base, head, out = (Path(p) for p in sys.argv[1:])
    rows = compare(base, head, out)
    changed = [r for r in rows if not r[1].startswith("identical")]
    lines = [f"{name}: {what}" for name, what in rows]
    print("\n".join(lines))
    print(f"\n{len(rows)} screen(s), {len(changed)} with differences")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("## Visual diff against the base branch\n\n| Screen | Result |\n|---|---|\n")
            fh.writelines(f"| {name} | {what} |\n" for name, what in rows)
            fh.write(f"\n{len(changed)} of {len(rows)} screen(s) differ. Images: artifact `telas-principais`.\n")
    if os.environ.get("GITHUB_ACTIONS"):
        body = "%0A".join(lines) if lines else "no screenshots"
        print(f"::notice title=Visual diff ({len(changed)} of {len(rows)} screens differ)::{body}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
