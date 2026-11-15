"""Task 5b: Rev-A footprints onto their places on the Roland drawing (one placement in roland_mm for both variants).

Inputs: work/place/footprints.json (tools/place.py, pcbnew: Rev-A pads in the footprint's local frame), work/reva.json,
work/holes_mm.json (Roland holes + grid candidates, roland_mm), work/holes.json ("unclear" candidates, scan_px -> through
the Task 4 warp), data/wire_pads_mm.json, data/outline_mm.json, data/frame-euro.json, data/reva-extras.json,
mechanical/service-manual-check/synth/cmp/diff.json (which Rev-A parts have no twin on the Roland drawing).

Method (numpy / scipy; the scan only for the last step):
  1. prediction of a part's Roland place from its Rev-A place: an affine G (Rev-A -> Roland, start: Task 5a's 14 ICs)
     plus a smooth local correction from already placed parts (kernel average of their residuals, sigma 5 mm);
  2. search: for each orientation (prior = Rev-A's), hypotheses "pad i on hole j" for holes within a radius of the
     predicted pad, refined by least squares on the pads that found a hole within MATCH_TOL; ranking: number of pad
     numbers with a hole, then distance to the prediction, residual and orientation (Rev-A's first);
  3. rounds: ICs first (unique patterns, they become anchors), then all parts with a shrinking radius; in each round the
     parts claim holes greedily (strongest first), a hole serves one part;
  4. parts whose pads do not all find a hole: "other pins" search (2-pin: a hole pair on the same axis with another
     pitch; more pins: a loose fit, tolerance LOOSE_TOL), else the scan is searched for a faint drill dot at each
     missing pad (scan_peak);
  5. final pose: rc.deviation.best_fit of the local pads onto the chosen holes (orientation fixed), kicad_rot only.

Conventions: rot_cw is rc.deviation's clockwise angle; kicad_rot = (-rot_cw) % 360 is what goes to
FOOTPRINT.SetOrientationDegrees; x, y is the footprint origin (KiCad position) in roland_mm; euro_mm = roland + shift.
"""
import hashlib
import json
import math
import pathlib
import re

import numpy as np
from scipy.spatial import cKDTree

from rc.deviation import best_fit

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
DATA, WORK = SYNTH / "data", SYNTH / "work"
FOOTPRINTS_JSON = WORK / "place" / "footprints.json"
REVA_JSON = WORK / "reva.json"
HOLES_MM_JSON = WORK / "holes_mm.json"
HOLES_PX_JSON = WORK / "holes.json"
WIRE_PADS_JSON = DATA / "wire_pads_mm.json"
OUTLINE_JSON = DATA / "outline_mm.json"
FRAME_EURO_JSON = DATA / "frame-euro.json"
EXTRAS_JSON = DATA / "reva-extras.json"
WARP_JSON = DATA / "roland_warp.json"
DIFF_JSON = REPO / "mechanical" / "service-manual-check" / "synth" / "cmp" / "diff.json"
PLACEMENT_JSON = DATA / "placement.json"

# acceptance (plan Task 5b)
PIN_TOL = 0.15          # mm, pin to Roland hole
CENTRE_TOL = 0.15       # mm, centre error (RMS of the pin residuals, see centre_err)
ROT_TOL = 2.0           # deg, residual rotation (Kabsch on the matched pins)

MATCH_TOL = 0.45        # mm, pad <-> hole association during the search
LOOSE_TOL = 1.6         # mm, "other pins": a pin of the Roland twin may be this far from the Rev-A pad
RIBBON_OFFSET = (-0.44, -0.84)   # Task 4/5a: drill dot of a ribbon pad = tick end + offset
WIRE_PAD_EXCL = 0.6     # mm, a hole this close to a Roland wire pad belongs to the wire pad, not to a part
ROTS = (0, 90, 180, 270)
WIDE_RADIUS = 3.5       # mm, last search for parts that are still incomplete
HOLE_SIGMA = 0.06       # mm, scatter of a drawn hole centre (Task 4: median pair error 0.057 mm)
SIGMA_CORR = 5.0        # mm, kernel of the local correction
W0_CORR = 0.02          # shrink of the local correction towards G where anchors are sparse

KIND_RANK = {"hole": 0, "grid": 1, "unclear": 2, "scan_peak": 3}


# ------------------------------------------------------------------------------------------------ small helpers

def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def rel(p):
    p = pathlib.Path(p).resolve()
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def rot_cw(pts, deg):
    """Same as rc.deviation._rotate: visually clockwise on screen (y down)."""
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    pts = np.asarray(pts, float).reshape(-1, 2)
    return pts @ np.array([[c, s], [-s, c]])


def roland_ref(ref):
    """Rev-A (KiCad) reference -> name on the Roland drawing (inverse of compare.py kref: VR->RV, TR->Q, IC->U)."""
    m = re.fullmatch(r"(RV|Q|U)(\d+)", ref)
    return {"RV": "VR", "Q": "TR", "U": "IC"}[m[1]] + m[2] if m else ref


def pad_groups(pads):
    """Indices of the pads grouped by pad number (a universal footprint has several pads per number)."""
    order, groups = [], {}
    for i, p in enumerate(pads):
        n = str(p["num"])
        if n not in groups:
            groups[n] = []
            order.append(n)
        groups[n].append(i)
    return [groups[n] for n in order], order


def kabsch_angle(src, dst):
    """Rotation (deg, clockwise on screen like rc.deviation) that best maps centred src onto centred dst."""
    a = np.asarray(src, float) - np.mean(src, axis=0)
    b = np.asarray(dst, float) - np.mean(dst, axis=0)
    # y down: clockwise on screen = positive atan2 in (x, y)
    num = float(np.sum(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]))
    den = float(np.sum(a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1]))
    return math.degrees(math.atan2(num, den))


def symmetric_under_180(local, groups):
    """True when the pad layout maps onto itself turned by 180 deg (as a set of positions)."""
    P = np.asarray(local, float)
    c = P.mean(axis=0)
    Q = 2 * c - P
    d = cKDTree(P).query(Q)[0]
    return bool(np.all(d < 1e-3))


# ------------------------------------------------------------------------------------------------ holes

