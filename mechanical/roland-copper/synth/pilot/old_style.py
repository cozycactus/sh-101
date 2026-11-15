"""Pilot comparison: the control board's vectoriser (rc.vectorize, no smoothing) on the same mask, drawn the same way.
Usage: old_style.py <out dir>   -> <out>/old-style.png
"""
import pathlib
import sys

import cv2
import numpy as np
import shapely
from shapely.geometry import LineString, Polygon

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import rc.vectorize as vz  # noqa: E402

MM_PX = 2.54 / 20.90
vz.K = MM_PX


class Warp:
    def apply(self, px):
        return np.asarray(px, float) * MM_PX


out = pathlib.Path(sys.argv[1])
cu = np.load(out / "mask.npz")["copper"]
c = vz.vectorize(cu, Warp(), {})
S = 3
polys = [LineString(np.array(t.pts) / MM_PX * S).buffer(t.width / MM_PX * S / 2) for t in c.tracks if len(t.pts) >= 2]
for z in c.zones:
    try:
        polys.append(Polygon(np.array(z.polygon) / MM_PX * S, [np.array(h) / MM_PX * S for h in z.holes]).buffer(0))
    except Exception:
        pass
geom = shapely.union_all(polys)
img = np.full((cu.shape[0] * S, cu.shape[1] * S, 3), 255, np.uint8)
for p in getattr(geom, "geoms", [geom]):
    if p.is_empty:
        continue
    cv2.fillPoly(img, [np.array(p.exterior.coords).round().astype(np.int32)], (200, 125, 70))
    for h in p.interiors:
        cv2.fillPoly(img, [np.array(h.coords).round().astype(np.int32)], (255, 255, 255))
cv2.imwrite(str(out / "old-style.png"), img)
print("tracks", len(c.tracks), "zones", len(c.zones), "points", sum(len(t.pts) for t in c.tracks))
