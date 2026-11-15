"""Task S-1a: stacking design of the `orig` pair (synth 052H398-2 + control 052H398-1).

The synth board is turned 180 deg about a horizontal axis (copper sides face each other) and laid on the control
board so that the 51 ribbon contacts (groups 1-12, 42-48, 57-61, 62-69, 74-82, 83-92) coincide.

Frames
  roland_mm   page 8 of the service manual through the Task 4 `Warp`; both boards are drawn in it (data/control/pair_mm.json).
              Each board keeps its own roland_mm coordinates for its copper.
  pair_mm     the stack frame = the control board's roland_mm (control unchanged, seen from its component side).
              A synth point s (its own roland_mm) goes to pair_mm by the fold  q = R(theta) (x, -y) + t.
              theta = 0 gives q = (x + tx, c - y): c is the "fold constant" (y_control + y_synth of a coinciding point).

Design pads Q (pair_mm) lie on six group grids (pitch p, origin, angle per group).  The control pad is Q itself;
the synth pad is fold^-1(Q).  Both boards coincide by construction (0 after the reflection); the "shift" of a pad
is the distance from its measured position on that board (control: drill dot; synth: drill dot or tick estimate).

Run:  ../.venv/bin/python -m sc.pair      (writes data/pair.json and work/pair-overlay.png)
"""
import hashlib
import json
import math
import pathlib

import cv2
import numpy as np

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
PAIR_IN = SYNTH / "data" / "control" / "pair_mm.json"
S_OUTLINE = SYNTH / "data" / "outline_mm.json"
C_OUTLINE = SYNTH / "data" / "control" / "outline_mm.json"
MASK = SYNTH / "work" / "mask.npz"
WARP = SYNTH / "data" / "roland_warp.json"
BLENDER_NUMBERS = REPO / "mechanical" / "blender" / "SH-101-orig-pair-numbers.json"
OUT_JSON = SYNTH / "data" / "pair.json"
OUT_PNG = SYNTH / "work" / "pair-overlay.png"

GROUPS = ((1, 12), (42, 48), (57, 61), (62, 69), (74, 82), (83, 92))
PITCHES = {"2.54": 2.54, "2.50": 2.50}
PAD_D_MM = 1.70            # design pad for a 0.64 mm square pin / wire: drill 1.02, ring 0.34
CLEAR_MM = 0.20            # copper-to-copper clearance used to judge the room around a moved pad
OWN_R_MM = 0.70            # copper components touching this disc around the measured centre belong to the pad
TOL_TICK = {"p95": 0.30, "max": 0.50}      # Addendum 3 p.5 (c): ribbon ticks vs scan
MM_PX = 0.121440           # Task 4 (Addendum 3 p.8): the single source of the scan scale


