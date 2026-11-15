"""Task S-2b: the `orig` pair folded "like a book", flexible ribbons around the spine, shared standoffs.

Decisions R13-R15 (plan, Addenda 4-6): ribbon pads exactly as Roland drew them (no common grid), TE A9AAT flat
ribbons (pitch 2.54, tinned tabs on both ends) soldered from the component sides; the synth board is turned under the
control board, copper sides facing each other, the ribbons bend around the facing edges (the "spine"); 3-4 shared M3
standoffs through both boards hold the stack without a case; native MH/CMH holes are not touched.

Frames
  roland_mm   page 8 of the service manual (Task 4 Warp); both boards are drawn in it, control above synth.
  fold_mm     the stack, seen from the control's component side: x, y = control roland_mm; a synth point (x, y_s)
              lands at (x, K - y_s).  K = y_c + y_s of two coinciding points ("fold sum"); the flat-state fold line is
              y = K / 2.  z: synth copper face z = 0, synth component face z = -T; control copper face z = g,
              control component face z = g + T (g = standoff height = gap between the copper faces).

Ribbon path (plane y-z, per contact): from the control pad (tab vertical through the board) a quarter bend r_b onto
the component side, a straight leg towards the spine, a half turn of radius R_u = (g + 2T)/2 + r_b round the stack,
a straight leg on the synth component side and a quarter bend r_b into the synth pad:
    L_min = pi r_b + (y_turn - y_c - r_b) + (y_turn - y_s' - r_b) + pi R_u,   y_s' = K - y_s,
    y_turn = max(edge_control, K - edge_synth)   (the outer of the two spine edges).
Spare length E = L - L_min moves the half turn outwards by E / 2 (the loop).

Run:  ../.venv/bin/python -m sc.fold     (data/pair-fold.json, data/pair-standoffs.json, work/pair-fold-overlay.png)
"""
import hashlib
import itertools
import json
import math
import pathlib

import cv2
import numpy as np

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
P = {
    "pair_mm": SYNTH / "data" / "control" / "pair_mm.json",
    "synth_outline": SYNTH / "data" / "outline_mm.json",
    "control_outline": SYNTH / "data" / "control" / "outline_mm.json",
    "synth_placement": SYNTH / "data" / "placement.json",
    "control_placement": SYNTH / "data" / "control" / "placement.json",
    "synth_mask": SYNTH / "work" / "mask.npz",
    "control_mask": SYNTH / "work" / "control" / "mask.npz",
    "heights_orig": SYNTH / "data" / "heights-orig.json",
    "cables": SYNTH / "data" / "cables.json",
    "warp": SYNTH / "data" / "roland_warp.json",
    "courtyards": SYNTH / "work" / "fold" / "courtyards.json",
    "synth_holes": SYNTH / "work" / "holes_mm.json",
    "control_holes": SYNTH / "data" / "control" / "holes_mm.json",
    "synth_wire_pads": SYNTH / "data" / "wire_pads_mm.json",
}
OUT_FOLD = SYNTH / "data" / "pair-fold.json"
OUT_STANDOFFS = SYNTH / "data" / "pair-standoffs.json"
OUT_PNG = SYNTH / "work" / "pair-fold-overlay.png"

# ---------------------------------------------------------------- parameters (sources in the report)
T = 1.6                    # board thickness, mm (estimate, standard FR-4; Roland not measured, R12)
RIB_T = 0.178              # A9AAT / Parlex PS-1635: conductor 0.076 + 2 x polyester 0.051 (S-2d)
RIB_PITCH = 2.54
R_BEND_EST = (1.1, 1.8)    # minimum bend radius estimate (S-2d: 6-10 x thickness; not documented)
R_B = 2.0                  # design bend radius at each pad (>= upper estimate 1.8)
TAB_BELOW = 1.0            # tab beyond the copper side (solder joint), mm
LEN_TOL = 6.35             # DigiKey FFC assembly length tolerance 0-30 in: +0.25 in / -0
G_STD = (5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0)   # common M3 female-female hex standoff lengths
G = 10.0                   # chosen gap between the copper faces = standoff length (see choose_g)
CLEAR_G = 1.0              # clearance kept between a lead end and the opposite board
TAB_PROTRUSION = 1.5       # ribbon tab + solder on the copper side
PIN_R = 1.0                # lead + solder fillet radius for the projection check

RIBBONS = (  # R15 (Addendum 6)
    {"group": "1-12", "first": 1, "last": 12, "mpn": "A9AAT-1202F", "conductors": 12, "length_mm": 50.8},
    {"group": "42-48", "first": 42, "last": 48, "mpn": "A9AAT-0802F", "conductors": 8, "length_mm": 50.8,
     "spare_conductor": "one, not soldered, end insulated with Kapton (Addendum 6)"},
    {"group": "57-61", "first": 57, "last": 61, "mpn": "A9AAT-0502F", "conductors": 5, "length_mm": 50.8},
    {"group": "62-69", "first": 62, "last": 69, "mpn": "A9AAT-0802F", "conductors": 8, "length_mm": 50.8},
    {"group": "74-82", "first": 74, "last": 82, "mpn": "A9AAT-0903F", "conductors": 9, "length_mm": 76.2},
    {"group": "83-92", "first": 83, "last": 92, "mpn": "A9AAT-1004F", "conductors": 10, "length_mm": 101.6},
)
LOOP_OK_MM = 20.0          # loop tip beyond the spine edge up to this: compact; more: "long loop" (question)

# standoffs
HOLE_D = 3.2               # M3 clearance (as Roland's own holes, estimate)
ZONE_R = 3.8               # no copper, no part, no wire jumper within this radius (washer 7 mm + 0.3 mm rule)
SHIFT_MAX = 2.0            # copper may be moved by <= 2 mm without asking (R14)
EDGE_MIN = 4.5             # hole centre to the (estimated) board edge
NATIVE_MIN = 8.0           # hole centre to a native MH / CMH centre
RIBBON_KEEP = 2.0          # washer edge to the ribbon footprint
PAD_R = 0.8                # copper pad round every drilled hole of the scan
WIRE_KEEP = 2.2            # extra room round the other wire-pad rows of the synth (cables to jacks, bender, SW...)
N_STANDOFFS = 4
STANDOFF_HW = {
    "standoff": "M3 hex female-female, 5.5 mm AF, length = g = 10 mm (brass or steel; Mouser / DigiKey / LCSC - "
                "stock to be read later)",
    "screws": "2 x ISO 7380 M3 x 6 (black, as the panel decision of 7 Nov 2026), one from each outer side",
    "washers": "optional M3 washers, OD 7 mm (inside the 3.8 mm zone)",
    "thread_engagement_mm": round(6.0 - T, 2),
}
GRID_MM = 0.5


