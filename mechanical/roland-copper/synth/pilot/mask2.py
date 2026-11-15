"""Pilot step 1b: copper mask of the window through rc.segment (bridges over ink, zigzag filter), synth scale.

Usage: mask2.py <scan.jpg> <out dir>   (needs <out>/holes.json from mask.py for the drill holes)
Overwrites <out>/mask.npz "copper" (keeps the mask.py one as "copper_simple").
rc.segment's module constants are in drawing px of the control scan (K = 0.0583 mm/px); here K is set to the
synth scan scale and the grey levels to the ones measured on this scan.
"""
import json
import pathlib
import sys

import cv2
import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import rc.segment as seg  # noqa: E402

MM_PX = 2.54 / 20.90
seg.K = MM_PX
seg.COPPER_LO, seg.COPPER_HI = 118, 218     # measured valley ink/copper ~112-128; copper/paper ~208-240
seg.SILK_MAX = 105
seg.MEDIAN = 3                               # 5 px here would be 0.6 mm: too coarse for 8 px/mm


def main():
    scan, out = sys.argv[1], pathlib.Path(sys.argv[2])
    z = dict(np.load(out / "mask.npz"))
    H = json.load(open(out / "holes.json"))
    x0, y0 = H["origin"]
    w0 = z["win"]
    img = cv2.imread(scan, cv2.IMREAD_GRAYSCALE)
    gray = img[y0:y0 + z["gray"].shape[0], x0:x0 + z["gray"].shape[1]]
    hm = np.zeros(gray.shape, np.uint8)
    for cx, cy, r, _ in H["holes"]:
        cv2.circle(hm, (int(round(cx)), int(round(cy))), max(2, int(round(r + 1))), 1, -1)
    seg.draw_holes = lambda shape, holes: hm.astype(bool)
    stats = {}
    m = seg.segment(gray, holes=[], stats=stats, curated={})
    z["copper_simple"] = z["copper"]
    z["copper"] = m.copper
    z["silk"] = m.silk
    np.savez_compressed(out / "mask.npz", **z)
    vis = cv2.cvtColor(cv2.medianBlur(gray, 3), cv2.COLOR_GRAY2BGR)
    vis[m.copper] = (0.45 * vis[m.copper] + 0.55 * np.array([255, 140, 40])).astype(np.uint8)
    cv2.imwrite(str(out / "mask2-overlay.png"), cv2.resize(vis, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST))
    print("copper px", int(m.copper.sum()), "simple", int(z["copper_simple"].sum()), "bridge", stats.get("bridge"))


if __name__ == "__main__":
    main()