def sha256(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def rel(p):
    return str(pathlib.Path(p).resolve().relative_to(REPO))


def group_of(no):
    for a, b in GROUPS:
        if a <= no <= b:
            return a, b
    raise KeyError(no)


def gname(g):
    return "%d-%d" % g


# ---------------------------------------------------------------- input

def load_contacts(path=PAIR_IN):
    d = json.loads(pathlib.Path(path).read_text())
    cs = sorted(d["contacts"], key=lambda c: c["roland_no"])
    return {
        "no": np.array([c["roland_no"] for c in cs]),
        "Pc": np.array([c["ctrl_pad_mm"] for c in cs], float),
        "Ps": np.array([c["synth_pad_mm"] for c in cs], float),
        "Pc_px": np.array([c["ctrl_pad_px"] for c in cs], float),
        "Ps_px": np.array([c["synth_pad_px"] for c in cs], float),
        "s_status": [("scan" if c["synth_pad_status"].startswith("scan") else "estimate") for c in cs],
        "c_status": [("scan" if c["ctrl_pad_status"].startswith("scan") else "estimate") for c in cs],
    }


# ---------------------------------------------------------------- fold (synth -> pair_mm)

class Fold:
    """q = R(theta) (x, -y) + t  (synth roland_mm -> pair_mm)."""

    def __init__(self, theta, t):
        self.theta = float(theta)
        self.t = np.asarray(t, float)

    @property
    def R(self):
        c, s = math.cos(self.theta), math.sin(self.theta)
        return np.array([[c, -s], [s, c]])

    def to_pair(self, p):
        p = np.atleast_2d(np.asarray(p, float))
        m = np.c_[p[:, 0], -p[:, 1]]
        return m @ self.R.T + self.t

    def from_pair(self, q):
        q = np.atleast_2d(np.asarray(q, float))
        m = (q - self.t) @ self.R
        return np.c_[m[:, 0], -m[:, 1]]

    def c_at(self, x, y_synth):
        """Fold constant y_pair + y_synth of the synth point (x, y_synth) (= c everywhere when theta = 0)."""
        q = self.to_pair([x, y_synth])[0]
        return float(q[1] + y_synth)

    def to_dict(self):
        return {"model": "q = R(theta) * (x_synth, -y_synth) + t", "theta_deg": math.degrees(self.theta),
                "t_mm": self.t.tolist(), "tx_mm": float(self.t[0]), "c_mm": float(self.t[1]) if not self.theta else None}


def fit_fold(Pc, Ps, rotate):
    """Least squares fold: translation (tx, c) and, if rotate, the angle theta (2-D Procrustes with reflection)."""
    M = np.c_[Ps[:, 0], -Ps[:, 1]]
    mc, mm = Pc.mean(0), M.mean(0)
    if rotate:
        A, B = M - mm, Pc - mc
        num = np.sum(A[:, 0] * B[:, 1] - A[:, 1] * B[:, 0])
        den = np.sum(A[:, 0] * B[:, 0] + A[:, 1] * B[:, 1])
        th = math.atan2(num, den)
    else:
        th = 0.0
    f = Fold(th, [0, 0])
    f.t = mc - (mm @ f.R.T)
    return f


# ---------------------------------------------------------------- group grids

def fit_grid(M, k, pitch):
    """Points M (n, 2) with indices k (0..n-1): Q_k = O + k p u(phi), least squares.  pitch None -> free pitch."""
    kb, Mb = k.mean(), M.mean(0)
    v = ((k - kb)[:, None] * (M - Mb)).sum(0)
    phi = math.atan2(v[1], v[0])
    u = np.array([math.cos(phi), math.sin(phi)])
    if pitch is None:
        pitch = float(v @ u / ((k - kb) ** 2).sum())
    O = Mb - kb * pitch * u
    Q = O + np.outer(k, u) * pitch
    return {"pitch_mm": float(pitch), "origin_mm": O.tolist(), "angle_deg": math.degrees(phi), "Q": Q}


def build_grids(no, Pc, TPs, pitch, weights):
    """weights: {group: (w_control, w_synth)} -> design Q (N, 2) and per-group grid records."""
    Q = np.zeros_like(Pc)
    recs = []
    for g in GROUPS:
        sel = (no >= g[0]) & (no <= g[1])
        wc, ws = weights[g]
        M = (wc * Pc[sel] + ws * TPs[sel]) / (wc + ws)
        k = (no[sel] - g[0]).astype(float)
        r = fit_grid(M, k, pitch)
        Q[sel] = r.pop("Q")
        r.update(group=gname(g), first=g[0], last=g[1], n=int(sel.sum()), weights={"control": wc, "synth": ws},
                 y_mid_mm=float(Q[sel][:, 1].mean()), x_first_mm=float(Q[sel][0, 0]), x_last_mm=float(Q[sel][-1, 0]))
        recs.append(r)
    return Q, recs


def summ(v):
    v = np.asarray(v, float)
    if not len(v):
        return {}
    return {"median": float(np.median(v)), "p95": float(np.percentile(v, 95)), "max": float(v.max()),
            "mean": float(v.mean())}


def evaluate(no, Pc, Ps, fold, Q):
    TPs = fold.to_pair(Ps)
    sc_ = Q - Pc                             # control shift, pair_mm = control frame
    ss_vec = fold.from_pair(Q) - Ps          # synth shift in the synth frame
    sc_n, ss_n = np.hypot(*sc_.T), np.hypot(*ss_vec.T)
    res = TPs - Pc
    per_group = []
    for g in GROUPS:
        sel = (no >= g[0]) & (no <= g[1])
        per_group.append({
            "group": gname(g),
            "residual_dx_mm": [float(res[sel, 0].min()), float(res[sel, 0].max())],
            "residual_dy_mm": [float(res[sel, 1].min()), float(res[sel, 1].max())],
            "control_shift_max_mm": float(sc_n[sel].max()), "control_shift_mean_mm": float(sc_n[sel].mean()),
            "synth_shift_max_mm": float(ss_n[sel].max()), "synth_shift_mean_mm": float(ss_n[sel].mean()),
            "control_over_0p5": int((sc_n[sel] > TOL_TICK["max"]).sum()),
            "synth_over_0p5": int((ss_n[sel] > TOL_TICK["max"]).sum()),
        })
    return {
        "residual_between_boards_mm": summ(np.hypot(*res.T)),
        "control_shift_mm": summ(sc_n), "synth_shift_mm": summ(ss_n),
        "control_over_0p5": int((sc_n > 0.5).sum()), "synth_over_0p5": int((ss_n > 0.5).sum()),
        "control_over_0p3": int((sc_n > 0.3).sum()), "synth_over_0p3": int((ss_n > 0.3).sum()),
        "tick_criterion_pass": {
            "control": bool(np.percentile(sc_n, 95) <= TOL_TICK["p95"] and sc_n.max() <= TOL_TICK["max"]),
            "synth": bool(np.percentile(ss_n, 95) <= TOL_TICK["p95"] and ss_n.max() <= TOL_TICK["max"])},
        "per_group": per_group,
        "_sc": sc_, "_ss": ss_vec, "_scn": sc_n, "_ssn": ss_n,
    }


# ---------------------------------------------------------------- room around the pads (copper masks)

def _scan_gray():
    from sc import geom
    g = geom.load_scan()
    return cv2.medianBlur(g, 3)


def control_copper(gray, box):
    """Copper of the control lower copy in box (x0, y0, x1, y1) px, Task 7 split levels (sc.mask.classes)."""
    from sc import mask as scmask
    x0, y0, x1, y1 = box
    cu, _ink = scmask.copper_mask(gray[y0:y1, x0:x1])
    return cu


def synth_copper():
    z = np.load(MASK, allow_pickle=False)
    cu = z["copper"] | z["restored"]
    return cu, tuple(int(v) for v in z["origin"])


def room(cu, origin, centres_px, others_px, moves_px, own_r_px):
    """For each pad: clearance (mm) from a design pad (PAD_D_MM) to foreign copper, at the measured centre and moved.

    Own copper = components touching the disc own_r_px around the measured centre; components holding another
    ribbon pad (others_px) move with the grid and are left out (pitch - pad = the ribbon's own clearance)."""
    n, lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)
    h, w = cu.shape
    yy, xx = np.mgrid[0:h, 0:w]
    out = []
    for i, (c, mv) in enumerate(zip(centres_px, moves_px)):
        cx, cy = c[0] - origin[0], c[1] - origin[1]
        win = 60
        xa, xb = int(max(cx - win, 0)), int(min(cx + win, w))
        ya, yb = int(max(cy - win, 0)), int(min(cy + win, h))
        L = lab[ya:yb, xa:xb]
        X, Y = xx[ya:yb, xa:xb], yy[ya:yb, xa:xb]
        own = set(np.unique(L[((X - cx) ** 2 + (Y - cy) ** 2) <= own_r_px ** 2])) - {0}
        for j, o in enumerate(others_px):
            if j == i:
                continue
            ox, oy = o[0] - origin[0], o[1] - origin[1]
            if xa <= ox < xb and ya <= oy < yb:
                own |= set(np.unique(L[((X - ox) ** 2 + (Y - oy) ** 2) <= own_r_px ** 2])) - {0}
        foreign = (L > 0) & ~np.isin(L, list(own))
        if not foreign.any():
            out.append((None, None))
            continue
        dt = cv2.distanceTransform((~foreign).astype(np.uint8), cv2.DIST_L2, 5)

        def clr(px, py):
            ix, iy = int(round(px - xa)), int(round(py - ya))
            if not (0 <= ix < dt.shape[1] and 0 <= iy < dt.shape[0]):
                return None
            return float(dt[iy, ix] * MM_PX - PAD_D_MM / 2)
        out.append((clr(cx, cy), clr(cx + mv[0], cy + mv[1])))
    return out


