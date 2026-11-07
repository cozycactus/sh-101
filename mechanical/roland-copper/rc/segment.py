"""Task 6: split the drawing into boolean layers (copper, silk, holes, jumper).

Method
------
copper  median-5 smoothed grey in [COPPER_LO, COPPER_HI]; then
          0. (first) curated cuts (holes-curated.json "cuts": [{"id", "a": [x, y], "b": [x, y], "w": mm}])
             are drawn as paper (neither copper nor solid) along a-b, w wide: necks where light-grey
             paper between two tracks reads as copper (the scan seam near x 289 mm).
             "cuts" and "bridge_accept" are in DRAWING mm (rc.geom.mm_to_px, the frame of the holes
             and contacts of holes-curated.json), not in the warped board frame of copper_geom.json.
          1. (after 2 and 3) black strokes lying across copper are bridged.  Candidates: a silk pixel
             with copper within BRIDGE_MM on BOTH sides of it along the stroke's normal (one of four
             directions 0/45/90/135 deg; text on white or at a copper edge has copper on one side only).
             The candidates are grouped into 8-connected PIECES and each piece is judged by the
             pre-bridge copper components it touches (Task 6b, R37):
               0 or 1  filled (it cannot connect anything new; a J dash lying on a pad stays on it);
               3+      rejected;
               2       rejected when it holds jumper-dash (+ rim) pixels: a J dash across a track is a
                       cut that Task 8b joins (R32), a dash between two tracks is no copper;
                       otherwise filled only as the continuation of ONE track across the stroke ("track"):
                       each side's direction is the main axis of its copper within the axis window of
                       the contact, pointing away from the piece; the angle between the two directions
                       >= TRACK_ANGLE_DEG, the offset between the two sides' copper centres across
                       their mean axis <= half the narrower width, |w_a - w_b| <= TRACK_DW_MM
                       (width = 2 x the largest distance to non-copper within SIDE_W_WIN_MM of the
                       contact).  Side copper = the part of the component within the window that is
                       connected to the contact.
                       or as a stroke lying inside a wide copper area ("pour"): both sides >= POUR_W_MM
                       wide and, over the stroke's whole length (its main axis), the band POUR_EXT_MM
                       wide on each side of it is >= POUR_FILL copper of that side's component.
                       Anything else ("sideways": letters, zigzags, ticks between two tracks) stays silk.
             Curated accepts (holes-curated.json "bridge_accept": [{"id", "at": [x, y]}]): the one
             rejected piece within ACCEPT_TOL_MM of "at" is filled ("curated"; ValueError when none
             or two are there) -- hand-checked crossings the rules cannot see (L-turns under silk,
             outline junctions inside a pour).
          2. the anti-aliased rim around silk on white paper is removed by a small opening
             (RIM_OPEN_MM) -- it falls in the copper grey range but is 1-2 px wide;
          3. components smaller than MIN_AREA_MM2 (halftone specks) are dropped.
          4. (last, after the holes and the zigzag filter) curated fill boxes (holes-curated.json "fill":
             [{"id", "box": [x0, y0, x1, y1]}], DRAWING mm; Task 9c, R54): letters printed over the GND pour (the
             board number, the Roland logo, the board title) are holes in it.  Inside each box every 4-connected
             non-copper region R that does not touch the box border is filled together with everything it
             encloses (scipy binary_fill_holes(R)) when that area holds no drill-hole pixel, its outer boundary
             is ONE copper component, and every copper island inside it (a letter's counter: the grey inside an
             "O", "8", "R") is at most FILL_ISLAND_MM2.  With 8-connected copper and 4-connected paper the outer
             boundary of a bounded region is always one component; the island limit and the drill-hole check
             are what keep a separate pour or a pad in its clearance ring from being joined.  Pure hole
             filling: a gap between two components that reach outside it is never closed.
             Second pass, for a glyph that touches the pour's own edge (its region then reaches the paper
             outside and the box border): the glyph part of such a region -- its silk (+ rim) pixels -- is
             taken alone, 4-connected; one that does not touch the box border is filled (with what it
             encloses, under the same drill-hole / island checks) when its outer boundary is copper of ONE
             component for at least FILL_EDGE_COPPER of its length (the rest being paper).  A glyph on paper
             beside a track, or one between two tracks, fails that test and stays silk.
silk    median-3 grey < SILK_MAX (raw layer, before the bridge).
holes   find_holes() result with holes-curated.json add/remove applied (apply_curation), drawn as
        filled discs of radius r (curated "add" holes have r=0 and get ADD_R_MM) in pixel space.
jumper  silk components that are dashes (long side JUMP_LEN_MM, short side <= JUMP_W_MM) and have a
        collinear dash neighbour within JUMP_GAP_MM (a dashed line, not a letter stroke).
"""
import math
import warnings
from collections import Counter, namedtuple

