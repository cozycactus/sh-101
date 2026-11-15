"""Centre-line -> smoothing spline -> G1 chain of biarcs, in Roland mm (pilot 1 smooth.py, curve half).

Everything here is in mm ("frame": "roland_mm").  The pilot worked in scan px; every px constant is carried over
through MM_PX, so the same chain gives the same curve (a smoothing spline and a biarc fit are scale-equivariant
when s and the tolerances scale with it).

fit_chain(points_mm, anchors_mm, width_mm, tol_mm) -> [Piece]
  points    centre-line samples from one end to the other (skeleton chain).
  anchors   two ends; each a point (x, y) (a plain node: no trim) or {"xy", "kind": "pad"|"pour"|"node", "r", "reach"}:
            r      samples within arc length r of that end are dropped (inside the pad / junction disc);
            reach  how far off the anchor a straight run along the tangent may end (inside its copper); default 0.6 r.
  smooth    cubic smoothing spline of x(s), y(s), s-factor N * sigma^2 (sigma = SIGMA_PX scan px), lowered until the
            systematic residual is <= BIAS_MM (smooth_spline).
  ends      the curve is cut where the anchor lies ahead within CUT_DEG of the tangent (so the end never turns back),
            then joined to the anchor by one tangent arc (R >= width, turn <= CONNECT_MAX_DEG), or a straight run
            along the tangent ending within reach of the anchor, or (last resort, a counted kink) a straight piece.
            A "pour" end runs on straight POUR_EXT_MM into the pour.
  biarcs    split in parameter until the two-sided distance curve <-> biarc <= tol_mm; tangents at the splits come
            from the curve, so the chain is G1 by construction.  Arcs with sagitta < FLAT_MM become segments, but only when
            that turns their end tangents by <= FLAT_DEG (pilot 1 had no angle guard: a flattened 0.3 mm arc with
            sagitta 0.003 mm leaves a 2.3 deg kink at each end).
pilot mode  bias_mm=None, flat_deg=None reproduces pilot 1 exactly (used to check the port).
Piece = {"type": "arc"|"seg", "start", "mid", "end", "frame": "roland_mm"} (+ "r" for arcs); "mid" of a segment is its
midpoint.
"""
import math

import numpy as np
from scipy.interpolate import splev, splprep

from .geom import MM_PX

FRAME = "roland_mm"
SIGMA_PX = 1.0
SIGMA_MM = SIGMA_PX * MM_PX
TOL_MM = 0.08
FLAT_MM = 0.003
FLAT_DEG = 0.05                      # a flattened arc may turn its end tangents by at most this
CUT_DEG = 40.0
CONNECT_MAX_DEG = 70.0
MIN_CORE_PTS = 6
POUR_EXT_MM = 5.0 * MM_PX            # pilot: 5 px (0.61 mm)
EPS_MM = 0.3 * MM_PX                 # pilot: 0.3 px "already at the anchor"
MIN_LEN_MM = 1.0 * MM_PX             # pilot: chains shorter than 1 px are dropped
MAX_DEPTH = 14
BIAS_MM = 0.03                       # largest systematic offset of the spline from the centre-line samples
BIAS_WIN_MM = 1.0
BIAS_ITERS = 8


# ---------------------------------------------------------------- arcs
def _arc(a, t, b):
    """Circle through a with tangent t at a, ending at b: (centre, signed radius) or None for a line."""
    n = np.array([-t[1], t[0]])
    v = b - a
    den = 2 * v @ n
    if abs(den) < 1e-9 * (v @ v + 1e-12):
        return None
    R = (v @ v) / den
    return a + R * n, R


def _arc_mid(a, b, arc):
    c, R = arc
    a0 = math.atan2(*(a - c)[::-1])
    a1 = math.atan2(*(b - c)[::-1])
    sweep = (a1 - a0) % (2 * math.pi)
    if R < 0:
        sweep -= 2 * math.pi
    am = a0 + sweep / 2
    return c + abs(R) * np.array([math.cos(am), math.sin(am)]), sweep


def end_tangent(a, t, b):
    """Tangent at b of the arc that leaves a with tangent t and ends at b (t mirrored about the chord normal)."""
    ch = b - a
    n = np.hypot(*ch)
    if n < 1e-12:
        return t
    c = ch / n
    return 2 * (t @ c) * c - t


def reverse_piece(pc):
    a, t, b = pc
    return (b, -end_tangent(a, t, b), a)


def biarc(p0, t0, p1, t1):
    """Two arcs p0 -> pm -> p1 with tangent t0 at p0 and t1 at p1 (equal tangent lengths): [(p0, t0, pm), (pm, tm, p1)]."""
    p0, t0, p1, t1 = (np.asarray(v, float) for v in (p0, t0, p1, t1))
    v = p1 - p0
    t = t0 + t1
    den = 2 * (1 - t0 @ t1)
    if den < 1e-9:
        vt = v @ t1
        if abs(vt) < 1e-12:
            return None
        d = (v @ v) / (4 * vt)
    else:
        disc = (v @ t) ** 2 + den * (v @ v)
        d = (-(v @ t) + math.sqrt(max(disc, 0))) / den
    pm = (p0 + d * t0 + p1 - d * t1) / 2
    tm = (p1 - d * t1) - (p0 + d * t0)
    nm = np.hypot(*tm)
    tm = tm / nm if nm > 1e-12 else t0
    return [(p0, t0, pm), (pm, tm, p1)]


def _sample(a, t, b, k=12):
    arc = _arc(a, t, b)
    if arc is None:
        return np.linspace(a, b, k)
    c, R = arc
    a0 = math.atan2(*(a - c)[::-1])
    _, sweep = _arc_mid(a, b, arc)
    ang = a0 + np.linspace(0, sweep, k)
    return c + abs(R) * np.c_[np.cos(ang), np.sin(ang)]


def fit_biarcs(tck, u0, u1, tol, depth=0):
    p0 = np.array(splev(u0, tck)); p1 = np.array(splev(u1, tck))
    d0 = np.array(splev(u0, tck, der=1)); d1 = np.array(splev(u1, tck, der=1))
    t0 = d0 / (np.hypot(*d0) or 1); t1 = d1 / (np.hypot(*d1) or 1)
    ba = biarc(p0, t0, p1, t1)
    curve = np.array(splev(np.linspace(u0, u1, 24), tck)).T
    if ba is not None:
        pts = np.concatenate([_sample(*pc, k=40) for pc in ba])
        err = max(np.min(np.hypot(*(pts - q).T)) for q in curve)
        err = max(err, max(np.min(np.hypot(*(curve - q).T)) for q in pts[::4]))
    else:
        err = 1e9
    if ba is not None and (err <= tol or depth >= MAX_DEPTH):
        return ba
    um = (u0 + u1) / 2
    return fit_biarcs(tck, u0, um, tol, depth + 1) + fit_biarcs(tck, um, u1, tol, depth + 1)


def cut_param(tck, anchor, u_end, u_limit, sign):
    """Parameter nearest u_end from which the anchor lies within CUT_DEG of the outward tangent (or closer than
    EPS_MM).  sign = +1 for the tail (outward = +tangent), -1 for the head."""
    for u in np.linspace(u_end, u_limit, 40):
        p = np.array(splev(u, tck)); d = np.array(splev(u, tck, der=1)) * sign
        v = anchor - p
        n = np.hypot(*v)
        if n < EPS_MM:
            return float(u)
        if math.degrees(math.acos(np.clip(d @ v / (np.hypot(*d) * n), -1, 1))) <= CUT_DEG:
            return float(u)
    return float(u_limit)


def connector(a, t, b, w, reach):
    """Pieces from a (tangent t) to the anchor b: tangent arc (R >= w, turn <= CONNECT_MAX_DEG), else a straight run
    along t ending within reach of b, else a straight piece a -> b (a kink)."""
    v = b - a
    n = np.hypot(*v)
    if n < EPS_MM:
        return []
    cosang = float(np.clip(t @ v / n, -1, 1))
    sin_half = math.sqrt(max(0.0, (1 - cosang) / 2))
    R = n / (2 * sin_half) if sin_half > 1e-9 else float("inf")
    if R >= w and math.degrees(math.acos(cosang)) <= CONNECT_MAX_DEG:
        return [(a, t, b)]
    along = float(v @ t)
    off = abs(float(v[0] * t[1] - v[1] * t[0]))
    if along > EPS_MM and off <= reach:
        return [(a, t, a + along * t)]
    return [(a, v / n, b)]


# ---------------------------------------------------------------- pieces
def pieces_out(pcs, flat=FLAT_MM, flat_deg=FLAT_DEG):
    """[(a, t, b)] -> [Piece]."""
    out = []
    for a, t, b in pcs:
        a, t, b = (np.asarray(v, float) for v in (a, t, b))
        chord = np.hypot(*(b - a))
        if chord < 1e-9:
            continue
        arc = _arc(a, t, b)
        if arc is not None:
            m, sweep = _arc_mid(a, b, arc)
            sag = abs(arc[1]) * (1 - math.cos(sweep / 2))
            if sag >= flat or (flat_deg is not None and math.degrees(abs(sweep)) / 2 > flat_deg):
                out.append({"type": "arc", "start": a.tolist(), "mid": m.tolist(), "end": b.tolist(),
                            "r": float(abs(arc[1])), "frame": FRAME})
                continue
        out.append({"type": "seg", "start": a.tolist(), "mid": ((a + b) / 2).tolist(), "end": b.tolist(), "frame": FRAME})
    return out


def _circle(p):
    (ax, ay), (bx, by), (cx, cy) = p["start"], p["mid"], p["end"]
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / d
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / d
    return np.array([ux, uy])


def piece_points(p, k=24):
    a, b = np.array(p["start"], float), np.array(p["end"], float)
    if p["type"] == "seg":
        return np.linspace(a, b, max(2, k // 4))
    m = np.array(p["mid"], float)
    c = _circle(p)
    r = np.hypot(*(a - c))
    t0, tm, t1 = (math.atan2(q[1] - c[1], q[0] - c[0]) for q in (a, m, b))
    s1, sm = (t1 - t0) % (2 * math.pi), (tm - t0) % (2 * math.pi)
    sweep = s1 if sm <= s1 else s1 - 2 * math.pi
    ang = t0 + np.linspace(0, sweep, k)
    return c + r * np.c_[np.cos(ang), np.sin(ang)]


def piece_tangent(p, where):
    """Exact unit tangent of a piece at "start" or "end", in the direction of travel."""
    a, b = np.array(p["start"], float), np.array(p["end"], float)
    if p["type"] == "seg":
        d = b - a
        return d / np.hypot(*d)
    m = np.array(p["mid"], float)
    c = _circle(p)
    q, ref = (a, m - a) if where == "start" else (b, b - m)
    r = q - c
    t = np.array([-r[1], r[0]]) / np.hypot(*r)
    return t if t @ ref > 0 else -t


def polyline(pieces, k=16):
    out = []
    for p in pieces:
        q = piece_points(p, k)
        out.append(q if not out else q[1:])
    return np.concatenate(out) if out else np.zeros((0, 2))


# ---------------------------------------------------------------- chains
def _anchor(a):
    if isinstance(a, dict):
        d = dict(a)
        d["xy"] = np.asarray(d["xy"], float)
        d.setdefault("kind", "node")
        d.setdefault("r", 0.0)
        d.setdefault("reach", 0.6 * d["r"])
        return d
    return {"xy": np.asarray(a, float), "kind": "node", "r": 0.0, "reach": 0.0}


def _cum(p):
    return np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


def bias(core, tck, u):
    """Systematic normal residual of the points against the spline: the signed normal residual averaged over a
    BIAS_WIN_MM run along the chain (pixel noise averages out, a spline cutting a bend does not)."""
    sp = np.array(splev(u, tck)).T
    d = np.array(splev(u, tck, der=1)).T
    n = np.c_[-d[:, 1], d[:, 0]] / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-12)[:, None]
    r = np.einsum("ij,ij->i", core - sp, n)
    step = np.median(np.hypot(*np.diff(core, axis=0).T))
    k = max(3, int(round(BIAS_WIN_MM / max(step, 1e-9))) | 1)
    if len(r) < k:
        return float(np.abs(r.mean()))
    return float(np.max(np.abs(np.convolve(r, np.ones(k) / k, mode="valid"))))


def smooth_spline(core, sigma_mm=SIGMA_MM, bias_mm=BIAS_MM):
    """Cubic smoothing spline x(s), y(s).  Pilot 1: s-factor N * sigma^2 only; FITPACK then spends the whole
    residual budget on few knots and cuts bends (0.35 mm off a 1.5 mm sinusoid of period 15 mm).  Here the s-factor
    is halved until the systematic residual (bias()) is <= BIAS_MM (at most BIAS_ITERS times)."""
    s = _cum(core)
    u = s / s[-1]
    sf = len(core) * sigma_mm ** 2
    tck = None
    for _ in range(BIAS_ITERS + 1):
        tck, _ = splprep([core[:, 0], core[:, 1]], u=u, k=3, s=sf)
        if bias_mm is None or bias(core, tck, u) <= bias_mm:
            break
        sf /= 2
    return tck


def fit_chain(points_mm, anchors_mm, width_mm, tol_mm=TOL_MM, sigma_mm=SIGMA_MM, flat_mm=FLAT_MM, bias_mm=BIAS_MM,
              flat_deg=FLAT_DEG):
    p = np.asarray(points_mm, float)
    e0, e1 = (_anchor(a) for a in anchors_mm)
    pin0, pin1 = e0["xy"], e1["xy"]
    c = _cum(p)
    core = p[(c >= e0["r"]) & (c <= c[-1] - e1["r"])]
    if len(core):
        d = np.r_[1.0, np.hypot(*np.diff(core, axis=0).T)]
        core = core[d > 1e-9]
    L = np.hypot(*(pin1 - pin0)) + (_cum(core)[-1] if len(core) > 1 else 0)
    if L < MIN_LEN_MM:
        return []

    def straight():
        v = pin1 - pin0
        return pieces_out([(pin0, v / max(np.hypot(*v), 1e-12), pin1)], flat_mm, flat_deg)

    if len(core) < MIN_CORE_PTS:
        return straight()
    tck = smooth_spline(core, sigma_mm, bias_mm)
    uh = cut_param(tck, pin0, 0.0, 0.45, -1)
    ut = cut_param(tck, pin1, 1.0, 0.55, +1)
    if ut - uh < 0.05:
        return straight()
    pcs = fit_biarcs(tck, uh, ut, tol_mm)
    a0 = np.array(splev(uh, tck)); a1 = np.array(splev(ut, tck))
    d0 = np.array(splev(uh, tck, der=1)); d1 = np.array(splev(ut, tck, der=1))
    t0 = d0 / np.hypot(*d0); t1 = d1 / np.hypot(*d1)
    head = connector(a0, -t0, pin0, width_mm, e0["reach"])
    tail = connector(a1, t1, pin1, width_mm, e1["reach"])
    pcs = [reverse_piece(x) for x in head[::-1]] + pcs + tail
    if e1["kind"] == "pour":
        a, t, b = pcs[-1]
        te = end_tangent(a, t, b)
        pcs.append((b, te, b + te * POUR_EXT_MM))
    if e0["kind"] == "pour":
        a, t, b = pcs[0]
        pcs.insert(0, (a - t * POUR_EXT_MM, t, a))
    return pieces_out(pcs, flat_mm, flat_deg)


# ==================================================================================================== Task 9b
# Axis and half-width from both copper edges, width set, buses of parallel tracks (all in Roland mm).
#
# copper_edges(gray, copper, ink, origin, comp)    scan px -> edge points
#   level     50 % tone between copper and paper, local: normalised Gaussian means of eroded copper and of eroded
#             paper (AXIS_PARAMS axis_level_sigma_px); the scan grey with ink replaced by the local copper tone where
#             the mask is copper (restored under ink) and by the paper tone elsewhere; skimage find_contours at 0.
#   weight    0 for points within axis_ink_px of ink (the edge there comes from the mask, not from the scan), else 1.
#   grad      unit gradient of (grey - level) at the point (towards paper); comp = copper component of the nearest
#             copper pixel.
# fit_axes(edges, chains, to_mm)                   edges and skeleton go to Roland mm (to_mm = sc.register Warp)
#   ref       the chain's skeleton in mm, smooth_spline (Task 1), resampled every 0.05 mm with normals.
#   obs       edge points owned by the chain (nearest skeleton point of all chains), same copper component, gradient
#             pointing outwards (cos >= axis_grad_cos), 0.25 h0 <= |d| <= 2.2 h0 + 0.2 mm, outside the end zones
#             (pad / junction discs, caps of tips, the run into a pour) and the discs of through-junctions.
#   joint     d_i = c(s_i) + side_i h(s_i): cubic P-splines (knots axis_knot_mm), second-difference penalty on c
#             (lambda), first-difference penalty axis_h_lam on h (h free to follow real width changes); lambda the
#             largest with weighted residual sum <= N sigma^2 (s = N sigma^2; sigma = the board noise on long
#             straights), lowered while the axis bias (1 mm windows, mean of the two sides' residuals) is > BIAS_MM
#             (Task 1 rule), never below axis_lam_min; robust passes (|r| > axis_robust_k * MAD-sigma -> weight 0).
#             The axis is c of this fit; the segment model of the widths does not refit it.
#   widths    binary segmentation of the half-width observations; a step is real when both parts are >=
#             axis_seg_min_mm, the widths differ by >= axis_step_min_mm, snap to different set widths, and the
#             transition (best ramp) is <= axis_step_ramp_max_mm; it is drawn as one taper of axis_taper_mm.
#   c         the axis offset from the smoothed skeleton (pixel skeleton of an even-width track sits 1/2 px off);
#             |c| > max(axis_far_mm, 0.6 h0) over >= 0.5 mm -> manual review.  fitdev = |axis - observed mid-line|
#             in 0.5 mm bins with both edges.
#   shift     the move of the axis away from its edge fit (bus guide / pitch, clearance): <= axis_shift_max_mm.
#   sigma     edge roughness per chain (robust sigma of the half-width observations about a 1.5 mm running median,
#             _edge_sigma); > axis_manual_sigma_px scan px -> manual review.
# buses                                            parallel tracks (angle <= bus_angle_deg, offset stable to
#   bus_pitch_sd_mm over >= bus_min_len_mm, nothing between): one guide g(s) (P-spline on the axis of the longest
#   member) plus one offset per member, solved together; offsets on a common pitch (integer multiples) when the
#   measured pitches agree within bus_snap_mm; blended into each member over bus_blend_mm.  A member whose move off
#   its edge fit has p95 > bus_shift_p95_mm leaves the bus; moves are clipped at axis_shift_max_mm (length recorded).
# clearance                                        track (axis +- set half-width) >= axis_clear_mm from the scan edges
#   of other copper components (edges with weight > 0: across ink the gap is unknown -- Task 11): shift the axis
#   (|total shift| <= axis_shift_max_mm; never inside a bus core), else the next narrower set width (journal),
#   else manual review.
# pad_stub / pad_pour chains                       a pad shape (centre, direction, reach, finger width), not a track.
import cv2
from scipy import ndimage as _ndi
from scipy import sparse as _sp
from scipy.interpolate import BSpline as _BSpline
from scipy.sparse.linalg import spsolve as _spsolve
from scipy.spatial import cKDTree as _KDTree

WIDTH_SET_MM = (0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0)
AXIS_PARAMS = {
    "axis_level_sigma_px": 15.0,
    "axis_ink_px": 2,
    "axis_grad_cos": 0.5,
    "axis_knot_mm": 0.4,
    "axis_h_lam": 0.1,
    "axis_lam_min": 1.0,
    "axis_far_mm": 0.3,
    "axis_ref_step_mm": 0.05,
    "axis_out_step_mm": 0.1,
    "axis_sigma_win_mm": 5.0,
    "axis_sigma_straight_mm": 0.03,
    "axis_sigma_default_mm": 0.035,
    "axis_robust_k": 4.0,
    "axis_manual_sigma_px": 1.2,
    "axis_shift_max_mm": 0.10,
    "axis_clear_mm": 0.2,
    "axis_narrow_max_mm": 0.3,
    "axis_step_min_mm": 0.15,
    "axis_seg_min_mm": 1.5,
    "axis_step_ramp_max_mm": 3.0,
    "axis_taper_mm": (1.0, 2.0),
    "axis_end_margin_mm": 0.15,
    "axis_pour_end_mm": 0.4,
    "axis_min_obs": 8,
    "axis_min_cover": 0.3,
    "axis_min_len_mm": 0.5,
    "bus_angle_deg": 5.0,
    "bus_pitch_max_mm": 3.0,
    "bus_min_len_mm": 4.0,
    "bus_pitch_sd_mm": 0.05,
    "bus_snap_mm": 0.08,
    "bus_blend_mm": 1.0,
    "bus_shift_p95_mm": 0.08,
    "bus_lane_mm": 0.3,
    "bus_knot_mm": 1.0,
    "bus_sample_mm": 0.25,
}


def snap_width(w_mm):
    """Nearest width of the set (ties -> the wider); below / above the set -> its ends."""
    best = min(WIDTH_SET_MM, key=lambda v: (abs(v - w_mm), -v))
    return float(best)


def _set_below(w):
    lo = [v for v in WIDTH_SET_MM if v < w - 1e-9]
    return float(lo[-1]) if lo else None


# ---------------------------------------------------------------- edges (scan px)
def tone_levels(gray, copper, ink, sigma_px=AXIS_PARAMS["axis_level_sigma_px"]):
    """Local copper and paper grey (normalised Gaussian means of the eroded classes); fallback: global medians."""
    g = np.asarray(gray, float)
    cu = _ndi.binary_erosion(copper & ~ink, iterations=2)
    pa = _ndi.binary_erosion(~copper & ~ink, iterations=2)
    out = []
    for m, default in ((cu, 165.0), (pa, 250.0)):
        a = _ndi.gaussian_filter(np.where(m, g, 0.0), sigma_px)
        b = _ndi.gaussian_filter(m.astype(float), sigma_px)
        glob = float(np.median(g[m])) if m.any() else default
        out.append(np.where(b > 1e-3, a / np.maximum(b, 1e-12), glob))
    return out[0], out[1]


def copper_edges(gray, copper, ink, origin=(0, 0), comp=None, params=None):
    """Edge points of the copper at the 50 % tone, on the scan with ink taken out.  gray (median-3), copper, ink:
    arrays of one region; origin: its top-left in scan px.  Returns {"px" (N, 2) scan px (x, y), "w" (N,) weight
    (0 near ink), "grad" (N, 2) unit gradient towards paper (px frame), "comp" (N,) or None, "contour" (N,) id}."""
    from skimage.measure import find_contours
    P = {**AXIS_PARAMS, **(params or {})}
    g = np.asarray(gray, float)
    copper = np.asarray(copper, bool)
    ink = np.asarray(ink, bool)
    lc, lp = tone_levels(g, copper, ink, P["axis_level_sigma_px"])
    img = g.copy()
    img[ink & copper] = lc[ink & copper]
    img[ink & ~copper] = lp[ink & ~copper]
    f = img - (lc + lp) / 2
    cs = [c for c in find_contours(f, 0.0) if len(c) >= 3]
    if not cs:
        z = np.zeros((0, 2))
        return {"px": z, "w": np.zeros(0), "grad": z, "comp": None if comp is None else np.zeros(0, int),
                "contour": np.zeros(0, int)}
    rc = np.concatenate(cs)
    cid = np.repeat(np.arange(len(cs)), [len(c) for c in cs])
    H, W = f.shape
    fs = _ndi.gaussian_filter(f, 0.7)
    gy, gx = np.gradient(fs)
    gxv = _ndi.map_coordinates(gx, rc.T, order=1, mode="nearest")
    gyv = _ndi.map_coordinates(gy, rc.T, order=1, mode="nearest")
    gn = np.hypot(gxv, gyv)
    grad = np.c_[gxv, gyv] / np.maximum(gn, 1e-12)[:, None]
    k = int(P["axis_ink_px"])
    inkd = _ndi.binary_dilation(ink, iterations=k) if k > 0 and ink.any() else ink
    r0 = np.clip(np.floor(rc[:, 0]).astype(int), 0, H - 1); r1 = np.clip(r0 + 1, 0, H - 1)
    c0 = np.clip(np.floor(rc[:, 1]).astype(int), 0, W - 1); c1 = np.clip(c0 + 1, 0, W - 1)
    near = inkd[r0, c0] | inkd[r0, c1] | inkd[r1, c0] | inkd[r1, c1]
    lab = None
    if comp is not None:
        comp = np.asarray(comp)
        _, (iy, ix) = _ndi.distance_transform_edt(comp == 0, return_indices=True)
        rr = np.clip(np.round(rc[:, 0]).astype(int), 0, H - 1)
        cc = np.clip(np.round(rc[:, 1]).astype(int), 0, W - 1)
        lab = comp[iy[rr, cc], ix[rr, cc]].astype(int)
    xy = rc[:, ::-1] + np.asarray(origin, float)
    return {"px": xy, "w": (~near).astype(float), "grad": grad, "comp": lab, "contour": cid}


# ---------------------------------------------------------------- reference curve and projection (mm)
def _resample(p, step):
    c = _cum(p)
    n = max(2, int(math.ceil(c[-1] / step)) + 1)
    t = np.linspace(0, c[-1], n)
    return np.c_[np.interp(t, c, p[:, 0]), np.interp(t, c, p[:, 1])], t


def ref_curve(points_mm, step=AXIS_PARAMS["axis_ref_step_mm"], sigma_mm=SIGMA_MM):
    """Smoothed skeleton (smooth_spline, Task 1) resampled by arc length: {"s", "P", "T", "N", "L"}."""
    p = np.asarray(points_mm, float)
    if len(p) > 1:
        keep = np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-9]
        p = p[keep]
    if len(p) < 2:
        p = np.r_[p, p + [1e-3, 0]] if len(p) else np.array([[0.0, 0.0], [1e-3, 0.0]])
    L0 = _cum(p)[-1]
    if len(p) >= MIN_CORE_PTS and L0 > 4 * step:
        try:
            tck = smooth_spline(p, sigma_mm)
            q = np.array(splev(np.linspace(0, 1, max(60, int(L0 / step * 3))), tck)).T
        except Exception:                                    # degenerate input: keep the polyline
            q = p
    else:
        q = p
    P, s = _resample(q, step)
    T = np.gradient(P, axis=0)
    T /= np.maximum(np.hypot(*T.T), 1e-12)[:, None]
    return {"s": s, "P": P, "T": T, "N": np.c_[-T[:, 1], T[:, 0]], "L": float(s[-1]), "tree": _KDTree(P)}