def mm_vec_to_px(v_mm, J_inv):
    return np.asarray(v_mm, float) @ J_inv.T


def warp_jinv():
    """px per mm (2x2) of the Task 4 similarity Warp (constant)."""
    from sc.register import Warp
    w = Warp.load(WARP)
    p0 = np.array([[2400.0, 2200.0]])
    J = np.c_[(w.apply(p0 + [1, 0]) - w.apply(p0))[0], (w.apply(p0 + [0, 1]) - w.apply(p0))[0]]
    return np.linalg.inv(J), J


# ---------------------------------------------------------------- outlines

def outlines():
    so = json.loads(S_OUTLINE.read_text())
    co = json.loads(C_OUTLINE.read_text())
    return so, co


def overlap(fold, so, co, step=1.0):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    sp = Polygon(fold.to_pair(np.array(so["edge"]["polygon_mm"]))).buffer(0)
    cp = Polygon(np.array(co["edge"]["polygon_mm"])).buffer(0)
    inter = sp.intersection(cp)
    s_only, c_only = sp.difference(cp), cp.difference(sp)

    from shapely.geometry import box as sbox
    ix0, iy0, ix1, iy1 = inter.bounds
    BIG = 1e4
    sides = {"top (y < overlap)": sbox(-BIG, -BIG, BIG, iy0), "bottom (y > overlap)": sbox(-BIG, iy1, BIG, BIG),
             "left (x < overlap)": sbox(-BIG, iy0, ix0, iy1), "right (x > overlap)": sbox(ix1, iy0, BIG, iy1),
             "inside the overlap box (steps, notches)": sbox(ix0, iy0, ix1, iy1)}

    def pieces(geom, min_area=1.0):
        out = []
        for side, b in sides.items():
            part = geom.intersection(b)
            for g in getattr(part, "geoms", [part]):
                if g.is_empty or g.area < min_area:
                    continue
                x0, y0, x1, y1 = g.bounds
                out.append({"side": side, "area_mm2": round(g.area, 1),
                            "bbox_mm": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                            "width_x_mm": round(x1 - x0, 2), "depth_y_mm": round(y1 - y0, 2)})
        return sorted(out, key=lambda r: -r["area_mm2"])

    from shapely.geometry import LineString
    x0, _, x1, _ = unary_union([sp, cp]).bounds
    prof = []
    for x in np.arange(math.floor(x0), math.ceil(x1) + step, step):
        ln = LineString([(x, -1e4), (x, 1e4)])
        a, b, c = ln.intersection(inter).length, ln.intersection(sp).length, ln.intersection(cp).length
        prof.append((float(x), a, b, c))
    prof = np.array(prof)
    on = prof[prof[:, 1] > 0]
    return {
        "synth_area_mm2": round(sp.area, 1), "control_area_mm2": round(cp.area, 1),
        "intersection_area_mm2": round(inter.area, 1),
        "intersection_share": {"of_synth": round(inter.area / sp.area, 4), "of_control": round(inter.area / cp.area, 4)},
        "synth_bbox_pair_mm": [round(v, 2) for v in sp.bounds], "control_bbox_mm": [round(v, 2) for v in cp.bounds],
        "intersection_bbox_mm": [round(v, 2) for v in inter.bounds],
        "overlap_x_range_mm": [float(on[0, 0]), float(on[-1, 0])] if len(on) else None,
        "overlap_height_mm": summ(on[:, 1]) | {"min": float(on[:, 1].min())} if len(on) else None,
        "overlap_height_at_x_mm": {str(int(x)): round(a, 2) for x, a, _, _ in prof if int(x) % 25 == 0},
        "synth_only": pieces(s_only), "control_only": pieces(c_only),
        "_inter": inter, "_sp": sp, "_cp": cp, "_profile": prof,
    }


