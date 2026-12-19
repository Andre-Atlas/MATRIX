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

import json
import os
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops

# A channel must move by more than this (0-255) for the pixel to count as changed. It keeps
# anti-aliasing noise out without hiding a real color change.
THRESHOLD = 16


def _color(value: str) -> tuple[float, ...] | None:
    """Parse a computed color (rgb, rgba, oklab, color(srgb)) to sRGB 0-255 plus alpha."""
    v = value.strip()
    nums = [float(x) for x in re.findall(r"-?[\d.]+(?:e-?\d+)?", v)]
    if v.startswith(("rgb(", "rgba(")) and len(nums) >= 3:
        return (*nums[:3], nums[3] if len(nums) > 3 else 1.0)
    if v.startswith("color(srgb") and len(nums) >= 3:
        return (*(n * 255 for n in nums[:3]), nums[3] if len(nums) > 3 else 1.0)
    if v.startswith("oklab(") and len(nums) >= 3:
        lab_l, lab_a, lab_b = nums[:3]
        l_ = (lab_l + 0.3963377774 * lab_a + 0.2158037573 * lab_b) ** 3
        m_ = (lab_l - 0.1055613458 * lab_a - 0.0638541728 * lab_b) ** 3
        s_ = (lab_l - 0.0894841775 * lab_a - 1.2914855480 * lab_b) ** 3
        lin = (
            4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
            -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
            -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
        )

        def enc(x: float) -> float:
            x = min(1.0, max(0.0, x))
            return 255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)

        return (*(enc(x) for x in lin), nums[3] if len(nums) > 3 else 1.0)
    return None


def _shadow(value: str) -> list[tuple]:
    """Box-shadow layers without the empty ones Tailwind pads with (0 offset, 0 blur, 0 spread)."""
    layers, depth, cur = [], 0, ""
    for ch in value + ",":
        if ch == "," and depth == 0:
            layers.append(cur.strip())
            cur = ""
            continue
        depth += ch == "("
        depth -= ch == ")"
        cur += ch
    out = []
    for layer in layers:
        color_match = re.match(r"((?:rgba?|oklab|color)\([^)]*\))\s*(.*)", layer)
        if not color_match:
            continue
        lengths = tuple(float(x) for x in re.findall(r"-?[\d.]+(?=px)", color_match.group(2)))
        if not any(lengths):
            continue
        color = _color(color_match.group(1)) or (0.0, 0.0, 0.0, 0.0)
        out.append(((*(round(c) for c in color[:3]), round(color[3] * 100)), lengths, "inset" in layer))
    return out


def _same(prop: str, a: str, b: str) -> bool:
    if a == b:
        return True
    if prop == "box-shadow":
        sa, sb = _shadow(a), _shadow(b)
        return len(sa) == len(sb) and all(
            x[1:] == y[1:] and all(abs(p - q) <= 2 for p, q in zip(x[0], y[0])) for x, y in zip(sa, sb)
        )
    if prop == "border-radius":
        try:
            # rounded-full: 9999px in Tailwind 3, calc(infinity * 1px) in Tailwind 4.
            return float(a.rstrip("px")) >= 9999 and float(b.rstrip("px")) >= 9999
        except ValueError:
            return False
    if "color" in prop:
        ca, cb = _color(a), _color(b)
        if ca and cb:
            if ca[3] == 0 and cb[3] == 0:
                return True
            return all(abs(x - y) <= 2 for x, y in zip(ca[:3], cb[:3])) and abs(ca[3] - cb[3]) <= 0.01
    return False


def _load(path: Path) -> tuple[list[str], list[dict]]:
    data = json.loads(path.read_text())
    if isinstance(data, list):
        return [], data
    return data["props"], data["nodes"]


STYLE_DIFFS: dict[tuple[str, str, str, str], set[str]] = {}
TEXT_DIFFS: list[str] = []