def sha256(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def rel(p):
    return str(pathlib.Path(p).resolve().relative_to(REPO))


def load(name):
    return json.loads(P[name].read_text())


def _r(v, n=3):
    if isinstance(v, (list, tuple)):
        return [_r(x, n) for x in v]
    if isinstance(v, dict):
        return {k: _r(x, n) for k, x in v.items()}
    if isinstance(v, (float, np.floating)):
        return round(float(v), n)
    if isinstance(v, np.integer):
        return int(v)
    return v


# ---------------------------------------------------------------- geometry of the fold

def fold_y(y_s, K):
    """synth roland_mm y -> fold_mm y (x unchanged)."""
    return K - np.asarray(y_s, float)


def unfold_y(y_f, K):
    return K - np.asarray(y_f, float)


def u_radius(g, t=T, r_b=R_B):
    return (g + 2 * t) / 2 + r_b


def ribbon_min_length(y_c, y_sf, y_turn, g, t=T, r_b=R_B):
    """Shortest ribbon path (mm) from the control pad (fold y = y_c) to the synth pad (fold y = y_sf) round the spine."""
    return math.pi * r_b + (y_turn - y_c - r_b) + (y_turn - y_sf - r_b) + math.pi * u_radius(g, t, r_b)


def ribbon_path(y_c, y_sf, y_turn, g, length, t=T, r_b=R_B, n=24):
    """Centre line of the ribbon in the y-z plane of fold_mm for the given length (>= minimum); list of (y, z)."""
    lmin = ribbon_min_length(y_c, y_sf, y_turn, g, t, r_b)
    s = max(0.0, (length - lmin) / 2)
    yt = y_turn + s
    ru = u_radius(g, t, r_b)
    zc_top, zc_bot = g + t, -t
    pts = []
    for a in np.linspace(math.pi, math.pi / 2, n // 2):          # bend at the control pad
        pts.append((y_c + r_b + r_b * math.cos(a), zc_top + r_b * math.sin(a)))
    pts.append((yt, zc_top + r_b))
    for a in np.linspace(math.pi / 2, -math.pi / 2, n):          # half turn round the spine
        pts.append((yt + ru * math.cos(a), g / 2 + ru * math.sin(a)))
    pts.append((y_sf + r_b, zc_bot - r_b))
    for a in np.linspace(-math.pi / 2, -math.pi, n // 2):         # bend into the synth pad
        pts.append((y_sf + r_b + r_b * math.cos(a), zc_bot + r_b * math.sin(a)))
    return pts


def path_length(pts):
    a = np.asarray(pts, float)
    return float(np.hypot(*np.diff(a, axis=0).T).sum())


# ---------------------------------------------------------------- outlines and edges

def polygons():
    from shapely.geometry import Polygon
    so, co = load("synth_outline"), load("control_outline")
    return Polygon(so["edge"]["polygon_mm"]).buffer(0), Polygon(co["edge"]["polygon_mm"]).buffer(0), so, co


def edge_in_span(poly, x0, x1, side, step=0.25):
    """Spine edge over x0..x1: control -> the largest y of its lower edge, synth -> the smallest y of its upper edge."""
    from shapely.geometry import LineString
    vals = []
    for x in np.arange(x0, x1 + 1e-9, step):
        g = LineString([(x, 150.0), (x, 400.0)]).intersection(poly)
        ys = [c[1] for p in getattr(g, "geoms", [g]) if not p.is_empty for c in p.coords]
        if not ys:
            continue
        if side == "control":
            vals.append(max(y for y in ys if y > 240))
        else:
            vals.append(min(y for y in ys if y < 280))
    return (max(vals) if side == "control" else min(vals)), (min(vals) if side == "control" else max(vals))


# ---------------------------------------------------------------- ribbons

def contacts():
    pm = load("pair_mm")
    out = {}
    for c in pm["contacts"]:
        out[c["roland_no"]] = {"control": c["ctrl_pad_mm"], "synth": c["synth_pad_mm"],
                               "control_status": c["ctrl_pad_status"], "synth_status": c["synth_pad_status"]}
    return out


def ribbon_layout(rb, cts):
    """Conductor x positions at each end (ribbon centred on its pads; a spare conductor goes after the last pad)."""
    nos = list(range(rb["first"], rb["last"] + 1))
    npad = len(nos)
    res = {}
    for side in ("control", "synth"):
        xs = np.array([cts[n][side][0] for n in nos])
        xc = xs.mean()
        cond = xc + (np.arange(npad) - (npad - 1) / 2) * RIB_PITCH
        mism = cond - xs
        spare = rb["conductors"] - npad
        allc = np.r_[cond, cond[-1] + RIB_PITCH * np.arange(1, spare + 1)] if spare else cond
        res[side] = {"x_pad": xs, "x_cond": cond, "mismatch": mism,
                     "span": (float(allc.min() - RIB_PITCH), float(allc.max() + RIB_PITCH))}
    return res


def ribbons(K, g, polys, cts):
    sp, cp = polys[0], polys[1]
    rows = []
    for rb in RIBBONS:
        lay = ribbon_layout(rb, cts)
        x0 = min(lay["control"]["span"][0], lay["synth"]["span"][0])
        x1 = max(lay["control"]["span"][1], lay["synth"]["span"][1])
        ec, ec_min = edge_in_span(cp, x0, x1, "control")
        es, es_max = edge_in_span(sp, x0, x1, "synth")
        y_turn = max(ec, K - es)
        nos = range(rb["first"], rb["last"] + 1)
        yc = np.array([cts[n]["control"][1] for n in nos])
        ysf = fold_y([cts[n]["synth"][1] for n in nos], K)
        lmins = np.array([ribbon_min_length(a, b, y_turn, g) for a, b in zip(yc, ysf)])
        lmin = float(lmins.max())
        L = rb["length_mm"]
        l_low = L - 2 * (T + TAB_BELOW)      # tabs counted inside the nominal length
        l_high = L + LEN_TOL                  # tabs added beyond it, plus the length tolerance
        ru = u_radius(g)
        dx = np.array([cts[n]["synth"][0] - cts[n]["control"][0] for n in nos])
        free = lmin - math.pi * R_B
        tip = {k: y_turn + max(0.0, (l - lmin) / 2) + ru - ec for k, l in
               (("min_length", lmin), ("low", l_low), ("nominal", L), ("high", l_high))}
        rows.append({
            **{k: rb[k] for k in ("group", "first", "last", "mpn", "conductors", "length_mm")},
            **({"spare_conductor": rb["spare_conductor"]} if "spare_conductor" in rb else {}),
            "pads": len(yc),
            "ribbon_width_mm": (rb["conductors"] + 1) * RIB_PITCH,
            "x_span_fold_mm": [x0, x1],
            "row_y_control_mm": [float(yc.min()), float(yc.max())],
            "row_y_synth_roland_mm": [float(K - ysf.max()), float(K - ysf.min())],
            "row_y_synth_fold_mm": [float(ysf.min()), float(ysf.max())],
            "edge_control_y_mm": ec, "edge_control_y_min_mm": ec_min,
            "edge_synth_y_roland_mm": es, "edge_synth_y_roland_max_mm": es_max,
            "edge_synth_y_fold_mm": K - es,
            "y_turn_mm": y_turn,
            "d_control_mm": float(ec - yc.mean()), "d_synth_mm": float((K - es) - ysf.mean()),
            "row_offset_after_fold_mm": float((ysf - yc).mean()),
            "lateral_dx_mm": {"mean": float(dx.mean()), "min": float(dx.min()), "max": float(dx.max())},
            "skew_deg": math.degrees(math.atan2(abs(float(dx.mean())), free)),
            "pitch_mismatch_mm": {"control_max": float(np.abs(lay["control"]["mismatch"]).max()),
                                  "synth_max": float(np.abs(lay["synth"]["mismatch"]).max())},
            "length_min_mm": lmin,
            "length_spread_across_row_mm": float(lmins.max() - lmins.min()),
            "length_low_mm": l_low, "length_high_mm": l_high,
            "spare_mm": {"low": l_low - lmin, "nominal": L - lmin, "high": l_high - lmin},
            "fits": bool(l_low >= lmin),
            "bend_radius_mm": {"pads": R_B, "spine": ru, "min_estimate": list(R_BEND_EST),
                               "ok": bool(min(R_B, ru) >= max(R_BEND_EST))},
            "loop_tip_beyond_control_edge_mm": tip,
            "loop_class": "compact" if tip["high"] <= LOOP_OK_MM else "long loop",
            "path_yz_nominal_mm": ribbon_path(float(yc.mean()), float(ysf.mean()), y_turn, g, L),
            "conductor_x_mm": {"control": lay["control"]["x_cond"].tolist(), "synth": lay["synth"]["x_cond"].tolist()},
        })
    return rows


def ribbon_footprints(rows, K):
    """Ribbon footprint per board in its own roland_mm: x span x (pad row .. spine edge) + loop region beyond."""
    from shapely.geometry import box
    out = {"control": [], "synth": []}
    for r in rows:
        x0, x1 = r["x_span_fold_mm"]
        tip = r["edge_control_y_mm"] + r["loop_tip_beyond_control_edge_mm"]["high"]
        out["control"].append(box(x0, r["row_y_control_mm"][0] - R_B, x1, tip))
        # on the synth (its own frame): row .. edge .. and beyond the edge (loop) = up the page
        ys_row = r["row_y_synth_roland_mm"][1] + R_B
        out["synth"].append(box(x0, K - tip, x1, ys_row))
    return out


# ---------------------------------------------------------------- scan masks -> distance fields in roland_mm

class Field:
    """Distance (mm) to the nearest set pixel of a scan-px raster; sampled at roland_mm points."""

    def __init__(self, A, b, origin, shape):
        self.A, self.b = A, b
        self.Ai = np.linalg.inv(A)
        self.origin = np.asarray(origin, float)
        self.shape = shape
        self.scale = math.sqrt(abs(np.linalg.det(A)))

    def mm_to_px(self, xy):
        xy = np.atleast_2d(np.asarray(xy, float))
        return (xy - self.b) @ self.Ai.T - self.origin

    def poly_mask(self, polys, fill=True):
        m = np.zeros(self.shape, np.uint8)
        for poly in polys:
            for g in getattr(poly, "geoms", [poly]):
                pts = np.round(self.mm_to_px(np.asarray(g.exterior.coords))).astype(np.int32)
                cv2.fillPoly(m, [pts], 1)
        return m.astype(bool)

    def dist(self, setmask):
        return cv2.distanceTransform((~setmask).astype(np.uint8), cv2.DIST_L2, 5) * self.scale

    def sample(self, field, xy):
        q = self.mm_to_px(xy)
        ix, iy = np.round(q[:, 0]).astype(int), np.round(q[:, 1]).astype(int)
        ok = (ix >= 0) & (iy >= 0) & (ix < self.shape[1]) & (iy < self.shape[0])
        out = np.full(len(q), np.nan)
        out[ok] = field[iy[ok], ix[ok]]
        return out


def warp_affine():
    from sc.register import Warp
    w = Warp.load(P["warp"])
    p = np.array([[1000.0, 1500.0], [4000.0, 1500.0], [1000.0, 3000.0]])
    m = w.apply(p)
    A = np.c_[(m[1] - m[0]) / 3000.0, (m[2] - m[0]) / 1500.0]
    b = m[0] - A @ p[0]
    chk = w.apply(np.array([[2500.0, 2200.0]]))[0] - (A @ np.array([2500.0, 2200.0]) + b)
    assert np.abs(chk).max() < 1e-6, "Warp is not affine"
    return A, b


def part_boxes(placement, courtyards):
    from shapely.geometry import Polygon
    out = []
    for p in placement["parts"]:
        cy = courtyards.get(p["fpid"])
        if not cy:
            continue
        x0, y0, x1, y1 = cy["bbox_local_mm"]
        a = math.radians(p["kicad_rot"])
        ca, sa = math.cos(a), math.sin(a)
        pts = [(p["x"] + lx * ca + ly * sa, p["y"] - lx * sa + ly * ca) for lx, ly in
               ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        out.append((p["ref"], Polygon(pts)))
    return out


def drilled_holes(name):
    """All drilled holes of the scan on one board (Task 3a / C-0), roland_mm."""
    d = load(name + "_holes")
    return [h["xy_mm"] for h in d["holes"] if h.get("board", name) == name]


def other_wire_pads():
    """Synth wire pads that are not the six control ribbons (cables to the jack board, bender, SW board, keyboard)."""
    return [p["xy_mm"] for p in load("synth_wire_pads")["pads"] if p["family"] != "control"]


def board_fields(name, poly, holes, parts, ribbon_polys, A, b):
    z = np.load(P[name + "_mask"], allow_pickle=False)
    cu = z["copper"] | z["restored"]
    F = Field(A, b, z["origin"], cu.shape)
    inside = F.poly_mask([poly])
    from shapely.geometry import Point
    wires = other_wire_pads() if name == "synth" else []
    f = {
        "copper": F.dist(cu & inside),
        "jumper": F.dist(z["jumper"] & inside),
        "ink": F.dist(z["ink"] & inside),
        "parts": F.dist(F.poly_mask([pp for _, pp in parts])),
        "native": F.dist(F.poly_mask([Point(h["xy_mm"]).buffer(h.get("d_mm", 3.2) / 2) for h in holes])),
        "ribbon": F.dist(F.poly_mask(ribbon_polys)),
        "holes": F.dist(F.poly_mask([Point(xy).buffer(PAD_R) for xy in drilled_holes(name)])),
        "wires": (F.dist(F.poly_mask([Point(xy).buffer(PAD_R) for xy in wires])) if wires
                  else np.full(cu.shape, 1e3, np.float32)),
    }
    return F, f, cu & inside, inside


# ---------------------------------------------------------------- standoffs

CLASSES = ("free", "copper shift <= 2 mm", "pour cut-out", "cuts copper")   # rank 0..3; 0-1 allowed (R14)
POUR_MIN_MM2 = 30.0        # a copper area this large touched by the zone is a fill / wide area, not a trace


def cutout(F, cu, labels, areas, xy, r_mm=ZONE_R, margin_px=60):
    """Copper removed by a zone of radius r_mm at xy (roland_mm) and whether it splits a copper area locally.

    Local test (window = zone + ~7 mm): a copper area that stays in one piece inside the window after the cut also
    stays connected on the board; more pieces than before = the cut may break a connection ("cuts copper")."""
    q = F.mm_to_px(xy)[0]
    rz = r_mm / F.scale
    cx, cy = int(round(q[0])), int(round(q[1]))
    R = int(math.ceil(rz)) + margin_px
    h, w = cu.shape
    xa, xb, ya, yb = max(cx - R, 0), min(cx + R + 1, w), max(cy - R, 0), min(cy + R + 1, h)
    L = labels[ya:yb, xa:xb]
    yy, xx = np.mgrid[ya:yb, xa:xb]
    disc = (xx - q[0]) ** 2 + (yy - q[1]) ** 2 <= rz ** 2
    touch = [int(v) for v in np.unique(L[disc]) if v]
    removed = float((L[disc] > 0).sum()) * F.scale ** 2
    split, small = False, False
    for lab in touch:
        comp = (L == lab).astype(np.uint8)
        n0 = cv2.connectedComponents(comp, connectivity=8)[0] - 1
        n1 = cv2.connectedComponents(comp & (~disc).astype(np.uint8), connectivity=8)[0] - 1
        if n1 > n0 or n1 == 0:
            split = True
        if areas[lab] * F.scale ** 2 < POUR_MIN_MM2:
            small = True
    return {"removed_mm2": removed, "areas_mm2": sorted((float(areas[t]) * F.scale ** 2 for t in touch), reverse=True),
            "split": split, "narrow": small}


def board_class(cu_d, cut):
    if cu_d >= ZONE_R:
        return 0
    if cu_d >= ZONE_R - SHIFT_MAX:
        return 1
    if not cut["split"] and not cut["narrow"]:
        return 2
    return 3


def candidates(K, polys, fields, masks=None):
    import shapely
    sp, cp = polys[0], polys[1]
    xs = np.arange(55.0, 547.0 + 1e-9, GRID_MM)
    ys = np.arange(180.0, 262.0 + 1e-9, GRID_MM)
    X, Y = np.meshgrid(xs, ys)
    pc = np.c_[X.ravel(), Y.ravel()]
    ps = np.c_[pc[:, 0], K - pc[:, 1]]
    ok = shapely.contains_xy(cp, pc[:, 0], pc[:, 1]) & shapely.contains_xy(sp, ps[:, 0], ps[:, 1])
    pc, ps = pc[ok], ps[ok]
    ec = shapely.distance(shapely.points(pc), cp.exterior)
    es = shapely.distance(shapely.points(ps), sp.exterior)
    ok = (ec >= EDGE_MIN) & (es >= EDGE_MIN)
    pc, ps, ec, es = pc[ok], ps[ok], ec[ok], es[ok]
    (Fc, fc), (Fs, fs) = fields["control"][:2], fields["synth"][:2]
    rec = {"pc": pc, "ps": ps, "edge_c": ec, "edge_s": es}
    for k in ("copper", "jumper", "ink", "parts", "native", "ribbon", "holes", "wires"):
        rec[k + "_c"] = Fc.sample(fc[k], pc)
        rec[k + "_s"] = Fs.sample(fs[k], ps)
    hard = np.ones(len(pc), bool)
    for k, lim in (("parts", ZONE_R), ("jumper", ZONE_R), ("native", NATIVE_MIN - HOLE_D / 2),
                   ("ribbon", ZONE_R + RIBBON_KEEP), ("holes", ZONE_R), ("wires", ZONE_R + WIRE_KEEP)):
        for s in ("_c", "_s"):
            hard &= np.nan_to_num(rec[k + s], nan=0.0) >= lim
    rec = {k: v[hard] for k, v in rec.items()}
    rec["cu_min"] = np.minimum(rec["copper_c"], rec["copper_s"])
    # copper class of each candidate on each board
    lab = {}
    for side in ("control", "synth"):
        cu = fields[side][2]
        n, L, st, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
        lab[side] = (fields[side][0], cu, L, st[:, cv2.CC_STAT_AREA])
    cls, cuts = [], []
    for j in range(len(rec["pc"])):
        cj = {}
        rank = 0
        for side, xy, key in (("control", rec["pc"][j], "copper_c"), ("synth", rec["ps"][j], "copper_s")):
            F, cu, L, ar = lab[side]
            c = cutout(F, cu, L, ar, xy) if rec[key][j] < ZONE_R - SHIFT_MAX else None
            cj[side] = c
            rank = max(rank, board_class(rec[key][j], c or {"split": False, "narrow": False}))
        cls.append(rank)
        cuts.append(cj)
    rec["rank"] = np.array(cls)
    rec["cuts"] = cuts
    rec["removed"] = np.array([sum(c["removed_mm2"] for c in cj.values() if c) for cj in cuts])
    return rec


def _hull_area(pts):
    from shapely.geometry import MultiPoint
    return MultiPoint([tuple(p) for p in pts]).convex_hull.area


def _col(x, columns):
    return min(abs(x - c) for c in columns)


def _min_width(pts):
    from shapely.geometry import MultiPoint
    r = MultiPoint([tuple(p) for p in pts]).minimum_rotated_rectangle
    if r.geom_type != "Polygon":
        return 0.0
    c = np.asarray(r.exterior.coords)[:4]
    return float(min(np.hypot(*(c[1] - c[0])), np.hypot(*(c[2] - c[1]))))


SUPPORT_MIN_WIDTH = 30.0   # the standoffs must not stand on one line (the stack would rock about it)
Y_HALF = 228.0             # control y splitting the overlap into the far half and the spine half


def shift_needed(rec, j):
    return max(0.0, ZONE_R - float(rec["cu_min"][j]))


def choose_standoffs(rec, x_range, columns, n=N_STANDOFFS, per_half=4, nms=4.0):
    """One standoff per quarter of the overlap length.  In each quarter and each half (far / spine) the candidates
    are ranked by the copper move they need (0 = free), then copper class, removed copper, closeness to a native
    hole column.  The combination: support polygon at least SUPPORT_MIN_WIDTH wide, then the fewest positions
    beyond the rule (questions), then support area / 1000 - 5 x (copper move beyond 2 mm) - distance to native
    columns / 40 (mm)."""
    xa, xb = x_range
    edges = np.linspace(xa, xb, n + 1)
    picks = []
    for i in range(n):
        keep = []
        for ya, yb in ((-1e9, Y_HALF), (Y_HALF, 1e9)):
            m = ((rec["pc"][:, 0] >= edges[i]) & (rec["pc"][:, 0] < edges[i + 1]) & (rec["pc"][:, 1] >= ya)
                 & (rec["pc"][:, 1] < yb))
            idx = np.where(m)[0]
            key = [(round(shift_needed(rec, j), 2), int(rec["rank"][j]), round(float(rec["removed"][j]), 1),
                    round(_col(rec["pc"][j, 0], columns), 1), float(rec["pc"][j, 0]), float(rec["pc"][j, 1]))
                   for j in idx]
            order = [idx[k] for k in sorted(range(len(idx)), key=lambda k: key[k])]
            got = []
            for j in order:
                if all(np.hypot(*(rec["pc"][j] - rec["pc"][k])) >= nms for k in got):
                    got.append(j)
                if len(got) >= per_half:
                    break
            keep += got
        picks.append(keep)
    best, best_val = None, None
    for combo in itertools.product(*picks):
        c = list(combo)
        pts = rec["pc"][c]
        wide = _min_width(pts) >= SUPPORT_MIN_WIDTH
        beyond = sum(max(0.0, ZONE_R - float(rec[k][j]) - SHIFT_MAX) for j in c for k in ("copper_c", "copper_s"))
        quest = int((rec["rank"][c] >= 2).sum())
        val = (int(wide), -quest, _hull_area(pts) / 1000.0 - 5.0 * beyond
               - sum(_col(rec["pc"][j, 0], columns) for j in c) / 40.0)
        if best_val is None or val > best_val:
            best, best_val = c, val
    return best, edges, picks


def native_columns(so, co):
    cols = []
    for h in so["mounting_holes"]:
        for c in co["mounting_holes"]:
            if abs(h["xy_mm"][0] - c["xy_mm"][0]) < 0.5:
                cols.append(round((h["xy_mm"][0] + c["xy_mm"][0]) / 2, 3))
    return sorted(cols)


def standoff_rows(K, sel, rec, polys, parts, so, co):
    from shapely.geometry import Point
    rows = []
    for i, j in enumerate(sel):
        pc, ps = rec["pc"][j], rec["ps"][j]
        near = {}
        for side, pts, pl in (("control", pc, parts["control"]), ("synth", ps, parts["synth"])):
            d = sorted((Point(pts).distance(pp), ref) for ref, pp in pl)[:3]
            near[side] = [{"ref": r, "dist_mm": dd} for dd, r in d]
        nh_c = min((math.hypot(*(np.array(h["xy_mm"]) - pc)), h["id"]) for h in co["mounting_holes"])
        nh_s = min((math.hypot(*(np.array(h["xy_mm"]) - ps)), h["id"]) for h in so["mounting_holes"])
        cu_c, cu_s = float(rec["copper_c"][j]), float(rec["copper_s"][j])
        status = CLASSES[int(rec["rank"][j])]
        cuts = {k: (None if v is None else {"removed_mm2": v["removed_mm2"], "areas_touched_mm2": v["areas_mm2"][:3],
                                            "splits_copper_locally": v["split"]})
                for k, v in rec["cuts"][j].items()}
        rows.append({
            "id": "SO%d" % (i + 1),
            "control_xy_mm": [float(pc[0]), float(pc[1])],
            "synth_xy_mm": [float(ps[0]), float(ps[1])],
            "fold_xy_mm": [float(pc[0]), float(pc[1])],
            "match_mm": float(np.hypot(pc[0] - ps[0], pc[1] - fold_y(ps[1], K))),
            "drill_mm": HOLE_D, "zone_r_mm": ZONE_R,
            "copper_clearance_mm": {"control": cu_c, "synth": cu_s},
            "copper_shift_needed_mm": {"control": max(0.0, ZONE_R - cu_c), "synth": max(0.0, ZONE_R - cu_s)},
            "status": status,
            "allowed_without_question": bool(rec["rank"][j] <= 1),
            "copper_move_needed_mm": shift_needed(rec, j),
            "pour_cutout": cuts,
            "edge_dist_mm": {"control": float(rec["edge_c"][j]), "synth": float(rec["edge_s"][j])},
            "part_courtyard_dist_mm": {"control": float(rec["parts_c"][j]), "synth": float(rec["parts_s"][j])},
            "jumper_dist_mm": {"control": float(rec["jumper_c"][j]), "synth": float(rec["jumper_s"][j])},
            "ink_dist_mm": {"control": float(rec["ink_c"][j]), "synth": float(rec["ink_s"][j])},
            "ribbon_dist_mm": {"control": float(rec["ribbon_c"][j]), "synth": float(rec["ribbon_s"][j])},
            "drilled_hole_pad_dist_mm": {"control": float(rec["holes_c"][j]), "synth": float(rec["holes_s"][j])},
            "other_wire_pad_dist_mm": {"synth": float(rec["wires_s"][j])},
            "nearest_native_hole": {"control": {"id": nh_c[1], "dist_mm": nh_c[0]},
                                    "synth": {"id": nh_s[1], "dist_mm": nh_s[0]}},
            "nearest_parts": near,
        })
    return rows


# ---------------------------------------------------------------- collisions in the stack

CONTROL_PROTRUSION = (  # no CAD heights for control orig; estimates (untrimmed leads / lugs), see report
    ("Potentiometer_Bourns_PTA3043", 4.0), ("Potentiometer_Bourns_PTL30", 4.0), ("PTV09A", 4.0),
    ("SW_Rotary_Grayhill", 4.5), ("SW_Slide_CK", 4.0),
)
CONTROL_PROTRUSION_DEFAULT = 2.5


def protrusions(K):
    h = load("heights_orig")
    by_ref = {}
    for g in h["groups"]:
        for r in g["refs"]:
            by_ref[r] = g.get("lead_protrusion_below_board_mm")
    pins = {"control": [], "synth": []}
    for p in load("synth_placement")["parts"]:
        v = by_ref.get(p["ref"])
        src = "heights-orig (CAD, untrimmed)" if v is not None else "default"
        v = v if v is not None else CONTROL_PROTRUSION_DEFAULT
        for q in p.get("pins", []):
            pins["synth"].append((p["ref"], q["x"], float(fold_y(q["y"], K)), v, src))
    for p in load("control_placement")["parts"]:
        v = next((val for key, val in CONTROL_PROTRUSION if key in p["fpid"]), CONTROL_PROTRUSION_DEFAULT)
        for q in p.get("pins", []):
            pins["control"].append((p["ref"], q["x"], q["y"], v, "estimate"))
    for n, c in contacts().items():
        pins["control"].append(("P%d" % n, c["control"][0], c["control"][1], TAB_PROTRUSION, "ribbon tab"))
        pins["synth"].append(("P%d" % n, c["synth"][0], float(fold_y(c["synth"][1], K)), TAB_PROTRUSION, "ribbon tab"))
    return pins


def collisions(K, g):
    pins = protrusions(K)
    s = np.array([[x, y, v] for _, x, y, v, _ in pins["synth"]])
    c = np.array([[x, y, v] for _, x, y, v, _ in pins["control"]])
    d = np.hypot(s[:, None, 0] - c[None, :, 0], s[:, None, 1] - c[None, :, 1])
    close = np.argwhere(d < 2 * PIN_R)
    worst = None
    for i, j in close:
        tot = s[i, 2] + c[j, 2]
        if worst is None or tot > worst[0]:
            worst = (tot, pins["synth"][i][0], pins["control"][j][0], float(d[i, j]))
    smax = max(pins["synth"], key=lambda r: r[3])
    cmax = max(pins["control"], key=lambda r: r[3])
    need_single = max(smax[3], cmax[3]) + CLEAR_G
    need_pair = (worst[0] + CLEAR_G) if worst else 0.0
    return {
        "pins": {"control": len(c), "synth": len(s)},
        "max_protrusion_mm": {"synth": {"ref": smax[0], "mm": smax[3], "source": smax[4]},
                              "control": {"ref": cmax[0], "mm": cmax[3], "source": cmax[4]}},
        "overlapping_pin_pairs": int(len(close)),
        "worst_overlapping_pair": {"synth": worst[1], "control": worst[2], "dist_mm": worst[3],
                                   "sum_mm": worst[0]} if worst else None,
        "g_needed_mm": max(need_single, need_pair),
        "g_needed_if_all_overlap_mm": smax[3] + cmax[3] + CLEAR_G,
        "g_mm": g,
        "ok": bool(g >= max(need_single, need_pair)),
        "outer_sides": "components on both outer sides point away from each other: no part-to-part collision",
    }


def choose_g(K, polys, cts):
    """Smallest standard standoff length that clears all leads even if they all overlapped, and with which every
    2-inch ribbon still fits at its shortest (tabs inside the nominal length)."""
    col = collisions(K, 0.0)
    rows = []
    for g in G_STD:
        rr = ribbons(K, g, polys, cts)
        rows.append({"g_mm": g, "leads_ok": g >= col["g_needed_if_all_overlap_mm"],
                     "all_ribbons_fit_low": all(r["fits"] for r in rr),
                     "loop_tip_high_mm": {r["group"]: r["loop_tip_beyond_control_edge_mm"]["high"] for r in rr},
                     "spare_low_mm": {r["group"]: r["spare_mm"]["low"] for r in rr}})
    ok = [r["g_mm"] for r in rows if r["leads_ok"] and r["all_ribbons_fit_low"]]
    return (min(ok) if ok else None), rows


def choose_K(polys, cts):
    """K = mean over the six groups of (control spine edge + synth spine edge): the two spine edges flush."""
    sp, cp = polys[0], polys[1]
    per = []
    for rb in RIBBONS:
        lay = ribbon_layout(rb, cts)
        x0 = min(lay["control"]["span"][0], lay["synth"]["span"][0])
        x1 = max(lay["control"]["span"][1], lay["synth"]["span"][1])
        ec, _ = edge_in_span(cp, x0, x1, "control")
        es, _ = edge_in_span(sp, x0, x1, "synth")
        per.append({"group": rb["group"], "edge_control": ec, "edge_synth": es, "K_flush": ec + es})
    K = round(float(np.mean([p["K_flush"] for p in per])) * 20) / 20     # 0.05 mm
    return K, per


def outline_overlap(K, polys):
    from shapely.affinity import affine_transform
    sp, cp = polys[0], polys[1]
    sf = affine_transform(sp, [1, 0, 0, -1, 0, K])
    inter = sf.intersection(cp)
    return {"synth_area_mm2": sf.area, "control_area_mm2": cp.area, "intersection_mm2": inter.area,
            "share": {"synth": inter.area / sf.area, "control": inter.area / cp.area},
            "intersection_bbox_mm": list(inter.bounds),
            "synth_only_mm2": sf.difference(cp).area, "control_only_mm2": cp.difference(sf).area,
            "_inter": inter, "_sf": sf}


def ribbon_side_clearance(rows, K, polys):
    """Distance in x from each ribbon to board material beyond the spine (control S1 tongue etc.)."""
    from shapely.affinity import affine_transform
    from shapely.geometry import box
    sp, cp = polys[0], polys[1]
    sf = affine_transform(sp, [1, 0, 0, -1, 0, K])
    out = []
    for r in rows:
        x0, x1 = r["x_span_fold_mm"]
        y0 = r["y_turn_mm"] + 0.05
        y1 = r["edge_control_y_mm"] + r["loop_tip_beyond_control_edge_mm"]["high"]
        rib = box(x0, y0, x1, y1)
        beyond = box(0, y0, 700, y1)
        d = []
        for name, poly in (("control", cp), ("synth", sf)):
            mat = poly.intersection(beyond)
            if mat.is_empty:
                continue
            d.append((rib.distance(mat), name, rib.intersects(mat)))
        m = min(d) if d else (None, None, False)
        out.append({"group": r["group"], "nearest_board_beyond_spine": m[1],
                    "gap_mm": m[0], "intersects": bool(m[2])})
    return out


def parts_under_legs(rows, K, parts):
    """Parts whose courtyard lies under a ribbon leg (outer faces, between the pad row and the spine edge)."""
    from shapely.geometry import box
    out = []
    for r in rows:
        x0, x1 = r["x_span_fold_mm"]
        cbox = box(x0, r["row_y_control_mm"][0], x1, r["edge_control_y_mm"])
        sbox = box(x0, r["edge_synth_y_roland_mm"], x1, r["row_y_synth_roland_mm"][1])
        out.append({"group": r["group"],
                    "control": sorted(ref for ref, pp in parts["control"] if pp.intersects(cbox)),
                    "synth": sorted(ref for ref, pp in parts["synth"] if pp.intersects(sbox))})
    return out


# ---------------------------------------------------------------- run

def solve():
    polys = polygons()
    sp, cp, so, co = polys
    cts = contacts()
    K, per = choose_K(polys, cts)
    g, g_table = choose_g(K, polys, cts)
    assert g == G, f"choose_g gives {g}, module constant G = {G}"
    rows = ribbons(K, g, polys, cts)
    cy = load("courtyards")
    parts = {"control": part_boxes(load("control_placement"), cy), "synth": part_boxes(load("synth_placement"), cy)}
    rfp = ribbon_footprints(rows, K)
    A, b = warp_affine()
    fields = {"control": board_fields("control", cp, co["mounting_holes"], parts["control"], rfp["control"], A, b),
              "synth": board_fields("synth", sp, so["mounting_holes"], parts["synth"], rfp["synth"], A, b)}
    rec = candidates(K, polys, fields)
    ov = outline_overlap(K, polys)
    ix0, _, ix1, _ = ov["_inter"].bounds
    cols = native_columns(so, co)
    sel, windows, picks = choose_standoffs(rec, (ix0, ix1), cols)
    st = standoff_rows(K, sel, rec, polys, parts, so, co)
    ok_idx = [j for j in range(len(rec["pc"])) if rec["rank"][j] <= 1]
    allowed_only = {"count_positions": len(ok_idx),
                    "x_mm_range": [float(rec["pc"][ok_idx, 0].min()), float(rec["pc"][ok_idx, 0].max())] if ok_idx
                    else None,
                    "y_mm_range": [float(rec["pc"][ok_idx, 1].min()), float(rec["pc"][ok_idx, 1].max())] if ok_idx
                    else None,
                    "quarters_with_allowed": sorted({int(np.searchsorted(windows, rec["pc"][j, 0]))
                                                     for j in ok_idx}),
                    "note": "positions allowed by the rule alone (free or copper move <= 2 mm on both boards)"}
    alts = []
    for i, pk in enumerate(picks):
        rows_i = standoff_rows(K, pk, rec, polys, parts, so, co)
        for r in rows_i:
            r["id"] = "Q%d-%s" % (i + 1, r["id"][2:])
        alts.append({"quarter": i + 1, "x_mm": [float(windows[i]), float(windows[i + 1])],
                     "best_class": CLASSES[int(min(rec["rank"][pk]))] if pk else None,
                     "allowed_in_quarter": int(((rec["pc"][:, 0] >= windows[i]) & (rec["pc"][:, 0] < windows[i + 1])
                                                & (rec["rank"] <= 1)).sum()),
                     "top": [{k: r[k] for k in ("id", "control_xy_mm", "synth_xy_mm", "status", "copper_clearance_mm",
                                                "copper_move_needed_mm",
                                                "pour_cutout", "part_courtyard_dist_mm")} for r in rows_i]})
    col = collisions(K, g)
    side = ribbon_side_clearance(rows, K, polys)
    legs = parts_under_legs(rows, K, parts)
    return {"K": K, "per": per, "g": g, "g_table": g_table, "rows": rows, "standoffs": st, "rec": rec,
            "windows": windows, "columns": cols, "alternatives": alts, "allowed_only": allowed_only, "collisions": col, "side": side, "legs": legs, "overlap": ov,
            "polys": polys, "fields": fields, "parts": parts, "rfp": rfp, "cts": cts}


def inputs_block():
    return {k: {"path": rel(p), "sha256": sha256(p)} for k, p in P.items()}


def fold_json(s):
    K, g = s["K"], s["g"]
    ov = s["overlap"]
    return _r({
        "frame": "fold_mm", "task": "S-2b",
        "frame_definition": "fold_mm = control roland_mm (page 8, lower direct copy) seen from the control component "
                            "side; synth (x, y_s) -> (x, K - y_s); z: synth copper face 0, synth component face -T, "
                            "control copper face g, control component face g + T.",
        "inputs": inputs_block(),
        "fold": {
            "K_mm": K, "flat_fold_line_y_mm": K / 2, "axis": "parallel to x (long side of both boards)",
            "direction": "book: synth turned 180 deg about the x axis under the control board; copper sides face "
                         "each other; component sides outwards (control up, synth down); the spine is the control "
                         "lower edge + synth upper edge (the facing edges of page 8)",
            "K_rule": "two spine edges flush: K = mean over the six ribbon groups of (control edge + synth edge) "
                      "in the ribbon span, rounded to 0.05 mm (estimated edges, R12)",
            "K_per_group": s["per"],
            "g_mm": g, "board_t_mm": T,
            "g_rule": "smallest standard M3 standoff length with: leads clear even if all overlapped (+1 mm), and "
                      "every 2-inch ribbon fits at its shortest reading of the length",
            "g_table": s["g_table"],
            "stack_height_mm": {"boards_and_gap": g + 2 * T, "with_screw_heads": g + 2 * T + 2 * 1.65},
            "native_hole_columns_after_fold": [
                {"synth": h["id"], "control": c["id"], "dx_mm": h["xy_mm"][0] - c["xy_mm"][0],
                 "dy_mm": (K - h["xy_mm"][1]) - c["xy_mm"][1]}
                for h in load("synth_outline")["mounting_holes"] for c in load("control_outline")["mounting_holes"]
                if abs(h["xy_mm"][0] - c["xy_mm"][0]) < 0.5],
        },
        "ribbon_model": {
            "soldered": "component side of both boards (the black cable rectangle of page 8 is drawn on the "
                        "component-side view of both boards, between the two pad rows, i.e. the cable leaves each "
                        "row towards the facing edge); tabs through the pad holes, solder on the copper side",
            "path": "pad -> bend r_b -> leg on the component side -> half turn R_u = (g + 2T)/2 + r_b round the "
                    "spine -> leg on the synth component side -> bend r_b -> pad",
            "r_b_mm": R_B, "ribbon_t_mm": RIB_T, "pitch_mm": RIB_PITCH,
            "length_low": "nominal - 2 x (T + 1.0): solder tabs counted inside the nominal length",
            "length_high": "nominal + 6.35: tabs added beyond the nominal length (DigiKey FFC assembly note) + "
                           "length tolerance +0.25 in / -0",
            "loop_tip": "outermost point of the loop beyond the control spine edge, mm",
            "loop_ok_mm": LOOP_OK_MM,
        },
        "ribbons": s["rows"],
        "ribbon_vs_boards_beyond_spine": s["side"],
        "parts_under_ribbon_legs": s["legs"],
        "collisions": s["collisions"],
        "outline_overlap": {k: v for k, v in ov.items() if not k.startswith("_")},
        "status_note": "outlines, edges and hole diameters are estimates (R12); drop-in into an original SH-101 not "
                       "checked; synth pad centres: 13 of 51 seen on the scan, 38 estimated from ticks (C-0)",
    })


def standoffs_json(s):
    return _r({
        "frame": "fold_mm (= control roland_mm); synth_xy_mm in synth roland_mm", "task": "S-2b",
        "inputs": inputs_block(),
        "K_mm": s["K"], "g_mm": s["g"],
        "rule": {
            "construction": "synth hole = (x, K - y) of the control hole: the pair coincides by construction "
                            "(0.000 mm)",
            "zone_r_mm": ZONE_R, "drill_mm": HOLE_D,
            "copper": "distance from the hole centre to copper (Task 7 / 7c masks, copper | restored; control "
                      "includes 49 faint islands - conservative) >= zone_r: free; >= zone_r - 2: copper moved "
                      "<= 2 mm (allowed by R14); less: question to the user (not used)",
            "parts": "courtyard (F.CrtYd + pads of the placed footprint) outside zone_r on both boards",
            "jumpers": "wire jumpers of the scan (component side) outside zone_r",
            "drilled_holes": "every drilled hole of the scan (with a %.1f mm pad) outside zone_r on both boards" % PAD_R,
            "other_wire_pads": "synth wire-pad rows to the jack board, bender, SW board, keyboard: zone_r + %.1f mm"
                               % WIRE_KEEP,
            "edge_min_mm": EDGE_MIN, "native_min_mm": NATIVE_MIN,
            "ribbon_keep_mm": RIBBON_KEEP,
            "spread": "one per quarter of the overlap length; best combination of: all free, copper clearance, "
                      "area of the support polygon, closeness to native hole columns",
            "grid_mm": GRID_MM,
        },
        "hardware": STANDOFF_HW,
        "native_hole_columns_x_mm": s["columns"],
        "quarter_windows_x_mm": list(s["windows"]),
        "candidates_passing_non_copper_rules": int(len(s["rec"]["pc"])),
        "candidates_by_class": {c: int((s["rec"]["rank"] == i).sum()) for i, c in enumerate(CLASSES)},
        "classes": {"free": "no copper within zone_r on both boards",
                    "copper shift <= 2 mm": "copper within zone_r but >= zone_r - 2 mm away: allowed (R14)",
                    "pour cut-out": "the zone takes a round cut-out from a wide copper area (>= %g mm2) without "
                                    "splitting it locally: question to the user" % POUR_MIN_MM2,
                    "cuts copper": "the cut would split copper / remove a trace: not used"},
        "support_polygon_area_mm2": _hull_area([r["control_xy_mm"] for r in s["standoffs"]]),
        "support_polygon_min_width_mm": _min_width([r["control_xy_mm"] for r in s["standoffs"]]),
        "support_min_width_rule_mm": SUPPORT_MIN_WIDTH,
        "allowed_only_set": s["allowed_only"],
        "standoffs": s["standoffs"],
        "alternatives_per_quarter": s["alternatives"],
    })


# ---------------------------------------------------------------- picture

def overlay(s, path=OUT_PNG):
    K, g = s["K"], s["g"]
    Fc, fc, cu_c, _ = s["fields"]["control"]
    Fs, fs, cu_s, _ = s["fields"]["synth"]
    S = 4.0
    X0, Y0, X1, Y1 = 50.0, 160.0, 552.0, 305.0
    W, H = int((X1 - X0) * S), int((Y1 - Y0) * S)
    xs = X0 + (np.arange(W) + 0.5) / S
    ys = Y0 + (np.arange(H) + 0.5) / S
    XX, YY = np.meshgrid(xs, ys)

    def sample_mask(F, m, x, y):
        q = F.mm_to_px(np.c_[x.ravel(), y.ravel()]).astype(np.float32)
        return cv2.remap(m.astype(np.uint8) * 255, q[:, 0].reshape(x.shape), q[:, 1].reshape(x.shape),
                         cv2.INTER_NEAREST, borderValue=0) > 0

    def to_px(x, y):
        return int(round((x - X0) * S)), int(round((y - Y0) * S))

    top = np.full((H, W, 3), 255, np.uint8)
    mc = sample_mask(Fc, cu_c, XX, YY)
    ms = sample_mask(Fs, cu_s, XX, K - YY)
    top[mc] = (235, 170, 120)
    top[ms] = (120, 170, 235)
    top[mc & ms] = (150, 110, 150)

    def poly(img, pg, col, t, fy=False, tf=to_px):
        for gg in getattr(pg, "geoms", [pg]):
            pts = np.array([tf(x, (K - y) if fy else y) for x, y in gg.exterior.coords], np.int32)
            cv2.polylines(img, [pts], True, col, t, cv2.LINE_AA)

    sp, cp = s["polys"][0], s["polys"][1]
    poly(top, cp, (200, 90, 20), 2)
    poly(top, sp, (20, 110, 230), 2, fy=True)
    for r in s["rows"]:
        x0, x1 = r["x_span_fold_mm"]
        ytip = r["edge_control_y_mm"] + r["loop_tip_beyond_control_edge_mm"]["high"]
        ynom = r["edge_control_y_mm"] + r["loop_tip_beyond_control_edge_mm"]["nominal"]
        col = (60, 160, 60) if r["loop_class"] == "compact" else (40, 40, 220)
        cv2.rectangle(top, to_px(x0, r["row_y_control_mm"][0]), to_px(x1, ytip), col, 2)
        cv2.line(top, to_px(x0, ynom), to_px(x1, ynom), col, 1)
        cv2.putText(top, "%s %s %.0f" % (r["group"], r["mpn"][6:], r["length_mm"]), to_px(x0, ytip + 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 1, cv2.LINE_AA)
    for h in s["polys"][3]["mounting_holes"]:
        cv2.circle(top, to_px(*h["xy_mm"]), int(1.6 * S), (200, 90, 20), 1, cv2.LINE_AA)
    for h in s["polys"][2]["mounting_holes"]:
        cv2.circle(top, to_px(h["xy_mm"][0], K - h["xy_mm"][1]), int(1.6 * S), (20, 110, 230), 1, cv2.LINE_AA)
    for st in s["standoffs"]:
        x, y = st["control_xy_mm"]
        cv2.circle(top, to_px(x, y), int(ZONE_R * S), (0, 150, 0), 2, cv2.LINE_AA)
        cv2.circle(top, to_px(x, y), int(HOLE_D / 2 * S), (0, 0, 0), -1, cv2.LINE_AA)
        cv2.putText(top, st["id"], to_px(x + 4.5, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 110, 0), 2, cv2.LINE_AA)
    for xw in s["windows"]:
        cv2.line(top, to_px(xw, Y0), to_px(xw, Y0 + 6), (90, 90, 90), 1)
    cv2.putText(top, "S-2b fold_mm: control (blue) + synth folded (orange), K=%.2f g=%.0f; "
                     "ribbons: rectangle = row .. loop tip (longest reading), thin line = nominal tip; "
                     "green rings = standoff zones r 3.8" % (K, g), (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (0, 0, 0), 1, cv2.LINE_AA)

    # side profiles of the six ribbons (y-z), one common scale so that the longest loop fits a panel
    pw = W // 6
    ext = max(r["edge_control_y_mm"] + r["loop_tip_beyond_control_edge_mm"]["high"] - r["row_y_control_mm"][0] + 12
              for r in s["rows"])
    Z = (pw - 16) / ext
    ph = int((g + 2 * T + 2 * R_B + 2 * u_radius(g)) * Z) + 150
    prof = np.full((ph, W, 3), 255, np.uint8)
    for i, r in enumerate(s["rows"]):
        ox = i * pw
        y_ref = r["row_y_control_mm"][0] - 10

        def tp(y, z, ox=ox, y_ref=y_ref):
            return int(ox + 8 + (y - y_ref) * Z), int(ph - 50 - (z + T + R_B + 2) * Z)
        ec, esf = r["edge_control_y_mm"], r["edge_synth_y_fold_mm"]
        cv2.rectangle(prof, tp(y_ref, g), tp(ec, g + T), (200, 90, 20), -1)
        cv2.rectangle(prof, tp(y_ref, -T), tp(esf, 0), (20, 110, 230), -1)
        yc = float(np.mean(r["row_y_control_mm"]))
        ysf = float(np.mean(r["row_y_synth_fold_mm"]))
        for L, col, t in ((r["length_min_mm"], (150, 150, 150), 1), (r["length_mm"], (0, 0, 0), 2),
                          (r["length_high_mm"], (40, 40, 220), 1)):
            pts = np.array([tp(y, z) for y, z in ribbon_path(yc, ysf, r["y_turn_mm"], g, L)], np.int32)
            cv2.polylines(prof, [pts], False, col, t, cv2.LINE_AA)
        for k, txt in enumerate(("%s  %s %.1f mm" % (r["group"], r["mpn"], r["length_mm"]),
                                 "min %.1f  spare %.1f..%.1f mm" % (r["length_min_mm"], r["spare_mm"]["low"],
                                                                    r["spare_mm"]["high"]),
                                 "loop tip %.1f..%.1f mm beyond edge" % (
                                     r["loop_tip_beyond_control_edge_mm"]["low"],
                                     r["loop_tip_beyond_control_edge_mm"]["high"]))):
            cv2.putText(prof, txt, (ox + 6, 20 + 18 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
        cv2.line(prof, (ox, 0), (ox, ph), (180, 180, 180), 1)
    cv2.putText(prof, "side views (y-z, %.1f px/mm): control (blue) over synth (orange), g = %.0f mm; grey = shortest "
                      "path, black = nominal length, red = longest reading" % (Z, g), (8, ph - 12),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)

    # zoom windows of the standoffs: control | synth (own frames), 20 px/mm, 24 x 24 mm
    Zs, half = 20, 12.0
    tiles = []
    for st in s["standoffs"]:
        pair = []
        for F, cu, inkf, xy, col in ((Fc, cu_c, fc["ink"], st["control_xy_mm"], (235, 170, 120)),
                                     (Fs, cu_s, fs["ink"], st["synth_xy_mm"], (120, 170, 235))):
            n = int(2 * half * Zs)
            gx = xy[0] - half + (np.arange(n) + 0.5) / Zs
            gy = xy[1] - half + (np.arange(n) + 0.5) / Zs
            GX, GY = np.meshgrid(gx, gy)
            t = np.full((n, n, 3), 255, np.uint8)
            t[sample_mask(F, cu, GX, GY)] = col
            t[sample_mask(F, inkf < 0.06, GX, GY)] = (60, 60, 60)
            c0 = (n // 2, n // 2)
            cv2.circle(t, c0, int(ZONE_R * Zs), (0, 150, 0), 2, cv2.LINE_AA)
            cv2.circle(t, c0, int(HOLE_D / 2 * Zs), (0, 0, 0), 2, cv2.LINE_AA)
            cv2.rectangle(t, (0, 0), (n - 1, n - 1), (120, 120, 120), 1)
            pair.append(t)
        tile = np.hstack(pair)
        lab = "%s control (%.1f, %.1f) cu %.2f | synth (%.1f, %.1f) cu %.2f" % (
            st["id"], *st["control_xy_mm"], st["copper_clearance_mm"]["control"], *st["synth_xy_mm"],
            st["copper_clearance_mm"]["synth"])
        cv2.putText(tile, lab, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        tiles.append(tile)
    row = np.hstack(tiles)
    if row.shape[1] < W:
        row = np.hstack([row, np.full((row.shape[0], W - row.shape[1], 3), 255, np.uint8)])
    else:
        row = cv2.resize(row, (W, int(row.shape[0] * W / row.shape[1])))
    img = np.vstack([top, prof, row])
    cv2.imwrite(str(path), img)
    return img.shape


def build(write=True, image=True):
    s = solve()
    fj, sj = fold_json(s), standoffs_json(s)
    if write:
        OUT_FOLD.write_text(json.dumps(fj, indent=1, ensure_ascii=False) + "\n")
        OUT_STANDOFFS.write_text(json.dumps(sj, indent=1, ensure_ascii=False) + "\n")
    if image:
        overlay(s)
    return s, fj, sj


if __name__ == "__main__":
    s, fj, sj = build()
    print("K", fj["fold"]["K_mm"], "g", fj["fold"]["g_mm"])
    for r in fj["ribbons"]:
        print(r["group"], r["mpn"], "min %.1f low %.1f spare %s tip %s fits %s %s" % (
            r["length_min_mm"], r["length_low_mm"], r["spare_mm"], r["loop_tip_beyond_control_edge_mm"],
            r["fits"], r["loop_class"]))
    for st in sj["standoffs"]:
        print(st["id"], st["control_xy_mm"], st["synth_xy_mm"], st["copper_clearance_mm"], st["status"],
              st["part_courtyard_dist_mm"], st["edge_dist_mm"])
    print(json.dumps(fj["collisions"], indent=0))
    print(fj["ribbon_vs_boards_beyond_spine"])
    print(fj["parts_under_ribbon_legs"])