def holes_after(fold, so, co):
    rows = []
    ch = [(h["id"], np.array(h["xy_mm"])) for h in co["mounting_holes"]]
    for h in so["mounting_holes"]:
        q = fold.to_pair(h["xy_mm"])[0]
        d, cid = min((float(np.hypot(*(q - p))), i) for i, p in ch)
        rows.append({"synth": h["id"], "xy_pair_mm": [round(q[0], 3), round(q[1], 3)], "nearest_control": cid,
                     "dist_mm": round(d, 3)})
    return rows


# ---------------------------------------------------------------- run

VARIANTS = ("a", "b", "c")


def solve(data=None, with_room=True):
    data = data or load_contacts()
    no, Pc, Ps = data["no"], data["Pc"], data["Ps"]
    folds = {"a": fit_fold(Pc, Ps, False), "b": fit_fold(Pc, Ps, True)}
    folds["c"] = folds["a"]
    half = {g: (0.5, 0.5) for g in GROUPS}
    res = {}
    for v in VARIANTS:
        f = folds[v]
        TPs = f.to_pair(Ps)
        res[v] = {}
        for pk, p in list(PITCHES.items()) + [("free", None)]:
            if v == "c":
                res[v][pk] = {"control_fixed": None, "synth_fixed": None}
                for side, w in (("control_fixed", (1.0, 0.0)), ("synth_fixed", (0.0, 1.0))):
                    Q, recs = build_grids(no, Pc, TPs, p, {g: w for g in GROUPS})
                    res[v][pk][side] = {"Q": Q, "grids": recs, "eval": evaluate(no, Pc, Ps, f, Q)}
            else:
                Q, recs = build_grids(no, Pc, TPs, p, half)
                res[v][pk] = {"Q": Q, "grids": recs, "eval": evaluate(no, Pc, Ps, f, Q)}
    rooms = None
    if with_room:
        rooms = room_tables(data, folds, res)
        # variant c: per group, the board that keeps its measured pads is the one with less room (the other moves)
        choice = {}
        for gi, g in enumerate(GROUPS):
            sel = (no >= g[0]) & (no <= g[1])
            r = rooms["c_2.54"]
            # control_fixed -> synth moves: worst synth clearance; synth_fixed -> control moves: worst control clearance
            cs = [x for x, s in zip(r["synth_fixed_control"], sel) if s and x is not None]
            ss = [x for x, s in zip(r["control_fixed_synth"], sel) if s and x is not None]
            mc = min(cs) if cs else -9
            ms = min(ss) if ss else -9
            choice[g] = (1.0, 0.0) if ms >= mc else (0.0, 1.0)
        TPs = folds["c"].to_pair(Ps)
        for pk, p in list(PITCHES.items()) + [("free", None)]:
            Q, recs = build_grids(no, Pc, TPs, p, choice)
            res["c"][pk]["chosen"] = {"Q": Q, "grids": recs, "eval": evaluate(no, Pc, Ps, folds["c"], Q)}
        rooms["c_choice"] = {gname(g): ("synth moves (control pads kept)" if w == (1.0, 0.0)
                                        else "control moves (synth pads kept)") for g, w in choice.items()}
    return data, folds, res, rooms


