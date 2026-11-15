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