class HolePool:
    """Roland holes (roland_mm) with an owner per hole (a hole serves one part)."""

    def __init__(self, xy, kind, ids):
        self.xy = np.asarray(xy, float).reshape(-1, 2)
        self.kind = list(kind)
        self.ids = list(ids)
        self.tree = cKDTree(self.xy)
        self.owner = [None] * len(self.xy)

    def free(self, j, me):
        return self.owner[j] is None or self.owner[j] == me

    def near(self, q, r, me=None):
        return [j for j in self.tree.query_ball_point(q, r) if self.free(j, me)]

    def nearest(self, q, tol, me=None, k=6):
        """(index, distance) of the nearest free hole within tol, or (None, inf)."""
        d, j = self.tree.query(q, k=min(k, len(self.xy)), distance_upper_bound=tol)
        for dd, jj in zip(np.atleast_1d(d), np.atleast_1d(j)):
            if np.isfinite(dd) and self.free(int(jj), me):
                return int(jj), float(dd)
        return None, math.inf

    def claim(self, js, me):
        for j in js:
            self.owner[j] = me

    def release(self, me):
        self.owner = [None if o == me else o for o in self.owner]

    def add(self, xy, kind, ids):
        """Append holes (no owner); the tree is rebuilt."""
        if not len(xy):
            return
        self.xy = np.vstack([self.xy, np.asarray(xy, float).reshape(-1, 2)])
        self.kind += list(kind)
        self.ids += list(ids)
        self.owner += [None] * len(kind)
        self.tree = cKDTree(self.xy)


def match_groups(P, s, pool, groups, tol, me):
    """For each pad number the pad and free hole with the smallest distance (holes distinct within the part).
    Returns {group index: (pad index, hole index, distance)}."""
    Q = P + s
    cand = []
    for g, idx in enumerate(groups):
        for i in idx:
            for j in pool.near(Q[i], tol, me):
                cand.append((float(np.hypot(*(pool.xy[j] - Q[i]))), g, i, j))
    cand.sort()
    out, used = {}, set()
    for d, g, i, j in cand:
        if g in out or j in used:
            continue
        out[g] = (i, j, d)
        used.add(j)
    return out


def refine(P, s, pool, groups, tol, me, iters=3):
    m = {}
    for _ in range(iters):
        m = match_groups(P, s, pool, groups, tol, me)
        if not m:
            return s, m
        i = [v[0] for v in m.values()]
        j = [v[1] for v in m.values()]
        s = s + (pool.xy[j] - (P[i] + s)).mean(axis=0)
    return s, match_groups(P, s, pool, groups, tol, me)


def rot_penalty(rot, prior, symmetric):
    d = (rot - prior) % 360
    if d == 0:
        return 0.0
    if d == 180:
        return 0.05 if symmetric else 0.6
    return 0.9


def search(local, groups, pred_centroid, pool, radius, tol, me, prior_rot, rots=ROTS, symmetric=False):
    """Candidate poses (best first).  pred_centroid: predicted centre of the pads (roland_mm)."""
    L = np.asarray(local, float)
    n = len(L)
    anchors = [0]
    if n > 1:
        far = int(np.argmax(np.hypot(*(L - L[0]).T)))
        anchors.append(far)
        mid = int(np.argmin(np.hypot(*(L - L.mean(axis=0)).T)))
        if mid not in anchors:
            anchors.append(mid)
    out = []
    for rot in rots:
        P = rot_cw(L, rot)
        s0 = np.asarray(pred_centroid, float) - P.mean(axis=0)
        seen = []
        for i in anchors:
            for j in pool.near(s0 + P[i], radius, me):
                s = pool.xy[j] - P[i]
                if any(np.hypot(*(s - t)) < 0.15 for t in seen):
                    continue
                seen.append(s)
                s2, m = refine(P, s, pool, groups, tol, me)
                if not m:
                    continue
                res = np.array([v[2] for v in m.values()])
                dist = float(np.hypot(*(s2 + P.mean(axis=0) - pred_centroid)))
                if dist > radius + tol:
                    continue
                if rot_penalty(rot, prior_rot, symmetric) >= 0.5 and (len(m) < len(groups) or res.max() > 0.2):
                    continue                   # another orientation than Rev-A's only with every pin on a hole
                out.append({"rot": rot, "s": s2, "c": s2 + P.mean(axis=0), "m": m, "n": len(m), "rms": float(np.sqrt(np.mean(res ** 2))),
                            "maxd": float(res.max()), "dist": dist,
                            "pen": dist / max(radius, 1e-6) + float(np.sqrt(np.mean(res ** 2))) / tol
                            + rot_penalty(rot, prior_rot, symmetric)})
    # dedupe (same pose reached from several hypotheses)
    out.sort(key=lambda c: (-c["n"], c["pen"]))
    uniq = []
    for c in out:
        if any(np.hypot(*(u["c"] - c["c"])) < 0.2 and (u["rot"] == c["rot"] or
                                                       (symmetric and (u["rot"] - c["rot"]) % 180 == 0))
               for u in uniq):
            continue
        uniq.append(c)
    return uniq


def ambiguity(cands, groups_n):
    """Distance between the best pose and the best other pose with as many matched pads and a similar penalty
    (a neighbour of the same footprint), or None."""
    if len(cands) < 2:
        return None
    b = cands[0]
    cb = b["c"]
    for c in cands[1:]:
        if c["n"] < b["n"]:
            break
        if np.hypot(*(c["c"] - cb)) > 0.8 and c["pen"] - b["pen"] < 0.25:
            return float(np.hypot(*(c["c"] - cb)))
    return None


# ------------------------------------------------------------------------------------------------ prediction

class Predictor:
    """Rev-A centre (euro_mm) -> Roland centre (roland_mm): affine G plus kernel-averaged residuals of anchors."""

    def __init__(self, G, anchors_a=(), anchors_b=(), sigma=SIGMA_CORR, w0=W0_CORR):
        self.G = np.asarray(G, float)          # 2 x 3
        self.a = np.asarray(anchors_a, float).reshape(-1, 2)
        self.b = np.asarray(anchors_b, float).reshape(-1, 2)
        self.sigma, self.w0 = sigma, w0
        self.r = self.b - self.g(self.a) if len(self.a) else np.zeros((0, 2))

    def g(self, q):
        q = np.asarray(q, float).reshape(-1, 2)
        return q @ self.G[:, :2].T + self.G[:, 2]

    def __call__(self, q, skip=None):
        q = np.asarray(q, float).reshape(2)
        base = self.g(q)[0]
        if not len(self.a):
            return base
        d2 = np.sum((self.a - q) ** 2, axis=1)
        w = np.exp(-d2 / (2 * self.sigma ** 2))
        if skip is not None:
            w[skip] = 0.0
        return base + (w[:, None] * self.r).sum(axis=0) / (w.sum() + self.w0)

    def loo(self):
        """Leave-one-out prediction errors of the anchors (mm)."""
        return np.array([np.hypot(*(self(self.a[k], skip=k) - self.b[k])) for k in range(len(self.a))])


