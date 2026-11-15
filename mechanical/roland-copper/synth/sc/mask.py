"""Scan -> copper mask, ink and drill holes for a window (pilot 1 mask.py + dip_complete.py, in the package).

Grey levels (sc.geom, median-3): ink < INK_MAX, copper CU_LO..CU_HI, paper > PAPER_MIN.  The anti-aliased levels
between the classes go to the nearer class: the split is the middle of each valley,
    ink | copper at (INK_MAX + CU_LO) / 2 = 111.5,   copper | paper at (CU_HI + PAPER_MIN) / 2 = 224
(pilot 1 used 110 / 222 by eye; the midpoints give the same window within 0.002 of coverage).

copper  copper-grey pixels, opened with a 3x3 square (drops the 1-2 px copper-grey rim of ink on paper), plus ink
        pixels with copper within BRIDGE_PX on both sides along x, y or a diagonal (an outline or letter drawn over
        copper), minus specks < MIN_AREA_PX.  Task 7 replaces this with the full-board mask (restored-under-ink layer).
holes   small round paper blobs (> HOLE_PAPER_MIN) ringed by copper (>= RING_FRAC of a 1.5-4.5 px ring around them).
        HOLE_PAPER_MIN stays at pilot 1's 222: drill dots are 2-3 px wide and their rim is grey, so at 224 seven real
        holes of the VCO window drop out, while at 222 four letters ("o", "C", "R") get in.  Task 3a classifies all
        candidates (hole / letter / halftone) and replaces this.
"""
import cv2
import numpy as np

from . import geom

SPLIT_INK_CU = (geom.INK_MAX + geom.CU_LO) / 2
SPLIT_CU_PAPER = (geom.CU_HI + geom.PAPER_MIN) / 2
HOLE_PAPER_MIN = 222
MIN_AREA_PX = 25                 # ~0.37 mm2
BRIDGE_PX = 4                    # an ink pixel becomes copper with copper within this on both sides
RING_FRAC = 0.6


def classes(g):
    """(ink, copper) boolean masks of a median-filtered grey crop."""
    ink = g < SPLIT_INK_CU
    cu = (g >= SPLIT_INK_CU) & (g <= SPLIT_CU_PAPER)
    return ink, cu


def bridge_ink(cu, ink, bridge_px=BRIDGE_PX):
    """Ink pixels with copper within bridge_px on both sides along x, y or a diagonal become copper."""
    cu8 = cu.astype(np.uint8)
    add = np.zeros_like(cu)
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        near_a = np.zeros_like(cu)
        near_b = np.zeros_like(cu)
        for k in range(1, bridge_px + 1):
            near_a |= np.roll(np.roll(cu8, k * dy, 0), k * dx, 1).astype(bool)
            near_b |= np.roll(np.roll(cu8, -k * dy, 0), -k * dx, 1).astype(bool)
        add |= ink & near_a & near_b
    return cu | add