def project(ref, X):
    """Arc length s, signed normal offset d (+ = left of travel) and foot index of points X on the reference."""
    X = np.atleast_2d(np.asarray(X, float))
    if not len(X):
        return np.zeros(0), np.zeros(0), np.zeros(0, int)
    _, i = ref["tree"].query(X)
    v = X - ref["P"][i]
    return ref["s"][i] + np.einsum("ij,ij->i", v, ref["T"][i]), np.einsum("ij,ij->i", v, ref["N"][i]), i


def _at(ref, s, key):
    s = np.clip(s, 0, ref["L"])
    A = ref[key]
    return np.c_[np.interp(s, ref["s"], A[:, 0]), np.interp(s, ref["s"], A[:, 1])]


# ---------------------------------------------------------------- P-splines
def _bspl(s, lo, hi, knot):
    if hi - lo < 1e-6:
        hi = lo + 1e-6
    n = max(1, int(math.ceil((hi - lo) / knot - 1e-9)))
    t = np.r_[[lo] * 3, np.linspace(lo, hi, n + 1), [hi] * 3]
    B = _BSpline.design_matrix(np.clip(np.asarray(s, float), lo, hi), t, 3).tocsr()
    return B, t


def _dmat(K, order):
    D = _sp.eye(K, format="csr")
    for _ in range(order):
        D = D[1:] - D[:-1]
    return D


def _lsq(X, y, w, Pen):
    W = _sp.diags(w)
    A = (X.T @ W @ X + Pen + 1e-10 * _sp.eye(X.shape[1])).tocsc()
    return np.atleast_1d(_spsolve(A, X.T @ (w * y)))


class _Joint:
    """d = c(s) + side h(s) (h_fixed None) or d = c(s) + side h_fixed (h known)."""

    def __init__(self, s, d, side, lo, hi, knot, lam_h):
        self.s, self.d, self.side = s, d, side
        self.lo, self.hi, self.knot = lo, hi, knot
        self.B, self.t = _bspl(s, lo, hi, knot)
        K = self.B.shape[1]
        self.K = K
        D2, D1 = _dmat(K, 2), _dmat(K, 1)
        self.P2 = (D2.T @ D2).tocsr()
        self.P1 = (lam_h * D1.T @ D1).tocsr()
        self.X = _sp.hstack([self.B, _sp.diags(side) @ self.B]).tocsr()

    def solve(self, w, lam, h_fixed=None):
        if h_fixed is None:
            Pen = _sp.block_diag([lam * self.P2, self.P1])
            coef = _lsq(self.X, self.d, w, Pen)
            a, b = coef[:self.K], coef[self.K:]
            return a, b, self.B @ a + self.side * (self.B @ b)
        a = _lsq(self.B, self.d - self.side * h_fixed, w, lam * self.P2)
        return a, None, self.B @ a + self.side * h_fixed

    def spl(self, coef):
        return _BSpline(self.t, coef, 3, extrapolate=False)

    def ev(self, coef, s):
        return self.spl(coef)(np.clip(s, self.lo, self.hi))


def _bias(s, r, w, side, win=BIAS_WIN_MM, step=None):
    """Systematic offset of the AXIS: largest |(mean left residual + mean right residual) / 2| over windows of win
    along s (half-overlapping; both sides >= 3 points).  Opposite residuals of the two sides are a width change (the
    half-width spline takes them), equal ones move the axis -- what cuts a bend."""
    m = w > 0
    s, r, side = s[m], r[m], side[m]
    if len(s) < 6:
        return 0.0
    step = step or win / 2
    worst = 0.0
    out = {}
    for sd in (1, -1):
        q = side == sd
        ss, rr = s[q], r[q]
        o = np.argsort(ss)
        ss, rr = ss[o], rr[o]
        cs = np.r_[0, np.cumsum(rr)]
        a = np.arange(s.min(), max(s.max() - win, s.min()) + 1e-9, step)
        lo = np.searchsorted(ss, a)
        hi = np.searchsorted(ss, a + win)
        out[sd] = ((cs[hi] - cs[lo]) / np.maximum(hi - lo, 1), hi - lo)
    (mL, nL), (mR, nR) = out[1], out[-1]
    ok = (nL >= 3) & (nR >= 3)
    if ok.any():
        worst = float(np.max(np.abs(mL[ok] + mR[ok]) / 2))
    return worst


def _smooth_fit(J, w, sigma, h_fixed=None, bias_mm=BIAS_MM, lam_min=AXIS_PARAMS["axis_lam_min"]):
    """Penalty with weighted RSS = N sigma^2 (largest such), then lowered x4 while the bias is > bias_mm; never below
    lam_min (below it the P-spline interpolates the pixel noise and runs wild in gaps of the observations)."""
    N = float(w.sum())
    target = N * sigma ** 2

    def rss(lam):
        _, _, m = J.solve(w, lam, h_fixed)
        return float(np.sum(w * (J.d - m) ** 2))
    lo, hi = math.log10(lam_min), 7.0
    if rss(10 ** lo) > target:
        lam = 10 ** lo
    elif rss(10 ** hi) <= target:
        lam = 10 ** hi
    else:
        for _ in range(26):
            mid = (lo + hi) / 2
            if rss(10 ** mid) <= target:
                lo = mid
            else:
                hi = mid
        lam = 10 ** lo
    for _ in range(BIAS_ITERS + 1):
        a, b, m = J.solve(w, lam, h_fixed)
        if bias_mm is None or _bias(J.s, J.d - m, w, J.side) <= bias_mm or lam <= lam_min * (1 + 1e-9):
            break
        lam = max(lam / 4, lam_min)
    return a, b, m, lam


# ---------------------------------------------------------------- width steps
def _ramp_len(s, h, sc, m1, m2, span=3.0):
    """Best ramp (m1 -> m2) length (0 .. axis_step_ramp_max_mm + 0.5) and centre around sc, least squares."""
    sel = np.abs(s - sc) <= span
    ss, hh = s[sel], h[sel]
    best = (np.inf, 0.0, sc)
    for c in np.arange(sc - 1.0, sc + 1.0001, 0.05):
        for L in np.arange(0.0, 3.51, 0.1):
            if L < 1e-9:
                mod = np.where(ss < c, m1, m2)
            else:
                mod = m1 + (m2 - m1) * np.clip((ss - (c - L / 2)) / L, 0, 1)
            e = float(np.sum((hh - mod) ** 2))
            if e < best[0] - 1e-12:
                best = (e, float(L), float(c))
    return best[1], best[2]


def width_steps(s, h, P):
    """Binary segmentation of half-width observations (sorted by s).  Returns segments [(i0, i1, mean_h)] and steps
    [{"s", "ramp_mm", "h_from", "h_to"}] between them."""
    o = np.argsort(s)
    s, h = s[o], h[o]
    n = len(s)
    segmin, dmin, rmax = P["axis_seg_min_mm"], P["axis_step_min_mm"], P["axis_step_ramp_max_mm"]
    cut = []

    def split(i0, i1):
        if i1 - i0 < 10 or s[i1 - 1] - s[i0] < 2 * segmin:
            return
        cs = np.r_[0, np.cumsum(h[i0:i1])]
        cq = np.r_[0, np.cumsum(h[i0:i1] ** 2)]
        k = np.arange(5, i1 - i0 - 5)
        ok = (s[i0 + k] - s[i0] >= segmin) & (s[i1 - 1] - s[i0 + k] >= segmin)
        k = k[ok]
        if not len(k):
            return
        m = i1 - i0
        sse = (cq[k] - cs[k] ** 2 / k) + (cq[m] - cq[k] - (cs[m] - cs[k]) ** 2 / (m - k))
        j = int(k[np.argmin(sse)])
        m1, m2 = cs[j] / j, (cs[m] - cs[j]) / (m - j)
        if abs(m2 - m1) * 2 < dmin or snap_width(2 * m1) == snap_width(2 * m2):
            return
        L, c = _ramp_len(s[i0:i1], h[i0:i1], s[i0 + j], m1, m2)
        if L > rmax:
            return
        cut.append((i0 + j, L, c))
        split(i0, i0 + j)
        split(i0 + j, i1)

    split(0, n)
    cut.sort()
    bounds = [0] + [c[0] for c in cut] + [n]
    segs = []
    for (a, b) in zip(bounds[:-1], bounds[1:]):
        segs.append([a, b, float(np.median(h[a:b]))])
    steps = [{"s": c[2], "ramp_mm": c[1]} for c in cut]
    # merge neighbours that snap to the same width
    k = 0
    while k < len(steps):
        if snap_width(2 * segs[k][2]) == snap_width(2 * segs[k + 1][2]):
            a, b = segs[k][0], segs[k + 1][1]
            segs[k:k + 2] = [[a, b, float(np.median(h[a:b]))]]
            steps.pop(k)
        else:
            k += 1
    for k, st in enumerate(steps):
        st["h_from"], st["h_to"] = segs[k][2], segs[k + 1][2]
    return [(s[a], s[b - 1], m) for a, b, m in segs], steps


def _profile(s, levels, steps, ramp_key):
    """Piecewise-constant half-width with linear ramps (length steps[k][ramp_key]) at the step centres."""
    out = np.full(len(s), levels[0], float)
    for k, st in enumerate(steps):
        L = max(st[ramp_key], 1e-6)
        a = np.clip((s - (st["s"] - L / 2)) / L, 0, 1)
        out = out + (levels[k + 1] - levels[k]) * a
    return out


# ---------------------------------------------------------------- one chain
def _obs(ref, X, G, comp_pts, chain, P):
    """Selection of edge observations for one chain: s, d, side, mask."""
    s, d, i = project(ref, X)
    side = np.where(d >= 0, 1.0, -1.0)
    outward = side[:, None] * ref["N"][i]
    cosg = np.einsum("ij,ij->i", G, outward)
    h0 = max(chain["h0"], 0.1)
    ok = (np.abs(d) >= 0.25 * h0) & (np.abs(d) <= 2.2 * h0 + 0.2) & (cosg >= P["axis_grad_cos"])
    if comp_pts is not None and chain.get("comp"):
        ok &= comp_pts == chain["comp"]
    marg = P["axis_end_margin_mm"]
    s_lo, s_hi = 0.0, ref["L"]
    for k, e in enumerate(chain["ends"]):
        kind = e["kind"]
        if kind in ("pad", "junction") and e.get("xy") is not None:
            r = e.get("r_pad", e.get("r", 0.0)) + 0.5 * h0 + marg
            ok &= np.hypot(*(X - e["xy"]).T) >= r
            cut = r
        elif kind == "pour":
            cut = h0 + P["axis_pour_end_mm"]
        else:
            cut = h0 + marg
        if k == 0:
            s_lo = max(s_lo, cut)
        else:
            s_hi = min(s_hi, ref["L"] - cut)
    for e in chain.get("internal", ()):
        ok &= np.hypot(*(X - e["xy"]).T) >= e.get("r", 0.0) + 0.5 * h0 + marg
    ok &= (s >= s_lo) & (s <= s_hi)
    return s, d, side, ok, s_lo, s_hi


def _cover(s, side, lo, hi, step=0.2):
    if hi - lo < step:
        return 0.0, 0.0
    nb = int(math.ceil((hi - lo) / step))
    out = []
    for sd in (1, -1):
        b = np.unique(np.clip(((s[side == sd] - lo) / step).astype(int), 0, nb - 1))
        out.append(len(b) / nb)
    return out[0], out[1]


def straight_sigmas(ref, s, d, side, w, P):
    """Residual std of each edge about its own line, in windows of axis_sigma_win_mm where the reference is straight
    (chord deviation <= axis_sigma_straight_mm) and both sides have points over >= 60 % of the window."""
    win = P["axis_sigma_win_mm"]
    out = []
    if ref["L"] < win:
        return out
    for a in np.arange(0, ref["L"] - win + 1e-9, win):
        q = ref["P"][(ref["s"] >= a) & (ref["s"] <= a + win)]
        ch = q[-1] - q[0]
        n = np.hypot(*ch)
        if n < 0.5 * win:
            continue
        dev = np.abs((q - q[0]) @ np.array([-ch[1], ch[0]]) / n)
        if dev.max() > P["axis_sigma_straight_mm"]:
            continue
        res = []
        for sd in (1, -1):
            m = (side == sd) & (w > 0) & (s >= a) & (s <= a + win)
            if m.sum() < 10 or (np.ptp(s[m]) if m.any() else 0) < 0.6 * win:
                res = None
                break
            A = np.c_[s[m], np.ones(m.sum())]
            coef, *_ = np.linalg.lstsq(A, d[m], rcond=None)
            res.append(d[m] - A @ coef)
        if res:
            out.append(float(np.std(np.concatenate(res))))
    return out