def fit_affine(a, b, w=None):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    X = np.hstack([a, np.ones((len(a), 1))])
    if w is not None:
        X = X * np.sqrt(w)[:, None]
        b = b * np.sqrt(w)[:, None]
    sol, *_ = np.linalg.lstsq(X, b, rcond=None)
    return sol.T                              # 2 x 3


def robust_affine(a, b, iters=5, k=3.0, floor=0.5):
    keep = np.ones(len(a), bool)
    G = fit_affine(a, b)
    for _ in range(iters):
        G = fit_affine(a[keep], b[keep])
        r = np.hypot(*(b - (a @ G[:, :2].T + G[:, 2])).T)
        nk = r < max(k * float(np.median(r[keep])), floor)
        if (nk == keep).all():
            break
        keep = nk
    return G, keep


# ------------------------------------------------------------------------------------------------ one part

class Part:
    def __init__(self, fp):
        self.ref = fp["ref"]
        self.fp = fp
        self.local = np.array([[p["lx"], p["ly"]] for p in fp["pads"]], float)
        self.groups, self.nums = pad_groups(fp["pads"])
        self.prior = int(round((-fp["rot"]) % 360)) % 360          # rc.deviation rot_cw of Rev-A's orientation
        self.reva_abs = np.array([[p["x"], p["y"]] for p in fp["pads"]], float)
        # Rev-A centre = centre of the pads that are used (one per number for universal footprints)
        self.reva_centre = self.reva_abs.mean(axis=0)
        self.symmetric = symmetric_under_180(self.local, self.groups)
        self.best = None
        self.amb = None

    @property
    def ng(self):
        return len(self.groups)


def place_round(parts, pool, pred, radius, tol=MATCH_TOL, order_key=None):
    """Search every part without claims, then claim greedily (strongest first) and search again among free holes."""
    first = {}
    for p in parts:
        pool.release(p.ref)
    for p in parts:
        c = search(p.local, p.groups, pred(p.reva_centre), pool, radius, tol, p.ref, p.prior, symmetric=p.symmetric)
        first[p.ref] = c
    def strength(p):
        c = first[p.ref]
        if not c:
            return (1, 0, 0, 0)
        b = c[0]
        amb = ambiguity(c, p.ng) is not None
        return (0, -b["n"] / p.ng, amb, -p.ng, b["pen"])
    for p in sorted(parts, key=strength):
        c = search(p.local, p.groups, pred(p.reva_centre), pool, radius, tol, p.ref, p.prior, symmetric=p.symmetric)
        p.best = c[0] if c else None
        p.amb = ambiguity(c, p.ng)
        p.cands = c[:5]
        if p.best is not None:
            pool.claim([v[1] for v in p.best["m"].values()], p.ref)


def confident(p, maxd=0.3):
    b = p.best
    return b is not None and b["n"] == p.ng and b["maxd"] <= maxd and p.amb is None


# ------------------------------------------------------------------------------------------------ other pins

def pair_search(p, pool, pred_c, radius):
    """2-pin parts: two free holes on the part's axis (any pitch) near the predicted centre."""
    if p.ng != 2:
        return None
    pitch = float(np.hypot(*(p.local[p.groups[1][0]] - p.local[p.groups[0][0]])))
    best = None
    lo, hi = max(1.5, 0.4 * pitch), max(1.6 * pitch, pitch + 5.0)
    cand = pool.near(pred_c, radius + hi / 2, p.ref)
    P0 = rot_cw(p.local, p.prior)
    ax = P0[p.groups[1][0]] - P0[p.groups[0][0]]
    ax = ax / np.linalg.norm(ax)
    for ii, j1 in enumerate(cand):
        for j2 in cand[ii + 1:]:
            v = pool.xy[j2] - pool.xy[j1]
            Lv = float(np.linalg.norm(v))
            if not lo <= Lv <= hi:
                continue
            cosang = abs(float(np.dot(v / Lv, ax)))
            if cosang < math.cos(math.radians(4)):
                continue
            mid = (pool.xy[j1] + pool.xy[j2]) / 2
            dm = float(np.hypot(*(mid - pred_c)))
            if dm > radius:
                continue
            score = dm + 0.15 * abs(Lv - pitch)
            if best is None or score < best[0]:
                # pin 1 on the hole on pin 1's side (Rev-A orientation kept)
                a, b = (j1, j2) if np.dot(pool.xy[j2] - pool.xy[j1], ax) > 0 else (j2, j1)
                best = (score, a, b, Lv, dm)
    if best is None:
        return None
    _, a, b, Lv, dm = best
    return {"holes": [a, b], "pitch_roland": Lv, "pitch_reva": pitch, "dist": dm}


def pitch_of(p):
    return float(np.hypot(*(p.local[p.groups[1][0]] - p.local[p.groups[0][0]])))


def pitch_found(p, chosen, pool):
    j = [chosen[g][1] for g in sorted(chosen)]
    return float(np.hypot(*(pool.xy[j[1]] - pool.xy[j[0]])))


def axis_scale(p, chosen, pool, rot):
    """Separate x / y scale of the pin layout that best maps the (rotated) pads onto their holes.
    Returns (sx, sy, max residual after the scaled fit)."""
    gi = sorted(chosen)
    P = rot_cw(p.local[[chosen[g][0] for g in gi]], rot)
    H = pool.xy[[chosen[g][1] for g in gi]]
    Pc, Hc = P - P.mean(axis=0), H - H.mean(axis=0)
    sc = []
    for k in (0, 1):
        den = float(np.sum(Pc[:, k] ** 2))
        sc.append(float(np.sum(Pc[:, k] * Hc[:, k]) / den) if den > 1e-6 else 1.0)
    res = np.hypot(*(Hc - Pc * np.array(sc)).T)
    return sc[0], sc[1], float(res.max())


def rot_sigma(src_rotated):
    """1-sigma of the Kabsch angle (deg) from HOLE_SIGMA scatter of the holes."""
    a = np.asarray(src_rotated, float)
    r2 = float(np.sum((a - a.mean(axis=0)) ** 2))
    return math.degrees(HOLE_SIGMA / math.sqrt(r2)) if r2 > 0 else None