def copper_mask(g):
    ink, cu = classes(g)
    cu = cv2.morphologyEx(cu.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    cu = bridge_ink(cu, ink)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
    keep = st[:, 4] >= MIN_AREA_PX
    keep[0] = False
    return keep[lab], ink


def find_holes(g, cu):
    """[[x, y, r, ring_frac, src]] in crop px: round paper blobs ringed by copper."""
    paper = (g > HOLE_PAPER_MIN).astype(np.uint8)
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
        if frac >= RING_FRAC:
            out.append([float(cx), float(cy), float(r), float(frac), "scan"])
    return out


DIP_PITCH_PX = 2.54 / geom.MM_PX
DIP_ROW_MM = (7.62, 15.24)
DIP_FILL = 0.8


def dip_candidates(holes, cu):
    """Pilot dip_complete.py: positions on a DIP grid (>= 4 holes on the 2.54 mm pitch, the other side 7.62 or
    15.24 mm across) where the copper is a pad blob.  Only candidates: Task 3a/5b decide (pilot 1 used a hand-checked
    subset for IC13, sc.geom.WINDOWS["vco"]["extra_holes"])."""
    pts = np.array([h[:2] for h in holes]) if holes else np.zeros((0, 2))
    added = []
    for ax in (1, 0):
        other = 1 - ax
        for i in range(len(pts)):
            same = np.nonzero(np.abs(pts[:, other] - pts[i, other]) < 2.5)[0]
            v = np.sort(pts[same, ax])
            k = np.round((v - v[0]) / DIP_PITCH_PX)
            ok = np.abs(v - v[0] - k * DIP_PITCH_PX) < 2.5
            if ok.sum() < 4:
                continue
            ks = np.unique(k[ok]).astype(int)
            base = pts[i, other]
            for wmm in DIP_ROW_MM:
                for sgn in (-1, 1):
                    across = base + sgn * wmm / geom.MM_PX
                    for kk in range(ks.min(), ks.max() + 1):
                        q = np.zeros(2)
                        q[ax] = v[0] + kk * DIP_PITCH_PX
                        q[other] = across
                        if q[0] < 5 or q[1] < 5 or q[0] > cu.shape[1] - 5 or q[1] > cu.shape[0] - 5:
                            continue
                        allp = np.r_[pts, np.array(added).reshape(-1, 2)]
                        if np.min(np.hypot(*(allp - q).T)) < 6:
                            continue
                        yy, xx = np.mgrid[-5:6, -5:6]
                        disc = np.hypot(xx, yy) <= 5
                        win = cu[int(round(q[1])) - 5:int(round(q[1])) + 6, int(round(q[0])) - 5:int(round(q[0])) + 6]
                        if win.shape == disc.shape and win[disc].mean() >= DIP_FILL:
                            added.append(q.tolist())
    A = np.array(added).reshape(-1, 2)
    return [a.tolist() for a in A if np.sum((np.abs(A[:, 0] - a[0]) < 2.5) | (np.abs(A[:, 1] - a[1]) < 2.5)) >= 3]


def window_mask(gray, win):
    """Mask of one window (sc.geom.window(...)) from the full grey scan.
    Returns {"frame": "scan_px", "origin", "box", "gray", "copper", "ink", "holes", "dip_candidates"};
    arrays are the padded crop, holes in crop px (scan holes, then the window's hand-checked extra holes)."""
    x0, y0 = win["origin"]
    bx0, by0, bx1, by1 = win["box"]
    pad = win["pad"]
    g = cv2.medianBlur(gray[y0:by1 + pad, x0:bx1 + pad], geom.MEDIAN)
    cu, ink = copper_mask(g)
    hs = find_holes(g, cu)
    hs += [[float(x), float(y), 2.0, 1.0, "manual-dip"] for x, y in win.get("extra_holes", [])]
    return {"frame": "scan_px", "origin": (int(x0), int(y0)), "box": tuple(win["box"]), "gray": g, "copper": cu,
            "ink": ink, "holes": hs,
            "dip_candidates": dip_candidates([h for h in hs if h[4] == "scan"], cu)}


# ==================================================================================================================
# Task 7: copper mask of a region (any rectangle of page 8, optionally clipped by a polygon).
#
#   grey      median-3 of the crop (region box + pad).
#   classes   ink < split_ink_cu <= copper <= split_cu_paper < paper (sc.geom.MASK_SPLITS, measured, report Task 7);
#             outside the region polygon everything is paper.  Hand cuts (curation "cuts") are paper.
#   copper    copper-grey pixels; within RIM_PX of ink opened with a 3 x 3 square (drops the 1-2 px copper-grey rim of
#             ink on paper; away from ink thin light tracks keep their necks).
#   bridge    an ink pixel is a CANDIDATE when the straight run of ink through it along x or y is <= BRIDGE_PX px,
#             or along a diagonal walked as a staircase of x and y steps is <= DIAG_STAIR_PX px (6 / sqrt 2 = 4.24 px
#             across, the nearest to 4), and the run ends in copper at both ends (no paper on the way).
#             Candidates are grouped into 8-connected PIECES; a piece is judged by the copper components (>= SPECK)
#             it touches (rules and constants from rc.segment, R37, in mm, so they hold at this scale):
#               0 or 1   "fill"     restored (cannot join anything new);
#               3+       "many"     stays ink;
#               2        "track"    restored when the two sides continue ONE track across the stroke (sides face
#                                   each other >= TRACK_ANGLE_DEG, lateral offset <= half the narrower width,
#                                   widths within TRACK_DW_MM), or
#                        "pour"     the stroke lies inside a wide copper area (both sides >= POUR_W_MM, the band
#                                   POUR_EXT_MM on each side >= POUR_FILL copper of that side): LISTED, not restored
#                                   (POUR_AUTO = False: unstable at +-10 grey levels; curation "bridge_accept");
#                        "sideways" otherwise (a line between two tracks, a track ending on an outline): stays ink,
#                                   Task 8 joins free ends across strokes.
#             Curation "bridge_accept" / "bridge_reject" (a point within ACCEPT_TOL_PX of exactly one piece) override.
#   dropout   light paper-grey pixels (s2 .. s2 + DROPOUT_DG) in a run <= DROPOUT_AXIS_PX (x, y) / DROPOUT_STAIR_PX
#             (staircase) between copper: halftone dropouts of thin light tracks.  Candidates like the ink ones, judged
#             in the same pieces; accepted ones are the layer "dropout" (copper, not ink).
#   restored  the accepted ink pixels: a separate layer (inside copper and inside ink).
#   rejected  the pieces that stayed ink (for Task 8 and review).
#   dropped   copper components < SPECK_MM2 (halftone specks), removed from copper.
#   jumper    dashed lines of ink (J jumpers, also dashed outlines): dashes JUMP_LEN_MM long, <= JUMP_W_MM thick,
#             with a collinear dash neighbour; jumper_lines = the chained dashes (Task 11 picks the J among them).
# ==================================================================================================================
import math                                   # noqa: E402

from scipy import ndimage as ndi              # noqa: E402

SPECK_MM2 = 0.3
RIM_PX = 2                                    # the rim opening acts within this of ink
DROPOUT_DG = 12                               # light paper-grey (s2 .. s2 + 12) inside a light track: a halftone dropout,
DROPOUT_AXIS_PX = 2                           # bridged like ink when <= 2 px along x / y (3 staircase px) between copper
DROPOUT_STAIR_PX = 3                          # and judged by the same piece rules
SPECK_PX = SPECK_MM2 / geom.MM_PX ** 2       # 20.3 px
DIAG_STAIR_PX = 6
TRACK_ANGLE_DEG = 150.0
TRACK_DW_MM = 0.3
SIDE_W_WIN_MM = 1.5
SIDE_AXIS_K = 2.0
SIDE_AXIS_MM = (1.0, 3.0)
POUR_W_MM = 1.3
POUR_EXT_MM = 1.0
POUR_FILL = 0.8
POUR_AUTO = False                             # "pour" pieces are listed, not restored (Task 7 report: the rule flips
                                              # VCO connectivity at +-10 grey levels around the VR6/VR7 outlines)
ACCEPT_TOL_PX = 3.0
JUMP_LEN_MM = (0.8, 3.0)
JUMP_W_MM = 0.62                              # measured dashes 2-4 px thick (minAreaRect + 1 px <= 5 px)
JUMP_GAP_MM = 3.0
JUMP_PERP_MM = 0.25
JUMP_ANG_DEG = 12.0


def region(box, pad=12, polygon=None, name=None):
    """A region of the scan: box (x0, y0, x1, y1) global scan px, pad px read around it, optional clip polygon (scan px)."""
    return {"name": name, "frame": "scan_px", "box": tuple(int(v) for v in box), "pad": int(pad),
            "polygon": None if polygon is None else [[float(x), float(y)] for x, y in polygon]}


def _shift(a, dx, dy):
    """out[y, x] = a[y + dy, x + dx], False / 0 outside."""
    out = np.zeros_like(a)
    H, W = a.shape
    if abs(dx) >= W or abs(dy) >= H:
        return out
    ys, yd = (slice(0, H - dy), slice(dy, H)) if dy >= 0 else (slice(-dy, H), slice(0, H + dy))
    xs, xd = (slice(0, W - dx), slice(dx, W)) if dx >= 0 else (slice(-dx, W), slice(0, W + dx))
    out[ys, xs] = a[yd, xd]
    return out


def _grow(m):
    return cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)


