"""Local pours (pilot 1, decision R6): wide copper is poured where a disc_mm disc fits, white channels are kept.

local_pours(filled, disc_mm=2.0) -> bool mask (window px)
    morphological opening of the hole-filled copper with a disc of diameter disc_mm, plus the small slivers the
    opening shaved off its corners (< SLIVER_MM2, touching the pour).  The opening never adds copper, so every white
    channel stays white; narrow tracks joined to a pour stay tracks.
pour_zones(pour, origin_px, comp_lab=None) -> [{"id", "comp", "outline", "holes", "frame": "roland_mm"}]
    outer ring and every hole (>= POUR_HOLE_MIN_PX) of each pour piece, smoothed (sigma POUR_SIGMA_PX) and
    simplified, converted to Roland mm.
Task 10 (below): zones_mm (any px -> mm mapping, split by copper component), zone_clearance (measured gap), fillet_mask
and fillet_zone_mask (fillets of track joins by the scan).  PARAMS mirrored in data/params.json (pour_*, fillet_*).
"""
import math

import cv2
import numpy as np

from .geom import MM_PX, px_to_mm

SLIVER_MM2 = 1.5
POUR_SIGMA_PX = 1.2
POUR_HOLE_MIN_PX = 4
SIMPLIFY_PX = 0.25