import cv2
import numpy as np
from scipy import ndimage as ndi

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
TRACK_ANGLE_DEG = 150.0          # brief (R37): the two sides face each other ...
TRACK_DW_MM = 0.3                # ... with widths within 0.3 mm; lateral offset <= half the narrower width
SIDE_W_WIN_MM = 1.5              # a side's width is measured within this of the contact
SIDE_AXIS_K = 2.0                # a side's axis window radius = SIDE_AXIS_K x its width, clipped to
SIDE_AXIS_MM = (1.0, 3.0)        # these (a 0.7 mm track end: 1.4 mm; a pour: 3 mm)
POUR_W_MM = 1.3                  # both sides at least this wide (measured: every listed sideways bridge has a side <= 1.08 mm)
POUR_EXT_MM = 1.0                # controller: both sides extend >= 1 mm away from the stroke along its normal
POUR_FILL = 0.8                  # measured: straight lines across pours 0.81-1.00 (the band is clipped where the pour
                                 # ends beside the line), outline corners around pad lands 0.68-0.75
ACCEPT_TOL_MM = 0.3              # controller: a curated accept names the rejected piece within this of its point
FILL_ISLAND_MM2 = 4.0            # Task 9c (R54): letter counters on the drawing measure up to ~3 mm^2 ("D", "0")
FILL_EDGE_COPPER = 0.7           # Task 9c (R54): measured ring copper share: "H", "9" of the number 0.90-0.96, "D" of BOARD 0.75 (a scan line), "O" of BOARD on the pour edge 0.60, "B" over a track (2 components)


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


def _candidates(copper, silk, solid):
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


def _grow(mask):
    """mask grown by one pixel (3 x 3, 8-neighbourhood)."""
    return cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)


def _axis(pts):
    """Main axis (unit, x/y) and centre of a set of (x, y) points."""
    c = pts.mean(0)
    if len(pts) < 3:
        return np.array([1.0, 0.0]), c
    _, v = np.linalg.eigh(np.cov((pts - c).T))
    return v[:, 1], c


def _side(P, X, dt):
    """One side of a piece: P = piece, X = that component's copper, dt = distance to non-copper (px),
    all crops of one window.  -> (width mm, centre px, outward axis) of X near the contact."""
    C = _grow(P) & X
    dC = ndi.distance_transform_edt(~C) * K

    def near(r):
        lab, _ = ndi.label(X & (dC <= r), structure=np.ones((3, 3)))
        return np.isin(lab, np.unique(lab[C]))
    w = 2 * float(dt[near(SIDE_W_WIN_MM)].max()) * K
    S = near(min(max(SIDE_AXIS_K * w, SIDE_AXIS_MM[0]), SIDE_AXIS_MM[1]))
    a, c = _axis(np.argwhere(S)[:, ::-1].astype(float))
    if a @ (c - np.argwhere(P)[:, ::-1].mean(0)) < 0:
        a = -a
    return w, c, a


def _is_track(sa, sb):
    """The two sides continue one track across the stroke (angle, lateral offset, widths)."""
    (wa, ca, aa), (wb, cb, ab) = sa, sb
    if math.degrees(math.acos(max(-1.0, min(1.0, float(aa @ ab))))) < TRACK_ANGLE_DEG:
        return False
    u = (ab - aa) / np.linalg.norm(ab - aa)          # axis, from side a to side b
    g = cb - ca
    lateral = abs(g[0] * u[1] - g[1] * u[0]) * K
    return bool(g @ u > 0 and lateral <= min(wa, wb) / 2 and abs(wa - wb) <= TRACK_DW_MM)


