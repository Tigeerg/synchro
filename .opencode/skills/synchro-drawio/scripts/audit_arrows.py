"""Audit SVG arrowheads vs boxes for the Synchro house-style diagrams.

Root cause this guards against: the notched marker (markerWidth=11, refX=2) draws
its tip ~9px BEYOND the path endpoint. If a path ends on a box edge or inside it,
the arrowhead visually overlaps the box. End paths at <= boxEdge - 12px.

Usage:
    python audit_arrows.py file1.svg file2.svg ...
    python audit_arrows.py            # scans ./ and docs/assets for *.svg

Exit code 0 if no issues, 1 otherwise. Large background containers
(width > 560 or height > 300) are ignored, since arrows legitimately end
inside them at inner boxes.
"""
import math
import os
import re
import sys

THRESHOLD = 9.0  # arrowhead overhang past the endpoint (markerWidth - refX)


def rects(text):
    out = []
    for m in re.finditer(r"<rect\b([^>]*?)/?>", text):
        a = m.group(1)

        def g(name):
            mm = re.search(name + r'="(-?[\d.]+)"', a)
            return float(mm.group(1)) if mm else None

        x, y, w, h = g("x"), g("y"), g("width"), g("height")
        if None in (x, y, w, h):
            continue
        # skip big background containers
        if w > 560 or h > 300:
            continue
        out.append((x, y, w, h))
    return out


def arrow_endpoints(text):
    out = []
    for m in re.finditer(r"<path\b([^>]*?)>", text):
        a = m.group(1)
        if "marker-end" not in a:
            continue
        dm = re.search(r'\bd="([^"]+)"', a)
        if not dm:
            continue
        nums = re.findall(r"-?\d+\.?\d*", dm.group(1))
        if len(nums) < 2:
            continue
        out.append((float(nums[-2]), float(nums[-1])))
    return out


def dist_to_rect(px, py, r):
    x, y, w, h = r
    dx = max(x - px, 0.0, px - (x + w))
    dy = max(y - py, 0.0, py - (y + h))
    inside = x <= px <= x + w and y <= py <= y + h
    return math.hypot(dx, dy), inside


def collect_files(argv):
    if argv:
        return argv
    files = []
    for d in (".", os.path.join("docs", "assets")):
        if os.path.isdir(d):
            files += [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".svg")]
    return files


def main():
    files = collect_files(sys.argv[1:])
    total = 0
    for f in files:
        try:
            text = open(f, encoding="utf-8").read()
        except OSError:
            continue
        rs = rects(text)
        issues = []
        for px, py in arrow_endpoints(text):
            for r in rs:
                d, inside = dist_to_rect(px, py, r)
                if inside:
                    issues.append((px, py, "INSIDE", r))
                    break
                if d < THRESHOLD:
                    issues.append((px, py, "NEAR %.1f" % d, r))
                    break
        if issues:
            total += len(issues)
            print("== %s (%d)" % (f, len(issues)))
            for px, py, kind, r in issues:
                print("   endpoint (%.0f,%.0f) %s rect=%s" % (px, py, kind, r))
    print("TOTAL:", total)
    sys.exit(0 if total == 0 else 1)


if __name__ == "__main__":
    main()