def _edge_sigma(s, h, bin_mm=0.25, win_bins=6):
    """Edge roughness: robust sigma of the half-width observations about their running median over win_bins x bin_mm
    (the axis is the joint fit; a locally constant width keeps steps, takes out roughness below ~1.5 mm)."""
    if len(s) < 8:
        return float("nan")
    b = ((s - s.min()) / bin_mm).astype(int)
    nb = b.max() + 1
    med = np.full(nb, np.nan)
    for k in np.unique(b):
        med[k] = np.median(h[b == k])
    idx = np.flatnonzero(np.isfinite(med))
    med = np.interp(np.arange(nb), idx, med[idx])
    run = np.array([np.median(med[max(0, k - win_bins // 2):k + win_bins // 2 + 1]) for k in range(nb)])
    e = h - run[b]
    return 1.4826 * float(np.median(np.abs(e - np.median(e))))


def _fit_track(ref, s, d, side, w, s_lo, s_hi, h0, sigma, P):
    """Joint axis / half-width fit of one chain.  Returns dict with model functions and diagnostics."""
    use = w > 0
    J = _Joint(s, d, side, float(s[use].min()), float(s[use].max()), P["axis_knot_mm"], P["axis_h_lam"])
    w = w.copy()
    rej = 0
    for _ in range(3):
        a, b, m, lam = _smooth_fit(J, w, sigma, lam_min=P["axis_lam_min"])
        r = d - m
        sel = w > 0
        sc_ = 1.4826 * np.median(np.abs(r[sel])) if sel.any() else sigma
        thr = max(P["axis_robust_k"] * sc_, 3 * sigma)
        bad = sel & (np.abs(r) > thr)
        if not bad.any():
            break
        w[bad] = 0
        rej += int(bad.sum())
    c_s = J.ev(a, s)
    hobs = side * (d - c_s)
    sel = w > 0
    segs, steps = width_steps(s[sel], hobs[sel], P)
    levels = [sg[2] for sg in segs]
    r = d - m                                  # the axis is c of the joint fit (h free): no refit with the segments
    sig = _edge_sigma(s[sel], hobs[sel])
    return {"J": J, "a": a, "segs": segs, "steps": steps, "levels": levels, "w": w, "rejected": rej,
            "sigma": sig, "lam": lam, "resid": r}


def _empty_track(ch, ref, P, reason):
    hs = snap_width(2 * ch["h0"]) / 2
    return {"source": "skeleton", "reasons": [reason], "c": lambda s: np.zeros(len(np.atleast_1d(s))),
            "segs": [(0.0, ref["L"], ch["h0"])], "steps": [], "levels": [ch["h0"]], "sigma": float("nan"),
            "n_obs": 0, "n_ink0": 0, "cover": (0.0, 0.0), "rejected": 0, "hs": hs}


def fit_chain_axis(ref, obs, w, ch, sigma, P):
    """Axis, half-width, segments and steps of one track chain; obs = _obs(...) (s, d, side, ok, s_lo, s_hi)."""
    if ref["L"] < P["axis_min_len_mm"]:
        return _empty_track(ch, ref, P, "short")
    s, d, side, ok, s_lo, s_hi = obs
    use = ok & (w > 0)
    n_ink0 = int((ok & (w <= 0)).sum())
    cov = _cover(s[use], side[use], s_lo, s_hi)
    nl, nr = int((use & (side > 0)).sum()), int((use & (side < 0)).sum())
    if s_hi - s_lo < P["axis_min_len_mm"] or min(nl, nr) < P["axis_min_obs"] or min(cov) < P["axis_min_cover"]:
        out = _empty_track(ch, ref, P, "few edge observations (left %d, right %d, cover %.2f / %.2f)"
                           % (nl, nr, cov[0], cov[1]))
        out.update(n_obs=int(use.sum()), n_ink0=n_ink0, cover=cov)
        return out
    f = _fit_track(ref, s[ok], d[ok], side[ok], w[ok], s_lo, s_hi, ch["h0"], sigma, P)
    if f["sigma"] > 1.5 * sigma:                         # noisier than the board: do not fit its noise
        f = _fit_track(ref, s[ok], d[ok], side[ok], w[ok], s_lo, s_hi, ch["h0"], f["sigma"], P)
    J, a = f["J"], f["a"]
    # fit deviation: axis against the observed mid-line (0.5 mm bins with both edges)
    so, do, sdo = s[ok][f["w"] > 0], d[ok][f["w"] > 0], side[ok][f["w"] > 0]
    fitdev = []
    for b0 in np.arange(so.min(), so.max() - 0.5 + 1e-9, 0.5):
        mb = (so >= b0) & (so < b0 + 0.5)
        L_, R_ = mb & (sdo > 0), mb & (sdo < 0)
        if L_.sum() >= 2 and R_.sum() >= 2:
            fitdev.append(abs((np.median(do[L_]) + np.median(do[R_])) / 2 - float(J.ev(a, np.array([b0 + 0.25]))[0])))
    return {"source": "edges", "reasons": [], "c": lambda q: np.nan_to_num(J.ev(a, q)), "segs": f["segs"],
            "fitdev": np.asarray(fitdev),
            "steps": f["steps"], "levels": f["levels"], "sigma": f["sigma"], "n_obs": int(use.sum()),
            "n_ink0": n_ink0, "cover": cov, "rejected": f["rejected"], "obs_range": (s_lo, s_hi), "lam": f["lam"]}


def pad_shape(ch, X, w, comp_pts, P):
    """pad_stub: the pad with its finger -- centre, direction to the stub tip, reach of the copper along it and the
    finger width (median cross-width of the edges beyond 0.5 r_pad)."""
    pe = [e for e in ch["ends"] if e["kind"] == "pad"]
    if not pe:
        return None
    pe = pe[0]
    other = [e for e in ch["ends"] if e is not pe]
    c0 = np.asarray(pe["xy"], float)
    tip = np.asarray(other[0]["xy"] if other and other[0].get("xy") is not None else ch["pts"][-1], float)
    if np.hypot(*(tip - c0)) < 1e-6:
        tip = ch["pts"][-1] if np.hypot(*(ch["pts"][-1] - c0)) > np.hypot(*(ch["pts"][0] - c0)) else ch["pts"][0]
    u = (tip - c0) / max(np.hypot(*(tip - c0)), 1e-9)
    n = np.array([-u[1], u[0]])
    r_pad = float(pe.get("r_pad", ch["h0"]))
    m = w > 0
    if comp_pts is not None and ch.get("comp"):
        m &= comp_pts == ch["comp"]
    v = X[m] - c0
    al, cr = v @ u, v @ n
    reach = float(np.hypot(*(tip - c0)))
    fw = 2 * ch["h0"]
    near = np.abs(cr) <= max(r_pad, 2 * ch["h0"]) + 0.2
    if near.sum() >= 5:
        reach = float(np.percentile(al[near], 98))
    fz = near & (al >= r_pad + 0.05) & (al <= reach - 0.1)              # the finger beyond the pad disc
    if fz.sum() < 4:
        fz = near & (al >= 0.5 * r_pad) & (al <= reach - 0.1)
    if fz.sum() >= 4:
        fw = 2 * float(np.median(np.abs(cr[fz])))
    return {"pad": pe.get("pad"), "center": c0.tolist(), "dir_deg": math.degrees(math.atan2(u[1], u[0])),
            "r_pad_mm": r_pad, "reach_mm": reach, "finger_w_mm": fw, "oval": bool(fw >= 1.6 * r_pad),
            "n_obs": int(fz.sum())}


# ---------------------------------------------------------------- assembly, buses, clearance
def _normals(A):
    T = np.gradient(A, axis=0)
    T /= np.maximum(np.hypot(*T.T), 1e-12)[:, None]
    return T, np.c_[-T[:, 1], T[:, 0]]


def _assemble(ch, ref, fr, P):
    """Output samples of a track: s, axis, half-widths (measured / set), shift, segments and steps."""
    L = ref["L"]
    n = max(2, int(math.ceil(L / P["axis_out_step_mm"])) + 1)
    s = np.linspace(0, L, n)
    c = np.asarray(fr["c"](s), float) if fr["source"] == "edges" else np.zeros(n)
    far = max(P["axis_far_mm"], 0.6 * ch["h0"])
    far_len = float(np.sum(np.abs(c) > far) * (L / max(n - 1, 1)))
    c_max = float(np.max(np.abs(c))) if n else 0.0
    N = _at(ref, s, "N")
    N /= np.maximum(np.hypot(*N.T), 1e-12)[:, None]
    axis = _at(ref, s, "P") + c[:, None] * N
    levels, steps = fr["levels"], fr["steps"]
    lo_t, hi_t = P["axis_taper_mm"]
    st_out = []
    for k, st in enumerate(steps):
        st_out.append({"s": float(st["s"]), "ramp_mm": float(st["ramp_mm"]),
                       "taper": float(np.clip(st["ramp_mm"], lo_t, hi_t))})
    bnd = [0.0] + [st["s"] for st in st_out] + [L]
    segs = []
    for k, lv in enumerate(levels):
        segs.append({"s0": float(bnd[k]), "s1": float(bnd[k + 1]), "width_meas_mm": float(2 * lv),
                     "width_mm": snap_width(2 * lv)})
    r = {"chain": ch["id"], "role": ch["role"], "source": fr["source"], "reasons": list(fr["reasons"]),
         "s": s, "axis": axis, "c": c, "shift_mm": np.zeros(n), "N": N, "segments": segs, "steps_": st_out,
         "half_mm": _profile(s, levels, [dict(x, ramp_mm=x["ramp_mm"]) for x in st_out], "ramp_mm"),
         "sigma_mm": float(fr["sigma"]), "n_obs": int(fr["n_obs"]), "n_ink0": int(fr["n_ink0"]),
         "cover": [float(v) for v in fr["cover"]], "rejected": int(fr["rejected"]), "far_mm": far_len,
         "c_max_mm": c_max, "lam": fr.get("lam"), "obs_range": fr.get("obs_range"), "fitdev": fr.get("fitdev"),
         "comp": ch.get("comp"), "len_mm": float(L), "bus": None, "status": "auto"}
    _set_profile(r)
    return r


def _set_profile(r):
    s = r["s"]
    lv = [sg["width_mm"] / 2 for sg in r["segments"]]
    r["half_set_mm"] = _profile(s, lv, r["steps_"], "taper")
    longest = max(r["segments"], key=lambda sg: sg["s1"] - sg["s0"])
    r["width_mm"] = longest["width_mm"]
    r["width_meas_mm"] = longest["width_meas_mm"]
    r["steps"] = []
    for k, st in enumerate(r["steps_"]):
        i = int(np.argmin(np.abs(s - st["s"])))
        r["steps"].append({"s": st["s"], "xy": r["axis"][i].tolist(), "from_mm": r["segments"][k]["width_mm"],
                           "to_mm": r["segments"][k + 1]["width_mm"], "taper_mm": st["taper"],
                           "taper_meas_mm": st["ramp_mm"]})


def _runs(nb, off, s, P, gap=3):
    """Runs of one neighbour with a stable offset (gaps of <= gap samples bridged): [(i0, i1, nb, mean offset)]."""
    out = []
    n = len(nb)
    i = 0
    sd, mlen = P["bus_pitch_sd_mm"], P["bus_min_len_mm"]
    while i < n:
        if nb[i] < 0:
            i += 1
            continue
        j = i
        vals = [off[i]]
        while True:
            k = j + 1
            while k < n and k - j <= gap + 1 and nb[k] < 0:
                k += 1
            if k < n and k - j <= gap + 1 and nb[k] == nb[i] and abs(off[k] - np.median(vals)) <= 3 * sd:
                j = k
                vals.append(off[j])
            else:
                break
        if s[j] - s[i] >= mlen and np.std(vals) <= sd:
            out.append((i, j, int(nb[i]), float(np.mean(vals))))
        i = j + 1
    return out


def _chord_tangent(q, half):
    """Unit tangent from the chord over +-half samples (robust to sub-mm wobble of the axis)."""
    n = len(q)
    i = np.arange(n)
    a, b = q[np.clip(i - half, 0, n - 1)], q[np.clip(i + half, 0, n - 1)]
    T = b - a
    T /= np.maximum(np.hypot(*T.T), 1e-12)[:, None]
    return T, np.c_[-T[:, 1], T[:, 0]]


def find_buses(R, P):
    """Adjacent parallel stretches between track results: [(a, b, (s0, s1) on a, mean offset, side)]."""
    step = P["bus_sample_mm"]
    S = []
    for k, r in enumerate(R):
        if r["role"] != "track" or r["source"] != "edges" or r["len_mm"] < P["bus_min_len_mm"]:
            continue
        q, t = _resample(r["axis"], step)
        T, N = _chord_tangent(q, max(1, int(round(1.0 / step))))
        S.append((k, q, T, N, t))
    if len(S) < 2:
        return []
    own = np.concatenate([np.full(len(x[1]), x[0]) for x in S])
    allp = np.concatenate([x[1] for x in S])
    allT = np.concatenate([x[2] for x in S])
    tree = _KDTree(allp)
    cosmin = math.cos(math.radians(P["bus_angle_deg"]))
    out = []
    for k, q, T, N, t in S:
        lists = tree.query_ball_point(q, P["bus_pitch_max_mm"])
        ii = np.repeat(np.arange(len(q)), [len(x) for x in lists])
        jj = np.fromiter((j for x in lists for j in x), int, count=len(ii))
        m = own[jj] != k
        ii, jj = ii[m], jj[m]
        if not len(ii):
            continue
        v = allp[jj] - q[ii]
        off = np.einsum("ij,ij->i", v, N[ii])
        along = np.einsum("ij,ij->i", v, T[ii])
        foot = np.abs(along) <= step
        ii, jj, off = ii[foot], jj[foot], off[foot]
        par = np.abs(np.einsum("ij,ij->i", allT[jj], T[ii])) >= cosmin
        for sd in (1, -1):
            msd = (np.sign(off) == sd)
            nb = np.full(len(q), -1)
            ob = np.zeros(len(q))
            if msd.any():
                i2, j2, o2, p2 = ii[msd], jj[msd], off[msd], par[msd]
                order = np.lexsort((np.abs(o2), i2))
                i2, j2, o2, p2 = i2[order], j2[order], o2[order], p2[order]
                first = np.r_[True, i2[1:] != i2[:-1]]
                i2, j2, o2, p2 = i2[first], j2[first], o2[first], p2[first]
                keep = p2                                        # the nearest track on that side must be parallel
                nb[i2[keep]] = own[j2[keep]]
                ob[i2[keep]] = o2[keep]
            for i0, i1, b, mo in _runs(nb, ob, t, P):
                out.append((k, b, (float(t[i0]), float(t[i1])), mo, sd))
    return out


def _dense(axis, step=0.05, chord_mm=1.0):
    P_, s = _resample(axis, step)
    T, N = _chord_tangent(P_, max(1, int(round(chord_mm / step))))
    return {"s": s, "P": P_, "T": T, "N": N, "L": float(s[-1]), "tree": _KDTree(P_)}


def fit_buses(R, stretches, P):
    """Groups of adjacent parallel stretches -> buses: one guide + offsets on the measured (common) pitch.
    A candidate group is projected onto its longest member; members one after another on one line share a lane;
    consecutive lanes must be adjacent somewhere (a stretch between them with that offset), else the group is split
    there and each part is tried on its own (a bus never jumps over a gap)."""
    if not stretches:
        return []
    pairs = {}
    for a, b, (s0, s1), mo, sd in stretches:
        pairs.setdefault((min(a, b), max(a, b)), []).append(abs(mo))
    parent = {}

    def root(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b, *_ in stretches:
        parent[root(a)] = root(b)
    groups = {}
    for a in parent:
        groups.setdefault(root(a), set()).add(a)
    queue = [sorted(g) for g in groups.values() if len(g) >= 2]
    buses = []
    cosmin = math.cos(math.radians(P["bus_angle_deg"]))
    while queue:
        cand = queue.pop()
        cs = set(cand)
        hull = {}
        for a, b, (s0, s1), mo, sd in stretches:
            if a in cs and b in cs:
                h = hull.setdefault(a, [s0, s1])
                h[0], h[1] = min(h[0], s0), max(h[1], s1)
        if len(hull) < 2:
            continue
        ref_k = max(hull, key=lambda m: (hull[m][1] - hull[m][0], -m))
        F = _dense(R[ref_k]["axis"])
        obs = {}
        for m in cand:
            r = R[m]
            h0, h1 = hull.get(m, [0.0, r["len_mm"]])
            idx = np.where((r["s"] >= h0) & (r["s"] <= h1))[0]
            if len(idx) < 3:
                continue
            sf, d, i = project(F, r["axis"][idx])
            if m == ref_k:
                obs[m] = (idx, sf, d)
                continue
            Tm, _ = _chord_tangent(r["axis"], max(1, int(round(1.0 / P["axis_out_step_mm"]))))
            ok = (sf > 0.1) & (sf < F["L"] - 0.1) & (np.abs(np.einsum("ij,ij->i", Tm[idx], F["T"][i])) >= cosmin)
            ok &= np.abs(d) <= P["bus_pitch_max_mm"] * len(cand)
            if not ok.any():
                continue
            e = np.diff(np.r_[0, ok.astype(int), 0])
            st, en = np.where(e == 1)[0], np.where(e == -1)[0]
            b = int(np.argmax(en - st))
            blk = slice(st[b], en[b])
            if r["s"][idx[blk]][-1] - r["s"][idx[blk]][0] < P["bus_min_len_mm"]:
                continue
            obs[m] = (idx[blk], sf[blk], d[blk])
        mem = [m for m in cand if m in obs]
        if ref_k not in mem or len(mem) < 2:
            rest = [m for m in cand if m != ref_k]
            if len(rest) >= 2:
                queue.append(rest)
            continue
        model = _bus_model(R, ref_k, mem, obs, P)
        parts = _bus_split(model, pairs, R, P)
        if len(parts) != 1 or len(parts[0]) != len(model["lanes"]):
            for part in parts:
                ms = [m for k in part for m in model["lanes"][k]]
                if len(ms) >= 2:
                    queue.append(sorted(ms))
            continue
        bus, drop = _bus_apply(R, F, ref_k, mem, obs, model, P)
        if drop:
            rest = [m for m in mem if m not in drop]
            if len(rest) >= 2:
                queue.append(rest)
            continue
        bus["id"] = len(buses)
        buses.append(bus)
        for m in mem:
            R[m]["bus"] = bus["id"]
    return buses


def _bus_model(R, ref_k, mem, obs, P):
    """Guide g(s) (P-spline on the reference's arc length) + one offset per member, least squares; lanes and the
    measured pitch (common, on integer multiples, when the pitches agree within bus_snap_mm)."""
    others = [m for m in mem if m != ref_k]
    S = np.concatenate([obs[m][1] for m in mem])
    D = np.concatenate([obs[m][2] for m in mem])
    lo, hi = float(S.min()), float(S.max())
    B, t = _bspl(S, lo, hi, P["bus_knot_mm"])
    K = B.shape[1]
    rows = np.concatenate([np.full(len(obs[m][1]), j) for j, m in enumerate(mem)])
    E = _sp.csr_matrix((np.ones(len(S)), (np.arange(len(S)), rows)), shape=(len(S), len(mem)))
    keep_cols = [j for j, m in enumerate(mem) if m != ref_k]
    X = _sp.hstack([B, E[:, keep_cols]]).tocsr()
    D2 = _dmat(K, 2)
    w = np.ones(len(S))
    target = len(S) * (P["bus_pitch_sd_mm"] / 2) ** 2

    def solve(lam):
        Pen = _sp.block_diag([lam * (D2.T @ D2), _sp.csr_matrix((len(keep_cols), len(keep_cols)))])
        coef = _lsq(X, D, w, Pen)
        return coef, float(np.sum((D - X @ coef) ** 2))
    lo_l, hi_l = -6.0, 6.0
    for _ in range(24):
        mid = (lo_l + hi_l) / 2
        if solve(10 ** mid)[1] <= target:
            lo_l = mid
        else:
            hi_l = mid
    coef, _ = solve(10 ** lo_l)
    o = {ref_k: 0.0}
    for j, m in zip(range(len(keep_cols)), others):
        o[m] = float(coef[K + j])
    order = sorted(mem, key=lambda m: o[m])
    lanes = [[order[0]]]
    for m in order[1:]:
        if o[m] - o[lanes[-1][-1]] <= P["bus_lane_mm"]:
            lanes[-1].append(m)
        else:
            lanes.append([m])
    lo_ = [float(np.mean([o[m] for m in ln])) for ln in lanes]
    pitches = [b - a for a, b in zip(lo_[:-1], lo_[1:])]
    snapped, pbar = False, float("nan")
    if pitches:
        base = min(pitches)
        mult = [max(1, int(round(p / base))) for p in pitches]
        pbar = sum(pitches) / sum(mult)
        if all(abs(p - k * pbar) <= P["bus_snap_mm"] for p, k in zip(pitches, mult)):
            snapped = True
            pos = np.r_[0, np.cumsum(mult)] * pbar
            lo_ = list(pos - pos.mean() + np.mean(lo_))
    return {"g": _BSpline(t, coef[:K], 3, extrapolate=False), "lo": lo, "hi": hi, "order": order, "lanes": lanes,
            "lane_off": lo_, "pitches": pitches, "snapped": snapped, "pbar": pbar,
            "o": {m: float(lo_[k]) for k, ln in enumerate(lanes) for m in ln}}


def _bus_split(model, pairs, R, P):
    """Consecutive lanes linked by a real adjacent stretch with about that pitch (and wider than the tracks);
    returns runs of lane indices."""
    lanes, pitches = model["lanes"], model["pitches"]
    runs = [[0]]
    for k, p in enumerate(pitches):
        ok = False
        for a in lanes[k]:
            for b in lanes[k + 1]:
                for mo in pairs.get((min(a, b), max(a, b)), ()):
                    wmin = (R[a]["width_mm"] + R[b]["width_mm"]) / 2 + 0.1
                    if abs(mo - p) <= 0.15 and p >= wmin:
                        ok = True
        if ok:
            runs[-1].append(k + 1)
        else:
            runs.append([k + 1])
    return runs


def _bus_apply(R, F, ref_k, mem, obs, model, P):
    g, lo, hi, o = model["g"], model["lo"], model["hi"], model["o"]
    smax = P["axis_shift_max_mm"]
    blend = P["bus_blend_mm"]
    moves, drop = {}, []
    for m in mem:
        idx, sf, d = obs[m]
        delta = g(np.clip(sf, lo, hi)) + o[m] - d
        r = R[m]
        sm = r["s"][idx]
        wgt = np.clip(np.minimum(sm - sm[0], sm[-1] - sm) / max(blend, 1e-9), 0, 1)
        dd = wgt * delta
        tot = r["shift_mm"][idx] + dd
        if np.percentile(np.abs(tot), 95) > P["bus_shift_p95_mm"]:     # not parallel enough: not in this bus
            drop.append(m)
        clipped = np.abs(tot) > smax
        dd = np.clip(tot, -smax, smax) - r["shift_mm"][idx]               # the hard limit: pitch error there
        moves[m] = (idx, dd, sf, float(np.sum(clipped) * P["axis_out_step_mm"]), (wgt >= 1) & ~clipped)
    if drop:
        return None, drop
    for m, (idx, dd, sf, clip_len, core) in moves.items():
        r = R[m]
        r["bus_clipped_mm"] = clip_len
        bc = np.zeros(len(r["s"]), bool)
        bc[idx[core]] = True
        r["bus_core"] = bc
        Nf = _at(F, sf, "N")
        Nf /= np.maximum(np.hypot(*Nf.T), 1e-12)[:, None]
        r["axis"][idx] += dd[:, None] * Nf
        r["shift_mm"][idx] += dd
        r["status"] = "bus"
    order, lanes = model["order"], model["lanes"]
    # check on the written axes: core samples (full move, not clipped) of a lane against the next lane's axes,
    # where the foot of the normal falls inside that axis
    dev = []
    for k in range(len(lanes) - 1):
        pitch = model["lane_off"][k + 1] - model["lane_off"][k]
        for a in lanes[k]:
            idx, _, sfa, _, core = moves[a]
            for b in lanes[k + 1]:
                _, _, sfb, _, coreb = moves[b]
                if not coreb.any():
                    continue
                both = core & (sfa >= sfb[coreb].min()) & (sfa <= sfb[coreb].max())   # where both are in the bus
                if not both.any():
                    continue
                Fb = _dense(R[b]["axis"])
                sb, db, _ = project(Fb, R[a]["axis"][idx[both]])
                inside = (sb > 0.05) & (sb < Fb["L"] - 0.05)
                dev += list(np.abs(np.abs(db[inside]) - pitch))
    chk = [float(np.percentile(dev, 95)), float(np.max(dev))] if dev else None
    return {"members": [int(R[m]["chain"]) for m in order], "ref": int(R[ref_k]["chain"]),
            "pitch_check_p95_max_mm": chk,
            "lanes": [[int(R[m]["chain"]) for m in ln] for ln in lanes],
            "offsets_mm": [float(o[m]) for m in order], "pitches_meas_mm": [float(p) for p in model["pitches"]],
            "pitch_mm": float(model["pbar"]) if model["snapped"] else float(np.median(model["pitches"])),
            "uniform": model["snapped"], "len_mm": float(hi - lo), "_idx": [int(m) for m in order]}, []


def _obstacle_dist(A, N, comp, tree, X, comp_pts, R, w_pts=None):
    """Nearest scan edge of another copper component on the left (+N) and right of each sample."""
    n = len(A)
    dl, dr = np.full(n, np.inf), np.full(n, np.inf)
    lists = tree.query_ball_point(A, R)
    ii = np.repeat(np.arange(n), [len(x) for x in lists])
    jj = np.fromiter((j for x in lists for j in x), int, count=len(ii))
    if comp_pts is not None:
        m = (comp_pts[jj] != comp) & (comp_pts[jj] > 0)
        ii, jj = ii[m], jj[m]
    if w_pts is not None:                     # only edges seen on the scan: across ink the gap is unknown (Task 11)
        m = w_pts[jj] > 0
        ii, jj = ii[m], jj[m]
    if len(ii):
        v = X[jj] - A[ii]
        dist = np.hypot(*v.T)
        side = np.einsum("ij,ij->i", v, N[ii])
        np.minimum.at(dl, ii[side >= 0], dist[side >= 0])
        np.minimum.at(dr, ii[side < 0], dist[side < 0])
    return dl, dr


def _clearance(r, tree, X, comp_pts, P, journal, w_pts=None):
    """Keep axis +- set half-width >= axis_clear_mm from other copper: shift (|total shift| <= axis_shift_max_mm),
    then narrower set widths per segment (journal, at most axis_narrow_max_mm below the measured width), else manual
    review.  Three passes (the side distances are along the normal, the exact check is Euclidean).  Sets
    r["clear_min_mm"]."""
    clr, smax = P["axis_clear_mm"], P["axis_shift_max_mm"]
    Rq = max(sg["width_mm"] for sg in r["segments"]) / 2 + clr + smax + 0.1
    seg_of = np.zeros(len(r["s"]), int)
    for k, sg in enumerate(r["segments"]):
        seg_of[(r["s"] >= sg["s0"] - 1e-9)] = k
    ksm = max(1, int(round(0.5 / P["axis_out_step_mm"])))
    for it in range(3):
        A0 = r["axis"].copy()
        _, N = _normals(A0)
        dl, dr = _obstacle_dist(A0, N, r["comp"], tree, X, comp_pts, Rq, w_pts)
        sh0 = r["shift_mm"].copy()

        core = r.get("bus_core")

        def band():
            hs = r["half_set_mm"]
            lo_, hi_ = np.maximum(hs + clr - dr, -smax - sh0), np.minimum(dl - hs - clr, smax - sh0)
            if core is not None:                        # a bus keeps its pitch: no shift there, only narrowing
                ok0 = (lo_ <= 1e-9) & (hi_ >= -1e-9)
                lo_ = np.where(core, np.where(ok0, 0.0, 1.0), lo_)
                hi_ = np.where(core, 0.0, hi_)
            return lo_, hi_
        lo, hi = band()
        if it == 0:
            for _ in range(len(WIDTH_SET_MM)):
                bad = lo > hi + 1e-9
                if not bad.any():
                    break
                changed = False
                for k in np.unique(seg_of[bad]):
                    sg = r["segments"][k]
                    nw = _set_below(sg["width_mm"])
                    if nw is None or nw < sg["width_meas_mm"] - P["axis_narrow_max_mm"] - 1e-9:
                        continue
                    journal.append({"chain": r["chain"], "segment": int(k), "from_mm": sg["width_mm"], "to_mm": nw,
                                    "width_meas_mm": sg["width_meas_mm"]})
                    sg["width_mm"] = nw
                    changed = True
                if not changed:
                    break
                _set_profile(r)
                lo, hi = band()
        feas = lo <= hi + 1e-9
        delta = np.where(feas, np.clip(0.0, lo, hi), 0.0)
        if not np.any(np.abs(delta) > 1e-4):
            break
        for _ in range(3):                                    # smooth, keep inside the feasible band
            sm = _ndi.gaussian_filter1d(delta, ksm, mode="nearest")
            sm = np.where(np.abs(delta) > np.abs(sm), delta, sm)
            delta = np.where(feas, np.clip(sm, lo, hi), 0.0)
        r["axis"] = A0 + delta[:, None] * N
        r["shift_mm"] = sh0 + delta
    _, N1 = _normals(r["axis"])
    dl, dr = _obstacle_dist(r["axis"], N1, r["comp"], tree, X, comp_pts, Rq, w_pts)
    gap = np.minimum(dl, dr) - r["half_set_mm"]
    r["clear_min_mm"] = float(gap.min()) if np.isfinite(gap).any() else None
    viol = gap < clr - 1e-3
    r["clear_viol_mm"] = float(np.sum(viol) * P["axis_out_step_mm"])
    if viol.any():
        i = int(np.argmin(gap))
        r["reasons"].append("clearance %.3f mm < %.2f at (%.2f, %.2f), %.1f mm of track"
                            % (gap[i], clr, r["axis"][i, 0], r["axis"][i, 1], r["clear_viol_mm"]))
        r["clear_at"] = r["axis"][i].tolist()


# ---------------------------------------------------------------- the whole region
def _jac(to_mm, at):
    h = 5.0
    at = np.asarray(at, float)
    jx = (to_mm(np.atleast_2d(at + [h, 0])) - to_mm(np.atleast_2d(at - [h, 0])))[0] / (2 * h)
    jy = (to_mm(np.atleast_2d(at + [0, h])) - to_mm(np.atleast_2d(at - [0, h])))[0] / (2 * h)
    return np.c_[jx, jy]


def fit_axes(edges, chains, to_mm, params=None, sigma_mm=None, log=None):
    """Axes of all chains of a region.
    edges   copper_edges() output (scan px).
    chains  [{"id", "role" track|pad_stub|pad_pour, "px" (M, 2) skeleton path scan px, "width_mm" (graph, DT),
              "comp", "ends": [{"kind" pad|junction|pour|tip, "xy_px", "r_mm" (end disc), "r_pad_mm", "pad"}] x 2,
              "internal": [{"xy_px", "r_mm"}] (through-junctions)}]
    to_mm   scan px -> Roland mm (sc.register Warp.apply); edges and skeletons are mapped BEFORE any fitting.
    sigma_mm  edge noise for s = N sigma^2; None -> measured on long straights (median), fallback
              axis_sigma_default_mm.
    Returns {"chains": [result], "buses", "narrowed", "manual", "sigma", "stats"} (numpy arrays inside)."""
    P = {**AXIS_PARAMS, **(params or {})}
    px = np.asarray(edges["px"], float).reshape(-1, 2)
    X = np.asarray(to_mm(px), float).reshape(-1, 2) if len(px) else np.zeros((0, 2))
    ref_px = px.mean(axis=0) if len(px) else np.zeros(2)
    A = _jac(to_mm, ref_px)
    mm_px = float(math.sqrt(abs(np.linalg.det(A))))
    G = np.asarray(edges["grad"], float).reshape(-1, 2) @ np.linalg.inv(A)
    G /= np.maximum(np.hypot(*G.T), 1e-12)[:, None]
    w = np.asarray(edges["w"], float)
    comp_pts = None if edges.get("comp") is None else np.asarray(edges["comp"])
    tree_all = _KDTree(X) if len(X) else None

    C = []
    for ch in chains:
        c = dict(ch)
        c["pts"] = np.asarray(to_mm(np.asarray(ch["px"], float)), float).reshape(-1, 2)
        c["h0"] = max(float(ch.get("width_mm") or 0.4) / 2, 0.1)
        ends = []
        for e in ch["ends"]:
            e2 = dict(e)
            e2["xy"] = None if e.get("xy_px") is None else np.asarray(to_mm(np.atleast_2d(e["xy_px"])), float)[0]
            e2["r"] = float(e.get("r_mm", e.get("r_cap_mm", 0.0)) or 0.0)
            if e.get("r_pad_mm") is not None:
                e2["r_pad"] = float(e["r_pad_mm"])
            ends.append(e2)
        c["ends"] = ends
        c["internal"] = [{"xy": np.asarray(to_mm(np.atleast_2d(e["xy_px"])), float)[0], "r": float(e.get("r_mm", 0))}
                         for e in ch.get("internal", ())]
        C.append(c)
    # ownership: each edge point belongs to the chain with the nearest skeleton point
    owner = np.full(len(X), -1)
    if C and len(X):
        sk = np.concatenate([c["pts"] for c in C])
        sk_own = np.concatenate([np.full(len(c["pts"]), k) for k, c in enumerate(C)])
        dist, j = _KDTree(sk).query(X, distance_upper_bound=3.0)
        ok = np.isfinite(dist)
        owner[ok] = sk_own[j[ok]]
    groups = {}
    for i, k in enumerate(owner):
        if k >= 0:
            groups.setdefault(int(k), []).append(i)
    groups = {k: np.asarray(v) for k, v in groups.items()}
    empty = np.zeros(0, int)

    # pass 1: references, observations, noise on long straights
    pre = {}
    sig_win = []
    for k, c in enumerate(C):
        if c["role"] != "track":
            continue
        ref = ref_curve(c["pts"], P["axis_ref_step_mm"])
        idx = groups.get(k, empty)
        cp = None if comp_pts is None else comp_pts[idx]
        ob = _obs(ref, X[idx], G[idx], cp, c, P)
        pre[k] = (ref, idx, ob)
        s, d, side, ok, _, _ = ob
        sig_win += straight_sigmas(ref, s[ok], d[ok], side[ok], w[idx][ok], P)
    if sigma_mm is None:
        sigma_mm = float(np.median(sig_win)) if len(sig_win) >= 5 else P["axis_sigma_default_mm"]
    sigma = {"sigma_mm": float(sigma_mm), "sigma_px": float(sigma_mm / mm_px), "windows": len(sig_win),
             "p10_p50_p90_mm": [float(v) for v in np.percentile(sig_win, [10, 50, 90])] if sig_win else None,
             "mm_px": mm_px}
    log and log(f"axis: sigma {sigma_mm:.4f} mm ({sigma['sigma_px']:.2f} px) from {len(sig_win)} straight windows")

    # pass 2: fits
    R = []
    for k, c in enumerate(C):
        if c["role"] == "track":
            ref, idx, ob = pre[k]
            fr = fit_chain_axis(ref, ob, w[idx], c, sigma_mm, P)
            r = _assemble(c, ref, fr, P)
        else:
            idx = groups.get(k, empty)
            r = {"chain": c["id"], "role": c["role"], "comp": c.get("comp"), "reasons": [], "bus": None,
                 "len_mm": float(_cum(c["pts"])[-1]) if len(c["pts"]) > 1 else 0.0}
            if c["role"] == "pad_stub":
                r["status"] = "pad"
                r["pad_shape"] = pad_shape(c, X[idx], w[idx], None if comp_pts is None else comp_pts[idx], P)
            else:
                r["status"] = "pad_pour"
                r["pads"] = [e.get("pad") for e in c["ends"] if e["kind"] == "pad"]
                r["pours"] = [e.get("pour") for e in c["ends"] if e["kind"] == "pour"]
        R.append(r)

    # buses
    stretches = find_buses(R, P)
    buses = fit_buses(R, stretches, P)
    for b in buses:
        b.pop("_idx", None)

    # clearance
    narrowed = []
    if tree_all is not None:
        for r in R:
            if r["role"] == "track":
                _clearance(r, tree_all, X, comp_pts, P, narrowed, w)

    # manual review
    manual = []
    lim = P["axis_manual_sigma_px"] * mm_px
    for r in R:
        if r["role"] != "track":
            continue
        r["sigma_px"] = float(r["sigma_mm"] / mm_px) if np.isfinite(r["sigma_mm"]) else None
        why = []
        if np.isfinite(r["sigma_mm"]) and r["sigma_mm"] > lim:
            why.append("sigma %.2f px > %.1f px" % (r["sigma_px"], P["axis_manual_sigma_px"]))
        if r["far_mm"] >= 0.5:
            why.append("axis %.2f mm off the skeleton over %.1f mm" % (r["c_max_mm"], r["far_mm"]))
        if r.get("clear_viol_mm"):
            why.append([x for x in r["reasons"] if x.startswith("clearance")][-1])
        if why:
            r["status"] = "manual"
            r["reasons"] = [x for x in r["reasons"] if not x.startswith("clearance")] + why
            manual.append({"chain": r["chain"], "reasons": why,
                           "at": r.get("clear_at") or r["axis"][len(r["axis"]) // 2].tolist()})
    stats = {"tracks": sum(r["role"] == "track" for r in R),
             "edges_source": sum(r.get("source") == "edges" for r in R),
             "skeleton_source": sum(r.get("source") == "skeleton" for r in R),
             "pads": sum(r["role"] == "pad_stub" for r in R), "pad_pour": sum(r["role"] == "pad_pour" for r in R),
             "buses": len(buses), "bus_members": sum(len(b["members"]) for b in buses),
             "steps": sum(len(r.get("steps", [])) for r in R), "narrowed": len(narrowed), "manual": len(manual),
             "stretches": len(stretches)}
    return {"chains": R, "buses": buses, "narrowed": narrowed, "manual": manual, "sigma": sigma, "stats": stats}


# ---------------------------------------------------------------- region run (graph.json of Task 9a -> axes.json)
def board_chains(gdoc, gz):
    """fit_axes chains from a Task 9a graph document and its npz (full pixel paths)."""
    nodes = gdoc["nodes"]
    pads = {p["id"]: p for p in gdoc["pads"]}
    ptr, epx = gz["edge_ptr"], gz["edge_px"]
    out = []
    for c in gdoc["chains"]:
        parts = []
        for eid, rev in c["edges"]:
            p = np.asarray(epx[ptr[eid]:ptr[eid + 1]], float)
            p = p[::-1] if rev else p
            if parts and len(p) and np.hypot(*(parts[-1][-1] - p[0])) < 1e-9:
                p = p[1:]
            parts.append(p)
        px = np.concatenate(parts) if parts else np.zeros((0, 2))
        ends = []
        for e in c["ends"]:
            n = nodes[e["node"]]
            d = {"kind": e["kind"], "node": e["node"], "xy_px": n["px"],
                 "r_mm": float(n["r_mm"]) if e["kind"] == "junction" else 0.0}
            if e["kind"] == "pad" and e.get("pad") in pads:
                q = pads[e["pad"]]
                d.update(pad=e["pad"], xy_px=q["px"], r_mm=q["r_cap_mm"], r_pad_mm=q["r_pad_mm"])
            if e["kind"] == "pour":
                d.update(pour=e.get("pour"))
            ends.append(d)
        internal = [{"xy_px": nodes[k]["px"], "r_mm": float(nodes[k]["r_mm"])} for k in c["nodes"][1:-1]
                    if nodes[k]["px"] is not None]
        out.append({"id": c["id"], "role": c["role"], "px": px, "width_mm": c["width_mm"], "comp": c["comp"],
                    "ends": ends, "internal": internal, "edges": [int(e[0]) for e in c["edges"]],
                    "nodes": c["nodes"], "contested": c.get("contested", [])})
    return out


def _axes_step(gray, copper, ink, comp, origin, chains, warp_json, params):
    from . import register
    warp = register.Warp.load(warp_json)
    edges = copper_edges(gray, copper, ink, origin=origin, comp=comp, params=params)
    res = fit_axes(edges, chains, warp.apply, params=params, log=print)
    return {"edges": edges, "res": res}


def _r4(v):
    return None if v is None or (isinstance(v, float) and not np.isfinite(v)) else round(float(v), 4)


def _chain_doc(r, ch):
    d = {"chain": r["chain"], "role": r["role"], "status": r["status"], "reasons": r["reasons"], "bus": r["bus"],
         "edges": ch["edges"], "nodes": ch["nodes"], "comp": ch["comp"], "contested": ch["contested"],
         "ends": [{k: e.get(k) for k in ("kind", "node", "pad", "pour") if e.get(k) is not None} for e in ch["ends"]],
         "len_mm": _r4(r["len_mm"])}
    if r["role"] == "pad_stub":
        sh = r.get("pad_shape")
        d["pad_shape"] = None if sh is None else {k: (_r4(v) if isinstance(v, float) else
                                                      [_r4(x) for x in v] if isinstance(v, list) else v)
                                                  for k, v in sh.items()}
        return d
    if r["role"] == "pad_pour":
        d.update(pads=r.get("pads"), pours=r.get("pours"))
        return d
    sh = np.abs(r["shift_mm"])
    d.update(source=r["source"], width_mm=r["width_mm"], width_meas_mm=_r4(r["width_meas_mm"]),
             segments=[{k: _r4(v) for k, v in sg.items()} for sg in r["segments"]],
             steps=[{"s": _r4(st["s"]), "xy": [_r4(x) for x in st["xy"]], "from_mm": st["from_mm"],
                     "to_mm": st["to_mm"], "taper_mm": _r4(st["taper_mm"]), "taper_meas_mm": _r4(st["taper_meas_mm"])}
                    for st in r["steps"]],
             sigma_mm=_r4(r["sigma_mm"]), sigma_px=_r4(r.get("sigma_px")), n_obs=r["n_obs"], n_obs_ink0=r["n_ink0"],
             cover=[_r4(v) for v in r["cover"]], rejected=r["rejected"],
             shift_p95_mm=_r4(np.percentile(sh, 95)), shift_max_mm=_r4(sh.max()),
             c_max_mm=_r4(r["c_max_mm"]), far_mm=_r4(r["far_mm"]),
             fitdev_p95_mm=_r4(np.percentile(r["fitdev"], 95)) if r.get("fitdev") is not None and len(r["fitdev"])
             else None,
             clear_min_mm=_r4(r.get("clear_min_mm")),
             s=np.round(r["s"], 4).tolist(), axis=np.round(r["axis"], 4).tolist(),
             half_mm=np.round(r["half_mm"], 4).tolist(), half_set_mm=np.round(r["half_set_mm"], 4).tolist(),
             shift_mm=np.round(r["shift_mm"], 4).tolist())
    return d


AX_COLORS = {"auto": (60, 170, 0), "bus": (220, 110, 0), "manual": (0, 0, 230), "pad": (0, 140, 255),
             "skeleton": (160, 0, 160)}


def overlay_axes(res, chains, edges, gray, origin, shape, mm_to_px, box=None, scale=2, dots=False):
    """Scan (dimmed) with each track drawn as axis +- set half-width (green auto, orange bus, red manual, purple
    skeleton fallback), steps (magenta), pad shapes (orange circle + finger); dots: edge observations (cyan, ink-zero
    grey)."""
    ox, oy = origin
    H, W = shape
    if box is None:
        box = (int(ox), int(oy), int(ox) + W, int(oy) + H)
    x0, y0, x1, y1 = box
    v = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR).astype(float) * 0.6 + 100
    v = cv2.resize(v.astype(np.uint8), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)

    def tp(q):
        q = np.atleast_2d(q)
        return np.round((q - [x0, y0] + 0.5) * scale - 0.5).astype(np.int32)

    def vis(q):
        q = np.atleast_2d(q)
        return ((q[:, 0] >= x0 - 5) & (q[:, 0] <= x1 + 5) & (q[:, 1] >= y0 - 5) & (q[:, 1] <= y1 + 5)).any()
    if dots:
        e = edges["px"]
        m = (e[:, 0] >= x0) & (e[:, 0] < x1) & (e[:, 1] >= y0) & (e[:, 1] < y1)
        for q, ww in zip(tp(e[m]), edges["w"][m]):
            cv2.circle(v, tuple(int(a) for a in q), max(1, scale // 4), (230, 230, 0) if ww > 0 else (150, 150, 150), -1)
    lw = max(1, scale // 3)
    for r in res["chains"]:
        if r["role"] == "track":
            A = mm_to_px(r["axis"])
            if not vis(A):
                continue
            col = AX_COLORS["skeleton"] if r["source"] == "skeleton" else AX_COLORS.get(r["status"], (0, 0, 0))
            _, N = _normals(r["axis"])
            for sd in (1, -1):
                Q = mm_to_px(r["axis"] + sd * r["half_set_mm"][:, None] * N)
                cv2.polylines(v, [tp(Q)], False, col, lw, cv2.LINE_AA)
            cv2.polylines(v, [tp(A)], False, col, max(1, lw // 2), cv2.LINE_AA)
            for st in r["steps"]:
                cv2.circle(v, tuple(int(a) for a in tp(mm_to_px(np.array(st["xy"])))[0]), 3 * scale, (255, 0, 255),
                           lw, cv2.LINE_AA)
        elif r["role"] == "pad_stub" and r.get("pad_shape"):
            sh = r["pad_shape"]
            c0 = np.array(sh["center"])
            if not vis(mm_to_px(c0)):
                continue
            u = np.array([math.cos(math.radians(sh["dir_deg"])), math.sin(math.radians(sh["dir_deg"]))])
            mpx = float(np.hypot(*(mm_to_px(c0 + [1, 0]) - mm_to_px(c0))[0]))
            cv2.circle(v, tuple(int(a) for a in tp(mm_to_px(c0))[0]), int(round(sh["r_pad_mm"] * mpx * scale)),
                       AX_COLORS["pad"], lw, cv2.LINE_AA)
            a = tp(mm_to_px(c0))[0]
            b = tp(mm_to_px(c0 + u * max(sh["reach_mm"] - sh["finger_w_mm"] / 2, 0)))[0]
            cv2.line(v, tuple(int(x) for x in a), tuple(int(x) for x in b), AX_COLORS["pad"],
                     max(1, int(round(sh["finger_w_mm"] * mpx * scale))), cv2.LINE_AA)
    return v


def run(name="synth", graph_json=None, graph_npz=None, joins_npz=None, mask_npz=None, out_dir=None, cache_dir=None,
        images=True, log=print, warp_json=None):
    import json
    import pathlib
    import sys
    from . import geom, pipeline, register
    from .euro import similarity_matrix
    synth = pathlib.Path(__file__).resolve().parents[1]
    work = synth / "work"
    stem = "" if name == "synth" else f"{name}-"
    graph_json = pathlib.Path(graph_json or work / ("graph.json" if name == "synth" else f"graph-{name}.json"))
    graph_npz = pathlib.Path(graph_npz or graph_json.with_suffix(".npz"))
    joins_npz = pathlib.Path(joins_npz or work / "joins.npz")
    mask_npz = pathlib.Path(mask_npz or work / "mask.npz")
    out = pathlib.Path(out_dir or work)
    out.mkdir(parents=True, exist_ok=True)
    warp_json = pathlib.Path(warp_json or register.WARP_JSON)
    G = json.loads(graph_json.read_text())
    gz = np.load(graph_npz)
    jz = np.load(joins_npz)
    mz = np.load(mask_npz)
    origin = tuple(int(v) for v in G["origin_px"])
    for nm, z in (("graph.npz", gz), ("joins.npz", jz), ("mask.npz", mz)):
        if str(z["frame"]) != "scan_px" or str(z["scan_sha256"]) != geom.SCAN_SHA256:
            raise ValueError(f"{nm}: frame / scan SHA mismatch")
        if tuple(int(v) for v in z["origin"]) != origin:
            raise ValueError(f"{nm}: origin {tuple(z['origin'])} != graph {origin}")
    H, W = G["shape_px"]
    scan = geom.load_scan()
    g3 = cv2.medianBlur(scan, geom.MEDIAN)[origin[1]:origin[1] + H, origin[0]:origin[0] + W].astype(float)
    chains = board_chains(G, gz)
    params = dict(AXIS_PARAMS)
    t0 = __import__("time").time()
    o = pipeline.step(f"axes-{name}", {"gray": g3, "copper": jz["joined"], "ink": mz["ink"], "comp": gz["comp"],
                                       "origin": origin, "chains": chains, "warp_json": warp_json,
                                       "params": params},
                      _axes_step, cache_dir=cache_dir, log=log, code_deps=(sys.modules[__name__], geom))
    edges, res = o["edges"], o["res"]
    log and log(f"axes: {res['stats']} ({__import__('time').time() - t0:.1f} s)")

    # numbers
    T = [r for r in res["chains"] if r["role"] == "track"]
    TE = [r for r in T if r["source"] == "edges"]
    sh = np.concatenate([np.abs(r["shift_mm"]) for r in TE]) if TE else np.zeros(1)
    fd = np.concatenate([r["fitdev"] for r in TE if r.get("fitdev") is not None]) if TE else np.zeros(0)
    cc = np.concatenate([np.abs(r["c"]) for r in TE]) if TE else np.zeros(0)
    seg_w = [sg["width_mm"] for r in T for sg in r["segments"]]
    ch_w = [r["width_mm"] for r in T]
    dmeas = np.array([sg["width_meas_mm"] - sg["width_mm"] for r in TE for sg in r["segments"]])
    reasons = {}
    for m in res["manual"]:
        for x in m["reasons"]:
            key = x.split(" ")[0]
            reasons[key] = reasons.get(key, 0) + 1
    clear = np.array([r["clear_min_mm"] for r in T if r.get("clear_min_mm") is not None])
    numbers = {
        "sigma": res["sigma"],
        "shift_p95_mm": float(np.percentile(sh, 95)), "shift_p50_mm": float(np.median(sh)),
        "shift_max_mm": float(sh.max()),
        "shift_chains": sum(bool(np.any(r["shift_mm"] != 0)) for r in TE),
        "fitdev_p50_p95_max_mm": [float(v) for v in np.percentile(fd, [50, 95, 100])] if len(fd) else None,
        "c_p50_p95_max_mm": [float(v) for v in np.percentile(cc, [50, 95, 100])] if len(cc) else None,
        "tracks": len(T), "tracks_edges": len(TE), "tracks_skeleton": len(T) - len(TE),
        "skeleton_reasons": {k: sum(1 for r in T if r["source"] == "skeleton" and r["reasons"] and
                                    r["reasons"][0].startswith(k)) for k in ("short", "few")},
        "track_len_mm": float(sum(r["len_mm"] for r in T)),
        "widths_chain": {f"{w:g}": ch_w.count(w) for w in WIDTH_SET_MM},
        "widths_segment": {f"{w:g}": seg_w.count(w) for w in WIDTH_SET_MM},
        "width_meas_minus_set_mm": [float(v) for v in np.percentile(dmeas, [5, 50, 95])] if len(dmeas) else None,
        "buses": len(res["buses"]), "bus_members": res["stats"]["bus_members"],
        "bus_sizes": {str(k): sum(len(b["members"]) == k for b in res["buses"])
                      for k in sorted({len(b["members"]) for b in res["buses"]})},
        "steps": res["stats"]["steps"], "narrowed": len(res["narrowed"]), "manual": len(res["manual"]),
        "manual_reasons": reasons,
        "clear_min_p5_mm": float(np.percentile(clear, 5)) if len(clear) else None,
        "clear_violations": int(np.sum(clear < AXIS_PARAMS["axis_clear_mm"] - 1e-3)),
        "pad_stubs": sum(r["role"] == "pad_stub" for r in res["chains"]),
        "pad_stub_ovals": sum(1 for r in res["chains"] if r["role"] == "pad_stub" and r.get("pad_shape")
                              and r["pad_shape"]["oval"]),
        "pad_pour": sum(r["role"] == "pad_pour" for r in res["chains"]),
        "edge_points": int(len(edges["w"])), "edge_points_ink0": int(np.sum(edges["w"] == 0)),
    }
    from .graph import _rel, _sha
    inputs = {k: {"path": _rel(p), "sha256": _sha(p)} for k, p in
              (("graph_json", graph_json), ("graph_npz", graph_npz), ("joins_npz", joins_npz), ("mask_npz", mask_npz),
               ("warp", warp_json), ("params", synth / "data" / "params.json"),
               ("fit_code", pathlib.Path(__file__)))}
    inputs["scan"] = {"path": _rel(geom.SCAN), "sha256": geom.SCAN_SHA256}
    by_id = {c["id"]: c for c in chains}
    doc = {"frame": "roland_mm", "task": "9b", "region": name, "origin_px": list(origin), "inputs": inputs,
           "params": {k: (list(v) if isinstance(v, tuple) else v) for k, v in AXIS_PARAMS.items()},
           "width_set_mm": list(WIDTH_SET_MM), "numbers": numbers, "stats": res["stats"],
           "buses": res["buses"], "narrowed": res["narrowed"], "manual": res["manual"],
           "chains": [_chain_doc(r, by_id[r["chain"]]) for r in res["chains"]],
           "notes": {
               "axis": "axis = smoothed skeleton + c(s) normal (c from both 50 % tone edges, |c| <= axis_shift_max_mm), "
                       "then bus guide + offset and clearance shifts; s = arc length of the smoothed skeleton; "
                       "shift_mm = total normal shift from it; points every axis_out_step_mm",
               "half": "half_mm = measured half-width model (segments + measured ramps); half_set_mm = set width / 2 "
                       "with tapers of axis_taper_mm at real steps (one zone of the same net, Task 10)",
               "status": "auto | bus | manual (reasons) for tracks; pad (pad_stub: pad_shape, build as a pad) | "
                         "pad_pour (pad in a pour, Task 10); source edges | skeleton (too few edge observations: "
                         "skeleton axis, graph width)",
               "pad_shape": "center = pad centre, dir_deg towards the stub tip, reach_mm = copper extent along it, "
                            "finger_w_mm = cross width of the finger beyond the pad disc, oval if finger >= 1.6 r_pad"}}
    (out / f"{stem}axes.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    np.savez_compressed(out / f"{stem}axes-edges.npz", frame="scan_px", origin=np.array(origin),
                        scan_sha256=geom.SCAN_SHA256, px=edges["px"], w=edges["w"],
                        comp=edges["comp"] if edges["comp"] is not None else np.zeros(0))
    if images:
        warp = register.Warp.load(warp_json)
        A, t = similarity_matrix(warp)
        Ai = np.linalg.inv(A)
        m2p = lambda q: (np.asarray(q, float).reshape(-1, 2) - t) @ Ai.T          # noqa: E731
        cv2.imwrite(str(out / f"{stem}axes-overview.png"),
                    overlay_axes(res, chains, edges, scan, origin, (H, W), m2p, scale=2))
        frag = out / f"{stem}axes-frag"
        frag.mkdir(exist_ok=True)
        for f_ in frag.glob("*.png"):
            f_.unlink()
        for nm, at, half, sc_ in axes_fragments(res, m2p, origin, (H, W)):
            x, y = int(round(at[0])), int(round(at[1]))
            box = (max(x - half, origin[0]), max(y - half, origin[1]), min(x + half, origin[0] + W),
                   min(y + half, origin[1] + H))
            a = cv2.cvtColor(cv2.medianBlur(scan, 3)[box[1]:box[3], box[0]:box[2]], cv2.COLOR_GRAY2BGR)
            a = cv2.resize(a, None, fx=sc_, fy=sc_, interpolation=cv2.INTER_NEAREST)
            b = overlay_axes(res, chains, edges, scan, origin, (H, W), m2p, box=box, scale=sc_, dots=True)
            cv2.imwrite(str(frag / f"{nm}.png"), np.hstack([a, np.full((a.shape[0], 6, 3), 255, np.uint8), b]))
    return res, doc


def axes_fragments(res, m2p, origin, shape, n_each=4):
    """VCO window, the largest buses, steps, manual reviews, narrowed tracks, pad stubs (evenly spread)."""
    ox, oy = origin
    H, W = shape
    out = []
    if ox <= 2900 < ox + W and oy <= 2385 < oy + H:
        out.append(("vco", (2900, 2385), 230, 3))
    by = {r["chain"]: r for r in res["chains"]}

    def spread(items, k):
        return [items[int(i)] for i in np.linspace(0, len(items) - 1, k).round()] if len(items) > k else items
    for b in sorted(res["buses"], key=lambda b: (-len(b["members"]), -b["len_mm"]))[:n_each]:
        P_ = np.concatenate([m2p(by[m]["axis"]) for m in b["members"]])
        c = P_.mean(axis=0)
        half = int(min(max(np.ptp(P_[:, 0]), np.ptp(P_[:, 1])) / 2 + 15, 120))
        out.append((f"bus-{b['id']}", c, half, 4))
    steps = [(r["chain"], st) for r in res["chains"] if r["role"] == "track" for st in r["steps"]]
    for cid, st in spread(steps, 6):
        out.append((f"step-{cid}", m2p(np.array(st["xy"]))[0], 30, 7))
    for m in spread(res["manual"], 6):
        out.append((f"manual-{m['chain']}", m2p(np.array(m["at"]))[0], 30, 7))
    nar = sorted({j["chain"] for j in res["narrowed"]})
    for cid in spread(nar, n_each):
        r = by[cid]
        out.append((f"narrowed-{cid}", m2p(r["axis"][len(r["axis"]) // 2])[0], 30, 7))
    ps = [r for r in res["chains"] if r["role"] == "pad_stub" and r.get("pad_shape")]
    for r in spread(ps, 3):
        out.append((f"pad-stub-{r['chain']}", m2p(np.array(r["pad_shape"]["center"]))[0], 22, 7))
    return out


def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Task 9b: axis and width from both copper edges, buses (Roland mm)")
    ap.add_argument("--name", default="synth")
    for k in ("graph-json", "graph-npz", "joins-npz", "mask-npz", "out", "warp"):
        ap.add_argument(f"--{k}")
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args(argv)
    res, doc = run(a.name, a.graph_json, a.graph_npz, a.joins_npz, a.mask_npz, a.out, images=not a.no_images,
                   warp_json=a.warp)
    print(json.dumps(doc["numbers"], ensure_ascii=False, indent=1))


# ==================================================================================================== Task 9c
# Arcs and ends: axis (9b, Roland mm) -> curvature-limited curve -> G1 chain of biarcs -> KiCad arcs / segments.
#
# fit_track(axis, width, ends)                     one chain, from end 0 to end 1
#   trim      pad / junction ends: the trailing axis samples inside the anchor disc (r: pad copper radius, junction
#             DT radius) are dropped -- inside the pad the skeleton only hooks towards the centre.
#   resample  uniform arc_step_mm.
#   limit     limit_curvature: Whittaker smoother (second differences), global lambda from the denoise cut-off
#             wavelength arc_denoise_mm (takes out the sub-mm wave the 9b P-spline keeps from the edge noise), then
#             lambda raised x arc_lam_grow around every sample whose curvature exceeds kappa_max = 1/(1.5 w) (less
#             a margin), until none does.  BEFORE any arc is built; w = set width of the segment (wider one at a step).
#   cut       end at an anchor: from the end backwards, the first sample from which the anchor lies ahead within
#             arc_cut_deg of the tangent and a connector is possible (search back <= arc_cut_back_mm):
#               arc       one tangent arc to the anchor (R = n / (2 sin phi) >= 1.5 w; turn 2 phi <= 80 deg);
#               straight  a straight run along the tangent ending within reach (arc_reach_frac x r) of the anchor;
#             else (counted): arc+straight (an arc of R = 1.5 w turning until it points at the anchor, then straight,
#             G1), else kink (a straight piece to the anchor: a kink of phi <= 40 deg at the cut point).
#             pour end: a straight run of arc_pour_ext_mm along the end tangent into the pour.  tip: nothing.
#   biarcs    greedy: from each break the longest span whose biarc (equal tangent lengths, tangents of the limited
#             curve) is within arc_tol_mm of the curve both ways and whose arcs keep |kappa| <= kappa_max; forced
#             breaks at width steps (and bus core ends).  G1 by construction.
#   flat      an arc with sagitta < arc_flat_mm becomes a segment only when the actual kinks it makes with both
#             neighbours stay <= arc_flat_deg (so a join never exceeds 0.05 deg from flattening).
#   widths    pieces take the set width of their segment; a step is a break between two pieces and one taper
#             polygon of the same chain (zone, Task 10) of length taper_mm (9b).
# fit_tracks(chains, buses)                         a region: buses first (reference fitted once, with the curvature
#   limits of all members on their offsets; member cores = exact parallel offsets of the reference pieces --
#   concentric arcs -- joined G1 to the member's own fit outside the core), then the other chains.
# Measures: join_kinks (deg), curvature_jumps |dkappa| (1/mm), parasitic_arcs (short arcs with a small turn between
# longer neighbours).  Thresholds measured on the VCO and pilot-2 windows (work/reports/task-9c.md) and fixed in
# data/params.json before the whole board.
from scipy.linalg import solveh_banded as _solveh_banded

ARC_PARAMS = {
    "arc_tol_mm": 0.08,
    "arc_flat_mm": 0.003,
    "arc_flat_deg": 0.05,
    "arc_r_min_w": 1.5,
    "arc_step_mm": 0.05,
    "arc_denoise_mm": 2.0,
    "arc_kappa_margin": 0.05,
    "arc_r_guard": 0.005,
    "arc_lam_grow": 4.0,
    "arc_repair_iters": 40,
    "arc_cut_deg": 40.0,
    "arc_cut_back_mm": 3.0,
    "arc_reach_frac": 0.6,
    "arc_pour_ext_mm": 0.6,
    "arc_free_end_dev_mm": 0.15,
    "arc_ref_dev_mm": 0.03,
    "arc_pad_ring_w": 1.5,
    "arc_short_link_mm": 3.0,
    "arc_eps_mm": 0.036,
    "arc_min_piece_mm": 0.01,
    "arc_bus_core_tol_mm": 0.03,
    "arc_bus_end_margin_mm": 1.0,
    "arc_bus_min_len_mm": 4.0,
    "arc_bus_end_deg": 3.0,
    "arc_par_len_mm": 0.3,
    "arc_par_turn_deg": 1.0,
    "arc_par_ratio": 2.0,
    "arc_dk_max": 1.0,
}
KICAD_PY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"


def _AP(params):
    return {**ARC_PARAMS, **(params or {})}


# ---------------------------------------------------------------- curvature-limited curve
def _whittaker(P, lam, w=None):
    """argmin sum w_i |Q_i - P_i|^2 + sum lam_i |Q_i - 2 Q_i+1 + Q_i+2|^2 (lam per second difference, (n-2,))."""
    n = len(P)
    if n < 3:
        return np.array(P, float)
    lam = np.asarray(lam, float)
    w = np.ones(n) if w is None else np.asarray(w, float)
    d0 = w.copy()
    d1 = np.zeros(n - 1)
    d0[:-2] += lam
    d0[1:-1] += 4 * lam
    d0[2:] += lam
    d1[:-1] -= 2 * lam
    d1[1:] -= 2 * lam
    ab = np.zeros((3, n))
    ab[0, 2:] = lam
    ab[1, 1:] = d1
    ab[2] = d0
    return _solveh_banded(ab, np.asarray(P, float) * w[:, None])


def _kappa(Q):
    """Signed discrete curvature (+ = left turn) at every sample (turning angle / mean step)."""
    n = len(Q)
    k = np.zeros(n)
    if n < 3:
        return k
    d = np.diff(Q, axis=0)
    L = np.hypot(*d.T)
    th = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    k[1:-1] = np.diff(th) / np.maximum((L[:-1] + L[1:]) / 2, 1e-12)
    k[0], k[-1] = k[1], k[-2]
    return k


def _tangents(Q):
    T = np.gradient(Q, axis=0)
    return T / np.maximum(np.hypot(*T.T), 1e-15)[:, None]


def _lam_for(cut_mm, step):
    return 0.0 if not cut_mm else (cut_mm / (2 * math.pi * step)) ** 4


def _qidx(L, Lv):
    """Index of the sample of a curve (input arc length L per sample, non-decreasing) nearest to Lv."""
    j = int(np.clip(np.searchsorted(L, Lv), 1, len(L) - 1))
    return j if abs(L[j] - Lv) < abs(L[j - 1] - Lv) else j - 1


def _poly_near(P, X, tree=None):
    """Distance from points X to the polyline P (nearest sample, then its two segments)."""
    X = np.atleast_2d(np.asarray(X, float))
    if len(P) < 2:
        return np.hypot(*(X - P[0]).T) if len(P) else np.full(len(X), np.inf)
    tree = tree or _KDTree(P)
    _, j = tree.query(X)
    best = np.full(len(X), np.inf)
    for a_ in (j - 1, j):
        a_ = np.clip(a_, 0, len(P) - 2)
        A_, B_ = P[a_], P[a_ + 1]
        AB = B_ - A_
        t = np.clip(np.einsum("ij,ij->i", X - A_, AB) / np.maximum(np.einsum("ij,ij->i", AB, AB), 1e-24), 0, 1)
        best = np.minimum(best, np.hypot(*(X - A_ - t[:, None] * AB).T))
    return best


def _uniform(Q, Lm, h):
    c = _cum(Q)
    n = max(2, int(math.ceil(c[-1] / h - 1e-9)) + 1)
    t = np.linspace(0, c[-1], n)
    return np.c_[np.interp(t, c, Q[:, 0]), np.interp(t, c, Q[:, 1])], np.interp(t, c, Lm)


def _runs_of(mask):
    e = np.diff(np.r_[0, mask.astype(int), 0])
    return list(zip(np.where(e == 1)[0], np.where(e == -1)[0] - 1))


def _repair(Q, khi, klo, a0, b0, A, h, ends=("free", "free"), lo=0, hi=None):
    """Smallest stretch [a, b] around the run a0..b0 that one G1 biarc (end states of the curve) can replace with
    |kappa| <= limit on both arcs; among the feasible at that size, the one closest to the curve.  A stretch that
    reaches a free end is replaced by a straight run along the inner tangent; at an anchored end ("cut": pad or
    junction, the end connector re-aims at the anchor) the curve is cut back instead.  Returns (a, b, points) or None."""
    n = len(Q)
    hi = n - 1 if hi is None else hi
    T = _tangents(Q)
    m = 1 - 2 * A["arc_kappa_margin"]
    kmax_steps = int(math.ceil(8.0 / float(min(np.min(khi[a0:b0 + 1]), np.min(klo[a0:b0 + 1]))) / h)) + 2
    for k in range(1, kmax_steps):
        best = None
        for ka, kb in {(k, k), (k, max(k // 2, 0)), (max(k // 2, 0), k), (k, 0), (0, k)}:
            a, b = max(a0 - ka, lo), min(b0 + kb, hi)
            if b - a < 2:
                continue
            ba = biarc(Q[a], T[a], Q[b], T[b])
            if ba is None:
                continue
            kh, kl = float(np.min(khi[a:b + 1])) * m, float(np.min(klo[a:b + 1])) * m
            if any(_kap(*pc) > kh or -_kap(*pc) > kl for pc in ba):
                continue
            S = np.concatenate([_sample(*pc, k=max(3, int(np.hypot(*(pc[2] - pc[0])) / h) + 2)) for pc in ba])
            dev = float(_poly_dist(Q[a:b + 1:2], S).max())
            if best is None or dev < best[0]:
                best = (dev, a, b, ba)
        if best is not None:
            _, a, b, ba = best
            pts = [_sample(*pc, k=max(3, int(math.ceil(np.hypot(*(pc[2] - pc[0])) / h)) + 2)) for pc in ba]
            return a, b, np.concatenate([pts[0], pts[1][1:]])
        if hi == n - 1 and b0 + k >= n - 1 and ends[1] == "cut" and a0 - 1 >= max(2, lo):
            return a0 - 1, n - 1, Q[a0 - 1:a0]
        if lo == 0 and a0 - k <= 0 and ends[0] == "cut" and b0 + 1 <= min(n - 3, hi):
            return 0, b0 + 1, Q[b0 + 1:b0 + 2]
        if a0 - k <= lo and b0 + k >= hi:
            break
    # free end (tip, pour): the end run from the inner state, straight or at the largest allowed curvature (the
    # closer to the curve); if both leave it by more than arc_free_end_dev_mm, the end is cut back (tip shortened)
    if (lo == 0 and a0 - kmax_steps <= 0) or (hi == n - 1 and b0 + kmax_steps >= n - 1):
        c = _cum(Q)
        tail = hi == n - 1 and b0 + kmax_steps >= n - 1
        if tail:
            a = max(a0 - 1, 0)
            p0, t0, ss, orig = Q[a], T[a], c[a:] - c[a], Q[a:]
        else:
            b = min(b0 + 1, n - 1)
            p0, t0, ss, orig = Q[b], -T[b], c[b] - c[:b + 1][::-1], Q[:b + 1][::-1]
        kz = _kappa(Q)[a0:b0 + 1]
        sg = 1.0 if np.mean(kz) >= 0 else -1.0
        if not tail:
            sg = -sg
        left = (sg > 0) if tail else (sg < 0)               # a left turn in the forward direction
        lim_k = float(np.min((khi if left else klo)[a0:b0 + 1])) * m
        nl = np.array([-t0[1], t0[0]])
        cands = [p0 + ss[:, None] * t0]
        if lim_k > 1e-9:
            R = 1 / lim_k
            ang = ss / R
            cands.append(p0 + R * np.sin(ang)[:, None] * t0 + sg * R * (1 - np.cos(ang))[:, None] * nl)
        devs = [float(np.max(np.hypot(*(q - orig).T))) for q in cands]
        j = int(np.argmin(devs))
        q = cands[j]
        if devs[j] > A["arc_free_end_dev_mm"] and len(orig) > 2:
            q = q[:1]                                       # cut back
        if tail:
            return a, n - 1, q
        return 0, b, q[::-1]
    return None


def limit_curvature(P, kmax, kmax_lo=None, params=None, step=None, ends=("free", "free")):
    """Curve near the points P (mm) with kappa <= kmax (left turns) and -kappa <= kmax_lo (right turns), built BEFORE
    any arc.  kmax, kmax_lo: scalars or arrays over the samples of P.
    1. resample by arc length (arc_step_mm); denoise: Whittaker smoother (second differences), lambda from the cut-off
       wavelength arc_denoise_mm (the sub-mm wave the 9b fit keeps from the edge noise).
    2. every run of samples whose curvature exceeds the limit (x (1 - margin)) is replaced by the shortest
       stretch-wide G1 biarc that keeps both arcs within the limit (a rounded corner of R >= 1 / kmax, not a global
       smoothing); repeated until no run is left.
    Returns {"Q", "L" (input arc length of every sample of Q), "kappa", "dev" (|Q - input|), "ok", "iters",
    "repairs"}."""
    A = _AP(params)
    P = np.asarray(P, float)
    keep = np.r_[True, np.hypot(*np.diff(P, axis=0).T) > 1e-12] if len(P) > 1 else np.ones(len(P), bool)
    P = P[keep]
    Lin = _cum(P)
    h = step or A["arc_step_mm"]

    def per(v):
        v = np.asarray(v, float)
        if v.ndim == 0:
            return lambda Lq: np.full(len(Lq), float(v))
        vv = v[keep] if len(v) == len(keep) else v
        return lambda Lq: np.interp(Lq, Lin, vv)
    fhi = per(kmax)
    flo = per(kmax if kmax_lo is None else kmax_lo)
    if len(P) < 3 or Lin[-1] < 3 * h:
        k = _kappa(P)
        return {"Q": P, "L": Lin, "kappa": k, "dev": np.zeros(len(P)), "ok": True, "iters": 0, "repairs": 0}
    Pu, Lm = _uniform(P, Lin, h)
    hh = Lin[-1] / (len(Pu) - 1)
    lam0 = _lam_for(A["arc_denoise_mm"], hh)
    Q = _whittaker(Pu, np.full(len(Pu) - 2, lam0)) if lam0 > 0 else Pu.copy()
    mdet = 1 - A["arc_kappa_margin"]
    ok, it, nrep = False, 0, 0
    for it in range(A["arc_repair_iters"] + 1):
        k = _kappa(Q)
        khi, klo = fhi(Lm), flo(Lm)
        over = (k > khi * mdet) | (-k > klo * mdet)
        if not over.any():
            ok = True
            break
        if it == A["arc_repair_iters"]:
            break
        runs = _runs_of(over)
        # merge runs closer than the radius they need
        merged = []
        for a0, b0 in runs:
            gap = 0.5 / max(float(np.min(np.minimum(khi, klo)[a0:b0 + 1])), 1e-6) / hh
            if merged and a0 - merged[-1][1] <= gap:
                merged[-1] = (merged[-1][0], b0)
            else:
                merged.append((a0, b0))
        newQ, newL = Q, Lm
        changed = False
        floor = len(Q)
        for a0, b0 in merged[::-1]:                          # from the tail: indices before stay valid
            if b0 >= floor or b0 >= len(newQ):               # absorbed by a repair further on: next pass
                continue
            r = _repair(newQ, fhi(newL), flo(newL), a0, b0, A, hh, ends)
            if r is None:
                continue
            a, b, pts = r
            cs = _cum(pts)
            if len(pts) == 1:                                # cut back: the kept end sample keeps its L
                Lrep = np.array([newL[b] if (a == 0 and b < len(newQ) - 1) else newL[a]])
            else:
                Lrep = newL[a] + (newL[b] - newL[a]) * cs / max(cs[-1], 1e-12)
            newQ = np.r_[newQ[:a], pts, newQ[b + 1:]]
            newL = np.r_[newL[:a], Lrep, newL[b + 1:]]
            floor = a
            changed = True
            nrep += 1
        if not changed:
            break
        newL = np.maximum.accumulate(newL)
        if len(newQ) < 3:
            Q, Lm = newQ, newL
            break
        Q, Lm = _uniform(newQ, newL, hh)
    fallback = 0
    if not ok:
        # last resort (runs too close for one biarc each, e.g. a wave tighter than the radius): smooth the
        # remaining runs (and around them) harder until the limit holds -- never leave R < 1.5 w
        Q0 = Q.copy()
        lam = np.zeros(max(len(Q) - 2, 0))
        for fallback in range(1, 80):
            k = _kappa(Q)
            khi, klo = fhi(Lm), flo(Lm)
            over = (k > khi * mdet) | (-k > klo * mdet)
            if not over.any():
                ok = True
                break
            r = int(math.ceil(0.5 / max(float(np.min(np.minimum(khi, klo)[over])), 1e-6) / hh)) + 1
            zone = _ndi.binary_dilation(over, iterations=r)[1:-1]
            lam[zone] = np.maximum(lam[zone] * A["arc_lam_grow"], 1.0)
            Q = _whittaker(Q0, lam)
    k = _kappa(Q)
    return {"Q": Q, "L": Lm, "kappa": k, "dev": _poly_near(Pu, Q), "ok": bool(ok), "iters": it, "repairs": nrep,
            "fallback": fallback, "khi": fhi(Lm), "klo": flo(Lm)}


# ---------------------------------------------------------------- arcs, distances
def piece_kappa(p):
    """Signed curvature of a Piece (+ = left turn), 0 for a segment."""
    if p["type"] == "seg":
        return 0.0
    a, m, b = (np.asarray(p[k], float) for k in ("start", "mid", "end"))
    s = np.sign((m - a)[0] * (b - m)[1] - (m - a)[1] * (b - m)[0])
    return float(s / p["r"])


def piece_length(p):
    a, b = np.asarray(p["start"], float), np.asarray(p["end"], float)
    if p["type"] == "seg":
        return float(np.hypot(*(b - a)))
    ch = float(np.hypot(*(b - a)))
    m = np.asarray(p["mid"], float)
    half = math.asin(min(1.0, ch / (2 * p["r"])))
    # major arc if the mid lies beyond the chord on the far side of the centre
    c = _circle(p)
    if (m - (a + b) / 2) @ (c - (a + b) / 2) > 0:
        half = math.pi - half
    return float(2 * half * p["r"])


def piece_turn_deg(p):
    return 0.0 if p["type"] == "seg" else math.degrees(piece_length(p) / p["r"])


def join_kinks(pieces):
    """Kink (deg) at every join of a chain of Pieces (exact end / start tangents)."""
    out = []
    for p, q in zip(pieces[:-1], pieces[1:]):
        u, v = piece_tangent(p, "end"), piece_tangent(q, "start")
        out.append(math.degrees(math.acos(float(np.clip(u @ v, -1, 1)))))
    return np.asarray(out)


def curvature_jumps(pieces):
    """|kappa_i - kappa_i+1| (1/mm) at every join."""
    k = [piece_kappa(p) for p in pieces]
    return np.abs(np.diff(k)) if len(k) > 1 else np.zeros(0)


def parasitic_arcs(pieces, len_mm, turn_deg, ratio):
    """Indices of parasitic arcs: a run of consecutive arcs each shorter than len_mm (a lone short arc, or a short
    biarc -- its two halves are about equally long), whose total length is < len_mm and total turn < turn_deg, and
    whose neighbours on both sides are >= ratio x the run's length (short arcs with a small turn between longer ones).
    """
    L = [piece_length(p) for p in pieces]
    out = []
    j = 0
    n = len(pieces)
    while j < n:
        if pieces[j]["type"] != "arc" or L[j] >= len_mm:
            j += 1
            continue
        g = j
        while g + 1 < n and pieces[g + 1]["type"] == "arc" and L[g + 1] < len_mm:
            g += 1
        gl = sum(L[j:g + 1])
        turn = sum(piece_turn_deg(pieces[q]) for q in range(j, g + 1))
        if (j > 0 and g < n - 1 and gl < len_mm and turn < turn_deg and L[j - 1] >= ratio * gl
                and L[g + 1] >= ratio * gl):
            out += list(range(j, g + 1))
        j = g + 1
    return out


def _seg_dist(X, a, b):
    ab = b - a
    n2 = float(ab @ ab)
    if n2 < 1e-24:
        return np.hypot(*(X - a).T)
    t = np.clip((X - a) @ ab / n2, 0, 1)
    return np.hypot(*(X - (a + t[:, None] * ab)).T)


def _arc_dist(X, a, t, b):
    """Distance from points X to the arc leaving a with tangent t and ending at b."""
    arc = _arc(a, t, b)
    if arc is None:
        return _seg_dist(X, a, b)
    c, R = arc
    _, sweep = _arc_mid(a, b, arc)
    a0 = math.atan2(*(a - c)[::-1])
    ang = np.arctan2(X[:, 1] - c[1], X[:, 0] - c[0])
    rel = (ang - a0) % (2 * math.pi) if sweep >= 0 else (a0 - ang) % (2 * math.pi)
    inside = rel <= abs(sweep)
    d_in = np.abs(np.hypot(X[:, 0] - c[0], X[:, 1] - c[1]) - abs(R))
    d_end = np.minimum(np.hypot(*(X - a).T), np.hypot(*(X - b).T))
    return np.where(inside, d_in, d_end)


def _poly_dist(X, Q):
    """Distance from points X (k, 2) to the polyline Q (m, 2)."""
    if len(Q) == 1:
        return np.hypot(*(X - Q[0]).T)
    A = Q[:-1]
    AB = Q[1:] - A
    n2 = np.maximum(np.einsum("ij,ij->i", AB, AB), 1e-24)
    V = X[:, None, :] - A[None]
    t = np.clip(np.einsum("kij,ij->ki", V, AB) / n2, 0, 1)
    D = V - t[..., None] * AB[None]
    return np.sqrt(np.min(np.einsum("kij,kij->ki", D, D), axis=1))


def _kap(a, t, b):
    v = b - a
    vv = float(v @ v)
    return 0.0 if vv < 1e-24 else 2 * float(t[0] * v[1] - t[1] * v[0]) / vv


def biarc_r(p0, t0, p1, t1, r=1.0):
    """Biarc with tangent lengths d0 = r d1 (r = 1: biarc()).  [(p0, t0, pm), (pm, tm, p1)] or None."""
    if r == 1.0:
        return biarc(p0, t0, p1, t1)
    p0, t0, p1, t1 = (np.asarray(v, float) for v in (p0, t0, p1, t1))
    v = p1 - p0
    u = r * t0 + t1
    a = 2 * r * (t0 @ t1 - 1)
    b = -2 * (v @ u)
    c = v @ v
    if abs(a) < 1e-12:
        if abs(b) < 1e-15:
            return None
        d1 = -c / b
    else:
        disc = b * b - 4 * a * c
        if disc < 0:
            return None
        d1 = (-b - math.sqrt(disc)) / (2 * a)
    if not d1 > 0:
        return None
    d0 = r * d1
    q0, q1 = p0 + d0 * t0, p1 - d1 * t1
    tm = q1 - q0
    nm = np.hypot(*tm)
    tm = tm / nm if nm > 1e-12 else t0
    pm = q0 + d0 * tm
    return [(p0, t0, pm), (pm, tm, p1)]


def _biarc_ok(Q, i0, i1, s0, s1, khi, klo, tol, r=1.0, ref=None):
    p0, t0 = s0
    p1, t1 = s1
    ba = biarc_r(p0, t0, p1, t1, r)
    if ba is None:
        return None
    for a, t, b in ba:
        k = _kap(a, t, b)
        if k > khi or -k > klo:
            return None
    X = Q[i0 + 1:i1]
    if ref is not None:                       # the 9b axis samples of this span (where the curve was not repaired)
        X2 = ref(i0, i1)
        if len(X2):
            X = np.r_[X, X2] if len(X) else X2
    if len(X):
        d = np.minimum(_arc_dist(X, *ba[0]), _arc_dist(X, *ba[1]))
        if d.max() > tol:
            return None
    S = np.concatenate([_sample(*pc, k=max(6, min(40, int(np.hypot(*(pc[2] - pc[0])) / 0.05) + 2))) for pc in ba])
    if _poly_dist(S, Q[i0:i1 + 1]).max() > tol:
        return None
    return ba


def _fit_span_back(Q, T, i0, i1, khi, klo, tol, end, flags=None, ref=None):
    """_fit_span towards a fixed end state, run backwards from it (the fixed state is the start of the greedy, so the
    long first span absorbs its small offset from the curve).  Pieces in the forward direction."""
    Qr, Tr = Q[i0:i1 + 1][::-1], -T[i0:i1 + 1][::-1]
    kh, kl = klo[i0:i1 + 1][::-1], khi[i0:i1 + 1][::-1]          # left and right swap when reversed
    rr = None if ref is None else (lambda a, b: ref(i1 - b, i1 - a))
    raw = _fit_span(Qr, Tr, 0, len(Qr) - 1, kh, kl, tol, start=(end[0], -end[1]), flags=flags, ref=rr)
    out = []
    for p in raw[::-1]:
        a, t, b = reverse_piece((p["a"], p["t"], p["b"]))
        out.append(dict(p, a=a, t=t, b=b, i0=i1 - p["i1"], i1=i1 - p["i0"]))
    return out


def _fit_span(Q, T, i0, i1, khi, klo, tol, start=None, end=None, flags=None, ref=None):
    """Greedy biarc chain over samples i0..i1 of Q (tangents T); start / end override the end states.
    Returns raw pieces [{"a", "t", "b", "i0", "i1"}]."""
    out = []
    i = i0
    st = start if start is not None else (Q[i0], T[i0])
    while i < i1:
        def state(j):
            return end if (j == i1 and end is not None) else (Q[j], T[j])

        def lim(j):
            return float(np.min(khi[i:j + 1])), float(np.min(klo[i:j + 1]))

        def ok(j):
            return _biarc_ok(Q, i, j, st, state(j), *lim(j), tol, ref=ref)
        ba = ok(i1)
        j = i1
        if ba is None:
            good, gba, hi = None, None, i1
            step = 1
            while True:
                jj = i + step
                if jj >= i1:
                    break
                b2 = ok(jj)
                if b2 is None:
                    hi = jj
                    break
                good, gba = jj, b2
                step *= 2
            if good is None:
                # no equal-tangent biarc fits even one step: other joint positions, longest feasible span
                best = None
                for jj in range(min(i1, i + 60), i, -1):
                    for rr in (0.5, 2.0, 0.25, 4.0, 0.125, 8.0):
                        b2 = _biarc_ok(Q, i, jj, st, state(jj), *lim(jj), tol, r=rr, ref=ref)
                        if b2 is not None:
                            best = (jj, b2)
                            break
                    if best:
                        break
                if best is not None:
                    j, ba = best
                else:
                    j = i + 1
                    ba = biarc(st[0], st[1], *state(j))
                    if ba is None:
                        ba = [(st[0], st[1], state(j)[0])]
                    if flags is not None:
                        flags.append(("forced", i))
            else:
                lo = good
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    b2 = ok(mid)
                    if b2 is None:
                        hi = mid
                    else:
                        lo, gba = mid, b2
                j, ba = lo, gba
        for a, t, b in ba:
            out.append({"a": np.asarray(a, float), "t": np.asarray(t, float), "b": np.asarray(b, float),
                        "i0": i, "i1": j, "role": "body"})
        st = state(j)
        i = j
    return out


# ---------------------------------------------------------------- ends
def _ang(u, v):
    n = np.hypot(*u) * np.hypot(*v)
    return math.degrees(math.acos(float(np.clip(u @ v / n, -1, 1)))) if n > 0 else 0.0


def _connector(p, t, C, rmin, reach, A):
    """Connector from p (outward tangent t) to the anchor C: ("arc"|"straight"|"none", raw) or None."""
    v = C - p
    n = float(np.hypot(*v))
    if n < A["arc_eps_mm"]:
        return "none", []
    cross = float(t[0] * v[1] - t[1] * v[0])
    dot = float(t @ v)
    R = n * n / (2 * abs(cross)) if abs(cross) > 1e-15 else float("inf")
    if R >= rmin * (1 + A["arc_r_guard"]):
        return "arc", [(p, t, C)]
    if abs(cross) <= reach:
        if dot < A["arc_min_piece_mm"]:
            return "none", []
        return "straight", [(p, t, p + dot * t)]
    return None


def _arc_line(p, t, C, rmin):
    """Arc of radius rmin from p (tangent t) turning towards C until it points at C, then straight to C (G1)."""
    v = C - p
    s = 1.0 if (t[0] * v[1] - t[1] * v[0]) >= 0 else -1.0
    nl = np.array([-t[1], t[0]]) * s
    O = p + rmin * nl
    d = float(np.hypot(*(C - O)))
    if d <= rmin * (1 + 1e-9):
        return None
    u = (C - O) / d
    up = np.array([-u[1], u[0]])
    beta = math.acos(rmin / d)
    best = None
    for sg in (1, -1):
        Pt = O + rmin * (math.cos(beta) * u + sg * math.sin(beta) * up)
        r = Pt - O
        tan = np.array([-r[1], r[0]]) * s / rmin               # travel direction on the circle
        if tan @ (C - Pt) <= 0:
            continue
        a0 = math.atan2(*(p - O)[::-1])
        a1 = math.atan2(*(Pt - O)[::-1])
        sw = ((a1 - a0) * s) % (2 * math.pi)
        if best is None or sw < best[0]:
            best = (sw, Pt)
    if best is None or math.degrees(best[0]) >= 90:
        return None
    Pt = best[1]
    if np.hypot(*(Pt - p)) < 1e-9:
        return [(p, t, C)]
    pcs = [(p, t, Pt)]
    if np.hypot(*(C - Pt)) > 1e-9:
        pcs.append((Pt, (C - Pt) / np.hypot(*(C - Pt)), C))
    return pcs


def _end_cut(Q, T, C, w, reach, lim, head, A, r_disc=None):
    """Cut index and connector for an anchor C at the head (head=True) or tail of Q.  lim: the furthest index the
    search may reach (inclusive).  Returns (index, connector kind, raw pieces in OUTWARD direction, info).
    1. from the end backwards (<= max(arc_cut_back_mm, 45 % of the curve)): the first sample with the anchor ahead
       within arc_cut_deg and a tangent arc (R >= 1.5 w) or a straight run ending within reach;
    2. else, the same over the whole curve up to lim, then arc+straight (R = 1.5 w, G1, turn < 90 deg) at the
       best aligned sample, then a straight run ending inside the anchor disc r_disc;
    3. else "kink" (the caller replaces the chain by one straight piece between its ends: never a visible kink)."""
    n = len(Q)
    rmin = A["arc_r_min_w"] * w
    L = _cum(Q)
    far = max(A["arc_cut_back_mm"], 0.45 * L[-1])
    if head:
        every = list(range(0, min(lim, n - 1) + 1))
        dist = L[every] - L[0] if every else []
    else:
        every = list(range(n - 1, max(lim, 0) - 1, -1))
        dist = L[-1] - L[every] if every else []
    if not every:
        every = [0] if head else [n - 1]
        dist = [0.0]
    near = [i for i, d in zip(every, dist) if d <= far]
    rest = [i for i, d in zip(every, dist) if d > far]
    first = None
    for i in near + rest:
        t = -T[i] if head else T[i]
        v = C - Q[i]
        nv = float(np.hypot(*v))
        if nv < A["arc_eps_mm"]:
            return i, "none", [], {"cut_deg": 0.0, "dist": nv}
        phi = _ang(t, v)
        if phi > A["arc_cut_deg"]:
            continue
        if first is None:
            first = (i, phi)
        con = _connector(Q[i], t, C, rmin, reach, A)
        if con is not None:
            return i, con[0], con[1], {"cut_deg": phi, "dist": nv, "phase": 1 if i in near else 2}
    phis = [_ang(-T[j] if head else T[j], C - Q[j]) for j in every]
    for k in np.argsort(phis, kind="stable"):
        i, phi = every[int(k)], phis[int(k)]
        if phi >= 90.0:
            break
        t = -T[i] if head else T[i]
        al = _arc_line(Q[i], t, C, rmin * (1 + 2 * A["arc_r_guard"]))
        if al is not None:
            return i, "arc+straight", al, {"cut_deg": phi, "dist": float(np.hypot(*(C - Q[i])))}
    if r_disc:
        for i in near:
            t = -T[i] if head else T[i]
            v = C - Q[i]
            dot = float(t @ v)
            if dot > A["arc_min_piece_mm"] and abs(float(t[0] * v[1] - t[1] * v[0])) <= 0.9 * r_disc:
                return i, "straight", [(Q[i], t, Q[i] + dot * t)], {"cut_deg": _ang(t, v),
                                                                     "dist": float(np.hypot(*v)), "reach": "disc"}
    i, phi = (first if first is not None else (every[0], phis[0]))
    v = C - Q[i]
    nv = float(np.hypot(*v))
    return i, "kink", [(Q[i], v / nv, C)], {"cut_deg": phi, "dist": nv, "kink_deg": phi}


def _trim(P, C, r, head):
    """Index range after dropping the trailing (head / tail) samples within r of C."""
    d = np.hypot(*(P - C).T) <= r
    n = len(P)
    if head:
        k = 0
        while k < n and d[k]:
            k += 1
        return k
    k = n - 1
    while k >= 0 and d[k]:
        k -= 1
    return k


# ---------------------------------------------------------------- widths
def _width_model(width, La):
    """-> (w per axis sample, steps [{"L", "from_mm", "to_mm", "taper_mm"}], segments [(L0, L1, w)])."""
    if not isinstance(width, dict):
        w = snap_width(float(width))
        return np.full(len(La), w), [], [(0.0, float(La[-1]), w)]
    s = np.asarray(width.get("s", La), float)
    to_L = (lambda q: np.interp(q, s, La)) if len(s) == len(La) else (lambda q: q)
    segs = [(float(to_L(sg["s0"])), float(to_L(sg["s1"])), snap_width(float(sg["width_mm"])))
            for sg in width["segments"]]
    steps = [{"L": float(to_L(st["s"])), "from_mm": snap_width(st["from_mm"]), "to_mm": snap_width(st["to_mm"]),
              "taper_mm": float(st.get("taper_mm", 1.0)), "xy": st.get("xy")} for st in width.get("steps", [])]
    w = np.full(len(La), segs[0][2])
    for k, st in enumerate(steps):
        w[La >= st["L"]] = segs[min(k + 1, len(segs) - 1)][2]
    return w, steps, segs


# ---------------------------------------------------------------- one chain
def _anchor_of(e, A):
    kind = e.get("kind", "tip")
    xy = e.get("xy")
    r = float(e.get("r", 0.0) or 0.0)
    return {"kind": kind, "xy": None if xy is None else np.asarray(xy, float), "r": r,
            "reach": float(e.get("reach", A["arc_reach_frac"] * r)) if xy is not None else 0.0}


def fit_track(axis, width, ends, params=None, *, kmax_hi=None, kmax_lo=None, breaks_L=(), core=None,
              keep_raw=False):
    """One chain: axis (N, 2) Roland mm from end 0 to end 1; width: set width (float) or {"s" (axis arc length of the
    samples, 9b), "segments" [{"s0", "s1", "width_mm"}], "steps" [{"s", "from_mm", "to_mm", "taper_mm"}]};
    ends: two {"kind": pad|junction|pour|tip, "xy" (pad / junction), "r" (anchor disc), "reach"}.
    kmax_hi / kmax_lo: extra curvature limits (callables of the axis arc length L) -- bus reference.
    breaks_L: forced breaks (axis arc length).  core: {"L0", "L1", "raw"} -- pieces given for that range (bus member).
    Returns {"pieces", "ends", "tapers", "flags", "dev", "kappa_ok", ...}."""
    A = _AP(params)
    ax = np.asarray(axis, float)
    keep = np.r_[True, np.hypot(*np.diff(ax, axis=0).T) > 1e-12] if len(ax) > 1 else np.ones(len(ax), bool)
    if isinstance(width, dict) and "s" in width and len(width["s"]) == len(ax):
        width = dict(width, s=np.asarray(width["s"], float)[keep])
    ax = ax[keep]
    La = _cum(ax)
    wax, steps, segs = _width_model(width, La)
    e0, e1 = (_anchor_of(e, A) for e in ends)
    flags = []
    out = {"pieces": [], "ends": [], "tapers": [], "flags": flags, "dev": None, "kappa_ok": True, "raw": None}

    def anchor_pt(e, head):
        if e["xy"] is not None and e["kind"] in ("pad", "junction"):
            return e["xy"]
        return ax[0] if head else ax[-1]

    def straight_chain(reason):
        a, b = anchor_pt(e0, True), anchor_pt(e1, False)
        v = b - a
        n = float(np.hypot(*v))
        flags.append(reason)
        out["ends"] = [{"kind": e0["kind"], "connector": "straight_chain", "cut_deg": 0.0, "cut_mm": 0.0},
                       {"kind": e1["kind"], "connector": "straight_chain", "cut_deg": 0.0, "cut_mm": 0.0}]
        if n < A["arc_min_piece_mm"]:
            flags.append("degenerate")
            return out
        u = v / n
        raw = [{"a": a, "t": u, "b": b, "role": "straight_chain", "Lm": float(La[-1] / 2)}]
        if e1["kind"] == "pour":
            raw.append({"a": b, "t": u, "b": b + u * A["arc_pour_ext_mm"], "role": "pour_ext", "Lm": float(La[-1])})
        if e0["kind"] == "pour":
            raw.insert(0, {"a": a - u * A["arc_pour_ext_mm"], "t": u, "b": a, "role": "pour_ext", "Lm": 0.0})
        out["pieces"] = _emit(raw, segs, steps, A)
        out["raw"] = raw if keep_raw else None
        # deviation of the axis outside the anchor discs from the straight piece
        m = np.ones(len(ax), bool)
        for e in (e0, e1):
            if e["xy"] is not None and e["kind"] in ("pad", "junction"):
                m &= np.hypot(*(ax - e["xy"]).T) > e["r"]
        if m.any():
            dd = _seg_dist(ax[m], a, b)
            out["dev"] = {"axis": dd, "curve": dd, "limit": np.zeros(1)}
        return out
    if len(ax) < 2 or La[-1] < A["arc_min_piece_mm"]:
        return straight_chain("short")

    # trim the anchor discs
    ia, ib = 0, len(ax) - 1
    if e0["xy"] is not None and e0["kind"] in ("pad", "junction") and e0["r"] > 0:
        ia = _trim(ax, e0["xy"], e0["r"], True)
    if e1["xy"] is not None and e1["kind"] in ("pad", "junction") and e1["r"] > 0:
        ib = _trim(ax, e1["xy"], e1["r"], False)
    if ib - ia < 2 or La[ib] - La[ia] < 2 * A["arc_step_mm"]:
        return straight_chain("short after trim")
    sub = ax[ia:ib + 1]
    L0 = float(La[ia])
    Lsub = La[ia:ib + 1]
    w_sub = wax[ia:ib + 1].copy()
    for st in steps:                                     # the wider width around a step (taper zone)
        z = np.abs(Lsub - st["L"]) <= st["taper_mm"] / 2 + 0.2
        w_sub[z] = max(st["from_mm"], st["to_mm"])
    rw = A["arc_r_min_w"]
    khi = 1 / (rw * w_sub)
    klo = khi.copy()
    if kmax_hi is not None:
        khi = np.minimum(khi, kmax_hi(Lsub))
    if kmax_lo is not None:
        klo = np.minimum(klo, kmax_lo(Lsub))
    anch = tuple("cut" if (e["kind"] in ("pad", "junction") and e["xy"] is not None) else "free" for e in (e0, e1))
    lc = limit_curvature(sub, khi, klo, A, ends=anch)
    Q, L = lc["Q"], lc["L"] + L0
    if len(Q) < 3 or L[-1] - L[0] < 2 * A["arc_step_mm"]:
        return straight_chain("short after the curvature limit")
    if not lc["ok"]:
        flags.append("curvature limit not reached")
        out["kappa_ok"] = False
    T = _tangents(Q)
    n = len(Q)
    wq = np.interp(L, La, wax)
    kq_hi = np.interp(L, Lsub, khi) * (1 - A["arc_r_guard"])
    kq_lo = np.interp(L, Lsub, klo) * (1 - A["arc_r_guard"])

    def idx(Lv):
        return _qidx(L, Lv)

    ci0, ci1 = (idx(core["L0"]), idx(core["L1"])) if core else (None, None)
    # ends
    ends_info = []
    raw_head, raw_tail = [], []
    ih, it_ = 0, n - 1
    for k, e in enumerate((e0, e1)):
        head = k == 0
        info = {"kind": e["kind"], "connector": "none", "cut_deg": 0.0, "cut_mm": 0.0}
        if e["kind"] in ("pad", "junction") and e["xy"] is not None:
            lim = (ci0 - 1 if ci0 is not None else n - 2) if head else (ci1 + 1 if ci1 is not None else 1)
            i, kind, raw, inf = _end_cut(Q, T, e["xy"], float(wq[0] if head else wq[-1]), e["reach"], lim, head, A,
                                         r_disc=e["r"])
            info.update(inf, connector=kind, cut_mm=float(L[i] - L[0]) if head else float(L[-1] - L[i]),
                        trim_mm=float(L0) if head else float(La[-1] - La[ib]))
            if kind == "kink":
                info["kink_in_disc"] = bool(np.hypot(*(Q[i] - e["xy"])) <= e["r"] + 1e-9)
            pcs = [{"a": np.asarray(a, float), "t": np.asarray(t, float), "b": np.asarray(b, float),
                    "role": "kink" if kind == "kink" else "connector"} for a, t, b in raw]
            if head:
                ih = i
                raw_head = [dict(zip(("a", "t", "b"), reverse_piece((p["a"], p["t"], p["b"]))), role=p["role"])
                            for p in pcs[::-1]]
            else:
                it_ = i
                raw_tail = pcs
        ends_info.append(info)
    if core and (ih >= ci0 or it_ <= ci1 or ci1 - ci0 < 1):
        r2 = fit_track(axis, width, ends, params, breaks_L=breaks_L, keep_raw=keep_raw)
        r2["flags"].append("bus core dropped: end cut reached it")
        return r2
    if it_ - ih < 1:
        return straight_chain("ends overlap")
    if not core and any(e["connector"] == "kink" for e in ends_info):
        if La[-1] <= A["arc_short_link_mm"] and all((e["kind"] in ("pad", "junction") and e["xy"] is not None)
                                                    or e["kind"] == "pour" for e in (e0, e1)):
            return straight_chain("short link between anchors")
        r2 = straight_chain("end fallback: no G1 connector with R >= 1.5 w -- one straight piece")
        r2["fallback"] = [e.get("kink_deg") for e in ends_info if e["connector"] == "kink"]
        return r2
    # breaks
    br = set()
    for st in steps:
        b = idx(st["L"])
        if ih < b < it_:
            br.add(b)
    for Lb in breaks_L:
        b = idx(Lb)
        if ih < b < it_:
            br.add(b)
    tol = A["arc_tol_mm"]
    ff = []
    # the 9b axis samples where the curve kept to it (denoise only): the biarcs keep within tol of them too
    near = _poly_near(Q, sub) <= A["arc_ref_dev_mm"]
    subL = Lsub[near]
    subX = sub[near]

    def ref(i, j):
        a_, b_ = np.searchsorted(subL, [L[i], L[j]])
        return subX[a_:b_]
    if core:
        craw = [dict(p, role=p.get("role", "bus")) for p in core["raw"]]
        s_core = (craw[0]["a"], craw[0]["t"])
        e_core = (craw[-1]["b"], end_tangent(craw[-1]["a"], craw[-1]["t"], craw[-1]["b"]))
        parts = []
        bl = sorted(b for b in br if ih < b < ci0)
        cuts = [ih] + bl + [ci0]
        for a_, b_ in zip(cuts[:-1], cuts[1:]):
            if b_ == ci0:
                parts += _fit_span_back(Q, T, a_, b_, kq_hi, kq_lo, tol, s_core, flags=ff, ref=ref)
            else:
                parts += _fit_span(Q, T, a_, b_, kq_hi, kq_lo, tol, flags=ff, ref=ref)
        parts += craw
        bl = sorted(b for b in br if ci1 < b < it_)
        cuts = [ci1] + bl + [it_]
        for k, (a_, b_) in enumerate(zip(cuts[:-1], cuts[1:])):
            parts += _fit_span(Q, T, a_, b_, kq_hi, kq_lo, tol, start=e_core if k == 0 else None, flags=ff, ref=ref)
        body = parts
    else:
        cuts = [ih] + sorted(br) + [it_]
        body = []
        for a_, b_ in zip(cuts[:-1], cuts[1:]):
            body += _fit_span(Q, T, a_, b_, kq_hi, kq_lo, tol, flags=ff, ref=ref)
    if ff:
        flags.append("forced short spans %d" % len(ff))
    for p in body:
        if "i0" in p:
            p["Lm"] = float((L[p["i0"]] + L[p["i1"]]) / 2)
    for p in raw_head:
        p["Lm"] = float(L[ih])
    for p in raw_tail:
        p["Lm"] = float(L[it_])
    if core:
        for p in body:
            if p.get("role") == "bus":
                p["Lm"] = float(p.get("Lm", (core["L0"] + core["L1"]) / 2))
    raw = raw_head + body + raw_tail
    if e1["kind"] == "pour":
        last = raw[-1]
        te = end_tangent(last["a"], last["t"], last["b"])
        raw.append({"a": last["b"], "t": te, "b": last["b"] + te * A["arc_pour_ext_mm"], "role": "pour_ext",
                    "Lm": float(La[-1])})
        ends_info[1]["connector"] = "pour_ext"
    if e0["kind"] == "pour":
        first = raw[0]
        raw.insert(0, {"a": first["a"] - first["t"] * A["arc_pour_ext_mm"], "t": first["t"], "b": first["a"],
                       "role": "pour_ext", "Lm": 0.0})
        ends_info[0]["connector"] = "pour_ext"
    out["ends"] = ends_info
    out["pieces"] = _emit(raw, segs, steps, A)
    out["raw"] = raw if keep_raw else None
    out["Q"], out["QL"], out["T"], out["lc"] = Q, L, T, lc
    out["cut_idx"] = (ih, it_)
    # tapers
    if out["pieces"]:
        out["tapers"] = _tapers(out["pieces"], steps, Q, L, A)
    # deviation: axis samples between the cut points (not inside the discs / connectors) -> pieces
    lo, hi = L[ih], L[it_]
    m = (La >= lo - 1e-9) & (La <= hi + 1e-9)
    body_p = [p for p in out["pieces"] if p["role"] in ("body", "bus", "straight_chain")]
    if m.any() and body_p:
        D = polyline(body_p, k=24)
        tree = _KDTree(D)
        dd = _poly_near(D, ax[m], tree)
        dq = _poly_near(D, Q[ih:it_ + 1], tree)
        out["dev"] = {"axis": dd, "curve": dq, "limit": lc["dev"]}
    return out


def _emit(raw, segs, steps, A):
    """Raw G1 pieces -> Pieces (type, start, mid, end, r, frame, width_mm, role); flattening with the kink guard.
    Width: the set width of the segment the piece lies in (steps are forced breaks; Lm = piece position)."""
    out = []
    prev_t = None
    flat_mm, flat_deg = A["arc_flat_mm"], A["arc_flat_deg"]
    for k, p in enumerate(raw):
        a, t, b = (np.asarray(p[q], float) for q in ("a", "t", "b"))
        ch = float(np.hypot(*(b - a)))
        if ch < 1e-9:
            continue
        u = (b - a) / ch
        arc = _arc(a, t, b)
        Lm = p.get("Lm") or 0.0
        w = segs[0][2]
        for k_, st in enumerate(steps):
            if Lm > st["L"] + 1e-9:
                w = segs[min(k_ + 1, len(segs) - 1)][2]
        rec = {"role": p.get("role", "body"), "width_mm": snap_width(w), "frame": FRAME}
        keep_arc = arc is not None
        if keep_arc:
            m, sweep = _arc_mid(a, b, arc)
            sag = abs(arc[1]) * (1 - math.cos(sweep / 2))
            half = math.degrees(abs(sweep)) / 2
            if sag < flat_mm and half <= flat_deg:
                kp = _ang(prev_t, u) if (prev_t is not None and p.get("role") != "kink") else 0.0
                if kp <= flat_deg + 1e-12 and half <= flat_deg + 1e-12:
                    keep_arc = False
        if keep_arc:
            out.append({"type": "arc", "start": a.tolist(), "mid": m.tolist(), "end": b.tolist(),
                        "r": float(abs(arc[1])), **rec})
            prev_t = end_tangent(a, t, b)
        else:
            out.append({"type": "seg", "start": a.tolist(), "mid": ((a + b) / 2).tolist(), "end": b.tolist(), **rec})
            prev_t = u
    return out


def _tapers(pieces, steps, Q, L, A):
    if not steps:
        return []
    D = []
    for p in pieces:
        q = piece_points(p, 24)
        D.append(q if not D else q[1:])
    D = np.concatenate(D)
    s = _cum(D)
    T, N = _normals(D)
    out = []
    for st in steps:
        if not (L[0] < st["L"] < L[-1]):
            continue
        q = np.interp(st["L"], L, Q[:, 0]), np.interp(st["L"], L, Q[:, 1])
        j = int(np.argmin(np.hypot(D[:, 0] - q[0], D[:, 1] - q[1])))
        tl = float(np.clip(st["taper_mm"], *AXIS_PARAMS["axis_taper_mm"]))
        sel = (s >= s[j] - tl / 2) & (s <= s[j] + tl / 2)
        if sel.sum() < 2:
            continue
        frac = np.clip((s[sel] - (s[j] - tl / 2)) / tl, 0, 1)
        half = (st["from_mm"] + (st["to_mm"] - st["from_mm"]) * frac) / 2
        left = D[sel] + half[:, None] * N[sel]
        right = D[sel] - half[:, None] * N[sel]
        out.append({"L": float(st["L"]), "xy": [float(D[j, 0]), float(D[j, 1])], "from_mm": st["from_mm"],
                    "to_mm": st["to_mm"], "taper_mm": tl,
                    "outline": np.round(np.r_[left, right[::-1]], 5).tolist(), "frame": FRAME})
    return out


# ---------------------------------------------------------------- a region: buses + chains
def _offset_raw(raw, o):
    """Exact parallel offset (o mm to the left of travel) of a G1 raw chain: concentric arcs, shifted segments.
    Shared points are offset once (one normal per node)."""
    pts = [raw[0]["a"]] + [p["b"] for p in raw]
    tans = [raw[0]["t"]] + [end_tangent(p["a"], p["t"], p["b"]) for p in raw]
    new = [p_ + o * np.array([-t_[1], t_[0]]) for p_, t_ in zip(pts, tans)]
    out = []
    for k, p in enumerate(raw):
        out.append({"a": new[k], "t": p["t"], "b": new[k + 1], "role": "bus", "Lm": p.get("Lm")})
    return out


def _reverse_raw(raw):
    out = []
    for p in raw[::-1]:
        a, t, b = reverse_piece((p["a"], p["t"], p["b"]))
        out.append(dict(p, a=a, t=t, b=b))
    return out


def _chain_trims(ch, A):
    ax = np.asarray(ch["axis"], float)
    La = _cum(ax)
    e0, e1 = (_anchor_of(e, A) for e in ch["ends"])
    ia, ib = 0, len(ax) - 1
    if e0["xy"] is not None and e0["kind"] in ("pad", "junction") and e0["r"] > 0:
        ia = _trim(ax, e0["xy"], e0["r"], True)
    if e1["xy"] is not None and e1["kind"] in ("pad", "junction") and e1["r"] > 0:
        ib = _trim(ax, e1["xy"], e1["r"], False)
    ia, ib = min(ia, len(ax) - 1), max(ib, 0)
    return ax, La, float(La[ia]), float(La[ib])


def _bus_cores(chs, bus, A):
    """Cores of the members on the reference: {member: (Lm0, Lm1, Lr0, Lr1, o_rel, same_dir, w)}."""
    ref = bus["ref"]
    offs = dict(zip(bus["members"], bus["offsets_mm"]))
    rax, rLa, rlo, rhi = _chain_trims(chs[ref], A)
    F = _dense(rax, step=0.05, chord_mm=0.5)
    margin = A["arc_bus_end_margin_mm"]
    cores = {}
    for m in bus["members"]:
        if m == ref or m not in chs:
            continue
        o = float(offs[m] - offs[ref])
        max_, mLa, mlo, mhi = _chain_trims(chs[m], A)
        sf, d, i = project(F, max_)
        Tm, _ = _chord_tangent(max_, max(1, int(round(0.5 / max(np.median(np.diff(mLa)), 1e-6)))))
        same = np.einsum("ij,ij->i", Tm, F["T"][i])
        ok = (np.abs(d - o) <= A["arc_bus_core_tol_mm"]) & (sf > 0.05) & (sf < F["L"] - 0.05) & (np.abs(same) > 0.99)
        if not ok.any():
            continue
        e = np.diff(np.r_[0, ok.astype(int), 0])
        st, en = np.where(e == 1)[0], np.where(e == -1)[0]
        b = int(np.argmax(mLa[en - 1] - mLa[st]))
        j0, j1 = st[b], en[b] - 1
        Lm0 = max(mLa[j0], mlo + margin)
        Lm1 = min(mLa[j1], mhi - margin)
        if Lm1 - Lm0 < A["arc_bus_min_len_mm"]:
            continue
        sdir = bool(np.median(same[j0:j1 + 1]) > 0)
        # reference arc length of the core ends (F: reference resampled at 0.05 -> its own arc length = rLa)
        q0 = np.c_[np.interp(Lm0, mLa, max_[:, 0]), np.interp(Lm0, mLa, max_[:, 1])]
        q1 = np.c_[np.interp(Lm1, mLa, max_[:, 0]), np.interp(Lm1, mLa, max_[:, 1])]
        r0, r1 = float(project(F, q0)[0][0]), float(project(F, q1)[0][0])
        Lr0, Lr1 = max(min(r0, r1), rlo + margin), min(max(r0, r1), rhi - margin)
        if Lr1 - Lr0 < A["arc_bus_min_len_mm"]:
            continue
        # member arc length of the core ends: the offset reference points projected back onto the member (offset
        # curves differ in length, so equal arc-length shifts would leave the joins off along the track)
        Mf = _dense(max_, step=0.05, chord_mm=0.5)
        Nr = _at(F, np.array([Lr0, Lr1]), "N")
        Nr /= np.maximum(np.hypot(*Nr.T), 1e-12)[:, None]
        qr = _at(F, np.array([Lr0, Lr1]), "P") + o * Nr
        sm, dm, _ = project(Mf, qr)
        Lm0, Lm1 = float(min(sm)), float(max(sm))
        if np.max(np.abs(dm)) > 2 * A["arc_bus_core_tol_mm"] or Lm1 - Lm0 < A["arc_bus_min_len_mm"]:
            continue
        # the core ends only where the member still runs parallel (direction within arc_bus_end_deg of the
        # reference): a member turning away right at the core end cannot be joined G1 with R >= 1.5 w
        def mism(Lr, Lm):
            tr = _at(F, np.array([Lr]), "T")[0]
            tm = _at(Mf, np.array([Lm]), "T")[0]
            return _ang(tr, tm if sdir else -tm)
        step_ = 0.25
        ok_ = True
        for _ in range(200):
            if Lr1 - Lr0 < A["arc_bus_min_len_mm"]:
                ok_ = False
                break
            m0 = mism(Lr0, Lm0 if sdir else Lm1)
            m1 = mism(Lr1, Lm1 if sdir else Lm0)
            if m0 <= A["arc_bus_end_deg"] and m1 <= A["arc_bus_end_deg"]:
                break
            if m0 > A["arc_bus_end_deg"]:
                Lr0 += step_
            if m1 > A["arc_bus_end_deg"]:
                Lr1 -= step_
            qr = _at(F, np.array([Lr0, Lr1]), "P") + o * _at(F, np.array([Lr0, Lr1]), "N")
            sm, dm, _ = project(Mf, qr)
            Lm0, Lm1 = float(min(sm)), float(max(sm))
        if not ok_ or Lm1 - Lm0 < A["arc_bus_min_len_mm"]:
            continue
        wm = _width_model(chs[m]["width"], mLa)[0]
        wcore = float(np.max(wm[(mLa >= Lm0) & (mLa <= Lm1)])) if np.any((mLa >= Lm0) & (mLa <= Lm1)) else float(wm[0])
        steps_r = []
        for stp in _width_model(chs[m]["width"], mLa)[1]:
            if Lm0 < stp["L"] < Lm1:
                q = np.c_[np.interp(stp["L"], mLa, max_[:, 0]), np.interp(stp["L"], mLa, max_[:, 1])]
                steps_r.append(float(project(F, q)[0][0]))
        cores[m] = {"Lm0": float(Lm0), "Lm1": float(Lm1), "Lr0": Lr0, "Lr1": Lr1, "o": o, "same": sdir,
                    "w": wcore, "steps_r": steps_r}
    return cores


def fit_tracks(chains, buses=(), params=None, log=None):
    """chains: [{"id", "axis", "width", "ends", "status", "reasons", "comp"}]; buses: [{"id", "ref", "members",
    "offsets_mm"}] (9b).  Returns {"tracks": [{"chain", "bus", "status", "reasons", "pieces" (with id, chain, bus),
    "ends", "tapers", "flags", "dev"}], "buses": [...]}."""
    A = _AP(params)
    skipped = []
    keep = []
    for c in chains:
        why = pad_ring(c, A)
        if why:
            skipped.append({"chain": c["id"], "reason": why, "comp": c.get("comp"),
                            "pads": [e.get("pad") for e in c["ends"] if e.get("pad")]})
        else:
            keep.append(c)
    chains = keep
    chs = {c["id"]: c for c in chains}
    done = {}
    bus_doc = []
    rw = A["arc_r_min_w"]
    for bus in buses:
        ref = bus["ref"]
        if ref not in chs or ref in done:
            continue
        cores = _bus_cores(chs, bus, A)
        if not cores:
            bus_doc.append({"id": bus["id"], "ref": ref, "members": [], "note": "no core"})
            continue
        R = chs[ref]
        rax = np.asarray(R["axis"], float)
        rLa = _cum(rax[np.r_[True, np.hypot(*np.diff(rax, axis=0).T) > 1e-12]])
        zones = [(c["Lr0"], c["Lr1"], c["o"], c["w"]) for c in cores.values()]

        def lim(sign, zones=zones):
            def f(Lq):
                k = np.full(len(Lq), np.inf)
                for a, b, o, w in zones:
                    den = rw * w + sign * o
                    z = (Lq >= a - 0.5) & (Lq <= b + 0.5)
                    k[z] = np.minimum(k[z], 1 / den if den > 1e-9 else np.inf)
                return k
            return f
        brk = sorted({x for c in cores.values() for x in (c["Lr0"], c["Lr1"], *c["steps_r"])})
        rr = fit_track(R["axis"], R["width"], R["ends"], A, kmax_hi=lim(+1), kmax_lo=lim(-1), breaks_L=brk,
                       keep_raw=True)
        done[ref] = dict(rr, bus=bus["id"])
        members = []
        for m, c in cores.items():
            raw = [p for p in (rr["raw"] or []) if p.get("role") == "body" and "i0" in p]
            QL = rr.get("QL")
            if QL is None or not raw:
                continue
            i0, i1 = _qidx(QL, c["Lr0"]), _qidx(QL, c["Lr1"])
            sel = [p for p in raw if p["i0"] >= i0 and p["i1"] <= i1]
            if not sel or sel[0]["i0"] != i0 or sel[-1]["i1"] != i1:
                continue
            off = _offset_raw(sel, c["o"])
            if not c["same"]:
                off = _reverse_raw(off)
            for p in off:
                p["Lm"] = None
            M = chs[m]
            mLa = _cum(np.asarray(M["axis"], float))
            # Lm of each offset piece along the member (for its width): by nearest axis sample
            mx = np.asarray(M["axis"], float)
            for p in off:
                q = (p["a"] + p["b"]) / 2
                p["Lm"] = float(mLa[int(np.argmin(np.hypot(*(mx - q).T)))]) if len(mx) == len(mLa) else 0.0
            rm = fit_track(M["axis"], M["width"], M["ends"], A, core={"L0": c["Lm0"], "L1": c["Lm1"], "raw": off})
            if any(str(f).startswith("forced") for f in rm["flags"]):
                # the member could not be joined to its core within the limits: fitted on its own
                r2 = fit_track(M["axis"], M["width"], M["ends"], A)
                r2["flags"].append("bus core dropped: no G1 join within R >= 1.5 w")
                done[m] = dict(r2, bus=None)
                continue
            done[m] = dict(rm, bus=bus["id"])
            members.append({"chain": m, "offset_mm": c["o"], "core_mm": [c["Lm0"], c["Lm1"]],
                            "same_dir": c["same"], "pieces_core": len(off)})
        bus_doc.append({"id": bus["id"], "ref": ref, "members": members})
    tracks = []
    for c in chains:
        r = done.get(c["id"])
        if r is None:
            r = dict(fit_track(c["axis"], c["width"], c["ends"], A), bus=None)
        st = c.get("status", "auto")
        reasons = list(c.get("reasons", []))
        for k, e in enumerate(r["ends"]):
            if e.get("connector") == "kink":
                reasons.append("kink %.1f deg at end %d" % (e.get("kink_deg", 0.0), k))
        if any(str(f).startswith("end fallback") for f in r["flags"]):
            reasons.append("end fallback: straight piece between the ends (anchor not reachable G1 with R >= 1.5 w)")
        if not r["kappa_ok"]:
            reasons.append("curvature limit not reached")
        status = "manual" if (st == "manual" or reasons != list(c.get("reasons", []))) else "auto"
        pcs = []
        for k, p in enumerate(r["pieces"]):
            pcs.append({"id": "t%04d.%03d" % (int(c["id"]), k), "chain": c["id"], "bus": r["bus"], "status": status,
                        **p})
        tracks.append({"chain": c["id"], "bus": r["bus"], "status": status, "reasons": reasons, "pieces": pcs,
                       "ends": r["ends"], "tapers": r["tapers"], "flags": r["flags"], "dev": r["dev"],
                       "comp": c.get("comp"), "kappa_ok": r["kappa_ok"]})
    return {"tracks": tracks, "buses": bus_doc, "skipped": skipped}


def pad_ring(c, params=None):
    """A chain that is pad copper, not a track: both ends on the same pad (the ring around an unfilled hole), or a
    pad-tip hook lying within r_pad + arc_pad_ring_w x width of the pad centre.  Returns the reason or None."""
    A = _AP(params)
    e0, e1 = c["ends"]
    if e0.get("kind") == "pad" and e1.get("kind") == "pad" and e0.get("pad") and e0.get("pad") == e1.get("pad"):
        return "pad ring (both ends on %s)" % e0["pad"]
    kinds = {e0.get("kind"), e1.get("kind")}
    if kinds == {"pad", "tip"}:
        e = e0 if e0.get("kind") == "pad" else e1
        if e.get("xy") is not None:
            ax = np.asarray(c["axis"], float)
            w = _width_model(c["width"], _cum(ax))[0].max()
            if np.hypot(*(ax - np.asarray(e["xy"])).T).max() <= e["r"] + A["arc_pad_ring_w"] * w:
                return "pad hook (pad %s, within r + %.1f w)" % (e.get("pad"), A["arc_pad_ring_w"])
    return None


# ---------------------------------------------------------------- KiCad round trip (integer nm)
def kicad_payload(tracks):
    out = []
    for t in tracks:
        pcs = []
        for k, p in enumerate(t["pieces"]):
            pcs.append({"id": p.get("id") or "%s.%03d" % (t.get("id", t.get("chain")), k), "type": p["type"],
                        "start": p["start"], "mid": p["mid"], "end": p["end"],
                        "width_mm": p.get("width_mm", t.get("width_mm"))})
        out.append({"id": str(t.get("id", t.get("chain"))), "width_mm": t.get("width_mm", 0.5), "pieces": pcs})
    return {"frame": FRAME, "tracks": out}


def kicad_roundtrip(tracks, board_path, readback_path=None, kicad_py=KICAD_PY):
    """Write the pieces into a NEW KiCad board (synth/work/ only) with KiCad's Python, load it again and return what
    KiCad keeps: {"items": [{"id", "type", "start", "mid", "end"} nm], "missing": [...]}.  KiCad GUI must be closed."""
    import json
    import pathlib
    import subprocess
    r = subprocess.run("pgrep -fl -i 'kicad|eeschema|pcbnew' | grep -v pgrep", shell=True, capture_output=True,
                       text=True)
    if r.stdout.strip():
        raise RuntimeError("KiCad is running: " + r.stdout.strip())
    board_path = pathlib.Path(board_path)
    readback_path = pathlib.Path(readback_path or board_path.with_suffix(".readback.json"))
    pay = board_path.with_suffix(".tracks.json")
    pay.write_text(json.dumps(kicad_payload(tracks)))
    tool = pathlib.Path(__file__).resolve().parents[1] / "tools" / "arcs_kicad.py"
    if board_path.exists():
        board_path.unlink()
    p = subprocess.run([kicad_py, str(tool), "--tracks", str(pay), "--out", str(board_path), "--readback",
                        str(readback_path)], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("arcs_kicad.py failed: " + p.stderr[-2000:])
    return json.loads(readback_path.read_text())


def nm_piece(it):
    """A read-back KiCad item (nm) -> Piece in mm (for the tangent / kink measures)."""
    s, m, e = (np.asarray(it[k], float) / 1e6 for k in ("start", "mid", "end"))
    p = {"type": it["type"], "start": s.tolist(), "mid": m.tolist(), "end": e.tolist(), "frame": FRAME}
    if it["type"] == "arc":
        c = _circle(p)
        p["r"] = float(np.hypot(*(s - c)))
    return p


# ---------------------------------------------------------------- region run (axes.json + graph.json -> tracks.json)
def arc_chains(adoc, gdoc, box=None):
    """fit_tracks chains from a 9b axes document and its 9a graph (pads, nodes): track chains only (pad_stub /
    pad_pour are pad shapes, Task 10 / 13a).  box (x0, y0, x1, y1) mm: chains with an axis sample inside."""
    pads = {p["id"]: p for p in gdoc["pads"]}
    nodes = gdoc["nodes"]
    out = []
    for c in adoc["chains"]:
        if c["role"] != "track":
            continue
        ax = np.asarray(c["axis"], float)
        if box is not None:
            x0, y0, x1, y1 = box
            if not np.any((ax[:, 0] >= x0) & (ax[:, 0] <= x1) & (ax[:, 1] >= y0) & (ax[:, 1] <= y1)):
                continue
        ends = []
        for e in c["ends"]:
            d = {"kind": e["kind"], "node": e.get("node"), "pad": e.get("pad")}
            if e["kind"] == "pad" and e.get("pad") in pads:
                q = pads[e["pad"]]
                d.update(xy=q["xy"], r=float(q["r_pad_mm"]))
            elif e["kind"] == "junction":
                n = nodes[e["node"]]
                d.update(xy=n["xy"], r=float(n["r_mm"]))
            ends.append(d)
        out.append({"id": int(c["chain"]), "axis": ax,
                    "width": {"s": np.asarray(c["s"], float), "segments": c["segments"], "steps": c["steps"]},
                    "ends": ends, "status": "manual" if c["status"] == "manual" else "auto",
                    "reasons": list(c.get("reasons", [])), "comp": c.get("comp"), "bus9b": c.get("bus"),
                    "source": c.get("source")})
    return out


def arc_numbers(res, chains, params=None):
    """Counts and smoothness measures of a fit_tracks result."""
    A = _AP(params)
    by = {c["id"]: c for c in chains}
    T = res["tracks"]
    P = [p for t in T for p in t["pieces"]]
    arcs = [p for p in P if p["type"] == "arc"]
    rr = np.array([p["r"] / p["width_mm"] for p in arcs]) if arcs else np.zeros(0)
    kinks_vis, kinks_node, dk, par = [], [], [], 0
    for t in T:
        pcs = t["pieces"]
        if len(pcs) < 2:
            continue
        ends = [e for e in by[t["chain"]]["ends"] if e.get("xy") is not None]
        k = join_kinks(pcs)
        for j, kk in enumerate(k):
            q = np.asarray(pcs[j]["end"])
            in_node = any(np.hypot(*(q - np.asarray(e["xy"]))) <= e["r"] + 1e-9 for e in ends)
            (kinks_node if in_node else kinks_vis).append(float(kk))
        ok = [j for j in range(len(pcs) - 1) if "kink" not in (pcs[j]["role"], pcs[j + 1]["role"])]
        d = curvature_jumps(pcs)
        dk += [float(d[j]) for j in ok]
        par += len(parasitic_arcs(pcs, A["arc_par_len_mm"], A["arc_par_turn_deg"], A["arc_par_ratio"]))
    dev_ax = np.concatenate([t["dev"]["axis"] for t in T if t["dev"] is not None] or [np.zeros(0)])
    dev_cu = np.concatenate([t["dev"]["curve"] for t in T if t["dev"] is not None] or [np.zeros(0)])
    dev_lim = np.concatenate([t["dev"]["limit"] for t in T if t["dev"] is not None] or [np.zeros(0)])
    conn = {}
    cut = trimmed = 0
    for t in T:
        for e in t["ends"]:
            conn[e["connector"]] = conn.get(e["connector"], 0) + 1
            cut += e.get("cut_mm", 0) > 1e-9
            trimmed += e.get("trim_mm", 0) > 1e-9
    kv, kn = np.asarray(kinks_vis), np.asarray(kinks_node)
    dk = np.asarray(dk)
    lens = np.array([piece_length(p) for p in P]) if P else np.zeros(0)

    def pct(a, q):
        return [round(float(v), 4) for v in np.percentile(a, q)] if len(a) else None
    return {
        "chains": len(T), "elements": len(P), "arcs": len(arcs), "segments": len(P) - len(arcs),
        "arcs_r_below_1p5w": int(np.sum(rr < A["arc_r_min_w"] - 1e-9)),
        "arc_r_over_w_min": round(float(rr.min()), 4) if len(rr) else None,
        "kinks_over_0.1deg_visible": int(np.sum(kv > 0.1)), "kinks_over_0.1deg_in_nodes": int(np.sum(kn > 0.1)),
        "kink_max_visible_deg": round(float(kv.max()), 4) if len(kv) else 0.0,
        "kinks_over_0.05deg_visible": int(np.sum(kv > 0.05)),
        "parasitic_arcs": par,
        "dkappa_p50_p95_p99_per_mm": pct(dk, [50, 95, 99]),
        "dkappa_over_max": int(np.sum(dk > A["arc_dk_max"])),
        "dev_axis_p50_p95_max_mm": pct(dev_ax, [50, 95, 100]),
        "dev_curve_p95_max_mm": pct(dev_cu, [95, 100]),
        "dev_limit_p95_max_mm": pct(dev_lim, [95, 100]),
        "piece_len_p5_p50_p95_mm": pct(lens, [5, 50, 95]),
        "ends_connector": conn, "ends_cut": int(cut), "ends_trimmed": int(trimmed),
        "ends_kink": conn.get("kink", 0), "ends_arc_line": conn.get("arc+straight", 0),
        "tapers": sum(len(t["tapers"]) for t in T),
        "bus_chains": sum(t["bus"] is not None for t in T),
        "manual": sum(t["status"] == "manual" for t in T),
        "curvature_limit_failed": sum(not t["kappa_ok"] for t in T),
    }


def arc_distributions(res):
    """Raw per-join / per-arc data for choosing the thresholds (window runs)."""
    rows = []
    for t in res["tracks"]:
        pcs = t["pieces"]
        L = [piece_length(p) for p in pcs]
        k = [piece_kappa(p) for p in pcs]
        for j, p in enumerate(pcs):
            if p["type"] != "arc":
                continue
            nb = [L[q] for q in (j - 1, j + 1) if 0 <= q < len(pcs)]
            dks = [abs(k[j] - k[q]) for q in (j - 1, j + 1) if 0 <= q < len(pcs)]
            rows.append({"chain": t["chain"], "len": L[j], "turn": piece_turn_deg(p), "r": p["r"],
                         "w": p["width_mm"], "nb_min": min(nb) if len(nb) == 2 else None,
                         "dk_max": max(dks) if dks else 0.0, "role": p["role"]})
    return rows


def _mm_to_px(warp, X, iters=4):
    """Inverse of the scan px -> Roland mm warp (Newton from the similarity)."""
    from .euro import similarity_matrix
    X = np.atleast_2d(np.asarray(X, float))
    A_, t_ = similarity_matrix(warp)
    x = (X - t_) @ np.linalg.inv(A_).T
    for _ in range(iters):
        J = warp.jacobian(x)
        r = warp.apply(x) - X
        x = x - np.einsum("kij,kj->ki", np.linalg.inv(J), r)
    return x


def overlay_tracks(res, gray, box_px, m2p, scale=2, mpx=None, kinks=()):
    """Scan (dimmed) with every element drawn at its width: arcs blue, segments green, bus members orange, connectors
    magenta, manual chains red; tapers yellow; kinks (> 0.1 deg) red circles."""
    x0, y0, x1, y1 = box_px
    v = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR).astype(float) * 0.55 + 110
    v = cv2.resize(v.astype(np.uint8), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    ov = v.copy()

    def tp(q):
        q = np.atleast_2d(q)
        return np.round((q - [x0, y0] + 0.5) * scale - 0.5).astype(np.int32)
    xmm0 = m2p(np.array([[300.0, 300.0], [301.0, 300.0]]))
    mpx = mpx or float(np.hypot(*(xmm0[1] - xmm0[0])))
    cache = res.setdefault("_px", {})
    if not cache:                                  # every piece in scan px, once (one inverse-warp call)
        allp = [(id(p), piece_points(p, 12)) for t in res["tracks"] for p in t["pieces"]]
        if allp:
            Q_ = m2p(np.concatenate([q for _, q in allp]))
            k_ = 0
            for key, q in allp:
                cache[key] = Q_[k_:k_ + len(q)]
                k_ += len(q)
    for t in res["tracks"]:
        for p in t["pieces"]:
            q = cache[id(p)]
            if (q[:, 0].max() < x0 - 5 or q[:, 0].min() > x1 + 5 or q[:, 1].max() < y0 - 5
                    or q[:, 1].min() > y1 + 5):
                continue
            if t["status"] == "manual":
                col = (40, 40, 220)
            elif p["role"] in ("connector", "kink", "straight_chain"):
                col = (200, 0, 200)
            elif p["role"] == "pour_ext":
                col = (120, 120, 120)
            elif p["role"] == "bus" or t["bus"] is not None:
                col = (0, 140, 255)
            else:
                col = (200, 120, 30) if p["type"] == "arc" else (40, 160, 40)
            th = max(1, int(round(p["width_mm"] * mpx * scale)))
            cv2.polylines(ov, [tp(q)], False, col, th, cv2.LINE_AA)
        for tpz in t["tapers"]:
            cv2.polylines(ov, [tp(m2p(np.array(tpz["outline"])))], True, (0, 220, 255), max(1, scale // 2),
                          cv2.LINE_AA)
    v = cv2.addWeighted(ov, 0.55, v, 0.45, 0)
    for t in res["tracks"]:
        for p in t["pieces"]:
            q = cache[id(p)]
            if not ((q[:, 0] >= x0) & (q[:, 0] < x1) & (q[:, 1] >= y0) & (q[:, 1] < y1)).any():
                continue
            cv2.polylines(v, [tp(q)], False, (60, 60, 60), 1, cv2.LINE_AA)
    for xy in kinks:
        c = tp(m2p(np.asarray(xy)))[0]
        cv2.circle(v, (int(c[0]), int(c[1])), 4 * scale, (0, 0, 255), max(1, scale // 2), cv2.LINE_AA)
    return v


def _box_px(warp, box_mm, pad=2.0):
    x0, y0, x1, y1 = box_mm
    q = _mm_to_px(warp, np.array([[x0 - pad, y0 - pad], [x1 + pad, y0 - pad], [x0 - pad, y1 + pad],
                                  [x1 + pad, y1 + pad]]))
    return (int(math.floor(q[:, 0].min())), int(math.floor(q[:, 1].min())), int(math.ceil(q[:, 0].max())),
            int(math.ceil(q[:, 1].max())))


def arc_windows(gdoc, warp):
    """The threshold windows (Roland mm): VCO (sc.geom), pilot-2 narrow gap (gaps.json paper rank 4) and the ribbon
    row of group 1-12 (wire pads wpad-1 .. wpad-12)."""
    from . import geom as _g
    import json
    import pathlib
    out = {}
    b = _g.window("vco")["box"]
    q = warp.apply(np.array([[b[0], b[1]], [b[2], b[3]], [b[0], b[3]], [b[2], b[1]]], float))
    out["vco"] = (float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max()))
    gp = pathlib.Path(__file__).resolve().parents[1] / "work" / "gaps.json"
    if gp.exists():
        g = json.loads(gp.read_text())
        r4 = [x for x in g["narrowest_paper"] if x["rank"] == 4]
        if r4:
            c = (np.asarray(r4[0]["mm_a"]) + r4[0]["mm_b"]) / 2
            out["gap4"] = (float(c[0] - 8), float(c[1] - 8), float(c[0] + 8), float(c[1] + 8))
    rib = [p for p in gdoc["pads"] if p["id"] in {f"wpad-{k}" for k in range(1, 13)}]
    if rib:
        xy = np.array([p["xy"] for p in rib])
        out["ribbon1-12"] = (float(xy[:, 0].min() - 4), float(xy[:, 1].min() - 10), float(xy[:, 0].max() + 4),
                             float(xy[:, 1].max() + 6))
    return out


def run_arcs(name="synth", axes_json=None, graph_json=None, out_dir=None, box=None, params=None, images=True,
             kicad=True, log=print, tag=None):
    """Task 9c on a region (or a box of it): writes <out>/<tag>tracks.json ("frame": "roland_mm"), pictures, and the
    KiCad round trip (G1 after integer nm).  Returns (res, doc)."""
    import json
    import pathlib
    import time
    from . import geom, register
    from .graph import _rel, _sha
    synth = pathlib.Path(__file__).resolve().parents[1]
    work = synth / "work"
    stem = "" if name == "synth" else f"{name}-"
    tag = stem if tag is None else tag
    axes_json = pathlib.Path(axes_json or work / f"{stem}axes.json")
    graph_json = pathlib.Path(graph_json or work / ("graph.json" if name == "synth" else f"graph-{name}.json"))
    out = pathlib.Path(out_dir or work)
    out.mkdir(parents=True, exist_ok=True)
    A = _AP(params)
    adoc = json.loads(axes_json.read_text())
    gdoc = json.loads(graph_json.read_text())
    if adoc.get("frame") != "roland_mm" or gdoc.get("frame") != "roland_mm":
        raise ValueError("axes / graph: frame must be roland_mm")
    chains = arc_chains(adoc, gdoc, box)
    ids = {c["id"] for c in chains}
    buses = [{"id": b["id"], "ref": b["ref"], "members": b["members"], "offsets_mm": b["offsets_mm"]}
             for b in adoc["buses"] if b["ref"] in ids]
    t0 = time.time()
    res = fit_tracks(chains, buses, A)
    dt = time.time() - t0
    num = arc_numbers(res, chains, A)
    num["time_s"] = round(dt, 1)
    num["skipped_pad_copper"] = len(res.get("skipped", []))
    num["end_fallback_straight"] = sum(any(str(f).startswith("end fallback") for f in t["flags"])
                                       for t in res["tracks"])
    num["bus_cores_dropped"] = sum(any("bus core dropped" in str(f) for f in t["flags"]) for t in res["tracks"])
    log and log(f"arcs {tag or name}: {num['elements']} elements ({num['arcs']} arcs) in {dt:.1f} s")
    # KiCad round trip (integer nm): kinks and radii as KiCad keeps them
    if kicad:
        why = None
        try:
            rb = kicad_roundtrip([{"id": "t%04d" % t["chain"], "pieces": t["pieces"]} for t in res["tracks"]],
                                 out / f"{tag}tracks-g1.kicad_pcb", out / f"{tag}tracks-g1.readback.json")
        except Exception as ex:                       # noqa: BLE001
            rb, why = None, str(ex)
        if rb is not None:
            by = {}
            for it in rb["items"]:
                by.setdefault(it["id"].rsplit(".", 1)[0], []).append(it)
            wid = {p["id"]: p["width_mm"] for t in res["tracks"] for p in t["pieces"]}
            kv, shared, rmin = [], 0, []
            chs = {c["id"]: c for c in chains}
            for tid, its in by.items():
                pcs = [nm_piece(it) for it in its]
                ends = [e for e in chs[int(tid[1:])]["ends"] if e.get("xy") is not None]
                for j, (a, b) in enumerate(zip(its[:-1], its[1:])):
                    shared += a["end"] == b["start"]
                    q = np.asarray(pcs[j]["end"])
                    if any(np.hypot(*(q - np.asarray(e["xy"]))) <= e["r"] + 1e-9 for e in ends):
                        continue
                    kv.append(_ang(piece_tangent(pcs[j], "end"), piece_tangent(pcs[j + 1], "start")))
                for it, p in zip(its, pcs):
                    if p["type"] == "arc":
                        rmin.append(p["r"] / wid[it["id"]])
            kv = np.asarray(kv)
            njoin = sum(max(len(v) - 1, 0) for v in by.values())
            num["kicad"] = {"written": rb["n_written"], "read": len(rb["items"]), "missing": len(rb["missing"]),
                            "joins": njoin, "joins_same_nm": int(shared),
                            "kinks_over_0.1deg_visible": int(np.sum(kv > 0.1)),
                            "kink_max_visible_deg": round(float(kv.max()), 4) if len(kv) else 0.0,
                            "arc_r_over_w_min": round(float(min(rmin)), 4) if rmin else None,
                            "arcs_r_below_1p5w": int(np.sum(np.asarray(rmin) < A["arc_r_min_w"] - 1e-9)),
                            "board": _rel(out / f"{tag}tracks-g1.kicad_pcb")}
        else:
            num["kicad"] = {"skipped": why}
    inputs = {"axes_json": {"path": _rel(axes_json), "sha256": _sha(axes_json)},
              "graph_json": {"path": _rel(graph_json), "sha256": _sha(graph_json)},
              "params": {"path": _rel(synth / "data" / "params.json"), "sha256": _sha(synth / "data" / "params.json")},
              "fit_code": {"path": _rel(pathlib.Path(__file__)), "sha256": _sha(pathlib.Path(__file__))}}

    def r6(v):
        return [round(float(x), 6) for x in v]
    elements, chains_doc, tapers, manual = [], [], [], []
    for t in res["tracks"]:
        for p in t["pieces"]:
            e = {"id": p["id"], "type": p["type"], "start": r6(p["start"]), "mid": r6(p["mid"]), "end": r6(p["end"]),
                 "width_mm": p["width_mm"], "chain": p["chain"], "bus": p["bus"], "status": p["status"],
                 "role": p["role"], "comp": t["comp"]}
            if p["type"] == "arc":
                e["r_mm"] = round(p["r"], 6)
            elements.append(e)
        for k, tz in enumerate(t["tapers"]):
            tapers.append({"id": "z%04d.%d" % (t["chain"], k), "chain": t["chain"], "comp": t["comp"],
                           "from_mm": tz["from_mm"], "to_mm": tz["to_mm"], "taper_mm": tz["taper_mm"],
                           "xy": r6(tz["xy"]), "outline": tz["outline"], "frame": FRAME})
        dv = t["dev"]
        chains_doc.append({
            "chain": t["chain"], "status": t["status"], "reasons": t["reasons"], "bus": t["bus"], "comp": t["comp"],
            "elements": [p["id"] for p in t["pieces"]], "flags": [str(f) for f in t["flags"]],
            "ends": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in e.items()} for e in t["ends"]],
            "dev_axis_p95_max_mm": None if dv is None else [round(float(np.percentile(dv["axis"], 95)), 4),
                                                            round(float(dv["axis"].max()), 4)],
            "kappa_ok": t["kappa_ok"]})
        if t["status"] == "manual":
            q = t["pieces"][len(t["pieces"]) // 2]["mid"] if t["pieces"] else None
            manual.append({"chain": t["chain"], "reasons": t["reasons"], "at": None if q is None else r6(q)})
    doc = {"frame": "roland_mm", "task": "9c", "region": name, "box_mm": box, "inputs": inputs,
           "params": {k: (list(v) if isinstance(v, tuple) else v) for k, v in A.items()},
           "width_set_mm": list(WIDTH_SET_MM), "numbers": num, "buses": res["buses"], "manual": manual,
           "chains": chains_doc, "tapers": tapers, "skipped": res.get("skipped", []), "elements": elements,
           "notes": {
               "element": "id t<chain>.<k> (stable: chain id of 9a/9b + order along the chain); type arc|seg; "
                          "start / mid / end mm (KiCad PCB_ARC / PCB_TRACK); width from the set; role body | bus "
                          "(exact parallel offset of the bus reference) | connector (end at a pad / junction) | "
                          "kink (counted fallback) | pour_ext (0.6 mm into the pour) | straight_chain",
               "status": "auto | manual (9b manual review, or a 9c kink / curvature fallback; reasons in chains)",
               "taper": "width step: one polygon of the same chain (zone, Task 10) between two pieces of the two widths",
               "kicad": "numbers.kicad: written into a new board, loaded again, joins measured in integer nm"}}
    (out / f"{tag}tracks.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    if images:
        warp = register.Warp.load()
        scan = geom.load_scan()
        g3 = cv2.medianBlur(scan, 3)
        m2p = lambda q: _mm_to_px(warp, np.asarray(q, float).reshape(-1, 2))        # noqa: E731
        allpts = np.array([p["start"] for t in res["tracks"] for p in t["pieces"]])
        if len(allpts):
            bb = (allpts[:, 0].min(), allpts[:, 1].min(), allpts[:, 0].max(), allpts[:, 1].max())
            bpx = _box_px(warp, bb)
            sc_ = 2 if box is None else 5
            cv2.imwrite(str(out / f"{tag}tracks-overview.png"), overlay_tracks(res, g3, bpx, m2p, scale=sc_))
        if box is None:
            frag = out / f"{tag}tracks-frag"
            frag.mkdir(exist_ok=True)
            for f_ in frag.glob("*.png"):
                f_.unlink()
            for nm, bmm, sc_ in tracks_fragments(res, chains, A, gdoc, warp):
                bpx = _box_px(warp, bmm, 0.0)
                a = cv2.cvtColor(g3[bpx[1]:bpx[3], bpx[0]:bpx[2]], cv2.COLOR_GRAY2BGR)
                a = cv2.resize(a, None, fx=sc_, fy=sc_, interpolation=cv2.INTER_NEAREST)
                b = overlay_tracks(res, g3, bpx, m2p, scale=sc_)
                cv2.imwrite(str(frag / f"{nm}.png"), np.hstack([a, np.full((a.shape[0], 6, 3), 255, np.uint8), b]))
    return res, doc


def tracks_fragments(res, chains, A, gdoc, warp):
    """(name, box mm, scale): the threshold windows, the largest buses, tapers, end fallbacks, arc+straight ends,
    parasitic arcs, the largest |dkappa| and deviations (a few of each, evenly spread)."""
    by = {c["id"]: c for c in chains}
    out = [(k, b, 3 if k == "vco" else 5) for k, b in arc_windows(gdoc, warp).items()]

    def around(q, half):
        return (float(q[0] - half), float(q[1] - half), float(q[0] + half), float(q[1] + half))

    def spread(items, k):
        return [items[int(i)] for i in np.linspace(0, len(items) - 1, k).round()] if len(items) > k else items
    T = {t["chain"]: t for t in res["tracks"]}
    for b in sorted([b for b in res["buses"] if b["members"]], key=lambda b: -len(b["members"]))[:3]:
        P = np.concatenate([by[m]["axis"] for m in [b["ref"]] + [x["chain"] for x in b["members"]]])
        c = P.mean(axis=0)
        out.append((f"bus-{b['id']}", around(c, min(max(np.ptp(P[:, 0]), np.ptp(P[:, 1])) / 2 + 1, 12)), 5))
    tz = [(t["chain"], z) for t in res["tracks"] for z in t["tapers"]]
    for cid, z in spread(tz, 4):
        out.append((f"taper-{cid}", around(z["xy"], 3.0), 8))
    fb = [t for t in res["tracks"] if any(str(f).startswith("end fallback") for f in t["flags"])]
    for t in spread(fb, 6):
        out.append((f"fallback-{t['chain']}", around(by[t["chain"]]["axis"].mean(axis=0), 4.0), 8))
    al = [t for t in res["tracks"] if any(e["connector"] == "arc+straight" for e in t["ends"])]
    for t in spread(al, 3):
        e = [e for e in by[t["chain"]]["ends"] if e.get("xy") is not None]
        out.append((f"arc-line-{t['chain']}", around(e[0]["xy"] if e else by[t["chain"]]["axis"][0], 3.5), 8))
    par = []
    for t in res["tracks"]:
        for j in parasitic_arcs(t["pieces"], A["arc_par_len_mm"], A["arc_par_turn_deg"], A["arc_par_ratio"]):
            par.append((t["chain"], t["pieces"][j]["mid"]))
    for cid, q in spread(par, 4):
        out.append((f"parasitic-{cid}", around(q, 2.0), 10))
    dks = []
    for t in res["tracks"]:
        d = curvature_jumps(t["pieces"])
        if len(d):
            j = int(np.argmax(d))
            dks.append((float(d[j]), t["chain"], t["pieces"][j]["end"]))
    for v, cid, q in sorted(dks, reverse=True)[:3]:
        out.append((f"dkappa-{cid}", around(q, 2.5), 10))
    dv = sorted([(float(t["dev"]["axis"].max()), t["chain"]) for t in res["tracks"] if t["dev"] is not None],
                reverse=True)
    for v, cid in dv[:3]:
        ax = by[cid]["axis"]
        out.append((f"deviation-{cid}", around(ax.mean(axis=0), min(max(np.ptp(ax[:, 0]), np.ptp(ax[:, 1])) / 2 + 1, 8)),
                    6))
    return out


def window_compare(res, name="vco", out_dir=None):
    """Pilot window rebuilt through 9a-9c against the Task 1 window pipeline (pilot 1 port): coverage / extra on the
    window raster (report.metrics) with the Task 1 pours and pads, and tracks only.  The 9c tracks (Roland mm of the
    Task 4 warp) are mapped back to scan px and into the Task 1 frame (px x MM_PX)."""
    import pathlib
    from . import register, report, window as win
    from .geom import MM_PX
    synth = pathlib.Path(__file__).resolve().parents[1]
    old = win.run(name, out_dir=out_dir or synth / "work" / "arcs-win" / f"{name}-task1", images=False, log=None)
    g_old, m = old["geom"], old["mask"]
    warp = register.Warp.load()
    tr = []
    for t in res["tracks"]:
        for p in t["pieces"]:
            q = _mm_to_px(warp, np.array([p["start"], p["mid"], p["end"]])) * MM_PX
            pc = {"type": p["type"], "start": q[0].tolist(), "mid": q[1].tolist(), "end": q[2].tolist(), "frame": FRAME}
            if p["type"] == "arc":
                pc["r"] = float(np.hypot(*(q[0] - _circle(pc))))
            tr.append({"pieces": [pc], "width_mm": p["width_mm"]})
    out = {}
    for tag, tracks in (("task1", g_old["tracks"]), ("task9c", tr)):
        for kind, extra in (("with_task1_pours_pads", {}), ("tracks_only", {"zones": [], "pads": []})):
            g = dict(g_old, tracks=tracks, **extra)
            mm = report.metrics(dict(g, stats={}), m)
            out[f"{tag}/{kind}"] = {"orig_covered": mm["orig_covered"], "extra": mm["extra"]}
    out["task1_metrics"] = {k: old["metrics"].get(k) for k in ("arcs", "segments", "arc_r_min_mm", "arcs_r_below_0.3mm",
                                                                 "kinks_over_2deg_visible", "kinks_over_0.1deg_visible",
                                                                 "kink_max_deg", "piece_len_median_mm")}
    return out


def main_arcs(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Task 9c: arcs and ends (Roland mm) -> tracks.json")
    ap.add_argument("--name", default="synth")
    ap.add_argument("--axes-json")
    ap.add_argument("--graph-json")
    ap.add_argument("--out")
    ap.add_argument("--box", nargs=4, type=float)
    ap.add_argument("--tag")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--no-kicad", action="store_true")
    a = ap.parse_args(argv)
    res, doc = run_arcs(a.name, a.axes_json, a.graph_json, a.out, box=a.box, images=not a.no_images,
                        kicad=not a.no_kicad, tag=a.tag)
    print(json.dumps(doc["numbers"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    import sys as _sys
    if len(_sys.argv) > 1 and _sys.argv[1] == "arcs":
        main_arcs(_sys.argv[2:])
    else:
        main()