def _is_pour(P, XA, XB, wa, wb):
    """The stroke lies inside a wide copper area: both sides wide, and along the stroke's whole
    length the band POUR_EXT_MM wide on each side of it is mostly that side's copper."""
    if min(wa, wb) < POUR_W_MM:
        return False
    pts = np.argwhere(P)[:, ::-1].astype(float)
    s, c = _axis(pts)
    n = np.array([-s[1], s[0]])
    t = (pts - c) @ s
    ys, xs = np.mgrid[0:P.shape[0], 0:P.shape[1]]
    rs, rn = (xs - c[0]) * s[0] + (ys - c[1]) * s[1], (xs - c[0]) * n[0] + (ys - c[1]) * n[1]
    d = ndi.distance_transform_edt(~P) * K
    band = (d > 0) & (d <= POUR_EXT_MM) & (rs >= t.min()) & (rs <= t.max())
    CA = _grow(P) & XA
    if rn[CA].mean() > 0:                            # side a on the negative side of the normal
        rn = -rn
    neg, pos = band & (rn < 0), band & (rn > 0)
    return bool(neg.any() and pos.any() and XA[neg].mean() >= POUR_FILL and XB[pos].mean() >= POUR_FILL)


def _pieces_near(plab, x, y, r):
    """Labels of the pieces with a pixel within r px of the pixel point (x, y)."""
    H, W = plab.shape
    x0, y0, x1, y1 = max(int(x - r) - 1, 0), max(int(y - r) - 1, 0), min(int(x + r) + 2, W), min(int(y + r) + 2, H)
    if x1 <= x0 or y1 <= y0:
        return set()
    ys, xs = np.mgrid[y0:y1, x0:x1]
    sub = plab[y0:y1, x0:x1]
    return set(np.unique(sub[(np.hypot(xs - x, ys - y) <= r) & (sub > 0)]).tolist())