def layout_causes(base_file: Path, head_file: Path, limit: int = 4) -> list[str]:
    """Innermost elements whose size changed, from the *.layout.json dumps of u2-visual-shots.cjs.

    Also records, in STYLE_DIFFS, every computed style that differs between base and head.
    """
    if not base_file.exists() or not head_file.exists():
        return []
    props, a = _load(base_file)
    _, b = _load(head_file)
    n = min(len(a), len(b))
    for i in range(n):
        if a[i]["tag"] != b[i]["tag"] or a[i]["parent"] != b[i]["parent"]:
            n = i
            break
    notes = [] if n == len(a) == len(b) else [f"DOM differs after element {n} ({len(a)} -> {len(b)} elements)"]
    screen = head_file.name.replace(".layout.json", "")
    texts = [f'"{a[i]["text"]}" -> "{b[i]["text"]}"' for i in range(n) if a[i]["text"] != b[i]["text"]]
    if texts:
        TEXT_DIFFS.append(f"{screen}: {len(texts)} text(s) changed, e.g. " + "; ".join(texts[:3]))
    for i in range(n):
        if b[i]["tag"] == "option":
            continue  # drawn by the browser only when the select is open
        p = b[i]["parent"]
        # divide-y: the line moved from the top of the next row to the bottom of this one; same pixels.
        in_divide = 0 <= p < n and "divide-" in b[p]["cls"]
        # space-y: the gap moved from the top of the next child to the bottom of this one. A real
        # change in the gap still shows as a size change in layout_causes.
        in_space = 0 <= p < n and "space-y-" in b[p]["cls"]
        for j, prop in enumerate(props):
            if in_divide and prop.startswith("border-"):
                continue
            if in_space and prop in ("margin-top", "margin-bottom"):
                continue
            va, vb = a[i]["style"][j], b[i]["style"][j]
            if not _same(prop, va, vb):
                STYLE_DIFFS.setdefault((prop, va, vb, f"<{b[i]['tag']} class=\"{b[i]['cls'][:110]}\">"), set()).add(screen)
    changed = [abs(a[i]["box"][2] - b[i]["box"][2]) >= 1 or abs(a[i]["box"][3] - b[i]["box"][3]) >= 1 for i in range(n)]
    inner = [False] * n
    for i in range(n - 1, -1, -1):
        p = b[i]["parent"]
        if 0 <= p < n and (changed[i] or inner[i]):
            inner[p] = True
    for i in range(n):
        if changed[i] and not inner[i]:
            cls = b[i]["cls"][:90]
            text = f' "{b[i]["text"]}"' if b[i]["text"] else ""
            ab, bb = a[i]["box"], b[i]["box"]
            notes.append(f"<{b[i]['tag']} class=\"{cls}\">{text} {ab[2]}x{ab[3]} -> {bb[2]}x{bb[3]}")
            if len(notes) >= limit:
                break
    return notes


def elements_in(head_file: Path, box: tuple[int, int, int, int], limit: int = 4) -> list[str]:
    """Leaf elements of the head page that lie inside the changed area, to name what changed."""
    if not head_file.exists():
        return []
    _, nodes = _load(head_file)
    x0, y0, x1, y1 = box
    has_child = {nd["parent"] for nd in nodes}
    found = []
    for i, nd in enumerate(nodes):
        bx, by, bw, bh = nd["box"]
        if i in has_child or bw < 1 or bh < 1:
            continue
        if bx + bw >= x0 - 2 and bx <= x1 + 2 and by + bh >= y0 - 2 and by <= y1 + 2:
            found.append(f"<{nd['tag']} class=\"{nd['cls'][:80]}\"> {nd['text']}".rstrip())
            if len(found) >= limit:
                break
    return found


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
        causes = layout_causes(base / name.replace(".png", ".layout.json"), head / name.replace(".png", ".layout.json"))
        if not causes:
            causes = ["in: " + c for c in elements_in(head / name.replace(".png", ".layout.json"), (xs.min(), ys.min(), xs.max(), ys.max()))]
        why = "".join(f"; {c}" for c in causes)
        rows.append((name, f"{share:.3f}% of pixels changed ({box}){size}{why}"))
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

    styles = [
        f"{sorted(scr)[0]} (+{len(scr) - 1}): {prop}: {va} -> {vb} on {el}"
        for (prop, va, vb, el), scr in sorted(STYLE_DIFFS.items(), key=lambda kv: (sorted(kv[1])[0], kv[0]))
    ]
    if styles:
        print(f"\nComputed styles that differ ({len(styles)}):")
        print("\n".join(styles))

    if TEXT_DIFFS:
        print("\nText that differs (content, not style):")
        print("\n".join(TEXT_DIFFS))

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("## Visual diff against the base branch\n\n| Screen | Result |\n|---|---|\n")
            fh.writelines(f"| {name} | {what} |\n" for name, what in rows)
            fh.write(f"\n{len(changed)} of {len(rows)} screen(s) differ. Images: artifact `telas-principais`.\n")
    if os.environ.get("GITHUB_ACTIONS"):
        # GitHub keeps 4 KB of an annotation: list only the screens that differ, each line cut short.
        short = [line[:300] for line in lines if ": identical" not in line]
        body = "%0A".join(line.replace("%", "%25") for line in short) if short else "all screens identical"
        print(f"::notice title=Visual diff ({len(changed)} of {len(rows)} screens differ)::{body}")
        if styles:
            shown = "%0A".join(x[:300].replace("%", "%25") for x in styles[:40])
            print(f"::notice title=Computed styles that differ ({len(styles)})::{shown}")
        if TEXT_DIFFS:
            shown = "%0A".join(x[:200].replace("%", "%25") for x in TEXT_DIFFS)
            print(f"::notice title=Text that differs (content, not style)::{shown}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