def room_tables(data, folds, res):
    gray = _scan_gray()
    Jinv, _ = warp_jinv()
    no = data["no"]
    box = (600, 1900, 4400, 2125)
    ccu = control_copper(gray, box)
    scu, sorg = synth_copper()
    own_r = OWN_R_MM / MM_PX
    out = {}

    def run(cu, org, centres, mv_mm, mirror):
        mv = mm_vec_to_px(mv_mm, Jinv)
        return [r for r in room(cu, org, centres, centres, mv, own_r)]

    for key, entry in (("a_2.54", res["a"]["2.54"]), ("b_2.54", res["b"]["2.54"]), ("a_2.50", res["a"]["2.50"]),
                       ("b_2.50", res["b"]["2.50"])):
        e = entry["eval"]
        rc = run(ccu, (box[0], box[1]), data["Pc_px"], e["_sc"], False)
        rs = run(scu, sorg, data["Ps_px"], e["_ss"], True)
        out[key] = {"control_measured": [a for a, _ in rc], "control_moved": [b for _, b in rc],
                    "synth_measured": [a for a, _ in rs], "synth_moved": [b for _, b in rs]}
    for pk in ("2.54",):
        e1 = res["c"][pk]["control_fixed"]["eval"]
        e2 = res["c"][pk]["synth_fixed"]["eval"]
        out["c_" + pk] = {
            "control_fixed_synth": [b for _, b in run(scu, sorg, data["Ps_px"], e1["_ss"], True)],
            "control_fixed_control": [b for _, b in run(ccu, (box[0], box[1]), data["Pc_px"], e1["_sc"], False)],
            "synth_fixed_control": [b for _, b in run(ccu, (box[0], box[1]), data["Pc_px"], e2["_sc"], False)],
            "synth_fixed_synth": [b for _, b in run(scu, sorg, data["Ps_px"], e2["_ss"], True)],
        }
    out["_masks"] = {"control_box_px": list(box), "synth_mask_sha256": sha256(MASK)}
    return out


def room_by_group(no, rooms):
    """Worst clearance (mm) of a design pad to foreign copper per group, board and variant (None = > ~6 mm)."""
    def worst(vals, sel):
        v = [x for x, s in zip(vals, sel) if s and x is not None]
        return _r(min(v), 3) if v else None
    out = []
    for g in GROUPS:
        sel = (no >= g[0]) & (no <= g[1])
        row = {"group": gname(g)}
        for key in ("a_2.54", "b_2.54", "a_2.50", "b_2.50"):
            r = rooms[key]
            row[key] = {k: worst(r[k], sel) for k in ("control_measured", "control_moved", "synth_measured", "synth_moved")}
        r = rooms["c_2.54"]
        row["c_2.54"] = {"synth_moves": worst(r["control_fixed_synth"], sel),
                         "control_moves": worst(r["synth_fixed_control"], sel)}
        out.append(row)
    return out


def theta_sweep(no, Pc, Ps, so, pitch=2.54, thetas=(0.0, 0.05, 0.10, 0.15, 0.20, 0.25)):
    """Fold angle against pad shifts (symmetric split) and against how far synth edges/holes leave the theta = 0 stack."""
    M = np.c_[Ps[:, 0], -Ps[:, 1]]
    fa = fit_fold(Pc, Ps, False)
    fb = fit_fold(Pc, Ps, True)
    ed = np.array(so["edge"]["polygon_mm"])
    holes = np.array([h["xy_mm"] for h in so["mounting_holes"]])
    out = []
    for th in list(thetas) + [math.degrees(fb.theta)]:
        f = Fold(math.radians(th), [0, 0])
        f.t = Pc.mean(0) - (M.mean(0) @ f.R.T)
        Q, _ = build_grids(no, Pc, f.to_pair(Ps), pitch, {g: (0.5, 0.5) for g in GROUPS})
        e = evaluate(no, Pc, Ps, f, Q)
        out.append({"theta_deg": round(th, 4),
                    "residual_max_mm": _r(e["residual_between_boards_mm"]["max"], 3),
                    "control_shift_max_mm": _r(e["control_shift_mm"]["max"], 3),
                    "synth_shift_max_mm": _r(e["synth_shift_mm"]["max"], 3),
                    "shift_p95_worse_board_mm": _r(max(e["control_shift_mm"]["p95"], e["synth_shift_mm"]["p95"]), 3),
                    "pads_over_0p5": {"control": e["control_over_0p5"], "synth": e["synth_over_0p5"]},
                    "synth_edge_moves_max_mm": _r(np.hypot(*(f.to_pair(ed) - fa.to_pair(ed)).T).max(), 3),
                    "synth_holes_move_max_mm": _r(np.hypot(*(f.to_pair(holes) - fa.to_pair(holes)).T).max(), 3)})
    return out


