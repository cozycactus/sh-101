"""Task 6: split the drawing into boolean layers (copper, silk, holes, jumper).

Method
------
copper  median-5 smoothed grey in [COPPER_LO, COPPER_HI]; then
          1. (after 2 and 3) black strokes lying across copper are bridged: a silk pixel becomes copper when, in one of
             four directions (0/45/90/135 deg), copper lies within BRIDGE_MM on BOTH sides of it
             (a stroke crossing a track has copper on both sides along its normal; text on white or
             at a copper edge has copper on one side only);
          2. the anti-aliased rim around silk on white paper is removed by a small opening
             (RIM_OPEN_MM) -- it falls in the copper grey range but is 1-2 px wide;
          3. components smaller than MIN_AREA_MM2 (halftone specks) are dropped.
silk    median-3 grey < SILK_MAX (raw layer, before the bridge).
holes   find_holes() result with holes-curated.json add/remove applied (apply_curation), drawn as
        filled discs of radius r (curated "add" holes have r=0 and get ADD_R_MM) in pixel space.
jumper  silk components that are dashes (long side JUMP_LEN_MM, short side <= JUMP_W_MM) and have a
        collinear dash neighbour within JUMP_GAP_MM (a dashed line, not a letter stroke).
"""
import math
import warnings
from collections import namedtuple

import cv2
import numpy as np

from .geom import K, mm_to_px

Masks = namedtuple("Masks", "copper silk holes jumper")

COPPER_LO, COPPER_HI = 90, 215   # brief; VR13 window gives ~0.51 inside this range
SILK_MAX = 90                    # brief
SILK_MEDIAN = 3                  # px, thin strokes (>= 3 px) survive it; raw has <1% dark pixels in pours
MEDIAN = 5                       # px, brief
BRIDGE_MM = 0.6                  # brief: copper on both sides within 0.6 mm
RIM_OPEN_MM = 0.3                # leftover anti-aliased rim of silk on paper is <= 4 px wide; tracks >= 0.5 mm
MIN_AREA_MM2 = 0.5               # brief
NORMAL_TIE = 1.05                # a second direction is also the normal only if its silk run is within 5% of the shortest
ZIG_MAX_MM2 = 5.0                # hole-less components smaller than this are checked for zigzag shape
ZIG_DEFECTS = 4                  # zigzag evidence: >= 4 convexity defects deeper than ZIG_DEPTH_MM (a smooth arc/L has <= 2)
ZIG_DEPTH_MM = 0.25
ZIG_FILL = 0.45                  # synthetic zigzags fill 0.37-0.42; hole-less real track fragments in the VR13 window fill >= 0.67
ADD_R_MM = 0.3                   # holes-curated "add" has no radius; typical hole r 0.17-0.45 mm
JUMP_LEN_MM = (0.8, 3.0)         # brief
JUMP_W_MM = 0.45                 # dash stroke thickness seen on VR13/S2 crops (~0.25 mm)
JUMP_GAP_MM = 3.0                # max centre distance between neighbouring dashes along their axis
JUMP_PERP_MM = 0.25              # max sideways offset of neighbour (collinearity)
JUMP_ANG_DEG = 12                # max orientation difference


def _shift(a, dx, dy):
    """out[y, x] = a[y+dy, x+dx], False outside."""
    out = np.zeros_like(a)
    H, W = a.shape
    ys, yd = (slice(0, H - dy), slice(dy, H)) if dy >= 0 else (slice(-dy, H), slice(0, H + dy))
    xs, xd = (slice(0, W - dx), slice(dx, W)) if dx >= 0 else (slice(-dx, W), slice(0, W + dx))
    out[ys, xs] = a[yd, xd]
    return out


def _reach(copper, solid, d, steps):
    """True where, walking from the pixel along d for <= steps px, copper is met without crossing
    paper (every pixel on the way is in `solid` = copper or silk)."""
    r = np.zeros_like(copper)
    for _ in range(steps):
        r = _shift(copper | (solid & r), d[0], d[1])
        # r now = copper at p+d, or solid at p+d and reach from p+d (one step fewer)
    return r


def _run(mask, d, cap):
    """Length (px, in steps along d) of the run of `mask` through each pixel, both directions, capped."""
    cnt = mask.astype(np.int16)
    for sgn in (1, -1):
        alive = mask.copy()
        for _ in range(cap):
            alive = _shift(alive, sgn * d[0], sgn * d[1]) & mask
            cnt += alive
    return cnt * math.hypot(*d)


def _bridge(copper, silk, solid):
    """Silk (+rim) pixels with copper on both sides, within BRIDGE_MM, along the NORMAL of the stroke,
    with no paper between the pixel and the copper on either side.  The normal at a pixel is the
    direction (of 4) in which the silk run is shortest (ties within NORMAL_TIE), so a letter
    stroke running between two tracks is not bridged across its own length."""
    L = max(1, int(round(BRIDGE_MM / K)))
    dirs = ((1, 0), (0, 1), (1, 1), (1, -1))
    runs = [_run(silk, d, 2 * L) for d in dirs]
    rmin = np.minimum.reduce(runs)
    out = np.zeros_like(copper)
    for d, run in zip(dirs, runs):
        n = L if 0 in d else max(1, int(round(L / math.sqrt(2))))
        ok = run <= rmin * NORMAL_TIE
        out |= ok & _reach(copper, solid, d, n) & _reach(copper, solid, (-d[0], -d[1]), n)
    return out & silk


