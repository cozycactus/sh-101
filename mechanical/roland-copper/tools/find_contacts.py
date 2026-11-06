"""Task 9b: original connector contact positions (rows P1-12 ... P83-92 along the bottom edge of the
drawing) -> holes-curated.json "contacts".  The solid tick below every contact gives x; y is the
median of the automatically detected holes of the row (the hole of a contact is often too faint to
detect, the tick is not).  Overlay crops go to work/contacts/."""
import json
import pathlib
import sys

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.geom import K, load_ref_gray, mm_to_px, px_to_mm  # noqa: E402

# name, first, last, window x0..x1 (mm), connector of today's board
ROWS = [("P1", 1, 12, 84, 124), ("P42", 42, 48, 200, 230), ("P57", 57, 61, 275, 298),
        ("P62", 62, 69, 312, 345), ("P74", 74, 82, 405, 445), ("P83", 83, 92, 493, 535)]
Y0, Y1 = 205.0, 218.0
TICK_BAND = (0.9, 1.8)     # mm below the hole centre
DARK = 110


def find_row(gray, holes, name, first, last, xa, xb):
    n = last - first + 1
    row = [h for h in holes if xa <= h["x"] <= xb and 210.5 <= h["y"] <= 214.5 and h["y"] > 206.5]
    hy = float(np.median([h["y"] for h in row]))
    (pa, pb), (pc, pd) = mm_to_px(xa, hy + TICK_BAND[0]), mm_to_px(xb, hy + TICK_BAND[1])
    band = gray[int(round(pb)):int(round(pd)) + 1, int(pa):int(pc)]
    dark = (band < DARK).mean(axis=0) > 0.8
    runs, i = [], 0
    while i < len(dark):
        if dark[i]:
            j = i
            while j < len(dark) and dark[j]:
                j += 1
            runs.append((i + j - 1) / 2 + int(pa))
            i = j
        else:
            i += 1
    xs = [px_to_mm(r, 0)[0] for r in runs]
    return hy, xs


def contacts(hy, xs, holes, first):
    """Hole x where the detector found the hole (within 0.6 mm of the tick), else tick x minus the row's
    median tick-hole offset."""
    row = [h for h in holes if abs(h["y"] - hy) < 1.5]
    off, pairs = [], []
    for x in xs:
        near = [h for h in row if abs(h["x"] - x) < 0.6]
        pairs.append(min(near, key=lambda h: abs(h["x"] - x)) if near else None)
        if near:
            off.append(x - pairs[-1]["x"])
    d = float(np.median(off)) if off else 0.0
    res = {}
    for k, (x, h) in enumerate(zip(xs, pairs)):
        res[f"P{first + k}"] = [round(h["x"], 3), round(h["y"], 3)] if h else [round(x - d, 3), round(hy, 3)]
    return res, d, sum(h is not None for h in pairs)


def main():
    gray = load_ref_gray()
    holes = json.loads((ROOT / "work" / "holes.json").read_text())
    out = {}
    (ROOT / "work" / "contacts").mkdir(exist_ok=True)
    for name, f, l, xa, xb in ROWS:
        hy, xs = find_row(gray, holes, name, f, l, xa, xb)
        n = l - f + 1
        # the row's own leader line (vertical rules 42/48 etc.) can add extra ticks: keep the n ticks
        # whose spacing matches the pitch
        print(name, "expect", n, "ticks found", len(xs), [round(x, 2) for x in xs])
        assert len(xs) == n, (name, len(xs), n)
        res, d, nd = contacts(hy, xs, holes, f)
        print("   offset tick-hole", round(d, 3), "holes detected", nd, "of", n)
        out.update(res)
        # overlay
        (a, b), (c, e) = mm_to_px(xa, 203), mm_to_px(xb, 220)
        cr = cv2.cvtColor(gray[int(b):int(e), int(a):int(c)], cv2.COLOR_GRAY2BGR)
        for k, (x, y) in res.items():
            px, py = mm_to_px(x, y)
            cv2.circle(cr, (int(px - a), int(py - b)), 5, (0, 0, 255), 1)
            cv2.putText(cr, k[1:], (int(px - a) - 8, int(py - b) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 0, 0), 1)
        cv2.imwrite(str(ROOT / "work" / "contacts" / f"{name}_found.png"), cv2.resize(cr, None, fx=2, fy=2))
    path = ROOT / "holes-curated.json"
    d = json.loads(path.read_text())
    d["contacts"] = out
    path.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    print("wrote", len(out), "contacts")
    return out


if __name__ == "__main__":
    main()