def loose_fit(p, pool, pred_c, radius):
    cands = search(p.local, p.groups, pred_c, pool, radius, LOOSE_TOL, p.ref, p.prior, symmetric=p.symmetric)
    if not cands:
        return None
    b = cands[0]
    if b["n"] < max(2, math.ceil(0.75 * p.ng)):
        return None
    good = sum(1 for v in b["m"].values() if v[2] <= 0.3)
    if good < max(1, p.ng // 2):
        return None
    return b


# ------------------------------------------------------------------------------------------------ final pose

def final_pose(p, pool, hole_ids_by_group, rot):
    """best_fit of the chosen pads onto the chosen holes; orientation fixed; returns pose dict."""
    gi = sorted(hole_ids_by_group)
    pads_idx = [hole_ids_by_group[g][0] for g in gi]
    holes = [hole_ids_by_group[g][1] for g in gi]
    fit = best_fit(p.local[pads_idx], pool.xy[holes], rotations=(rot,))
    P = rot_cw(p.local, fit.rot) + np.array([fit.dx, fit.dy])
    return fit, P


def describe_pins(p, P, chosen, pool, scan_peaks):
    """Per pad: deviation to its hole (chosen hole, or nearest hole of any owner/kind, or scan peak)."""
    pins = []
    chosen_pad = {v[0]: v[1] for v in chosen.values()}
    for i, pad in enumerate(p.fp["pads"]):
        rec = {"num": str(pad["num"]), "x": round(float(P[i][0]), 4), "y": round(float(P[i][1]), 4)}
        if i in chosen_pad:
            j = chosen_pad[i]
            rec.update(hole=pool.ids[j], kind=pool.kind[j], dev=round(float(np.hypot(*(pool.xy[j] - P[i]))), 4))
        else:
            d, j = pool.tree.query(P[i])
            sp = scan_peaks.get((p.ref, i))
            if sp is not None and sp["dev"] < d:
                rec.update(hole=None, kind="scan_peak", dev=round(sp["dev"], 4), peak=sp)
            else:
                rec.update(hole=pool.ids[int(j)], kind=pool.kind[int(j)], dev=round(float(d), 4),
                           hole_owner=pool.owner[int(j)])
        pins.append(rec)
    return pins


# ------------------------------------------------------------------------------------------------ inputs

def load_json(p):
    return json.loads(pathlib.Path(p).read_text())


def wire_pad_centres(wp):
    out = []
    for p in wp["pads"]:
        xy = np.asarray(p["xy_mm"], float)
        if p["group"].startswith("control_"):
            xy = xy + RIBBON_OFFSET
        out.append((p["id"], p.get("roland_no"), xy))
    return out


def build_pool(holes_mm, holes_px, warp, wire_pads, mounting):
    xy, kind, ids, dropped = [], [], [], []
    wpc = np.array([c for _, _, c in wire_pads]) if wire_pads else np.zeros((0, 2))
    mh = np.array([m["xy_mm"] for m in mounting]) if mounting else np.zeros((0, 2))

    def add(q, k, i, why=None):
        q = np.asarray(q, float)
        if len(wpc) and np.min(np.hypot(*(wpc - q).T)) < WIRE_PAD_EXCL:
            dropped.append({"id": i, "kind": k, "why": "wire pad"})
            return
        if len(mh) and np.min(np.hypot(*(mh - q).T)) < 1.0:
            dropped.append({"id": i, "kind": k, "why": "mounting ring"})
            return
        if why == "mounting ring":
            dropped.append({"id": i, "kind": k, "why": "mounting ring"})
            return
        xy.append(q)
        kind.append(k)
        ids.append(i)

    for h in holes_mm["holes"]:
        if h.get("board") == "synth" and h.get("class") == "hole":
            add(h["xy_mm"], "hole", h["id"], h.get("why"))
    for h in holes_mm["grid_candidates"]:
        if h.get("board") == "synth":
            add(h["xy_mm"], "grid", h["id"])
    unc = [c for c in holes_px["candidates"] if c.get("board") == "synth" and c.get("class") == "unclear"]
    if unc and warp is not None:
        q = warp.apply(np.array([[c["x"], c["y"]] for c in unc], float))
        for c, m in zip(unc, q):
            add(m, "unclear", c["id"])
    # the same spot found twice (grid candidate on a found hole): keep the stronger kind
    keep = []
    order = sorted(range(len(xy)), key=lambda k: KIND_RANK[kind[k]])
    tree_pts = []
    for k in order:
        if tree_pts and np.min(np.hypot(*(np.array(tree_pts) - xy[k]).T)) < 0.25:
            dropped.append({"id": ids[k], "kind": kind[k], "why": "duplicate of a stronger candidate"})
            continue
        tree_pts.append(xy[k])
        keep.append(k)
    keep.sort()
    return HolePool([xy[k] for k in keep], [kind[k] for k in keep], [ids[k] for k in keep]), dropped


# ------------------------------------------------------------------------------------------------ scan peaks

def scan_peak_search(gray, mm_to_px, px_mm, q_mm, r_mm=0.3, contrast=45, peak_min=200, cu=(110, 205), paper_max=212):
    """A faint drill dot near q_mm: local maximum of the blurred scan within r_mm, brighter than the ring around it
    (3.5-5.5 px) by `contrast`, the ring being copper (median in `cu`) and closed: no twelfth of the ring is paper
    (sector median <= paper_max), so a bright spot on a copper / paper edge is not a dot.  Thresholds measured on the
    scan (task-5b report): found holes peak 224-248 / contrast 61-92 (5-95 %), ring 144-180.  Returns dict or None."""
    import cv2
    cx, cy = mm_to_px(np.asarray(q_mm, float).reshape(1, 2))[0]
    R = 9
    x0, y0 = int(round(cx)) - R, int(round(cy)) - R
    win = gray[y0:y0 + 2 * R + 1, x0:x0 + 2 * R + 1].astype(np.float32)
    if win.shape != (2 * R + 1, 2 * R + 1):
        return None
    b = cv2.GaussianBlur(win, (0, 0), 0.8)
    yy, xx = np.mgrid[0:2 * R + 1, 0:2 * R + 1]
    rr0 = np.hypot(xx - (cx - x0), yy - (cy - y0))
    m = rr0 <= r_mm / px_mm
    k = np.argmax(np.where(m, b, -1))
    py, px = divmod(int(k), 2 * R + 1)
    rr = np.hypot(xx - px, yy - py)
    ring = (rr >= 3.5) & (rr <= 5.5)
    ring_med = float(np.median(win[ring]))
    bring = b[ring]
    ang = np.arctan2(yy - py, xx - px)[ring]
    sec = ((ang + np.pi) / (2 * np.pi) * 12).astype(int) % 12
    sec_max = max(float(np.median(bring[sec == k])) for k in range(12) if np.any(sec == k))
    pk = float(b[py, px])
    ink = float(np.mean(win[ring] < 105))
    ok = (pk >= peak_min and pk - ring_med >= contrast and cu[0] <= ring_med <= cu[1]
          and sec_max <= paper_max)
    return {"ok": bool(ok), "px": [float(px + x0), float(py + y0)], "peak": round(pk, 1), "ring": round(ring_med, 1),
            "ring_sector_max": round(sec_max, 1), "ink_frac": round(ink, 2), "centre_gray": round(float(b[R, R]), 1)}


# ------------------------------------------------------------------------------------------------ finish

def finish_part(p, pool, pc, search_r, shift):
    """Final pose, metrics and status of one part (after the rounds).  pc: predicted centre (roland_mm)."""
    b = p.best
    status, reason, value = None, None, None
    chosen = dict(b["m"]) if b else {}
    rot = b["rot"] if b else p.prior
    alt = None
    if b is None or b["n"] < p.ng:
        # other pins?
        pool.release(p.ref)
        if p.ng == 2:
            ps = pair_search(p, pool, pc, search_r)
            if ps is not None and abs(ps["pitch_roland"] - ps["pitch_reva"]) > 2 * PIN_TOL:
                alt = ("pair", ps)
        elif p.ng >= 3:
            lf = loose_fit(p, pool, pc, search_r)
            if lf is not None and lf["n"] > (b["n"] if b else 0):
                alt = ("loose", lf)
        if alt is None and b is not None:
            pool.claim([v[1] for v in b["m"].values()], p.ref)
    if alt is not None and alt[0] == "pair":
        ps = alt[1]
        pool.claim(ps["holes"], p.ref)
        g0, g1 = p.groups[0][0], p.groups[1][0]
        mid = (pool.xy[ps["holes"][0]] + pool.xy[ps["holes"][1]]) / 2
        P = rot_cw(p.local, p.prior)
        s = mid - (P[g0] + P[g1]) / 2
        rot = p.prior
        chosen = {0: (g0, ps["holes"][0], float(np.hypot(*(pool.xy[ps['holes'][0]] - (P[g0] + s))))),
                  1: (g1, ps["holes"][1], float(np.hypot(*(pool.xy[ps['holes'][1]] - (P[g1] + s)))))}
        status = "other_pins"
        reason = (f"шаг Roland {ps['pitch_roland']:.2f} мм против {ps['pitch_reva']:.2f} мм у посадочного места "
                  f"Rev-A; центр — середина пары отверстий")
        value = abs(ps["pitch_roland"] - ps["pitch_reva"]) / 2
        fitp = {"rot_cw": rot, "dx": float(s[0]), "dy": float(s[1])}
    elif alt is not None and alt[0] == "loose":
        lf = alt[1]
        pool.claim([v[1] for v in lf["m"].values()], p.ref)
        chosen = dict(lf["m"])
        rot = lf["rot"]
    # final pose
    if chosen:
        if alt is not None and alt[0] == "pair":
            P = rot_cw(p.local, rot) + np.array([fitp["dx"], fitp["dy"]])
            kicad_rot = (-rot) % 360
            dx, dy, max_dev = fitp["dx"], fitp["dy"], max(v[2] for v in chosen.values())
        else:
            fit, P = final_pose(p, pool, chosen, rot)
            dx, dy, kicad_rot, max_dev = fit.dx, fit.dy, fit.kicad_rot, fit.max_dev
            rot = fit.rot
    else:
        P = rot_cw(p.local, p.prior) + (pc - rot_cw(p.local, p.prior).mean(axis=0))
        dx, dy = (P[0] - rot_cw(p.local, p.prior)[0]).tolist()
        kicad_rot, max_dev = (-p.prior) % 360, math.nan
    pins = describe_pins(p, P, chosen, pool, {})
    # metrics
    used_pins = []
    for g, idx in enumerate(p.groups):
        recs = [pins[i] for i in idx]
        used_pins.append(min(recs, key=lambda r: r["dev"]))
    devs = np.array([r["dev"] for r in used_pins])
    matched_pairs = [(p.local[v[0]], pool.xy[v[1]]) for v in chosen.values()]
    rot_err = None
    if len(matched_pairs) >= 2:
        src = rot_cw(np.array([m[0] for m in matched_pairs]), rot)
        dst = np.array([m[1] for m in matched_pairs])
        rot_err = kabsch_angle(src, dst)
        span = float(np.max(np.hypot(*(src - src.mean(axis=0)).T)))
        rsig = rot_sigma(src)
    else:
        span = 0.0
        rsig = None
    n_chosen = len(chosen)
    all_found = n_chosen == p.ng
    res_chosen = np.array([v[2] for v in chosen.values()]) if chosen else np.array([])
    centre_err = float(np.sqrt(np.mean(res_chosen ** 2))) if all_found and len(res_chosen) else None
    if status is None:
        pin_ok = bool(np.all(devs <= PIN_TOL))
        if all_found and pin_ok and centre_err <= CENTRE_TOL and (rot_err is None or abs(rot_err) <= ROT_TOL):
            status = "ok"
        elif alt is not None and alt[0] == "loose":
            status = "other_pins"
            bad = [r for r in used_pins if r["dev"] > PIN_TOL]
            reason = ("выводы Roland не совпадают с посадочным местом Rev-A: " +
                      ", ".join(f"{r['num']} {r['dev']:.2f}" for r in bad[:12]) + " мм; центр — по МНК всех выводов")
            value = float(max(r["dev"] for r in used_pins))
        elif p.ref.startswith("RV"):
            status = "other_pins"
            found = [r for r in used_pins if r["dev"] <= PIN_TOL]
            reason = ("подстроечник: у Roland свой корпус и раскладка выводов, универсальное посадочное место "
                      f"Bourns совпало с отверстиями Roland у {len(found)} из {p.ng} выводов "
                      f"(остальные до {devs.max():.2f} мм); центр — по найденным выводам и предсказанию")
            value = float(devs.max())
        elif all_found and p.ng == 2 and devs.max() > PIN_TOL and \
                abs(pitch_found(p, chosen, pool) - pitch_of(p)) >= 0.2:
            status = "other_pins"
            pr = pitch_found(p, chosen, pool)
            reason = (f"шаг Roland {pr:.2f} мм против {pitch_of(p):.2f} мм у посадочного места Rev-A; "
                      f"центр — середина пары отверстий")
            value = abs(pr - pitch_of(p)) / 2
        elif all_found and p.ng >= 4 and devs.max() > PIN_TOL and axis_scale(p, chosen, pool, rot)[2] <= PIN_TOL:
            sx, sy, mres = axis_scale(p, chosen, pool, rot)
            status = "other_pins"
            reason = (f"корпус Roland другого размера: по x ×{sx:.4f}, по y ×{sy:.4f} "
                      f"(после масштаба выводы ≤ {mres:.3f} мм); центр — по МНК всех выводов")
            value = float(devs.max())
        elif all_found:
            status = "out"
            reason = "все выводы нашли отверстие, но " + ", ".join(
                x for x in [f"вывод до {devs.max():.3f} мм" if devs.max() > PIN_TOL else "",
                            f"центр {centre_err:.3f} мм" if centre_err > CENTRE_TOL else "",
                            f"поворот {rot_err:.2f}°" if rot_err is not None and abs(rot_err) > ROT_TOL else ""]
                if x)
            value = float(devs.max())
        elif n_chosen == 0:
            status = "not_found"
            reason = "рядом с предсказанным местом нет свободных отверстий нужной раскладки"
        else:
            miss = [p.nums[g] for g in range(p.ng) if g not in chosen]
            vis = [r for r in used_pins if r["num"] in miss and r["kind"] == "scan_peak" and r["dev"] <= PIN_TOL]
            status = "partial"
            reason = (f"{p.ng - n_chosen} из {p.ng} выводов без найденного отверстия ({', '.join(miss[:12])}); "
                      f"из них по слабой точке на скане подтверждено {len(vis)}")
    rec = {"ref": p.ref, "roland_ref": roland_ref(p.ref), "value": p.fp["value"], "fpid": p.fp["fpid"],
           "side": p.fp["side"], "status": status, "reason": reason,
           "value_mm": None if value is None else round(float(value), 3),
           "x": round(float(dx), 4), "y": round(float(dy), 4), "kicad_rot": int(round(kicad_rot)) % 360,
           "rot_cw": int(rot) % 360, "reva_kicad_rot": int(round(p.fp["rot"])) % 360,
           "rot_changed": int(round(kicad_rot)) % 360 != int(round(p.fp["rot"])) % 360,
           "centroid": [round(float(c), 4) for c in P.mean(axis=0)],
           "euro": [round(float(dx + shift[0]), 4), round(float(dy + shift[1]), 4)],
           "reva_xy": [p.fp["x"], p.fp["y"]],
           "pred_centre": [round(float(c), 3) for c in pc],
           "pred_dist_mm": round(float(np.hypot(*(P.mean(axis=0) - pc))), 3),
           "n_pins": p.ng, "n_found": n_chosen,
           "centre_err_mm": None if centre_err is None else round(centre_err, 4),
           "rot_err_deg": None if rot_err is None else round(rot_err, 3),
           "rot_span_mm": round(span, 3),
           "rot_sigma_deg": None if rsig is None else round(rsig, 3),
           "rot_within_noise": None if rot_err is None else bool(abs(rot_err) <= max(ROT_TOL, 2.5 * rsig)),
           "max_pin_dev_mm": round(float(devs.max()), 4) if len(devs) else None,
           "ambiguous_mm": None if p.amb is None else round(p.amb, 3),
           "best_fit_max_dev_mm": None if not np.isfinite(max_dev) else round(float(max_dev), 4),
           "pins": pins}
    if status == "other_pins" and all_found:
        cp = rot_cw(np.array([m[0] for m in matched_pairs]), rot) + np.array([dx, dy])
        ch = np.array([m[1] for m in matched_pairs])
        rec["centre_err_mm"] = round(float(np.hypot(*(cp.mean(axis=0) - ch.mean(axis=0)))
                                           + HOLE_SIGMA / math.sqrt(len(ch))), 4)
        rec["centre_err_kind"] = "other_pins: |centre of pads - centre of Roland holes| + HOLE_SIGMA/sqrt(n)"
    return rec

# ------------------------------------------------------------------------------------------------ run

def run(log=print, write=True):
    import cv2  # noqa: F401  (venv)
    from . import geom
    from .register import load_warp
    from .euro import similarity_matrix

    fps = load_json(FOOTPRINTS_JSON)
    reva = load_json(REVA_JSON)
    holes_mm = load_json(HOLES_MM_JSON)
    holes_px = load_json(HOLES_PX_JSON)
    wp = load_json(WIRE_PADS_JSON)
    outline = load_json(OUTLINE_JSON)
    feuro = load_json(FRAME_EURO_JSON)
    diff = load_json(DIFF_JSON)
    warp = load_warp()
    A, t = similarity_matrix(warp)
    Ai = np.linalg.inv(A)
    px_mm = float(math.sqrt(abs(np.linalg.det(A))))

    def mm_to_px(q):
        return (np.asarray(q, float).reshape(-1, 2) - t) @ Ai.T

    def px_to_mm(q):
        return np.asarray(q, float).reshape(-1, 2) @ A.T + t

    wire = wire_pad_centres(wp)
    pool, dropped = build_pool(holes_mm, holes_px, warp, wire, outline["mounting_holes"])
    log(f"place: pool {len(pool.xy)} (hole {pool.kind.count('hole')}, grid {pool.kind.count('grid')}, "
        f"unclear {pool.kind.count('unclear')}), dropped {len(dropped)}")

    no_twin_extra = set(diff["extra_parts"])
    shift = (feuro["transform"]["dx"], feuro["transform"]["dy"])
    allfp = {f["ref"]: f for f in fps["footprints"]}
    twins = [Part(f) for f in fps["footprints"]
             if f["ref"] not in no_twin_extra and f["side"] == "F" and f["pads"]]
    by_ref = {p.ref: p for p in twins}

    # ---- G from Task 5a's ICs
    o = feuro["orientation"]
    a0 = np.array([q["reva_xy"] for q in o["parts"] if q.get("roland_xy")])
    b0 = np.array([q["roland_xy"] for q in o["parts"] if q.get("roland_xy")])
    G, keep = robust_affine(a0, b0)
    pred = Predictor(G)
    rounds = []

    # ---- round 1: big unique patterns
    big = [p for p in twins if p.ng >= 8]
    place_round(big, pool, pred, radius=8.0)
    anchors = [p for p in big if p.best is not None and p.best["n"] >= 0.7 * p.ng and p.best["maxd"] <= 0.35
               and p.amb is None]
    rounds.append({"round": 1, "parts": len(big), "radius": 8.0, "anchors": len(anchors)})
    log(f"place: round 1 {len(anchors)}/{len(big)} anchors")

    def centre_of(p):
        P = rot_cw(p.local, p.best["rot"]) + p.best["s"]
        return P.mean(axis=0)

    def rebuild(anchor_parts):
        a = np.array([p.reva_centre for p in anchor_parts])
        b = np.array([centre_of(p) for p in anchor_parts])
        G2, k2 = robust_affine(a, b)
        return Predictor(G2, a[k2], b[k2])

    pred = rebuild(anchors)
    radius = 5.0
    for rnd in range(2, 6):
        for p in twins:
            if p not in anchors or rnd > 2:
                pass
        place_round(twins, pool, pred, radius=radius)
        anchors = [p for p in twins if confident(p)]
        pred = rebuild(anchors)
        loo = pred.loo()
        p90 = float(np.percentile(loo, 90)) if len(loo) else radius
        rounds.append({"round": rnd, "parts": len(twins), "radius": radius, "anchors": len(anchors),
                       "loo_median": round(float(np.median(loo)), 3), "loo_p90": round(p90, 3),
                       "loo_max": round(float(loo.max()), 3)})
        log(f"place: round {rnd} radius {radius:.2f} anchors {len(anchors)}/{len(twins)} "
            f"LOO median {np.median(loo):.2f} p90 {p90:.2f} max {loo.max():.2f}")
        new_r = float(np.clip(2.5 * p90, 1.5, radius))
        if abs(new_r - radius) < 0.05 and rnd >= 3:
            break
        radius = new_r
    final_radius = radius

    # ---- faint drill dots on the scan at the pads that found no hole -> pool (kind scan_peak), one more round
    gray = geom.load_scan()
    add_xy, add_ids, peaks_info = [], [], {}
    for p in twins:
        b = p.best
        if b is None:
            continue
        P = rot_cw(p.local, b["rot"]) + b["s"]
        for g, idx in enumerate(p.groups):
            if g in b["m"]:
                continue
            for i in idx:
                sp = scan_peak_search(gray, mm_to_px, px_mm, P[i])
                if sp is None or not sp["ok"]:
                    continue
                q = px_to_mm(sp["px"])[0]
                if np.min(np.hypot(*(pool.xy - q).T)) < 0.25 or \
                        (add_xy and np.min(np.hypot(*(np.array(add_xy) - q).T)) < 0.25):
                    continue
                hid = f"sp-{p.ref}-{p.nums[g]}-{i}"
                sp["xy_mm"] = [round(float(q[0]), 4), round(float(q[1]), 4)]
                peaks_info[hid] = sp
                add_xy.append(q)
                add_ids.append(hid)
    pool.add(add_xy, ["scan_peak"] * len(add_xy), add_ids)
    place_round(twins, pool, pred, radius=final_radius)
    anchors = [p for p in twins if confident(p)]
    rounds.append({"round": "scan_peak", "radius": final_radius, "peaks_added": len(add_xy),
                   "anchors": len(anchors)})
    log(f"place: scan peaks added {len(add_xy)}; anchors {len(anchors)}/{len(twins)}")

    # ---- wider search for parts still incomplete (free holes only; accepted only when complete and unique)
    widened = []
    for p in sorted(twins, key=lambda q: -q.ng):
        b = p.best
        if (b is not None and b["n"] == p.ng) or p.ng < 3:
            continue                           # 2-pin parts: a wider window finds neighbours' holes (R101 test)
        pool.release(p.ref)
        c = search(p.local, p.groups, pred(p.reva_centre), pool, WIDE_RADIUS, MATCH_TOL, p.ref, p.prior,
                   symmetric=p.symmetric)
        if c and c[0]["n"] == p.ng and c[0]["maxd"] <= 0.3 and ambiguity(c, p.ng) is None and \
                (b is None or c[0]["n"] > b["n"]):
            p.best, p.amb = c[0], None
            widened.append(p.ref)
        if p.best is not None:
            pool.claim([v[1] for v in p.best["m"].values()], p.ref)
    rounds.append({"round": "wide", "radius": WIDE_RADIUS, "completed": widened})
    log(f"place: wide search completed {len(widened)}: {widened}")

    # ---- other pins for incomplete parts
    results = []
    other = []
    for p in twins:
        rec = finish_part(p, pool, pred(p.reva_centre), max(final_radius, 2.0) + 1.0, shift)
        results.append(rec)
        if rec["status"] == "other_pins":
            other.append({"ref": p.ref, "value": p.fp["value"], "fpid": p.fp["fpid"], "reason": rec["reason"],
                          "value_mm": rec["value_mm"]})

    # ---- no twin
    no_twin = {"connectors": [], "holes": [], "jumper": [], "other": []}
    extras = load_json(EXTRAS_JSON)
    for ref in sorted(no_twin_extra, key=lambda r: (re.sub(r"\d", "", r), int(re.sub(r"\D", "", r) or 0))):
        f = allfp.get(ref)
        base = {"ref": ref, "value": f["value"] if f else None, "fpid": f["fpid"] if f else None,
                "reva_xy": [f["x"], f["y"]] if f else None, "side": f["side"] if f else None,
                "roland_xy_of_reva_place": [round(f["x"] - shift[0], 3), round(f["y"] - shift[1], 3)] if f else None,
                "status": "no_twin"}
        if ref.startswith("H"):
            base["reason"] = "крепёж Rev-A (Eurorack); на рисунке Roland свой крепёж MH1–MH7 в других местах"
            no_twin["holes"].append(base)
        elif ref.startswith("JP"):
            base["reason"] = ("паяная перемычка Rev-A между R102 и +15V; на рисунке Roland площадки нет "
                              "(reva-extras A1: ambiguous)")
            no_twin["jumper"].append(base)
        elif ref.startswith("J"):
            base["reason"] = ("разъём Rev-A; у Roland вместо него площадки проводов (шлейф или провода к другим платам)")
            no_twin["connectors"].append(base)
        else:
            base["reason"] = "деталь добавлена в Rev-A, на листе 9 и рисунке Roland её нет (service-manual-check)"
            no_twin["other"].append(base)
    side_b = [f["ref"] for f in fps["footprints"] if f["side"] == "B" and f["ref"] not in no_twin_extra]

    # ---- holes not used by any part
    unused = [{"id": pool.ids[j], "kind": pool.kind[j], "xy_mm": [round(float(v), 3) for v in pool.xy[j]]}
              for j in range(len(pool.xy)) if pool.owner[j] is None]

    out = {
        "frame": "roland_mm", "task": "5b",
        "note": ("Одна расстановка для обоих вариантов. x, y — положение посадочного места (KiCad position) в мм Roland; "
                 "kicad_rot — угол для FOOTPRINT.SetOrientationDegrees; rot_cw — угол rc.deviation (по часовой). "
                 "euro = x, y + сдвиг frame-euro.json. centre_err_mm — RMS отклонений выводов от их отверстий "
                 "(верхняя оценка ошибки центра; только когда все выводы нашли отверстие); rot_err_deg — остаточный "
                 "поворот по выводам (Кабш, по часовой)."),
        "euro_shift": {"dx": shift[0], "dy": shift[1]},
        "params": {"PIN_TOL": PIN_TOL, "CENTRE_TOL": CENTRE_TOL, "ROT_TOL": ROT_TOL, "MATCH_TOL": MATCH_TOL,
                   "LOOSE_TOL": LOOSE_TOL, "WIRE_PAD_EXCL": WIRE_PAD_EXCL, "SIGMA_CORR": SIGMA_CORR,
                   "W0_CORR": W0_CORR, "final_radius": round(final_radius, 3)},
        "rounds": rounds,
        "pool": {"n": len(pool.xy), "by_kind": {k: pool.kind.count(k) for k in KIND_RANK}, "scan_peaks": peaks_info,
                 "dropped": dropped},
        "inputs": {rel(pth): sha256(pth) for pth in (FOOTPRINTS_JSON, REVA_JSON, HOLES_MM_JSON, HOLES_PX_JSON,
                                                      WIRE_PADS_JSON, OUTLINE_JSON, FRAME_EURO_JSON, EXTRAS_JSON,
                                                      WARP_JSON, DIFF_JSON, geom.SCAN, pathlib.Path(__file__))},
        "reva_source": fps["source"],
        "parts": results,
        "other_pins": other,
        "no_twin": no_twin,
        "side_b_with_twin": side_b,
        "breadboard": {"count": len([u for u in reva["unnamed_pads"] if u["group"] == "protoboard"]),
                       "status": "no_twin", "reason": "макетное поле Rev-A; на рисунке Roland его нет",
                       "decision": "вопрос пользователю на остановке 5c (data/variants.json → questions_5c)"},
        "unused_holes": unused,
    }
    out["summary"] = summarize(out)
    if write:
        PLACEMENT_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
        log(f"place: -> {PLACEMENT_JSON}")
    return out


def summarize(out):
    parts = out["parts"]
    from collections import Counter
    st = Counter(p["status"] for p in parts)
    n_nt = sum(len(v) for v in out["no_twin"].values())
    placed = [p for p in parts]
    ok_centre = [p for p in placed if p["centre_err_mm"] is not None and p["centre_err_mm"] <= CENTRE_TOL
                 and (p["rot_err_deg"] is None or abs(p["rot_err_deg"]) <= ROT_TOL)]
    other_refs = {p["ref"] for p in out["other_pins"]}
    pins_total = pins_ok = pins_other = 0
    for p in placed:
        # one pin per number (universal footprints: the pad of the number nearest its hole)
        best = {}
        for r in p["pins"]:
            if r["num"] not in best or r["dev"] < best[r["num"]]["dev"]:
                best[r["num"]] = r
        for r in best.values():
            pins_total += 1
            if r["dev"] <= PIN_TOL:
                pins_ok += 1
            elif p["ref"] in other_refs:
                pins_other += 1
    ok_noise = [p for p in placed if p["centre_err_mm"] is not None and p["centre_err_mm"] <= CENTRE_TOL
                and (p["rot_err_deg"] is None or p["rot_within_noise"])]
    kinds = Counter(r["kind"] for p in placed for r in p["pins"] if r["dev"] <= PIN_TOL)
    return {"parts_total": len(parts) + n_nt,
            "centre_le_tol_rot_within_noise": len(ok_noise),
            "centre_le_tol_rot_within_noise_frac": round(len(ok_noise) / len(parts), 4),
            "pins_le_tol_by_kind": dict(kinds), "with_twin": len(parts), "no_twin": n_nt,
            "status": dict(st),
            "centre_and_rot_in_tol": len(ok_centre), "centre_and_rot_in_tol_frac": round(len(ok_centre) / len(parts), 4),
            "pins_total": pins_total, "pins_le_tol": pins_ok, "pins_other_pins_list": pins_other,
            "pins_unexplained": pins_total - pins_ok - pins_other,
            "unused_holes": len(out["unused_holes"])}


if __name__ == "__main__":
    o = run()
    print(json.dumps(o["summary"], ensure_ascii=False, indent=1))


# ------------------------------------------------------------------------------------------------ overlay

STATUS_BGR = {"ok": (40, 170, 40), "out": (0, 140, 255), "other_pins": (200, 0, 200), "partial": (0, 0, 230),
              "not_found": (0, 0, 140)}


def draw_parts(img, out, P, s, label=True):
    """Parts of placement.json on a BGR image; P(mm xy) -> image px."""
    import cv2
    for p in out["parts"]:
        col = STATUS_BGR.get(p["status"], (0, 0, 0))
        pts = np.array([[r["x"], r["y"]] for r in p["pins"]])
        for r in p["pins"]:
            c = P([r["x"], r["y"]])
            pc = (40, 170, 40) if r["dev"] <= PIN_TOL else ((200, 0, 200) if p["status"] == "other_pins"
                                                             else (0, 0, 230))
            cv2.circle(img, c, max(3, int(0.8 * s)), pc, 1, cv2.LINE_AA)
        x0, y0 = pts.min(axis=0) - 1.0
        x1, y1 = pts.max(axis=0) + 1.0
        cv2.rectangle(img, P([x0, y0]), P([x1, y1]), col, 1, cv2.LINE_AA)
        if label:
            cv2.putText(img, p["ref"], P([x0, y0 - 0.2]), cv2.FONT_HERSHEY_SIMPLEX, 0.03 * s * 1.0, col, 1,
                        cv2.LINE_AA)
