"""Centres of the original drilled holes on the service-manual drawing.

The drawing is a halftone scan at ~17 px/mm: copper is mid-grey (~160) and a hole is a
tiny jagged light spot (~8x10 px, peak 220-255) inside a grey pad.  Halftone gaps, gaps
beside silkscreen lines and the counters of printed digits look similar, so a candidate
must pass several tests.

Deviations from the task brief, forced by the real drawing (see task-2 report):
  - a fixed gray>200 threshold merges holes with light halftone patches, so each hole is
    grown from a bright seed to 60 % of the way between its peak and the local grey;
  - hole radius is accepted from 0.19 mm (not 0.3): measured holes are 0.2-0.32 mm;
  - the roundness bound is 0.4 (not 0.7): scan-jagged holes have aspect down to ~0.5;
  - extra tests: grey ring in every sector, ring r+0.25..r+0.4 mm not black.
"""
from collections import namedtuple

import cv2
import numpy as np

from .geom import K, px_to_mm

Hole = namedtuple("Hole", "x y r pad_r")

R_MIN, R_MAX = 0.17, 0.45     # mm, hole radius (half-max level)
ROUND_MIN = 0.4               # blob area / area of the circle on its longest side
SEED = 205                    # blurred gray of the bright seed
BLUR = 0.8                    # px
MIN_CONTRAST = 74             # peak minus local grey (halftone specks reach ~70, holes >= 77)
LEVEL = 0.6                   # region = blurred gray above bg + LEVEL * (peak - bg)
RING_W = 0.6                  # mm, ring width outside the hole
RING_MAX = 170                # mean gray of the ring r..r+0.6 mm must be below this
SECTORS, SECTOR_MAX = 8, 200  # every ring sector median must be below this
MID_MIN = 100                 # mean gray of the ring r+0.25..r+0.4 mm
WIN = 1.0                     # mm, half size of the analysis window
PAD_MAX = 2.5                 # mm, radial search limit for pad_r
PAPER = 200                   # radial median above this = paper, pad ended


def _pad_r(gray, cx, cy, r_px):
    lim = int(PAD_MAX / K)
    xa, ya = max(int(cx) - lim, 0), max(int(cy) - lim, 0)
    xb, yb = min(int(cx) + lim + 1, gray.shape[1]), min(int(cy) + lim + 1, gray.shape[0])
    win = gray[ya:yb, xa:xb]
    yy, xx = np.mgrid[ya:yb, xa:xb]
    rr = np.hypot(xx - cx, yy - cy)
    for rad in np.arange(r_px + 1, lim):
        m = (rr >= rad) & (rr < rad + 1.5)
        if m.sum() and np.median(win[m]) > PAPER:
            return rad
    return float(lim)


def find_holes(gray):
    blur = cv2.GaussianBlur(gray, (0, 0), BLUR)
    n, lab, st, cen = cv2.connectedComponentsWithStats(
        (blur > SEED).astype(np.uint8), connectivity=8)
    a_min, a_max = np.pi * (R_MIN / K) ** 2, np.pi * (R_MAX / K) ** 2
    hw = int(WIN / K)
    H, W = gray.shape
    found = []
    for i in range(1, n):
        if st[i][4] > a_max or max(st[i][2], st[i][3]) > hw:   # paper, not a seed
            continue
        sx, sy = int(round(cen[i][0])), int(round(cen[i][1]))
        xa, ya, xb, yb = max(sx - hw, 0), max(sy - hw, 0), min(sx + hw + 1, W), min(sy + hw + 1, H)
        win, bwin = gray[ya:yb, xa:xb], blur[ya:yb, xa:xb]
        yy, xx = np.mgrid[ya:yb, xa:xb]
        rr0 = np.hypot(xx - cen[i][0], yy - cen[i][1])
        peak = bwin[lab[ya:yb, xa:xb] == i].max()
        bg = np.median(win[(rr0 >= 0.45 / K) & (rr0 <= 0.75 / K)])
        if peak - bg < MIN_CONTRAST:
            continue
        thr = bg + LEVEL * (peak - bg)
        m, lw, _, _ = cv2.connectedComponentsWithStats((bwin > thr).astype(np.uint8), connectivity=8)[0:4]
        k = lw[sy - ya, sx - xa]
        if k == 0:
            continue
        ys, xs = np.nonzero(lw == k)
        area = len(ys)
        if not a_min <= area <= a_max:
            continue
        w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        if area / (np.pi * (max(w, h) / 2) ** 2) < ROUND_MIN:
            continue
        cx, cy = xs.mean() + xa, ys.mean() + ya
        r_px = np.sqrt(area / np.pi)
        rr = np.hypot(xx - cx, yy - cy)
        ring = (rr >= r_px) & (rr <= r_px + RING_W / K)
        mid = (rr >= r_px + 0.25 / K) & (rr <= r_px + 0.4 / K)
        if not ring.any() or not mid.any():
            continue
        if win[ring].mean() >= RING_MAX:
            continue
        if win[mid].mean() < MID_MIN:
            continue
        sec = ((np.arctan2(yy - cy, xx - cx) + np.pi) / (2 * np.pi) * SECTORS).astype(int) % SECTORS
        if any(np.median(win[ring & (sec == s)]) >= SECTOR_MAX for s in range(SECTORS)):
            continue
        found.append((cx, cy, r_px))
    out = []
    for cx, cy, r_px in found:
        if any(np.hypot(cx - o[0], cy - o[1]) < 0.3 / K for o in out):
            continue
        out.append((cx, cy, r_px))
    res = []
    for cx, cy, r_px in out:
        mx, my = px_to_mm(cx, cy)
        res.append(Hole(round(float(mx), 3), round(float(my), 3), round(float(r_px * K), 3),
                        round(float(_pad_r(gray, cx, cy, r_px) * K), 3)))
    return res