def draw_holes(shape, holes):
    m = np.zeros(shape, np.uint8)
    for h in holes:
        px, py = mm_to_px(h.x, h.y)
        r = h.r if h.r > 0 else ADD_R_MM
        cv2.circle(m, (int(round(px)), int(round(py))), max(1, int(round(r / K))), 1, -1)
    return m.astype(bool)


def _drop_small(mask):
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    big = st[:, 4] * K * K >= MIN_AREA_MM2
    big[0] = False
    return big[lab]


def _drop_zigzags(copper, holes):
    """Remove resistor-symbol remnants: components with no hole, area < ZIG_MAX_MM2 and
    area / convex-hull area < ZIG_FILL and at least ZIG_DEFECTS deep convexity defects
    (a zigzag has many, a smooth arc or L-shaped track stub has at most 1-2)."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(copper.astype(np.uint8), connectivity=8)
    has_hole = np.zeros(n, bool)
    has_hole[np.unique(lab[holes & copper])] = True
    drop = np.zeros(n, bool)
    for i in range(1, n):
        if has_hole[i] or st[i][4] * K * K >= ZIG_MAX_MM2:
            continue
        x, y, w, h = st[i][:4]
        cnts, _ = cv2.findContours((lab[y:y + h, x:x + w] == i).astype(np.uint8),
                                   cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cnt = max(cnts, key=cv2.contourArea)
        hull = cv2.contourArea(cv2.convexHull(cnt))
        if not (hull > 0 and st[i][4] / hull < ZIG_FILL) or len(cnt) < 5:
            continue
        hi = cv2.convexHull(cnt, returnPoints=False)
        try:
            defects = cv2.convexityDefects(cnt, hi)
        except cv2.error:
            defects = None
        deep = 0 if defects is None else int((np.asarray(defects).reshape(-1, 4)[:, 3] / 256.0 > ZIG_DEPTH_MM / K).sum())
        if deep >= ZIG_DEFECTS:
            drop[i] = True
    return copper & ~drop[lab]


def _jumpers(silk):
    n, lab, st, _ = cv2.connectedComponentsWithStats(silk.astype(np.uint8), connectivity=8)
    lmin, lmax = JUMP_LEN_MM[0] / K, JUMP_LEN_MM[1] / K
    dashes = []   # (label, cx, cy, angle(rad), length)
    for i in range(1, n):
        if st[i][4] < 4:
            continue
        x, y, w, h = st[i][:4]
        if max(w, h) > lmax * 1.5 or max(w, h) < lmin * 0.7:
            continue
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        pts = np.column_stack([xs + x, ys + y]).astype(np.float32)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        ln, wd = max(rw, rh), min(rw, rh) + 1
        if not (lmin <= ln <= lmax and wd <= JUMP_W_MM / K):
            continue
        a = math.radians(ang if rw >= rh else ang + 90)
        dashes.append((i, cx, cy, a % math.pi, ln))
    keep = set()
    gap, perp = JUMP_GAP_MM / K, JUMP_PERP_MM / K
    for a in dashes:
        for b in dashes:
            if a[0] == b[0]:
                continue
            da = abs(a[3] - b[3])
            if min(da, math.pi - da) > math.radians(JUMP_ANG_DEG):
                continue
            dx, dy = b[1] - a[1], b[2] - a[2]
            al = math.hypot(dx, dy)
            if al == 0 or al > gap + (a[4] + b[4]) / 2:
                continue
            ux, uy = math.cos(a[3]), math.sin(a[3])
            if abs(-dx * uy + dy * ux) <= perp + 1 and abs(dx * ux + dy * uy) > 0:
                keep.update((a[0], b[0]))
                break
    return np.isin(lab, list(keep)) if keep else np.zeros(silk.shape, bool)


def segment(gray, holes=None):
    """gray: uint8 drawing (or a crop). holes: optional list of Hole in board mm; default is
    find_holes(gray) with holes-curated.json applied -- only valid for the full drawing."""
    sm = cv2.medianBlur(gray, MEDIAN)
    # median 5 erases strokes thinner than 3 px (text, resistor symbols) into mid-grey, so silk is
    # taken from a lighter median-3; the silk (+1 px rim) is cut out of the copper candidate
    silk = cv2.medianBlur(gray, SILK_MEDIAN) < SILK_MAX
    rim = cv2.dilate(silk.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    copper = (sm >= COPPER_LO) & (sm <= COPPER_HI) & ~rim
    k = max(1, int(round(RIM_OPEN_MM / K))) | 1
    copper = cv2.morphologyEx(copper.astype(np.uint8), cv2.MORPH_OPEN,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    copper = _drop_small(copper)          # clean copper first: rims of text must not count as sides
    copper |= _bridge(copper, rim, (sm <= COPPER_HI) | rim)
    copper = _drop_small(copper)          # bridging can leave / create small pieces
    if holes is None:
        if gray.shape == (1296, 8573):
            from .holes import find_holes
            from .targets import apply_curation, load_curated
            holes = apply_curation(find_holes(gray), load_curated())
        else:
            warnings.warn("segment(): holes not given for a crop, holes mask is empty and "
                          "the zigzag filter sees no holes")
            holes = []
    hm = draw_holes(gray.shape, holes)
    copper = _drop_zigzags(copper, hm)
    return Masks(copper, silk, hm, _jumpers(silk))