def _paths(axis_px=None, stair_px=None):
    """(offsets of the walk from a pixel, max ink px): x, y, and the two diagonals as staircases (x first, y first)."""
    axis_px = BRIDGE_PX if axis_px is None else axis_px
    stair_px = DIAG_STAIR_PX if stair_px is None else stair_px
    out = [([(k, 0) for k in range(1, axis_px + 2)], axis_px),
           ([(0, k) for k in range(1, axis_px + 2)], axis_px)]
    for sy in (1, -1):
        for x_first in (True, False):
            x = y = 0
            p = []
            for k in range(stair_px + 1):
                if (k % 2 == 0) == x_first:
                    x += 1
                else:
                    y += sy
                p.append((x, y))
            out.append((p, stair_px))
    return out


def _walk(ink, cu, offs, limit):
    """(ink px after each pixel along offs, capped at limit + 1; copper right after that run)."""
    f = np.zeros(ink.shape, np.int16)
    alive = np.ones(ink.shape, bool)
    for ox, oy in offs[:limit + 1]:
        alive &= _shift(ink, ox, oy)
        f += alive
    end = np.zeros(ink.shape, bool)
    for k in range(limit + 1):
        end |= (f == k) & _shift(cu, *offs[k])
    return f, end


def bridge_candidates(cu, ink, axis_px=None, stair_px=None):
    """Ink pixels on a straight (x, y) or staircase (diagonal) run of ink <= the limit with copper at both ends."""
    cand = np.zeros(ink.shape, bool)
    for offs, limit in _paths(axis_px, stair_px):
        f, ef = _walk(ink, cu, offs, limit)
        b, eb = _walk(ink, cu, [(-x, -y) for x, y in offs], limit)
        cand |= ink & ef & eb & (f + b + 1 <= limit)
    return cand


def _axis(pts):
    c = pts.mean(0)
    if len(pts) < 3:
        return np.array([1.0, 0.0]), c
    _, v = np.linalg.eigh(np.cov((pts - c).T))
    return v[:, 1], c


def _side(P, X, dt):
    """(width mm, centre px, outward axis) of copper X near the piece P (rc.segment._side)."""
    K = geom.MM_PX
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
    (wa, ca, aa), (wb, cb, ab) = sa, sb
    if math.degrees(math.acos(max(-1.0, min(1.0, float(aa @ ab))))) < TRACK_ANGLE_DEG:
        return False
    u = (ab - aa) / np.linalg.norm(ab - aa)
    g = cb - ca
    lateral = abs(g[0] * u[1] - g[1] * u[0]) * geom.MM_PX
    return bool(g @ u > 0 and lateral <= min(wa, wb) / 2 and abs(wa - wb) <= TRACK_DW_MM)


def _is_pour(P, XA, XB, wa, wb):
    if min(wa, wb) < POUR_W_MM:
        return False
    pts = np.argwhere(P)[:, ::-1].astype(float)
    s, c = _axis(pts)
    n = np.array([-s[1], s[0]])
    t = (pts - c) @ s
    ys, xs = np.mgrid[0:P.shape[0], 0:P.shape[1]]
    rs, rn = (xs - c[0]) * s[0] + (ys - c[1]) * s[1], (xs - c[0]) * n[0] + (ys - c[1]) * n[1]
    d = ndi.distance_transform_edt(~P) * geom.MM_PX
    band = (d > 0) & (d <= POUR_EXT_MM) & (rs >= t.min()) & (rs <= t.max())
    if rn[_grow(P) & XA].mean() > 0:
        rn = -rn
    neg, pos = band & (rn < 0), band & (rn > 0)
    return bool(neg.any() and pos.any() and XA[neg].mean() >= POUR_FILL and XB[pos].mean() >= POUR_FILL)


