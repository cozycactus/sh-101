"""Zoomed crops with a 1 mm grid + copper component labels for hand-checking jumper ends.
usage: confirm_crops.py name x0 y0 x1 y1 [name x0 y0 x1 y1 ...] (board mm) -> work/jumpers/confirm_<name>.png"""
import json
import pathlib
import sys

import cv2
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.geom import K, load_ref_gray, mm_to_px  # noqa: E402
from rc.holes import Hole  # noqa: E402
from rc.targets import apply_curation, load_curated  # noqa: E402

Z = 9


def main(args):
    g = load_ref_gray()
    holes = apply_curation([Hole(h["x"], h["y"], h["r"], h["pad_r"]) for h in
                            json.loads((ROOT / "work/holes.json").read_text())], load_curated())
    cg = json.loads((ROOT / "work/copper_geom.json").read_text())
    for k in range(0, len(args), 5):
        name, x0, y0, x1, y1 = args[k], *map(float, args[k + 1:k + 5])
        px0, py0 = mm_to_px(x0, y0)
        px1, py1 = mm_to_px(x1, y1)
        c = cv2.cvtColor(g[int(py0):int(py1), int(px0):int(px1)], cv2.COLOR_GRAY2BGR)
        c = cv2.resize(c, None, fx=Z, fy=Z, interpolation=cv2.INTER_CUBIC)
        s = Z / 1.0 * K * 1.0                      # not used
        mmpx = Z / K * 0 + 1                       # placeholder
        scale = Z                                  # image px per drawing px
        def to(x, y):
            px, py = mm_to_px(x, y)
            return int((px - int(px0)) * scale), int((py - int(py0)) * scale)
        for xx in range(int(np.ceil(x0)), int(x1) + 1):
            a = to(xx, y0)[0]
            cv2.line(c, (a, 0), (a, c.shape[0]), (255, 200, 0), 1)
            cv2.putText(c, str(xx), (a + 2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 0, 0), 1)
        for yy in range(int(np.ceil(y0)), int(y1) + 1):
            b = to(x0, yy)[1]
            cv2.line(c, (0, b), (c.shape[1], b), (255, 200, 0), 1)
            cv2.putText(c, str(yy), (2, b - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 0, 0), 1)
        for h in holes:
            if x0 <= h.x <= x1 and y0 <= h.y <= y1:
                cv2.circle(c, to(h.x, h.y), 6, (0, 0, 255), 1)
        for z in cg["zones"] + cg["tracks"]:
            pts = z.get("polygon") or z["pts"]
            q = np.array(pts)
            if (q[:, 0].max() < x0 or q[:, 0].min() > x1 or q[:, 1].max() < y0 or q[:, 1].min() > y1):
                continue
            m = q.mean(0)
            if x0 <= m[0] <= x1 and y0 <= m[1] <= y1:
                cv2.putText(c, f"c{z['component']}", to(*m), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 140, 0), 1)
        cv2.imwrite(str(ROOT / "work/jumpers" / f"confirm_{name}.png"), c)


main(sys.argv[1:])
