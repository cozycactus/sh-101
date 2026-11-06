"""Write work/holes.json, work/holes-overlay.png and zoomed check crops."""
import json
import pathlib
import sys

import cv2

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.geom import K, load_ref_gray, mm_to_px  # noqa: E402
from rc.holes import find_holes  # noqa: E402

WINDOWS = {"VR12-15": (200, 155, 270, 215), "S2": (105, 160, 135, 205),
           "S6S7": (445, 170, 480, 205), "J1": (70, 210, 125, 218)}


def draw(img, holes, scale):
    for h in holes:
        px, py = mm_to_px(h.x, h.y)
        cv2.circle(img, (round(px * scale), round(py * scale)),
                   max(round((h.r + 0.25) / K * scale), 3), (0, 0, 255), 1)


def main():
    work = ROOT / "work"
    (work / "holes-check").mkdir(parents=True, exist_ok=True)
    g = load_ref_gray()
    holes = find_holes(g)
    (work / "holes.json").write_text(json.dumps(
        [{"x": h.x, "y": h.y, "r": h.r, "pad_r": h.pad_r} for h in holes], indent=0))
    ov = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    draw(ov, holes, 1)
    cv2.imwrite(str(work / "holes-overlay.png"), ov)
    for name, (x0, y0, x1, y1) in WINDOWS.items():
        a, b = mm_to_px(x0, y0), mm_to_px(x1, y1)
        xa, ya, xb, yb = int(a[0]), int(a[1]), int(b[0]), int(b[1])
        s = min(3.0, 2400 / (xb - xa))
        crop = cv2.resize(cv2.cvtColor(g[ya:yb, xa:xb], cv2.COLOR_GRAY2BGR), None, fx=s, fy=s,
                          interpolation=cv2.INTER_LINEAR)
        draw_h = [type(h)(h.x - 0, h.y, h.r, h.pad_r) for h in holes if x0 <= h.x <= x1 and y0 <= h.y <= y1]
        for h in draw_h:
            px, py = mm_to_px(h.x, h.y)
            cv2.circle(crop, (round((px - xa) * s), round((py - ya) * s)),
                       max(round((h.r + 0.25) / K * s), 3), (0, 0, 255), 1)
        cv2.imwrite(str(work / "holes-check" / f"{name}.png"), crop)
        print(name, len(draw_h), "holes")
    print(len(holes), "holes total")


if __name__ == "__main__":
    main()