def pad_widths(data):
    """Width (mm) of the drawn ribbon pad copper across the row at the pad centre (masks; drill dot bridged)."""
    gray = _scan_gray()
    box = (600, 1900, 4400, 2125)
    ccu = control_copper(gray, box)
    scu, sorg = synth_copper()

    def width(m, o, p):
        x, y = int(round(p[0] - o[0])), int(round(p[1] - o[1]))
        ws = []
        for yy in range(y - 3, y + 4):
            row = m[yy]
            if not (row[x] or row[x - 2] or row[x + 2]):
                continue
            lo = x
            while lo > 0 and (row[lo - 1] or (abs(lo - x) < 6 and row[max(lo - 4, 0):lo - 1].any())):
                lo -= 1
            hi = x
            while hi < len(row) - 1 and (row[hi + 1] or (abs(hi - x) < 6 and row[hi + 2:hi + 5].any())):
                hi += 1
            ws.append((hi - lo + 1) * MM_PX)
        return max(ws) if ws else None
    out = {}
    for nm, m, o, P in (("synth", scu, sorg, data["Ps_px"]), ("control", ccu, box[:2], data["Pc_px"])):
        w = [x for x in (width(m, o, p) for p in P) if x]
        out[nm] = {"n": len(w), "median_mm": _r(np.median(w), 3), "p10_mm": _r(np.percentile(w, 10), 3)}
    return out


def _r(x, n=4):
    return None if x is None else round(float(x), n)


def clean_eval(e):
    return {k: v for k, v in e.items() if not k.startswith("_")}