def local_pours(filled, disc_mm=2.0):
    r = disc_mm / 2 / MM_PX
    k = 2 * int(round(r)) + 1
    wide = cv2.morphologyEx(filled.astype(np.uint8), cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    rest = filled & ~wide
    n, lab, st, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), connectivity=8)
    near = cv2.dilate(wide.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    small = st[:, 4] * MM_PX * MM_PX < SLIVER_MM2
    small[0] = False
    touch = np.zeros(n, bool)
    touch[np.unique(lab[near & rest])] = True
    return wide | (small & touch)[lab]


def smooth_ring(ring, sigma=POUR_SIGMA_PX):
    k = int(3 * sigma) * 2 + 1
    k = min(k, (len(ring) // 2) * 2 - 1)
    if k < 3:
        return ring
    ext = np.r_[ring[-k:], ring, ring[:k]]
    sm = np.c_[cv2.GaussianBlur(ext[:, 0].reshape(-1, 1), (1, k), sigma)[k:-k, 0],
               cv2.GaussianBlur(ext[:, 1].reshape(-1, 1), (1, k), sigma)[k:-k, 0]]
    return cv2.approxPolyDP(sm.astype(np.float32).reshape(-1, 1, 2), SIMPLIFY_PX, True)[:, 0, :].astype(float)


def pour_zones(pour, origin_px=(0, 0), comp_lab=None):
    zones = []
    n, plab = cv2.connectedComponents(pour.astype(np.uint8), connectivity=8)
    for c in range(1, n):
        m = plab == c
        comp = int(np.bincount(comp_lab[m]).argmax()) if comp_lab is not None else 0
        cs, hier = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        for ci, cnt in enumerate(cs):
            if hier[0][ci][3] != -1 or len(cnt) < 8:
                continue
            holes = []
            ch = hier[0][ci][2]
            while ch != -1:
                if cv2.contourArea(cs[ch]) >= POUR_HOLE_MIN_PX and len(cs[ch]) >= 6:
                    holes.append(px_to_mm(smooth_ring(cs[ch][:, 0, :].astype(float)), origin_px).tolist())
                ch = hier[0][ch][0]
            zones.append({"id": f"z{len(zones) + 1}", "comp": comp,
                          "outline": px_to_mm(smooth_ring(cnt[:, 0, :].astype(float)), origin_px).tolist(),
                          "holes": holes, "frame": "roland_mm"})
    return zones


# ==================================================================================================== Task 10
# Local pours with every cut-out, the measured zone clearance and the fillets of track joins (zones of the same copper,
# by the scan), for any region raster (scan px) and any px -> Roland mm mapping (sc.register warp).
#
#   zones_mm(mask, to_mm, comp_lab)   polygons (outline + every hole >= pour_hole_min_px) of each copper component of
#       mask, smoothed (sigma pour_sigma_px), simplified, grown by pour_grow_px (the contour runs through the centres
#       of the boundary pixels, half a pixel inside the copper; the hole contours half a pixel outside the paper), then
#       mapped to mm.  The opening never adds copper, so every white channel of the scan stays a hole of the zone.
#   zone_clearance(piece, foreign, mm_per_px)   the narrowest scan gap from the piece to copper of another component
#       (edge to edge, px centres -> (d - 1) px) -> (gap_mm or None, zone clearance = max(rule, min(gap - slack,
#       pour_clear_max_mm)) rounded down to 0.01 mm).  The zone keeps Roland's own gap; the slack lets the fitted tracks
#       sit up to 0.05 mm closer (criterion "gap >= min(original, rule) - 0.05").
#   fillet_mask(R, comp, n0_comp)   fillets = scan copper not yet covered by the board copper (tracks, tapers, pads,
#       pours, teardrops) that is thick (opened by fillet_open_px, half-thickness >= fillet_min_half_px, area >=
#       fillet_min_area_mm2) and touches board copper of its own component: the rounded joins of Roland's tracks, the
#       corners cut by R >= 1.5 w, pad fingers, rings and hooks.  1-2 px slivers along a track (width set rounding)
#       and loose copper never become fillets.
#   fillet_zone_mask(lab, n0_comp)   each fillet plus an overlap band (fillet_overlap_px) into board copper of the same
#       component only, so KiCad connects the zone to its track / pad.
PARAMS = {
    "pour_disc_mm": 2.0,                 # R6: a pour is where a 2 mm disc fits (opening) ...
    "pour_sliver_mm2": SLIVER_MM2,       # ... plus the corners the opening cut off, < 1.5 mm2, touching the pour
    "pour_sigma_px": POUR_SIGMA_PX,      # outline and holes smoothed with sigma 1.2 px
    "pour_hole_min_px": POUR_HOLE_MIN_PX,
    "pour_simplify_px": SIMPLIFY_PX,
    "pour_grow_px": 0.5,                 # contour through boundary pixel centres -> the pixel edge
    "pour_track_in_mm": 0.6,             # tracks run 0.6 mm into a pour (Task 9c arc_pour_ext_mm)
    "pour_min_thickness_mm": 0.1,
    "pour_clear_rule_mm": 0.2,           # project rule (.kicad_dru "RB min clearance")
    "pour_clear_slack_mm": 0.05,
    "pour_clear_max_mm": 0.5,
    "pour_clear_reach_mm": 1.0,          # no foreign copper within this: the rule
    "fillet_open_px": 3,
    "fillet_min_half_px": 2.0,
    "fillet_min_area_mm2": 0.05,
    "fillet_overlap_px": 2,
}


def _P(params):
    return dict(PARAMS, **(params or {}))


def _rings_px(sub, P):
    """Contours of one binary piece (crop): [(outer (K, 2), [holes])] in crop px, smoothed and simplified."""
    cs, hier = cv2.findContours(sub.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    out = []
    if hier is None:
        return out
    for ci, cnt in enumerate(cs):
        if hier[0][ci][3] != -1 or len(cnt) < 3:
            continue
        holes = []
        ch = hier[0][ci][2]
        while ch != -1:
            if cv2.contourArea(cs[ch]) >= P["pour_hole_min_px"] and len(cs[ch]) >= 6:
                holes.append(smooth_ring(cs[ch][:, 0, :].astype(float), P["pour_sigma_px"]))
            ch = hier[0][ch][0]
        out.append((smooth_ring(cnt[:, 0, :].astype(float), P["pour_sigma_px"]), holes))
    return out


def _grow(outer, holes, d):
    """Polygon grown by d px (mitre joins), as [(outer, holes)] -- possibly several after repair."""
    import shapely
    from shapely.geometry import Polygon
    if len(outer) < 3:
        return []
    g = shapely.make_valid(Polygon(outer, [h for h in holes if len(h) >= 3]))
    if d:
        g = g.buffer(d, join_style=2, mitre_limit=2.0)
    out = []
    for p in getattr(g, "geoms", [g]):
        if p.geom_type != "Polygon" or p.is_empty or p.area < 1.0:
            continue
        out.append((np.asarray(p.exterior.coords)[:-1], [np.asarray(h.coords)[:-1] for h in p.interiors]))
    return out


def zones_mm(mask, to_mm, comp_lab=None, params=None, kind="pour", prefix="z", offset=(0, 0)):
    """Zones (outline + holes, Roland mm) of every copper component of mask.  to_mm maps (K, 2) px of mask (+ offset)
    to mm.  -> [{"id", "kind", "comp", "outline", "holes", "area_mm2", "bbox_px", "frame": "roland_mm"}]"""
    from scipy import ndimage
    P = _P(params)
    mask = np.asarray(mask, bool)
    lab = np.where(mask, comp_lab if comp_lab is not None else 1, 0).astype(np.int32)
    out = []
    objs = ndimage.find_objects(lab)
    H, W = mask.shape
    import shapely
    from shapely.geometry import Polygon
    for c0, sl in enumerate(objs):
        if sl is None:
            continue
        c = c0 + 1
        y0, y1 = max(sl[0].start - 2, 0), min(sl[0].stop + 2, H)
        x0, x1 = max(sl[1].start - 2, 0), min(sl[1].stop + 2, W)
        sub = lab[y0:y1, x0:x1] == c
        # grown pieces of one component that touch (1 px apart before growing) are one zone: same-net zones of one
        # priority must not intersect in KiCad
        grown = [Polygon(o, hs) for outer, holes in _rings_px(sub, P) for o, hs in _grow(outer, holes,
                                                                                            P["pour_grow_px"])]
        if not grown:
            continue
        u = shapely.unary_union(grown) if len(grown) > 1 else grown[0]
        for pg in getattr(u, "geoms", [u]):
            if pg.geom_type != "Polygon" or pg.is_empty:
                continue
            sh = np.array([x0, y0], float) + offset
            ol = to_mm(np.asarray(pg.exterior.coords)[:-1] + sh)
            zh = [to_mm(np.asarray(h.coords)[:-1] + sh).tolist() for h in pg.interiors if len(h.coords) >= 4]
            bx = pg.bounds
            out.append({"id": f"{prefix}{len(out) + 1}", "kind": kind,
                        "comp": int(c) if comp_lab is not None else 0, "outline": ol.tolist(), "holes": zh,
                        "area_mm2": round(float(Polygon(ol, zh).area), 4),
                        "bbox_px": [max(int(math.floor(bx[0] + sh[0])), 0), max(int(math.floor(bx[1] + sh[1])), 0),
                                    min(int(math.ceil(bx[2] + sh[0])) + 1, W + int(offset[0])),
                                    min(int(math.ceil(bx[3] + sh[1])) + 1, H + int(offset[1]))],
                        "frame": "roland_mm"})
    return out


def zone_clearance(piece, foreign, mm_per_px, params=None):
    """(narrowest scan gap from piece to foreign copper in mm or None, zone clearance mm).  piece, foreign: bool rasters
    of the same shape (crop)."""
    P = _P(params)
    rule = P["pour_clear_rule_mm"]
    piece = np.asarray(piece, bool)
    foreign = np.asarray(foreign, bool)
    if not piece.any() or not foreign.any():
        return None, rule
    reach = int(math.ceil(P["pour_clear_reach_mm"] / mm_per_px)) + 2
    ys, xs = np.nonzero(piece)
    y0, y1 = max(ys.min() - reach, 0), min(ys.max() + reach + 1, piece.shape[0])
    x0, x1 = max(xs.min() - reach, 0), min(xs.max() + reach + 1, piece.shape[1])
    f = foreign[y0:y1, x0:x1]
    if not f.any():
        return None, rule
    dt = cv2.distanceTransform((~f).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    d = float(dt[piece[y0:y1, x0:x1]].min())
    gap = max(d - 1.0, 0.0) * mm_per_px
    if gap > P["pour_clear_reach_mm"]:
        return None, rule
    clr = max(rule, math.floor(min(gap - P["pour_clear_slack_mm"], P["pour_clear_max_mm"]) * 100 + 1e-9) / 100)
    return round(gap, 4), round(clr, 2)


def fillet_mask(R, comp, n0_comp, params=None, mm_per_px=MM_PX):
    """-> (label raster: comp id on fillet pixels, 0 elsewhere; pieces [{"comp", "area_px", "half_px", "xy_px"}])."""
    from scipy import ndimage
    P = _P(params)
    R = np.asarray(R, bool)
    n0 = np.asarray(n0_comp)
    miss = R & (n0 == 0)
    k = int(P["fillet_open_px"])
    se = np.ones((k, k), np.uint8)
    op = cv2.morphologyEx(miss.astype(np.uint8), cv2.MORPH_OPEN, se).astype(bool)
    n, lab = cv2.connectedComponents(op.astype(np.uint8), connectivity=8)
    if n <= 1:
        return np.zeros(R.shape, np.int32), []
    dt = cv2.distanceTransform(miss.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    idx = np.arange(1, n)
    half = np.asarray(ndimage.maximum(dt, lab, idx))
    area = np.asarray(ndimage.sum(op, lab, idx))
    compv = np.asarray(comp)
    # comp of a piece: its pixels are scan copper of one 8-connected component
    pc = np.asarray(ndimage.maximum(np.where(op, compv, 0), lab, idx)).astype(int)
    # touches board copper of the same component (3 x 3 neighbourhood)
    own = np.zeros(R.shape, bool)
    cp = np.pad(n0, 1)
    H, W = R.shape
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            own |= cp[1 + dy:1 + dy + H, 1 + dx:1 + dx + W] == compv
    own &= op & (compv > 0)
    touch = np.asarray(ndimage.maximum(own, lab, idx)).astype(bool)
    keep = (half >= P["fillet_min_half_px"]) & (area * mm_per_px ** 2 >= P["fillet_min_area_mm2"]) & touch & (pc > 0)
    kl = np.zeros(n, bool)
    kl[1:] = keep
    kept = kl[lab]
    rec = cv2.dilate(kept.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & miss
    out = np.where(rec, compv, 0).astype(np.int32)
    cy = np.asarray(ndimage.mean(np.indices(R.shape)[0], lab, idx))
    cx = np.asarray(ndimage.mean(np.indices(R.shape)[1], lab, idx))
    pieces = [{"comp": int(pc[i]), "area_px": int(area[i]), "half_px": round(float(half[i]), 2),
               "xy_px": [round(float(cx[i]), 1), round(float(cy[i]), 1)]} for i in np.nonzero(keep)[0]]
    return out, pieces


def fillet_zone_mask(lab, n0_comp, params=None):
    """Fillet pixels plus an overlap band of fillet_overlap_px into board copper of the SAME component -> label raster."""
    P = _P(params)
    lab = np.asarray(lab)
    ov = int(P["fillet_overlap_px"])
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ov + 1, 2 * ov + 1))
    dil = cv2.dilate(lab.astype(np.float32), se).astype(np.int64)
    band = (dil > 0) & (np.asarray(n0_comp) == dil) & (lab == 0)
    return np.where(lab > 0, lab, np.where(band, dil, 0)).astype(np.int32)