def judge_pieces(cand, cu):
    """Label the candidate pieces and judge each: (plab, keep[n + 1], rule[n + 1])."""
    plab, n = ndi.label(cand, structure=np.ones((3, 3)))
    blab, nb = ndi.label(cu, structure=np.ones((3, 3)))
    area = np.bincount(blab.ravel(), minlength=nb + 1)
    big = area >= SPECK_PX
    big[0] = False
    dt = cv2.distanceTransform(cu.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    pad = int(math.ceil((max(SIDE_AXIS_MM[1], SIDE_W_WIN_MM, POUR_EXT_MM) + 0.5) / geom.MM_PX))
    H, W = cu.shape
    keep = np.zeros(n + 1, bool)
    rule = np.array([""] * (n + 1), dtype=object)
    for i, sl in enumerate(ndi.find_objects(plab), 1):
        y0, x0 = max(sl[0].start - pad, 0), max(sl[1].start - pad, 0)
        y1, x1 = min(sl[0].stop + pad, H), min(sl[1].stop + pad, W)
        P = plab[y0:y1, x0:x1] == i
        bl = blab[y0:y1, x0:x1]
        sides = [s for s in np.unique(bl[_grow(P) & ~P]).tolist() if s and big[s]]
        if len(sides) <= 1:
            keep[i], rule[i] = True, "fill"
        elif len(sides) >= 3:
            rule[i] = "many"
        else:
            XA, XB = bl == sides[0], bl == sides[1]
            sa, sb = (_side(P, X, dt[y0:y1, x0:x1]) for X in (XA, XB))
            if _is_track(sa, sb):
                keep[i], rule[i] = True, "track"
            elif _is_pour(P, XA, XB, sa[0], sb[0]):
                keep[i], rule[i] = POUR_AUTO, "pour"
            else:
                rule[i] = "sideways"
    return plab, keep, rule


def jumpers(ink):
    """Dashed lines of ink: (mask of the dashes, [{"dashes", "a", "b", "length_px", "labels"}] in crop px)."""
    K = geom.MM_PX
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    lmin, lmax = JUMP_LEN_MM[0] / K, JUMP_LEN_MM[1] / K
    dashes = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 4 or max(w, h) > lmax * 1.5 or max(w, h) < lmin * 0.7:
            continue
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        pts = np.column_stack([xs + x, ys + y]).astype(np.float32)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        ln, wd = max(rw, rh), min(rw, rh) + 1
        if not (lmin <= ln <= lmax and wd <= JUMP_W_MM / K):
            continue
        dashes.append((i, cx, cy, math.radians(ang if rw >= rh else ang + 90) % math.pi, ln))
    parent = {d[0]: d[0] for d in dashes}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    gap, perp = JUMP_GAP_MM / K, JUMP_PERP_MM / K
    linked = set()
    for a in dashes:
        for b in dashes:
            if a[0] >= b[0]:
                continue
            da = abs(a[3] - b[3])
            if min(da, math.pi - da) > math.radians(JUMP_ANG_DEG):
                continue
            dx, dy = b[1] - a[1], b[2] - a[2]
            al = math.hypot(dx, dy)
            if al == 0 or al > gap + (a[4] + b[4]) / 2:
                continue
            ux, uy = math.cos(a[3]), math.sin(a[3])
            if abs(-dx * uy + dy * ux) <= perp + 1:
                parent[root(a[0])] = root(b[0])
                linked.update((a[0], b[0]))
    groups = {}
    for d in dashes:
        if d[0] in linked:
            groups.setdefault(root(d[0]), []).append(d[0])
    m = np.isin(lab, sorted(linked)) if linked else np.zeros(ink.shape, bool)
    lines = []
    for labels in groups.values():
        pts = np.argwhere(np.isin(lab, labels))[:, ::-1].astype(float)
        u, c = _axis(pts)
        t = (pts - c) @ u
        a, b = c + t.min() * u, c + t.max() * u
        lines.append({"dashes": len(labels), "a": a.tolist(), "b": b.tolist(),
                      "length_px": float(t.max() - t.min()), "labels": sorted(int(v) for v in labels)})
    lines.sort(key=lambda L: (L["a"][1], L["a"][0]))
    return m, lines


def _line_mask(shape, a, b, w):
    m = np.zeros(shape, np.uint8)
    t = max(1, int(round(w)))
    cv2.line(m, (int(round(a[0] * 8)), int(round(a[1] * 8))), (int(round(b[0] * 8)), int(round(b[1] * 8))), 1, t,
             lineType=cv2.LINE_8, shift=3)
    return m.astype(bool)


def _piece_at(plab, x, y, cand_ids):
    """Labels in cand_ids with a pixel within ACCEPT_TOL_PX of (x, y)."""
    H, W = plab.shape
    r = ACCEPT_TOL_PX
    x0, y0, x1, y1 = max(int(x - r) - 1, 0), max(int(y - r) - 1, 0), min(int(x + r) + 2, W), min(int(y + r) + 2, H)
    if x1 <= x0 or y1 <= y0:
        return []
    yy, xx = np.mgrid[y0:y1, x0:x1]
    sub = plab[y0:y1, x0:x1]
    found = np.unique(sub[(np.hypot(xx - x, yy - y) <= r) & (sub > 0)]).tolist()
    return [i for i in found if cand_ids[i]]


def _inside(shape, origin, xy):
    x, y = xy[0] - origin[0], xy[1] - origin[1]
    return 0 <= x < shape[1] and 0 <= y < shape[0], x, y


def region_mask(gray, reg, splits=None, curation=None):
    """Copper mask of a region (module section above).  gray = the whole grey scan (or any image in scan px).
    Returns {"frame": "scan_px", "origin", "box", "splits", "gray" (median crop), "copper", "restored", "dropout", "rejected",
    "ink", "dropped", "jumper", "jumper_lines" (scan px), "pieces" (judged pieces except "fill": rule, centre scan px, px),
    "stats", "curation_applied"}; arrays are the padded crop, origin = its top-left in scan px."""
    s1, s2 = splits or geom.MASK_SPLITS
    cur = curation or {}
    bx0, by0, bx1, by1 = reg["box"]
    pad = reg.get("pad", 0)
    H, W = gray.shape
    x0, y0 = max(bx0 - pad, 0), max(by0 - pad, 0)
    x1, y1 = min(bx1 + pad, W), min(by1 + pad, H)
    g = cv2.medianBlur(np.ascontiguousarray(gray[y0:y1, x0:x1]), geom.MEDIAN)
    origin = (x0, y0)
    inside = np.ones(g.shape, bool)
    if reg.get("polygon"):
        pm = np.zeros(g.shape, np.uint8)
        poly = np.round((np.asarray(reg["polygon"], float) - origin) * 8).astype(np.int32)
        cv2.fillPoly(pm, [poly], 1, shift=3)
        inside = pm.astype(bool)
    paper_cut = np.zeros(g.shape, bool)
    n_cut = 0
    for c in cur.get("cuts", []):
        a = (c["a"][0] - x0, c["a"][1] - y0)
        b = (c["b"][0] - x0, c["b"][1] - y0)
        if not (_inside(g.shape, origin, c["a"])[0] or _inside(g.shape, origin, c["b"])[0]):
            continue
        paper_cut |= _line_mask(g.shape, a, b, c.get("w_px", 2))
        n_cut += 1
    ink = (g < s1) & inside & ~paper_cut
    cu_cls = (g >= s1) & (g <= s2) & inside & ~paper_cut
    # the copper-grey rim of ink on paper (1-2 px): a 3 x 3 opening, applied only next to ink (within RIM_PX), so a
    # thin light track with a halftone dropout away from ink is not cut at its neck
    opened = cv2.morphologyEx(cu_cls.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    near_ink = cv2.dilate(ink.astype(np.uint8), np.ones((2 * RIM_PX + 1,) * 2, np.uint8)).astype(bool)
    cu = cu_cls & (opened | ~near_ink)
    # specks go first: a run of ink must end in real copper, and a chain stroke-speck-stroke cannot join two tracks
    nc0, lab0, st0, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
    big0 = st0[:, 4] >= SPECK_PX
    big0[0] = False
    specks = cu & ~big0[lab0]
    cu &= ~specks

    light = (g > s2) & (g <= s2 + DROPOUT_DG) & inside & ~paper_cut
    cand_ink = bridge_candidates(cu, ink)
    cand_light = bridge_candidates(cu, light, DROPOUT_AXIS_PX, DROPOUT_STAIR_PX) & ~cand_ink
    cand = cand_ink | cand_light
    plab, keep, rule = judge_pieces(cand, cu)
    n_rule = {r: int((rule[1:] == r).sum()) for r in ("fill", "track", "pour", "many", "sideways")}
    applied = {"bridge_accept": 0, "bridge_reject": 0, "cuts": n_cut}
    for kind, want in (("bridge_accept", False), ("bridge_reject", True)):
        for e in cur.get(kind, []):
            ok, x, y = _inside(g.shape, origin, e["at"])
            if not ok:
                continue
            ids = _piece_at(plab, x, y, keep == want)
            if len(ids) != 1:
                raise ValueError(f"{kind} {e.get('id')!r}: {len(ids)} {'accepted' if want else 'rejected'} pieces "
                                 f"within {ACCEPT_TOL_PX} px of scan px {tuple(e['at'])} (need exactly one)")
            keep[ids[0]] = not want
            applied[kind] += 1
    kept = keep[plab] & cand
    restored = kept & cand_ink
    dropout = kept & cand_light
    rejected = cand_ink & ~kept

    full = cu | kept
    nc, lab, st, _ = cv2.connectedComponentsWithStats(full.astype(np.uint8), connectivity=8)
    big = st[:, 4] >= SPECK_PX
    big[0] = False
    copper = big[lab]
    dropped = (full & ~copper) | specks
    restored &= copper
    dropout &= copper
    jm, jl = jumpers(ink)
    for L in jl:                                   # scan px
        L["a"] = [L["a"][0] + x0, L["a"][1] + y0]
        L["b"] = [L["b"][0] + x0, L["b"][1] + y0]
        del L["labels"]

    pieces = []
    for i, sl in enumerate(ndi.find_objects(plab), 1):
        if rule[i] == "fill":
            continue
        ys, xs = np.nonzero(plab[sl] == i)
        pieces.append({"rule": rule[i], "restored": bool(keep[i]), "px": int(len(xs)),
                       "at": [float(xs.mean() + sl[1].start + x0), float(ys.mean() + sl[0].start + y0)]})
    stats = {"pieces": int(plab.max()), "rules": n_rule, "restored_px": int(restored.sum()),
             "dropout_px": int(dropout.sum()),
             "rejected_px": int(rejected.sum()), "copper_px": int(copper.sum()),
             "components": int(big.sum()), "dropped_specks": int(nc0 - 1 - big0.sum() + nc - 1 - big.sum()),
             "dropped_px": int(dropped.sum()),
             "jumper_lines": len(jl), "jumper_dashes": int(sum(L["dashes"] for L in jl))}
    return {"frame": "scan_px", "origin": origin, "box": tuple(reg["box"]), "splits": (float(s1), float(s2)),
            "gray": g, "copper": copper, "restored": restored, "dropout": dropout, "rejected": rejected, "ink": ink, "dropped": dropped,
            "jumper": jm, "jumper_lines": jl, "pieces": pieces, "stats": stats, "curation_applied": applied}


def pad_partition(copper, holes, r=6):
    """Which holes share a copper component: sorted tuple of tuples of hole indices (a hole on no copper is alone).
    The component of a hole is the most common copper label within r px of its centre (sc.window.hole_component)."""
    _, lab = cv2.connectedComponents(copper.astype(np.uint8), connectivity=8)
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = np.hypot(xx, yy) <= r
    groups = {}
    for k, (x, y) in enumerate(holes):
        ys_ = np.clip(int(round(y)) + yy[disc], 0, lab.shape[0] - 1)
        xs_ = np.clip(int(round(x)) + xx[disc], 0, lab.shape[1] - 1)
        v = lab[ys_, xs_]
        v = v[v > 0]
        c = int(np.bincount(v).argmax()) if len(v) else -(k + 1)
        groups.setdefault(c, []).append(k)
    return tuple(sorted(tuple(sorted(v)) for v in groups.values()))


# ---- gaps, grey levels, threshold sweep -----------------------------------------------------------------------

GAP_MAX_PX = 16                               # ~2 mm: pairs of copper components farther apart are not listed


def gaps(copper, ink, origin=(0, 0), max_px=GAP_MAX_PX, paper=None):
    """Narrowest gap between each pair of copper components that face each other (Voronoi neighbours).
    Gap = distance between the two nearest copper pixel centres - 1 px (edge to edge).
    Returns [{"a", "b" (component labels), "gap_px", "gap_mm" (MM_PX), "pa", "pb" (nearest copper px, scan px),
    "ink_frac", "paper_frac" (shares of ink / paper-grey on the segment between them), "kind": "paper" (paper share
    >= 0.5: a real clearance), "ink" (ink share >= 0.5: an unbridged stroke) or "rim" (copper-grey next to ink that
    the rim opening removed: part of a stroke crossing)}], narrowest first, and the label image.
    paper: the paper-grey mask (default: neither copper nor ink)."""
    if paper is None:
        paper = ~copper & ~ink
    _, lab = cv2.connectedComponents(copper.astype(np.uint8), connectivity=8)
    _, (iy, ix) = ndi.distance_transform_edt(~copper, return_indices=True)
    L = lab[iy, ix]
    rows = []
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        H, W = L.shape
        ys = slice(max(0, -dy), H - max(0, dy))
        ys2 = slice(ys.start + dy, ys.stop + dy)
        xs, xs2 = slice(0, W - dx), slice(dx, W)
        la, lb = L[ys, xs], L[ys2, xs2]
        m = (la != lb) & (la > 0) & (lb > 0)
        ya, xa = iy[ys, xs][m], ix[ys, xs][m]
        yb, xb = iy[ys2, xs2][m], ix[ys2, xs2][m]
        d = np.hypot(ya - yb, xa - xb)
        k = d <= max_px + 1
        a, b = la[m][k], lb[m][k]
        sw = a > b
        a2, b2 = np.where(sw, b, a), np.where(sw, a, b)
        pa = np.where(sw[:, None], np.c_[xb[k], yb[k]], np.c_[xa[k], ya[k]])
        pb = np.where(sw[:, None], np.c_[xa[k], ya[k]], np.c_[xb[k], yb[k]])
        rows.append(np.c_[a2, b2, d[k], pa, pb])
    R = np.concatenate(rows) if rows else np.zeros((0, 7))
    if not len(R):
        return [], lab
    order = np.lexsort((R[:, 2], R[:, 1], R[:, 0]))
    R = R[order]
    first = np.r_[True, (R[1:, 0] != R[:-1, 0]) | (R[1:, 1] != R[:-1, 1])]
    R = R[first]
    out = []
    ox, oy = origin
    for a, b, d, xa, ya, xb, yb in R:
        n = max(2, int(math.ceil(d)) + 1)
        t = np.linspace(0, 1, n)[1:-1]
        sx = np.round(xa + (xb - xa) * t).astype(int)
        sy = np.round(ya + (yb - ya) * t).astype(int)
        inner = ~copper[sy, sx] if len(t) else np.zeros(0, bool)
        frac = float(ink[sy, sx][inner].mean()) if inner.any() else 0.0
        pfrac = float(paper[sy, sx][inner].mean()) if inner.any() else 0.0
        kind = "paper" if pfrac >= 0.5 else "ink" if frac >= 0.5 else "rim"
        out.append({"a": int(a), "b": int(b), "gap_px": round(float(d) - 1, 3),
                    "gap_mm": round((float(d) - 1) * geom.MM_PX, 4),
                    "pa": [float(xa + ox), float(ya + oy)], "pb": [float(xb + ox), float(yb + oy)],
                    "ink_frac": round(frac, 3), "paper_frac": round(pfrac, 3), "kind": kind})
    out.sort(key=lambda g: (g["gap_px"], g["pa"][1], g["pa"][0]))
    return out, lab


def grey_levels(g, inside=None, smooth=11, within=0.10):
    """Histogram of a median grey crop (inside the mask): peaks of ink / copper / paper, the two valley minima and
    the valley bands (smoothed histogram within `within` of the valley minimum)."""
    v = g[inside] if inside is not None else g.ravel()
    h = np.bincount(v.ravel(), minlength=256).astype(float)
    hs = np.convolve(h, np.ones(smooth) / smooth, "same")

    def valley(lo, hi):
        m = int(np.argmin(hs[lo:hi]) + lo)
        band = np.nonzero(hs[lo:hi] <= hs[m] * (1 + within))[0] + lo
        return m, [int(band.min()), int(band.max())]
    v1, b1 = valley(85, 140)
    v2, b2 = valley(195, 240)
    return {"n": int(h.sum()), "smooth": smooth, "within": within,
            "peak_ink": int(np.argmax(hs[:v1])), "peak_cu": int(np.argmax(hs[v1:v2]) + v1),
            "peak_paper": int(np.argmax(hs[v2:]) + v2), "valley_ink_cu": v1, "band_ink_cu": b1,
            "valley_cu_paper": v2, "band_cu_paper": b2, "hist": h.astype(int).tolist()}


def connectivity_sweep(gray, reg, holes_xy, s1_values=(), s2_values=(), base=None):
    """Pad connectivity (pad_partition of holes, scan px) for split values around base: {"s1"|"s2": [[value,
    groups, differing groups vs base]]}."""
    base = tuple(base or geom.MASK_SPLITS)
    r0 = region_mask(gray, reg, splits=base)
    ox, oy = r0["origin"]
    hs = [(x - ox, y - oy) for x, y in holes_xy]
    P0 = pad_partition(r0["copper"], hs)
    out = {"base": list(base), "holes": len(hs), "groups": len(P0), "s1": [], "s2": []}
    for key, vals in (("s1", s1_values), ("s2", s2_values)):
        for v in vals:
            sp = (v, base[1]) if key == "s1" else (base[0], v)
            P = pad_partition(region_mask(gray, reg, splits=sp)["copper"], hs)
            out[key].append([float(v), len(P), len(set(P) ^ set(P0))])
    return out


# ---- whole-region run: python -m sc.mask [--outline data/outline.json] [--name synth] ----------------------------

WINDOW_MM = 60.0
WINDOW_OVERLAP_MM = 5.0
COLORS = {"copper": (40, 140, 255), "restored": (0, 190, 0), "dropout": (0, 230, 230), "rejected": (0, 0, 255), "jumper": (255, 120, 0),
          "dropped": (200, 0, 200)}        # BGR


def outline_region(outline_path, pad=4, name=None):
    """Region of a board from its outline JSON (sc.holes / Task 3a, C-0 format): the edge polygon and its bbox."""
    import json
    import pathlib
    d = json.loads(pathlib.Path(outline_path).read_text())
    if d.get("frame") != "scan_px":
        raise ValueError(f"{outline_path}: frame {d.get('frame')!r}, need scan_px")
    poly = d["edge"]["polygon"]
    P = np.asarray(poly, float)
    box = (int(np.floor(P[:, 0].min())), int(np.floor(P[:, 1].min())), int(np.ceil(P[:, 0].max())) + 1,
           int(np.ceil(P[:, 1].max())) + 1)
    return region(box, pad=pad, polygon=poly, name=name)


def tile_windows(box, size_mm=WINDOW_MM, overlap_mm=WINDOW_OVERLAP_MM):
    """Windows (x0, y0, x1, y1) scan px of about size_mm covering box, overlapping by overlap_mm."""
    size, ov = size_mm / geom.MM_PX, overlap_mm / geom.MM_PX
    out = []
    x0, y0, x1, y1 = box

    def starts(a, b):
        n = max(1, int(math.ceil((b - a - ov) / (size - ov))))
        step = (b - a - size) / (n - 1) if n > 1 else 0
        return [int(round(a + k * step)) for k in range(n)], int(round(min(size, b - a)))
    xs, wx = starts(x0, x1)
    ys, wy = starts(y0, y1)
    for y in ys:
        for x in xs:
            out.append((x, y, x + wx, y + wy))
    return out


def overlay(r, box=None, scale=1, layers=("copper", "restored", "dropout", "rejected", "jumper", "dropped")):
    ox, oy = r["origin"]
    if box is None:
        sl = (slice(None), slice(None))
    else:
        sl = (slice(box[1] - oy, box[3] - oy), slice(box[0] - ox, box[2] - ox))
    v = cv2.cvtColor(r["gray"][sl], cv2.COLOR_GRAY2BGR).astype(float)
    for name in layers:
        m = r[name][sl]
        if name == "copper":
            m = m & ~r["restored"][sl] & ~r["dropout"][sl]
        a = 0.55 if name == "copper" else 0.8
        v[m] = (1 - a) * v[m] + a * np.array(COLORS[name], float)
    v = v.astype(np.uint8)
    if scale != 1:
        v = cv2.resize(v, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST if scale > 1 else cv2.INTER_AREA)
    return v


def _region_step(scan, reg, curation, splits):
    r = region_mask(geom.load_scan(scan), reg, splits=splits, curation=curation)
    return r


def run(outline, name, curation_path, out_dir, cache_dir=None, sweep=False, log=print):
    import hashlib
    import json
    import pathlib
    from . import pipeline, register
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reg = outline_region(outline, name=name)
    cur_p = pathlib.Path(curation_path)
    cur = json.loads(cur_p.read_text()) if cur_p.exists() else {}
    if cur and cur.get("frame") != "scan_px":
        raise ValueError(f"{cur_p}: frame must be scan_px")
    if cur.get("scan_sha256") not in (None, geom.SCAN_SHA256):
        raise ValueError(f"{cur_p}: scan_sha256 differs from sc.geom.SCAN_SHA256")
    cur_mask = {k: cur.get(k, []) for k in ("bridge_accept", "bridge_reject", "cuts")}
    r = pipeline.step(f"region-mask-{name}", {"scan": geom.SCAN, "reg": reg, "curation": cur_mask,
                                               "splits": tuple(geom.MASK_SPLITS)},
                      _region_step, cache_dir=cache_dir, log=log, code_deps=(geom,) + (__import__(__name__,
                                                                                                    fromlist=["x"]),))
    warp = register.load_warp()
    mm = lambda p: [round(float(v), 4) for v in warp.apply(np.asarray(p, float))]   # noqa: E731
    sha = lambda p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()       # noqa: E731
    inputs = {"scan": {"path": str(geom.SCAN.relative_to(geom.REPO)), "sha256": geom.SCAN_SHA256},
              "outline": {"path": str(pathlib.Path(outline)), "sha256": sha(outline)},
              "curation": {"path": str(cur_p), "sha256": sha(cur_p) if cur_p.exists() else None},
              "warp": {"path": str(register.WARP_JSON.relative_to(geom.REPO)), "sha256": sha(register.WARP_JSON)},
              "mask_code_sha256": sha(__file__), "splits": list(r["splits"])}
    np.savez_compressed(out / "mask.npz", frame="scan_px", origin=np.array(r["origin"]), box=np.array(r["box"]),
                        splits=np.array(r["splits"]), scan_sha256=geom.SCAN_SHA256,
                        copper=r["copper"], restored=r["restored"], dropout=r["dropout"], rejected=r["rejected"],
                        ink=r["ink"],
                        dropped=r["dropped"], jumper=r["jumper"])
    # gaps
    gl, lab = gaps(r["copper"], r["ink"], origin=r["origin"], paper=r["gray"] > r["splits"][1])
    bins = np.round(np.arange(0, 2.05, 0.05), 2)

    def hist(sel):
        h, _ = np.histogram([g["gap_mm"] for g in sel], bins=bins)
        return [[float(bins[i]), float(bins[i + 1]), int(h[i])] for i in range(len(h))]
    paper = [g for g in gl if g["kind"] == "paper"]
    inky = [g for g in gl if g["kind"] != "paper"]
    for g in gl[:200]:
        g["mm_a"], g["mm_b"] = mm(g["pa"]), mm(g["pb"])
    gj = {"frame": "scan_px", "region": name, "inputs": inputs, "gap_def": "edge to edge = |nearest copper px "
          "centres| - 1 px; pairs of facing components (Voronoi neighbours) within %d px; kind paper = paper-grey "
          ">= 0.5 of the segment (a real clearance); ink / rim = an unbridged stroke or the copper-grey next to it "
          "(Task 8 joins or keeps apart)" % GAP_MAX_PX,
          "n_pairs": len(gl), "n_paper": len(paper), "n_ink_or_rim": len(inky),
          "hist_mm_paper": hist(paper), "hist_mm_ink": hist(inky),
          "narrowest_paper": [dict(g, rank=i + 1) for i, g in enumerate(paper[:30])],
          "narrowest_ink": [dict(g, rank=i + 1) for i, g in enumerate(inky[:30])]}
    for g in gj["narrowest_paper"] + gj["narrowest_ink"]:
        g.setdefault("mm_a", mm(g["pa"]))
        g.setdefault("mm_b", mm(g["pb"]))
        g["frame_mm"] = "roland_mm"
    (out / "gaps.json").write_text(json.dumps(gj, indent=1))
    # pictures
    cv2.imwrite(str(out / "mask-overview.png"), overlay(r))
    cv2.imwrite(str(out / "restored-under-ink.png"), overlay(r, layers=("restored", "rejected")))
    wdir = out / "mask-windows"
    wdir.mkdir(exist_ok=True)
    wins = []
    vco = geom.window("vco")["box"] if "vco" in geom.WINDOWS else None
    rb = r["box"]
    tiles = ([("vco", vco)] if vco and rb[0] <= vco[0] and vco[2] <= rb[2] and rb[1] <= vco[1] and vco[3] <= rb[3]
             else []) + [(f"w{i + 1:02d}", t) for i, t in enumerate(tile_windows(rb))]
    ox, oy = r["origin"]
    for wname, (x0, y0, x1, y1) in tiles:
        sl = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
        cv2.imwrite(str(wdir / f"{wname}.png"), overlay(r, (x0, y0, x1, y1), scale=2))
        inw = [p for p in r["pieces"] if x0 <= p["at"][0] < x1 and y0 <= p["at"][1] < y1]
        ng = [g for g in paper if x0 <= g["pa"][0] < x1 and y0 <= g["pa"][1] < y1]
        wins.append({"name": wname, "box_px": [x0, y0, x1, y1], "image": f"mask-windows/{wname}.png",
                     "copper_px": int(r["copper"][sl].sum()), "restored_px": int(r["restored"][sl].sum()),
                     "rejected_px": int(r["rejected"][sl].sum()),
                     "pieces": {k: sum(p["rule"] == k for p in inw) for k in ("track", "pour", "many", "sideways")},
                     "narrowest_paper_gap_mm": ng[0]["gap_mm"] if ng else None})
    # the VCO window on its own against the board run (locality of the rules)
    local = None
    if vco and tiles and tiles[0][0] == "vco":
        w = geom.window("vco")
        try:
            rv = region_mask(geom.load_scan(), region(w["box"], pad=w["pad"], polygon=reg["polygon"]),
                             curation=cur_mask)
        except ValueError as ex:      # a hand entry at the window edge names a piece the window cuts in two (Task 11)
            rv, local = None, {"window": "vco", "error": str(ex)}
        if rv is not None:
            vx0, vy0 = rv["origin"]
            bx0, by0, bx1, by1 = w["box"]
            a = rv["copper"][by0 - vy0:by1 - vy0, bx0 - vx0:bx1 - vx0]
            b = r["copper"][by0 - oy:by1 - oy, bx0 - ox:bx1 - ox]
            local = {"window": "vco", "differing_px": int((a ^ b).sum()), "copper_px": int(b.sum())}
    summ = {"frame": "scan_px", "region": name, "inputs": inputs, "box": list(r["box"]), "origin": list(r["origin"]),
            "stats": r["stats"], "curation_applied": r["curation_applied"],
            "windows": wins, "vco_alone_vs_board": local,
            "jumper_lines": [dict(L, mm_a=mm(L["a"]), mm_b=mm(L["b"])) for L in r["jumper_lines"]],
            "pieces": r["pieces"]}
    (out / "mask-summary.json").write_text(json.dumps(summ, indent=1))
    if sweep:
        import pathlib as _p
        g = r["gray"]
        ins = np.zeros(g.shape, np.uint8)
        cv2.fillPoly(ins, [np.round((np.asarray(reg["polygon"]) - r["origin"]) * 8).astype(np.int32)], 1, shift=3)
        ins = ins.astype(bool)
        lv = {"frame": "scan_px", "region": name, "board": grey_levels(g, ins), "windows": []}
        for wname, (x0, y0, x1, y1) in tiles[1:]:
            sl = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
            q = grey_levels(g[sl], ins[sl])
            q.pop("hist")
            lv["windows"].append(dict(q, name=wname))
        hol = json.loads((_p.Path(outline).parent.parent / "work" / "holes.json").read_text()) \
            if (_p.Path(outline).parent.parent / "work" / "holes.json").exists() else None
        if hol and vco:
            w = geom.window("vco")
            gray = geom.load_scan()
            wr = region(w["box"], pad=w["pad"])
            hs = [(c["x"], c["y"]) for c in hol["candidates"] if c["class"] == "hole"
                  and w["box"][0] - w["pad"] <= c["x"] < w["box"][2] + w["pad"]
                  and w["box"][1] - w["pad"] <= c["y"] < w["box"][3] + w["pad"]]
            s1, s2 = geom.MASK_SPLITS
            lv["vco_sweep"] = connectivity_sweep(gray, wr, hs, np.arange(s1 - 16, s1 + 18, 2), np.arange(s2 - 16, s2 + 18, 2))
            hb = [(c["x"], c["y"]) for c in hol["candidates"] if c["class"] == "hole" and c.get("board") == name]
            if hb:
                lv["board_sweep"] = connectivity_sweep(gray, reg, hb, [s1 - 10, s1 - 5, s1 + 5, s1 + 10],
                                                       [s2 - 10, s2 - 5, s2 + 5, s2 + 10])
        (out / "mask-levels.json").write_text(json.dumps(lv))
    return r, summ, gj


def main(argv=None):
    import argparse
    import json
    import pathlib
    synth = pathlib.Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description="copper mask of a board region of page 8")
    ap.add_argument("--outline", default=str(synth / "data" / "outline.json"))
    ap.add_argument("--name", default="synth")
    ap.add_argument("--curation", default=str(synth / "data" / "curation.json"))
    ap.add_argument("--out", default=str(synth / "work"))
    ap.add_argument("--sweep", action="store_true", help="also grey levels and the +-split connectivity sweep")
    a = ap.parse_args(argv)
    r, summ, gj = run(a.outline, a.name, a.curation, a.out, sweep=a.sweep)
    print(json.dumps({"stats": summ["stats"], "curation_applied": summ["curation_applied"],
                      "vco_alone_vs_board": summ["vco_alone_vs_board"],
                      "narrowest_paper_mm": [g["gap_mm"] for g in gj["narrowest_paper"][:10]]}))


if __name__ == "__main__":
    main()