def build(write=True, images=True, log=print):
    data, folds, res, rooms = solve()
    so, co = outlines()
    no, Pc, Ps = data["no"], data["Pc"], data["Ps"]

    # recommended: (b) rotation 0.29 deg, symmetric split, pitch 2.54 (see report task-S1a.md)
    REC = ("b", "2.54")
    rec = res[REC[0]][REC[1]]
    f = folds[REC[0]]
    Q = rec["Q"]
    Qs = f.from_pair(Q)
    e = rec["eval"]
    rk = rooms["%s_%s" % REC]

    from shapely.geometry import Point, Polygon
    c_edge = Polygon(co["edge"]["polygon_mm"]).buffer(0)
    s_edge = Polygon(so["edge"]["polygon_mm"]).buffer(0)

    def edge_d(poly, p):
        d = poly.exterior.distance(Point(p))
        return d if poly.contains(Point(p)) else -d

    contacts = []
    for i, n in enumerate(no):
        g = group_of(int(n))
        contacts.append({
            "roland_no": int(n), "group": gname(g), "k": int(n - g[0]),
            "pair_xy_mm": [_r(Q[i, 0], 4), _r(Q[i, 1], 4)],
            "control_xy_mm": [_r(Q[i, 0], 4), _r(Q[i, 1], 4)],
            "synth_xy_mm": [_r(Qs[i, 0], 4), _r(Qs[i, 1], 4)],
            "control_measured_mm": [_r(Pc[i, 0]), _r(Pc[i, 1])], "control_measured_status": data["c_status"][i],
            "synth_measured_mm": [_r(Ps[i, 0]), _r(Ps[i, 1])], "synth_measured_status": data["s_status"][i],
            "control_shift_mm": [_r(e["_sc"][i, 0]), _r(e["_sc"][i, 1])], "control_shift_abs_mm": _r(e["_scn"][i]),
            "synth_shift_mm": [_r(e["_ss"][i, 0]), _r(e["_ss"][i, 1])], "synth_shift_abs_mm": _r(e["_ssn"][i]),
            "room_control_mm": {"measured": _r(rk["control_measured"][i], 3), "moved": _r(rk["control_moved"][i], 3)},
            "room_synth_mm": {"measured": _r(rk["synth_measured"][i], 3), "moved": _r(rk["synth_moved"][i], 3)},
            "edge_dist_mm": {"control": _r(edge_d(c_edge, Q[i]), 3), "synth": _r(edge_d(s_edge, Qs[i]), 3)},
        })

    def var_block(v):
        blk = {"fold": folds[v].to_dict()}
        for pk in list(PITCHES) + ["free"]:
            if v == "c":
                blk[pk] = {s: {"grids": res[v][pk][s]["grids"], "eval": clean_eval(res[v][pk][s]["eval"]),
                               "control_shift_abs_mm": [_r(x, 3) for x in res[v][pk][s]["eval"]["_scn"]],
                               "synth_shift_abs_mm": [_r(x, 3) for x in res[v][pk][s]["eval"]["_ssn"]]}
                           for s in ("control_fixed", "synth_fixed", "chosen")}
            else:
                r_ = res[v][pk]
                blk[pk] = {"grids": r_["grids"], "eval": clean_eval(r_["eval"]),
                           "control_shift_abs_mm": [_r(x, 3) for x in r_["eval"]["_scn"]],
                           "synth_shift_abs_mm": [_r(x, 3) for x in r_["eval"]["_ssn"]]}
        blk["mounting_holes_after_fold"] = holes_after(folds[v], so, co)
        ov = overlap(folds[v], so, co)
        blk["outline_overlap"] = {k: v_ for k, v_ in ov.items() if not k.startswith("_")}
        return blk

    # what the 0.29 deg turn moves (b against a): synth features in pair_mm
    fa, fb = folds["a"], folds["b"]
    feats = {h["id"]: h["xy_mm"] for h in so["mounting_holes"]}
    ed = np.array(so["edge"]["polygon_mm"])
    bb = so["edge"]["bbox_mm"]
    feats.update({"edge_corner_x0y0": [bb[0], bb[1]], "edge_corner_x1y0": [bb[2], bb[1]],
                  "edge_corner_x0y1": [bb[0], bb[3]], "edge_corner_x1y1": [bb[2], bb[3]]})
    turn = {k: _r(np.hypot(*(fb.to_pair(p)[0] - fa.to_pair(p)[0])), 3) for k, p in feats.items()}
    edge_move = np.hypot(*(fb.to_pair(ed) - fa.to_pair(ed)).T)
    turn["edge_polygon_max"] = _r(edge_move.max(), 3)

    # check against the Blender numbers (tx = 0, c = mean): same data, same residual
    fbl = Fold(0.0, [0.0, float(np.mean(Pc[:, 1] + Ps[:, 1]))])
    rbl = np.hypot(*(fbl.to_pair(Ps) - Pc).T)
    blender = json.loads(BLENDER_NUMBERS.read_text()) if BLENDER_NUMBERS.exists() else None

    pitch_table = []
    for v in ("a", "b"):
        for gi, g in enumerate(GROUPS):
            row = {"variant": v, "group": gname(g)}
            for pk in list(PITCHES) + ["free"]:
                pg = res[v][pk]["eval"]["per_group"][gi]
                row[pk] = {"control_max": _r(pg["control_shift_max_mm"], 3), "synth_max": _r(pg["synth_shift_max_mm"], 3),
                           "pitch": _r(res[v][pk]["grids"][gi]["pitch_mm"], 4)}
            pitch_table.append(row)

    out = {
        "frame": "pair_mm",
        "task": "S-1a",
        "frame_definition": ("pair_mm = roland_mm of the control board (page 8, lower direct copy, Task 4 Warp). Synth "
                             "(its own roland_mm) -> pair_mm: q = R(theta) (x, -y) + t (turned 180 deg about the board's "
                             "long axis, copper sides facing). Control copper stays in roland_mm unchanged."),
        "inputs": {k: {"path": rel(p), "sha256": sha256(p)} for k, p in (
            ("pair_mm", PAIR_IN), ("synth_outline_mm", S_OUTLINE), ("control_outline_mm", C_OUTLINE),
            ("roland_warp", WARP), ("mask_task7", MASK), ("blender_numbers", BLENDER_NUMBERS))},
        "roland_pad_width_mm": pad_widths(data),
        "design_pad": {"d_mm": PAD_D_MM, "drill_mm": 1.02, "ring_mm": round((PAD_D_MM - 1.02) / 2, 3),
                       "room_clearance_mm": CLEAR_MM, "own_copper_disc_mm": OWN_R_MM},
        "recommended": {"variant": REC[0], "pitch": REC[1], "fold": f.to_dict(),
                        "why": "see work/reports/task-S1a.md; final choice - user at stop S-1 (after S-1b)"},
        "axis": {"a": fa.to_dict(), "b": fb.to_dict(), "c": folds["c"].to_dict(),
                 "blender_check": {"c_mm": float(fbl.t[1]), "radial": summ(rbl),
                                   "blender_file": blender and {k: blender[k] for k in ("fold_constant_c_mm", "radial_mm")}},
                 "turn_b_vs_a_moves_mm": turn,
                 "theta_sweep_2p54": theta_sweep(no, Pc, Ps, so)},
        "groups": rec["grids"],
        "contacts": contacts,
        "pitch_table": pitch_table,
        "options": {v: var_block(v) for v in VARIANTS},
        "room_by_group": room_by_group(no, rooms),
        "room": {"c_choice": rooms["c_choice"], "masks": rooms["_masks"],
                 **{k: {kk: [_r(x, 3) for x in vv] for kk, vv in v_.items()} for k, v_ in rooms.items()
                    if not k.startswith("_") and k != "c_choice"}},
    }
    if write:
        OUT_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
        log("wrote", rel(OUT_JSON))
    if images:
        overlay(data, folds, res, so, co, REC)
        log("wrote", rel(OUT_PNG))
    return out


# ---------------------------------------------------------------- picture

GCOL = [(60, 60, 230), (0, 150, 255), (0, 200, 200), (60, 180, 60), (230, 140, 30), (200, 60, 170)]  # BGR


