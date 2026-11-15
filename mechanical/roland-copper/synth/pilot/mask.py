"""Pilot step 1: copper mask, ink and drill holes for one window of the 052H398-2 scan (synth board).

Usage: mask.py <scan.jpg> <out dir> [x0 y0 x1 y1]   (window in scan pixels; default = VCO window around IC13)

Levels measured on the scan (median-3): ink < INK_MAX, copper INK_MAX..PAPER_MIN, paper > PAPER_MIN.
copper  = copper-grey pixels, plus ink pixels that lie between copper on two opposite sides
          (a black outline or letter drawn over copper), minus specks < MIN_AREA_PX.
holes   = small round paper blobs ringed by copper (pad drill holes).
"""
import json
import pathlib
import sys

import cv2
import numpy as np

INK_MAX, PAPER_MIN = 110, 222
MIN_AREA_PX = 25               # ~0.37 mm2 at 8.2 px/mm
BRIDGE_PX = 4                  # copper must be within this many px on both sides of an ink pixel
WIN = (2650, 2170, 3150, 2600)
PAD = 12                       # extra margin read around the window


def holes(g, cu):
    paper = (g > PAPER_MIN).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(paper, connectivity=4)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (6 <= a <= 160 and 0.55 <= w / h <= 1.8 and max(w, h) <= 16):
            continue
        cx, cy = cen[i]
        r = np.sqrt(a / np.pi)
        R = int(r) + 7
        y0, x0 = int(round(cy)) - R, int(round(cx)) - R
        if y0 < 0 or x0 < 0 or y0 + 2 * R + 1 > g.shape[0] or x0 + 2 * R + 1 > g.shape[1]:
            continue
        yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
        d = np.hypot(xx - (cx - x0 - R), yy - (cy - y0 - R))
        ring = (d >= r + 1.5) & (d <= r + 4.5)
        frac = cu[y0:y0 + 2 * R + 1, x0:x0 + 2 * R + 1][ring].mean()
        if frac >= 0.6:
            out.append([float(cx), float(cy), float(r), float(frac)])
    return out


def bridge_ink(cu, ink):
    """Ink pixels with copper within BRIDGE_PX on both sides along x, y or a diagonal become copper."""
    cu8 = cu.astype(np.uint8)
    add = np.zeros_like(cu)
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        near_a = np.zeros_like(cu)
        near_b = np.zeros_like(cu)
        for k in range(1, BRIDGE_PX + 1):
            near_a |= np.roll(np.roll(cu8, k * dy, 0), k * dx, 1).astype(bool)
            near_b |= np.roll(np.roll(cu8, -k * dy, 0), -k * dx, 1).astype(bool)
        add |= ink & near_a & near_b
    return cu | add


def main():
    scan, out = sys.argv[1], pathlib.Path(sys.argv[2])
    win = tuple(map(int, sys.argv[3:7])) if len(sys.argv) >= 7 else WIN
    out.mkdir(parents=True, exist_ok=True)
    img = cv2.imread(scan, cv2.IMREAD_GRAYSCALE)
    x0, y0, x1, y1 = win[0] - PAD, win[1] - PAD, win[2] + PAD, win[3] + PAD
    g = cv2.medianBlur(img[y0:y1, x0:x1], 3)
    ink = g < INK_MAX
    cu = (g >= INK_MAX) & (g <= PAPER_MIN)
    # the anti-aliased rim of ink on paper is copper-grey for 1-2 px: drop copper pixels that touch ink
    # and have paper within 2 px but no wider copper around them
    open_cu = cv2.morphologyEx(cu.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    cu = open_cu
    cu = bridge_ink(cu, ink)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
    keep = st[:, 4] >= MIN_AREA_PX
    keep[0] = False
    cu = keep[lab]
    hs = holes(g, cu)
    np.savez_compressed(out / "mask.npz", copper=cu, ink=ink, gray=g, origin=np.array([x0, y0]), win=np.array(win))
    json.dump({"origin": [x0, y0], "window": list(win), "holes": hs}, open(out / "holes.json", "w"), indent=1)
    vis = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    vis[cu] = (0.45 * vis[cu] + 0.55 * np.array([255, 140, 40])).astype(np.uint8)
    for cx, cy, r, _ in hs:
        cv2.circle(vis, (int(round(cx)), int(round(cy))), 3, (0, 0, 255), 1)
    cv2.imwrite(str(out / "mask-overlay.png"), cv2.resize(vis, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST))
    print(f"window {win}  copper px {int(cu.sum())}  holes {len(hs)}")


if __name__ == "__main__":
    main()
