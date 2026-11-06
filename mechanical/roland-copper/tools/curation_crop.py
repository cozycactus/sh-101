"""Render a zoomed crop of the drawing around a part, with automatic holes (red) and curated holes (green)."""
import json
import pathlib
import sys

import cv2

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.geom import K, load_ref_gray, mm_to_px  # noqa: E402


def crop(ref, x0, y0, x1, y1, scale=3, curated=None, out=None, lugs=None):
    g = load_ref_gray()
    holes = json.loads((ROOT / "work" / "holes.json").read_text())
    px0, py0 = mm_to_px(x0, y0)
    px1, py1 = mm_to_px(x1, y1)
    px0, py0, px1, py1 = int(px0), int(py0), int(px1), int(py1)
    im = cv2.cvtColor(g[py0:py1, px0:px1], cv2.COLOR_GRAY2BGR)
    im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    for h in holes:
        px, py = mm_to_px(h["x"], h["y"])
        c = (round((px - px0) * scale), round((py - py0) * scale))
        if 0 <= c[0] < im.shape[1] and 0 <= c[1] < im.shape[0]:
            cv2.circle(im, c, round(0.5 / K * scale), (0, 0, 255), 1)
    for i, (x, y) in enumerate(curated or []):
        px, py = mm_to_px(x, y)
        c = (round((px - px0) * scale), round((py - py0) * scale))
        cv2.drawMarker(im, c, (0, 200, 0), cv2.MARKER_CROSS, 24, 2)
        cv2.putText(im, str(i), (c[0] + 8, c[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 140, 0), 2)
    for x, y in lugs or []:
        px, py = mm_to_px(x, y)
        c = (round((px - px0) * scale), round((py - py0) * scale))
        cv2.drawMarker(im, c, (0, 140, 255), cv2.MARKER_DIAMOND, 24, 2)
    # mm ticks every 5 mm
    import math
    for xm in range(math.ceil(x0 / 5) * 5, int(x1) + 1, 5):
        px, _ = mm_to_px(xm, y0)
        cx = round((px - px0) * scale)
        cv2.line(im, (cx, 0), (cx, 12), (255, 0, 0), 2)
        cv2.putText(im, str(xm), (cx + 3, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1)
    for ym in range(math.ceil(y0 / 5) * 5, int(y1) + 1, 5):
        _, py = mm_to_px(x0, ym)
        cy = round((py - py0) * scale)
        cv2.line(im, (0, cy), (12, cy), (255, 0, 0), 2)
        cv2.putText(im, str(ym), (16, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1)
    out = out or ROOT / "work" / "curation" / f"{ref}.png"
    cv2.imwrite(str(out), im)
    return out


if __name__ == "__main__":
    ref = sys.argv[1]
    x0, y0, x1, y1 = map(float, sys.argv[2:6])
    scale = float(sys.argv[6]) if len(sys.argv) > 6 else 3
    cur = lug = None
    cf = ROOT / "holes-curated.json"
    if cf.exists():
        d = json.loads(cf.read_text())
        cur, lug = d.get("parts", {}).get(ref), d.get("lugs", {}).get(ref)
    print(crop(ref, x0, y0, x1, y1, scale, cur, lugs=lug))