def overlay(data, folds, res, so, co, rec, path=OUT_PNG):
    f = folds[rec[0]]
    ov = overlap(f, so, co)
    S = 5.0                                  # px per mm, full view
    x0, y0, x1, y1 = (min(ov["_sp"].bounds[0], ov["_cp"].bounds[0]) - 8, min(ov["_sp"].bounds[1], ov["_cp"].bounds[1]) - 14,
                      max(ov["_sp"].bounds[2], ov["_cp"].bounds[2]) + 8, max(ov["_sp"].bounds[3], ov["_cp"].bounds[3]) + 8)
    W, H1 = int((x1 - x0) * S), int((y1 - y0) * S)
    ZH, MAG = 200, 6                        # zoom panels: height, offset magnification
    H = H1 + 2 * (ZH + 40) + 40
    img = np.full((H, W, 3), 255, np.uint8)

    def P(p):
        p = np.atleast_2d(p)
        return np.round(np.c_[(p[:, 0] - x0) * S, (p[:, 1] - y0) * S]).astype(np.int32)

    def poly(geom, color, fill=None):
        gs = getattr(geom, "geoms", [geom])
        for g in gs:
            if g.is_empty:
                continue
            pts = P(np.array(g.exterior.coords))
            if fill is not None:
                lay = img.copy()
                cv2.fillPoly(lay, [pts], fill)
                cv2.addWeighted(lay, 0.35, img, 0.65, 0, img)
            cv2.polylines(img, [pts], True, color, 2, cv2.LINE_AA)

    poly(ov["_inter"], (150, 150, 150), (200, 230, 200))
    poly(ov["_cp"], (200, 90, 20))
    poly(ov["_sp"], (20, 110, 230))
    for h in co["mounting_holes"]:
        cv2.circle(img, tuple(P(h["xy_mm"])[0]), int(1.6 * S), (200, 90, 20), 1, cv2.LINE_AA)
    for h in so["mounting_holes"]:
        cv2.circle(img, tuple(P(f.to_pair(h["xy_mm"]))[0]), int(1.6 * S), (20, 110, 230), 1, cv2.LINE_AA)
    no, Pc, Ps = data["no"], data["Pc"], data["Ps"]
    TPs = f.to_pair(Ps)
    Q = res[rec[0]][rec[1]]["Q"]
    for gi, g in enumerate(GROUPS):
        sel = (no >= g[0]) & (no <= g[1])
        for q in Q[sel]:
            cv2.circle(img, tuple(P(q)[0]), 3, GCOL[gi], -1, cv2.LINE_AA)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, "S-1a pair_mm: control (blue edge) + synth turned 180 deg (orange edge), overlap green; variant %s, "
                "pitch %s, theta %.3f deg; outlines = estimates" % (rec[0], rec[1], math.degrees(f.theta)),
                (10, 22), font, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    # zoom panels: one row per variant (a, b), one panel per group; same scale everywhere, offsets x MAG
    pw = W // 6
    zs = (pw - 30) / (12 * 2.54 + 4)
    for ri, v in enumerate(("a", rec[0]) if rec[0] != "a" else ("a", "b")):
        fv = folds[v]
        Tv = fv.to_pair(Ps)
        Qv = res[v][rec[1]]["Q"]
        ev = res[v][rec[1]]["eval"]
        for gi, g in enumerate(GROUPS):
            sel = (no >= g[0]) & (no <= g[1])
            cx, cy = Qv[sel][:, 0].mean(), Qv[sel][:, 1].mean()
            ox, oy = gi * pw, H1 + 40 + ri * (ZH + 40)
            cv2.rectangle(img, (ox + 4, oy), (ox + pw - 4, oy + ZH), (180, 180, 180), 1)
            pg = ev["per_group"][gi]
            cv2.putText(img, "%s %s: ctrl max %.2f, synth max %.2f mm" % (v, gname(g), pg["control_shift_max_mm"],
                                                                         pg["synth_shift_max_mm"]),
                        (ox + 8, oy - 8), font, 0.45, GCOL[gi], 1, cv2.LINE_AA)

            def Z(p, q):
                d = (np.asarray(q) - [cx, cy]) * zs + (np.asarray(p) - q) * zs * MAG
                return int(ox + pw / 2 + d[0]), int(oy + ZH / 2 + d[1])
            # 0.5 mm tolerance ring (x MAG) around each design pad
            for q, pc, ts in zip(Qv[sel], Pc[sel], Tv[sel]):
                cv2.circle(img, Z(q, q), int(0.5 * zs * MAG), (210, 210, 210), 1, cv2.LINE_AA)
                cv2.drawMarker(img, Z(q, q), (90, 90, 90), cv2.MARKER_CROSS, 8, 1)
                cv2.line(img, Z(q, q), Z(pc, q), (200, 90, 20), 1, cv2.LINE_AA)
                cv2.circle(img, Z(pc, q), 3, (200, 90, 20), -1, cv2.LINE_AA)
                cv2.line(img, Z(q, q), Z(ts, q), (20, 110, 230), 1, cv2.LINE_AA)
                cv2.circle(img, Z(ts, q), 3, (20, 110, 230), -1, cv2.LINE_AA)
    cv2.putText(img, "zoom (rows: variant a = rigid fold, variant %s): cross = design pad (grid %s), grey ring = 0.5 mm, "
                "blue = control measured, orange = synth measured (turned); offsets x%d" % (rec[0], rec[1], MAG),
                (10, H - 12), font, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(str(path), img)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(SYNTH))
    build()