def _bridge(copper, silk, solid, jumper=None, stats=None, accepts=()):
    """Bridge candidates (_candidates) grouped into pieces; a piece is filled when it touches 0 or 1
    copper components, or 2 that it joins as one track or across a pour and it holds no pixel of a
    `jumper` dash (+ rim), or when a curated accept names it (module docstring).  accepts: [(id,
    (x, y) drawing px)].  `stats`, if a dict, gets the piece counts per rule."""
    cand = _candidates(copper, silk, solid) & ~copper
    plab, n = ndi.label(cand, structure=np.ones((3, 3)))
    dash = np.zeros(n + 1, bool)                     # pieces holding jumper-dash (+ rim) pixels
    if jumper is not None:
        dash[np.unique(plab[_grow(jumper)])] = True
    blab, _ = ndi.label(copper, structure=np.ones((3, 3)))
    dt = cv2.distanceTransform(copper.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    pad = int(math.ceil((max(SIDE_AXIS_MM[1], SIDE_W_WIN_MM, POUR_EXT_MM) + 0.5) / K))
    H, W = copper.shape
    keep = np.zeros(n + 1, bool)
    rule_of = [""] * (n + 1)
    acc = {"fill": 0, "track": 0, "pour": 0, "curated": 0}
    rej = {"sideways": 0, "jumper": 0, "many": 0}
    for i, sl in enumerate(ndi.find_objects(plab), 1):
        y0, x0 = max(sl[0].start - pad, 0), max(sl[1].start - pad, 0)
        y1, x1 = min(sl[0].stop + pad, H), min(sl[1].stop + pad, W)
        P = plab[y0:y1, x0:x1] == i
        bl = blab[y0:y1, x0:x1]
        ring = _grow(P) & ~P
        sides = sorted(set(np.unique(bl[ring]).tolist()) - {0})
        if len(sides) <= 1:
            keep[i], rule = True, "fill"
        elif len(sides) >= 3:
            rule = "many"
        elif dash[i]:
            rule = "jumper"
        else:
            XA, XB = bl == sides[0], bl == sides[1]
            sa, sb = (_side(P, X, dt[y0:y1, x0:x1]) for X in (XA, XB))
            if _is_track(sa, sb):
                keep[i], rule = True, "track"
            elif _is_pour(P, XA, XB, sa[0], sb[0]):
                keep[i], rule = True, "pour"
            else:
                rule = "sideways"
        rule_of[i] = rule
        (acc if keep[i] else rej)[rule] += 1
    r = ACCEPT_TOL_MM / K
    for name, (x, y) in accepts:
        near = sorted(i for i in _pieces_near(plab, x, y, r) if not keep[i])
        if len(near) != 1:
            raise ValueError(f"bridge_accept {name!r}: {len(near)} rejected bridge pieces within {ACCEPT_TOL_MM} mm "
                             f"of drawing px ({x:.0f}, {y:.0f}) (need exactly one)")
        i = near[0]
        keep[i] = True
        rej[rule_of[i]] -= 1
        acc["curated"] += 1
    if stats is not None:
        by = Counter(rule_of[1:])                    # the rules' own verdicts, before the curated accepts
        stats["bridge"] = {"pieces": n, "touching": {"0-1": by["fill"], "3+": by["many"],
                                                      "2": n - by["fill"] - by["many"]},
                           "accepted": acc, "rejected": rej, "accepted_px": int(keep[plab].sum())}
    return keep[plab]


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


def _to_px(xy, origin):
    x, y = mm_to_px(*xy)
    return x - origin[0], y - origin[1]


def draw_cuts(shape, cuts, origin=(0, 0)):
    """Paper mask of the curated cuts (drawing mm; origin = drawing pixel of the image's top-left)."""
    m = np.zeros(shape, np.uint8)
    for c in cuts:
        a, b = (tuple(int(round(v)) for v in _to_px(c[k], origin)) for k in ("a", "b"))
        cv2.line(m, a, b, 1, max(1, int(round(c["w"] / K))))
    return m.astype(bool)


def _fill_area(area, cu, hs, ls, st, outer_min=None):
    """Shared checks of the curated fill: no drill hole inside `area`, the copper on its outer ring is ONE
    component (and, with `outer_min`, at least that share of the ring), every copper island inside <=
    FILL_ISLAND_MM2.
    -> (ok, reason, islands)."""
    if hs[area].any():
        return False, "drill", 0
    ring = _grow(area) & ~area
    rl = ls[ring]
    outer = set(np.unique(rl).tolist()) - {0}
    inner = set(np.unique(ls[area & cu]).tolist()) - {0} - outer     # the pour itself may reach in diagonally
    if len(outer) != 1 or (outer_min is not None and (rl > 0).mean() < outer_min):
        return False, "outer", 0
    if any(st[k, cv2.CC_STAT_AREA] * K * K > FILL_ISLAND_MM2 for k in inner):
        return False, "island", 0
    return True, "", len(inner)


def fill_boxes(copper, holes, boxes, stats=None, glyph=None):
    """Curated fill (module docstring, step 4).  boxes: [(x0, y0, x1, y1)] in pixels of `copper`; glyph: the
    silk (+ rim) mask for the second pass (None: hole filling only)."""
    n_lab, lab, st, _ = cv2.connectedComponentsWithStats(copper.astype(np.uint8), connectivity=8)
    out = copper.copy()
    H, W = copper.shape
    n_reg = n_px = n_isl = n_edge = 0
    skipped = {"border": 0, "drill": 0, "outer": 0, "island": 0}

    def touches(sl, h, w):
        return sl[0].start == 0 or sl[1].start == 0 or sl[0].stop == h or sl[1].stop == w

    for bx in boxes:
        x0, y0, x1, y1 = (int(round(v)) for v in bx)
        x0, y0, x1, y1 = max(min(x0, x1), 0), max(min(y0, y1), 0), min(max(x0, x1), W), min(max(y0, y1), H)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        h, w = y1 - y0, x1 - x0
        cu, hs, ls = copper[y0:y1, x0:x1], holes[y0:y1, x0:x1], lab[y0:y1, x0:x1]
        n, bl = cv2.connectedComponents((~cu).astype(np.uint8), connectivity=4)
        done = np.zeros(cu.shape, bool)
        edge = np.zeros(cu.shape, bool)                       # regions that reach the box border
        for i, sl in enumerate(ndi.find_objects(bl), 1):
            if sl is None:
                continue
            reg = bl == i
            if touches(sl, h, w):
                skipped["border"] += 1
                edge |= reg
                continue
            if done[reg].any():
                continue                                      # already filled inside an outer region
            area = ndi.binary_fill_holes(reg)
            ok, why, isl = _fill_area(area, cu, hs, ls, st)
            if not ok:
                skipped[why] += 1
                continue
            out[y0:y1, x0:x1][area] = True
            done |= area
            n_reg += 1
            n_isl += isl
            n_px += int((area & ~cu).sum())
        if glyph is None:
            continue
        g = edge & glyph[y0:y1, x0:x1]
        ng, gl = cv2.connectedComponents(g.astype(np.uint8), connectivity=4)
        for i, sl in enumerate(ndi.find_objects(gl), 1):
            if sl is None or touches(sl, h, w):
                continue
            area = ndi.binary_fill_holes(gl == i)
            ok, why, isl = _fill_area(area, cu, hs, ls, st, outer_min=FILL_EDGE_COPPER)
            if not ok:
                continue
            out[y0:y1, x0:x1][area] = True
            n_edge += 1
            n_isl += isl
            n_px += int((area & ~cu).sum())
    if stats is not None:
        stats["fill"] = {"boxes": len(boxes), "regions": n_reg, "edge_glyphs": n_edge, "islands_absorbed": n_isl,
                         "px": n_px, "skipped": skipped}
    return out


def segment(gray, holes=None, stats=None, curated=None, origin=(0, 0)):
    """gray: uint8 drawing (or a crop). holes: optional list of Hole in board mm; default is
    find_holes(gray) with holes-curated.json applied -- only valid for the full drawing.
    stats: optional dict, gets the bridge piece counts ("bridge").
    curated: dict with "cuts" / "bridge_accept" / "fill" (drawing mm); default holes-curated.json for the full
    drawing, none for a crop.  origin: drawing pixel of a crop's top-left corner (for those)."""
    full = gray.shape == (1296, 8573)
    if curated is None:
        if full:
            from .targets import load_curated
            curated = load_curated()
        else:
            curated = {}
    sm = cv2.medianBlur(gray, MEDIAN)
    # median 5 erases strokes thinner than 3 px (text, resistor symbols) into mid-grey, so silk is
    # taken from a lighter median-3; the silk (+1 px rim) is cut out of the copper candidate
    silk = cv2.medianBlur(gray, SILK_MEDIAN) < SILK_MAX
    rim = _grow(silk)
    jumper = _jumpers(silk)
    paper = draw_cuts(gray.shape, curated.get("cuts", []), origin)
    copper = (sm >= COPPER_LO) & (sm <= COPPER_HI) & ~rim & ~paper
    k = max(1, int(round(RIM_OPEN_MM / K))) | 1
    copper = cv2.morphologyEx(copper.astype(np.uint8), cv2.MORPH_OPEN,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    copper = _drop_small(copper)          # clean copper first: rims of text must not count as sides
    accepts = [(a.get("id"), _to_px(a["at"], origin)) for a in curated.get("bridge_accept", [])]
    copper |= _bridge(copper, rim, ((sm <= COPPER_HI) | rim) & ~paper, jumper, stats, accepts)
    copper = _drop_small(copper)          # bridging can leave / create small pieces
    if holes is None:
        if full:
            from .holes import find_holes
            from .targets import apply_curation, load_curated
            holes = apply_curation(find_holes(gray), load_curated())
        else:
            warnings.warn("segment(): holes not given for a crop, holes mask is empty and "
                          "the zigzag filter sees no holes")
            holes = []
    hm = draw_holes(gray.shape, holes)
    copper = _drop_zigzags(copper, hm)
    fills = curated.get("fill", [])
    if fills:
        boxes = []
        for f in fills:
            (ax, ay), (bx_, by) = _to_px(f["box"][:2], origin), _to_px(f["box"][2:], origin)
            boxes.append((ax, ay, bx_, by))
        copper = fill_boxes(copper, hm, boxes, stats, glyph=rim)
    return Masks(copper, silk, hm, jumper)
