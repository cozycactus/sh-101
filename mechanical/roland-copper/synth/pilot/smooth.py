"""Pilot step 2: copper mask -> smooth centre-lines -> G1 biarc chains (KiCad arcs), pours, pads.

Usage: smooth.py <out dir>        (reads <out>/mask.npz and <out>/holes.json from mask.py)
Writes <out>/geom.json (px frame of the window) and prints counts.

Method
------
graph     hole-filled mask -> skeleton -> pixel graph with spur pruning (rc.vectorize._skeleton_edges).
classes   per copper component: 95th percentile of 2*DT over its skeleton > ZONE_W_MM -> pour (zone),
          else tracks.
chains    at a junction of degree 3-4 the two branches that are most nearly opposite (angle >= THROUGH_DEG,
          widths within THROUGH_DW) are joined into one chain, so a track running through a T stays one
          smooth curve; the third branch ends on that curve.
ends      pixels within the end radius (DT at a junction, PAD_TRIM x pad radius at a pad) are dropped and the
          end is pinned: at a pad to the hole centre, at a junction to the node or (branch) to the nearest
          point of the through chain.
smooth    cubic smoothing spline of x(s), y(s) (s = arc length) with s-factor n * SIGMA_PX^2; ends weighted
          END_W so they stay pinned.
biarcs    curve -> chain of biarcs (equal-tangent-length construction), split in parameter until the max
          distance from the curve to the biarc is <= TOL_MM; arcs with sagitta < FLAT_MM become segments.
          Tangents at the split points come from the curve, so the chain is G1 by construction.
width     median of 2*DT - 0.5 px over the chain's interior pixels, rounded to WIDTH_STEP_MM.
pours     contour of the component (drill dots filled), Gaussian-smoothed (POUR_SIGMA_PX), simplified.
"""
import json
import math
import pathlib
import sys
from collections import defaultdict

import cv2
import numpy as np
from scipy.interpolate import splev, splprep
from skimage.morphology import skeletonize

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from rc.vectorize import PRUNE_ITERS, SPUR_K, SPUR_PX, _JUNCTION, _TIP, _graph, _node_r, _path_xy, _trace  # noqa: E402

MM_PX = 2.54 / 20.90          # measured: DIP pitch 2.54 mm = 20.90 px on the 300 dpi scan
ZONE_W_MM = float(__import__("os").environ.get("ZONE_W_MM", 2.0))
THROUGH_DEG = 145.0
THROUGH_DW = 0.35
PAD_TRIM = 0.8
SIGMA_PX = float(__import__("os").environ.get("SIGMA_PX", 1.0))
END_W = 50.0
TOL_MM = float(__import__("os").environ.get("TOL_MM", 0.08))
FLAT_MM = 0.003
WIDTH_STEP_MM = 0.05
WIDTH_MIN_MM = 0.3
POUR_SIGMA_PX = float(__import__("os").environ.get("POUR_SIGMA_PX", 1.2))
HOLE_FILL_PX = 70             # enclosed paper blobs below this are drill dots / pinholes
PAD_R_PX = 9.0                # a skeleton tip within this of a hole centre ends at that hole


WIDE_R_PX = ZONE_W_MM / 2 / MM_PX        # a pour is where a ZONE_W_MM disc fits
SLIVER_MM2 = 1.5                          # pieces shaved off by the opening and touching the pour go back to it
POUR_HOLE_MIN_PX = 4
POUR_EXT_PX = 5.0


def local_pours(filled):
    """Wide copper only (morphological opening with a ZONE_W_MM disc), plus the small slivers the opening shaved
    off its corners.  Narrow tracks joined to a pour stay tracks."""
    k = 2 * int(round(WIDE_R_PX)) + 1
    wide = cv2.morphologyEx(filled.astype(np.uint8), cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    rest = filled & ~wide
    n, l, st, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), connectivity=8)
    near = cv2.dilate(wide.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    small = (st[:, 4] * MM_PX * MM_PX < SLIVER_MM2)
    small[0] = False
    touch = np.zeros(n, bool)
    touch[np.unique(l[near & rest])] = True
    return wide | (small & touch)[l]


def smooth_ring(ring):
    k = int(3 * POUR_SIGMA_PX) * 2 + 1
    k = min(k, (len(ring) // 2) * 2 - 1)
    if k < 3:
        return ring
    ext = np.r_[ring[-k:], ring, ring[:k]]
    sm = np.c_[cv2.GaussianBlur(ext[:, 0].reshape(-1, 1), (1, k), POUR_SIGMA_PX)[k:-k, 0],
               cv2.GaussianBlur(ext[:, 1].reshape(-1, 1), (1, k), POUR_SIGMA_PX)[k:-k, 0]]
    return cv2.approxPolyDP(sm.astype(np.float32).reshape(-1, 1, 2), 0.25, True)[:, 0, :]


def hole_component(lab, x, y, r=6):
    """Copper component of a pad: the most common non-zero label within r px of the hole centre."""
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    m = np.hypot(xx, yy) <= r
    ys_, xs_ = np.clip(int(round(y)) + yy[m], 0, lab.shape[0] - 1), np.clip(int(round(x)) + xx[m], 0, lab.shape[1] - 1)
    v = lab[ys_, xs_]
    v = v[v > 0]
    return int(np.bincount(v).argmax()) if len(v) else 0


def fill_small(cu):
    n, lab, st, _ = cv2.connectedComponentsWithStats((~cu).astype(np.uint8), connectivity=4)
    small = st[:, 4] < HOLE_FILL_PX
    border = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    small[border] = False
    small[0] = False if lab[0, 0] == 0 and not cu[0, 0] else small[0]
    return cu | small[lab]


def cum(p):
    return np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


def end_dir(p, r):
    """Unit direction pointing from the node (p[0]) into the path, read beyond radius r."""
    c = cum(p)
    sel = (c >= r) & (c <= r + 10)
    q = p[sel] if sel.sum() >= 2 else p[: min(len(p), 6)]
    d = q.mean(axis=0) - p[0]
    n = np.hypot(*d)
    return d / n if n > 0 else np.array([1.0, 0.0])


# ---------------------------------------------------------------- biarcs
def _arc(a, t, b):
    """Circle through a with tangent t at a, ending at b: (centre, radius signed) or None for a line."""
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
    if R < 0:                                     # clockwise in this (y-down) frame
        sweep -= 2 * math.pi
    am = a0 + sweep / 2
    return c + abs(R) * np.array([math.cos(am), math.sin(am)]), sweep


def biarc(p0, t0, p1, t1):
    """Two arcs p0->pm->p1, tangent t0 at p0 and t1 at p1 (equal tangent length d)."""
    v = p1 - p0
    t = t0 + t1
    den = 2 * (1 - t0 @ t1)
    if den < 1e-9:                                # parallel tangents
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


def _sample_piece(a, t, b, k=12):
    arc = _arc(a, t, b)
    if arc is None:
        return np.linspace(a, b, k)
    c, R = arc
    a0 = math.atan2(*(a - c)[::-1])
    _, sweep = _arc_mid(a, b, arc)
    ang = a0 + np.linspace(0, sweep, k)
    return c + abs(R) * np.c_[np.cos(ang), np.sin(ang)]


def fit_biarcs(tck, u0, u1, tol_px, depth=0):
    p0 = np.array(splev(u0, tck)); p1 = np.array(splev(u1, tck))
    d0 = np.array(splev(u0, tck, der=1)); d1 = np.array(splev(u1, tck, der=1))
    t0 = d0 / (np.hypot(*d0) or 1); t1 = d1 / (np.hypot(*d1) or 1)
    ba = biarc(p0, t0, p1, t1)
    us = np.linspace(u0, u1, 24)
    curve = np.c_[splev(us, tck)].T if False else np.array(splev(us, tck)).T
    if ba is not None:
        pts = np.concatenate([_sample_piece(*pc, k=40) for pc in ba])
        err = max(np.min(np.hypot(*(pts - q).T)) for q in curve)
        # also: the biarc must not run far from the curve
        err = max(err, max(np.min(np.hypot(*(curve - q).T)) for q in pts[::4]))
    else:
        err = 1e9
    if (err <= tol_px or depth >= 14) and ba is not None:
        return ba
    um = (u0 + u1) / 2
    return fit_biarcs(tck, u0, um, tol_px, depth + 1) + fit_biarcs(tck, um, u1, tol_px, depth + 1)


MIN_CORE_PTS = 6
CONNECT_MAX_DEG = 70.0        # an end connector turning more than this becomes a straight piece


def end_tangent(a, t, b):
    """Tangent at b of the arc that leaves a with tangent t and ends at b (mirror of t about the chord normal)."""
    ch = b - a
    n = np.hypot(*ch)
    if n < 1e-12:
        return t
    c = ch / n
    return 2 * (t @ c) * c - t


def reverse_piece(pc):
    a, t, b = pc
    return (b, -end_tangent(a, t, b), a)


CUT_DEG = 40.0


def cut_param(tck, anchor, u_end, u_limit, sign):
    """Parameter nearest the curve end (u_end) from which the anchor lies within CUT_DEG of the outward
    tangent (or is closer than 0.3 px).  sign = +1 for the tail (outward = +tangent), -1 for the head."""
    for u in np.linspace(u_end, u_limit, 40):
        p = np.array(splev(u, tck)); d = np.array(splev(u, tck, der=1)) * sign
        v = anchor - p
        n = np.hypot(*v)
        if n < 0.3:
            return float(u)
        if math.degrees(math.acos(np.clip(d @ v / (np.hypot(*d) * n), -1, 1))) <= CUT_DEG:
            return float(u)
    return float(u_limit)


def connector(a, t, b, w_px, reach_px):
    """Pieces from a (tangent t) to the anchor b.
    - a tangent arc a->b when its radius is >= the track width (R >= w);
    - otherwise a straight run along t to the point nearest b, when that point is within reach_px of b
      (inside the pad / junction disc): G1, ends in the copper of the anchor;
    - otherwise a straight piece a->b (a kink, counted by the metrics)."""
    v = b - a
    n = np.hypot(*v)
    if n < 0.3:
        return []
    cosang = float(np.clip(t @ v / n, -1, 1))
    sin_half = math.sqrt(max(0.0, (1 - cosang) / 2))
    R = n / (2 * sin_half) if sin_half > 1e-9 else float("inf")
    if R >= w_px and math.degrees(math.acos(cosang)) <= CONNECT_MAX_DEG:
        return [(a, t, b)]
    along = float(v @ t)
    off = abs(float(v[0] * t[1] - v[1] * t[0]))
    if along > 0.3 and off <= reach_px:
        return [(a, t, a + along * t)]
    return [(a, v / n, b)]


def skeleton_edges(sk, dt, stats, pads):
    """rc.vectorize._skeleton_edges with one change: a spur whose tip lies within PAD_R_PX of a drill hole is a
    branch to a pad and is never pruned.  sk, dt and pads (x, y) are in the padded frame."""
    pruned = 0
    for _ in range(PRUNE_ITERS):
        ys, xs, indptr, nbr = _graph(sk)
        node_px, kind, node_of, edges = _trace(ys, xs, indptr, nbr)
        r = _node_r(node_of, dt[ys, xs], len(kind))
        deg = np.zeros(len(kind), int)
        cand = defaultdict(list)
        for i, (a, b, path) in enumerate(edges):
            deg[a] += 1
            deg[b] += 1
            if {kind[a], kind[b]} != {_TIP, _JUNCTION}:
                continue
            j, tip = (a, b) if kind[a] == _JUNCTION else (b, a)
            if len(pads) and np.min(np.hypot(*(pads - node_px[tip]).T)) <= PAD_R_PX:
                continue
            p = _path_xy(edges[i], xs, ys, node_px)
            L = float(np.sum(np.hypot(*np.diff(p, axis=0).T)))
            if L <= SPUR_K * r[j] + SPUR_PX:
                cand[j].append((L, i))
        rm = []
        for j, lst in cand.items():
            lst.sort()
            if len(lst) >= deg[j]:
                lst = lst[:-1]
            for _, i in lst:
                a, b, path = edges[i]
                rm.extend(q for q in path if node_of[q] != j)
            pruned += len(lst)
        if not rm:
            break
        rm = np.asarray(rm)
        sk[ys[rm], xs[rm]] = False
    stats["spurs_pruned"] = pruned
    return ys, xs, node_px, kind, node_of, edges


def pieces_out(pcs, flat_px):
    """[(a, t, b)] -> [{"type": "arc", "start", "mid", "end"} | {"type": "seg", ...}]"""
    out = []
    for a, t, b in pcs:
        if np.hypot(*(b - a)) < 1e-6:
            continue
        arc = _arc(a, t, b)
        if arc is not None:
            m, sweep = _arc_mid(a, b, arc)
            chord = np.hypot(*(b - a))
            sag = abs(arc[1]) * (1 - math.cos(sweep / 2))
            if sag >= flat_px and chord > 1e-3:
                out.append({"type": "arc", "start": a.tolist(), "mid": m.tolist(), "end": b.tolist(),
                            "r": float(abs(arc[1]))})
                continue
        out.append({"type": "seg", "start": a.tolist(), "end": b.tolist()})
    return out


# ---------------------------------------------------------------- main
def main():
    out = pathlib.Path(sys.argv[1])
    z = np.load(out / "mask.npz")
    cu = z["copper"]
    H = json.load(open(out / "holes.json"))
    ox, oy = H["origin"]
    holes = np.array([[h[0], h[1]] for h in H["holes"]]) if H["holes"] else np.zeros((0, 2))

    filled = fill_small(cu)
    pour = local_pours(filled)
    pad = np.pad(filled & ~pour, 1)
    dt = cv2.distanceTransform(pad.astype(np.uint8), cv2.DIST_L2, 5)
    sk = skeletonize(pad)
    stats = {}
    ys, xs, node_px, kind, node_of, edges = skeleton_edges(sk, dt, stats, holes + 1.0)
    xs0, ys0 = xs - 1, ys - 1
    node_px = node_px - 1.0
    dt_at = dt[ys, xs]
    r_node = np.zeros(len(kind))
    isn = node_of >= 0
    np.maximum.at(r_node, node_of[isn], dt_at[isn])

    ncomp, lab = cv2.connectedComponents(filled.astype(np.uint8), connectivity=8)
    zone_comp = set()
    pour_dist = cv2.distanceTransform((~pour).astype(np.uint8), cv2.DIST_L2, 5)

    # pixel paths in window px, ends at nodes
    paths = []
    for (a, b, path) in edges:
        p = np.c_[xs0[path], ys0[path]].astype(float)
        p[0], p[-1] = node_px[a], node_px[b]
        comp = int(lab[ys0[path[len(path) // 2]], xs0[path[len(path) // 2]]])
        w = 2 * dt_at[path] - 0.5
        paths.append({"a": a, "b": b, "p": p, "w": w, "comp": comp})
    paths = [e for e in paths if e["comp"] not in zone_comp]

    # node -> hole (pad) attachment
    node_hole = {}
    for k in range(len(kind)):
        if len(holes):
            d = np.hypot(*(holes - node_px[k]).T)
            j = int(np.argmin(d))
            if d[j] <= max(PAD_R_PX, r_node[k]):
                node_hole[k] = j

    # chain through junctions
    inc = defaultdict(list)                       # node -> [(edge idx, end 0|1)]
    for i, e in enumerate(paths):
        inc[e["a"]].append((i, 0))
        inc[e["b"]].append((i, 1))

    def dir_at(i, end):
        e = paths[i]
        p = e["p"] if end == 0 else e["p"][::-1]
        return end_dir(p, r_node[e["a"] if end == 0 else e["b"]])

    def width(i):
        e = paths[i]
        c = cum(e["p"])
        ra, rb = r_node[e["a"]], r_node[e["b"]]
        sel = (c >= ra) & (c <= c[-1] - rb)
        w = e["w"][sel] if sel.sum() >= 3 else e["w"]
        return float(np.median(w))

    widths = [width(i) for i in range(len(paths))]
    through = {}                                  # (edge, end) -> (edge, end) joined at a junction
    for k, lst in inc.items():
        if len(lst) < 3 or len(lst) > 4 or k in node_hole:
            continue
        best = []
        for x in range(len(lst)):
            for y in range(x + 1, len(lst)):
                (i, ei), (j, ej) = lst[x], lst[y]
                if i == j:
                    continue
                ang = math.degrees(math.acos(np.clip(dir_at(i, ei) @ dir_at(j, ej), -1, 1)))
                dw = abs(widths[i] - widths[j]) / max(widths[i], widths[j])
                if ang >= THROUGH_DEG and dw <= THROUGH_DW:
                    best.append((ang, x, y))
        best.sort(reverse=True)
        used = set()
        for ang, x, y in best:
            if x in used or y in used:
                continue
            used |= {x, y}
            through[lst[x]] = lst[y]
            through[lst[y]] = lst[x]

    # build chains
    seen = set()
    chains = []
    for i in range(len(paths)):
        if i in seen:
            continue
        # walk to one end of the chain
        cur, end = i, 0
        guard = 0
        while (cur, end) in through and guard < 1000:
            nxt = through[(cur, end)]
            if nxt[0] == i:
                break
            cur, end = nxt[0], 1 - nxt[1]
            guard += 1
        # now walk forward from (cur, end) side
        seq = []
        start_edge, start_end = cur, end
        e_idx, e_end = start_edge, start_end
        guard = 0
        while guard < 1000:
            seq.append((e_idx, e_end))
            seen.add(e_idx)
            nxt = through.get((e_idx, 1 - e_end))
            if nxt is None or nxt[0] in seen:
                break
            e_idx, e_end = nxt[0], nxt[1]
            guard += 1
        chains.append(seq)

    def oriented(i, end):
        e = paths[i]
        if end == 0:
            return e["p"], e["a"], e["b"]
        return e["p"][::-1], e["b"], e["a"]

    tol_px = TOL_MM / MM_PX
    flat_px = FLAT_MM / MM_PX
    tracks = []
    for seq in chains:
        pts, ws = [], []
        first_node = last_node = None
        for n_i, (i, end) in enumerate(seq):
            p, na, nb = oriented(i, end)
            if n_i == 0:
                first_node = na
            last_node = nb
            pts.append(p if n_i == 0 else p[1:])
            ws.append(widths[i])
        p = np.concatenate(pts)
        w_px = float(np.median(ws))
        # trim the ends inside pads / junction discs, pin the ends
        ends = []
        for side, node in ((0, first_node), (1, last_node)):
            if node in node_hole:
                hc = holes[node_hole[node]]
                rr = PAD_TRIM * PAD_R_PX
                ends.append(("pad", hc, rr, node_hole[node]))
            elif kind[node] == _TIP and pour_dist[int(round(node_px[node][1])), int(round(node_px[node][0]))] <= 2.5:
                ends.append(("pour", node_px[node], 0.0, node))
            else:
                ends.append(("node", node_px[node], r_node[node] * 0.9, node))
        c = cum(p)
        keep = (c >= ends[0][2]) & (c <= c[-1] - ends[1][2])
        core = p[keep]
        pin0, pin1 = np.asarray(ends[0][1], float), np.asarray(ends[1][1], float)
        if len(core):
            d = np.r_[1.0, np.hypot(*np.diff(core, axis=0).T)]
            core = core[d > 1e-6]
        L = np.hypot(*(pin1 - pin0)) + (cum(core)[-1] if len(core) > 1 else 0)
        if L < 1.0:
            continue
        if len(core) < MIN_CORE_PTS:
            # too short to carry a curve: one straight piece between the two anchors
            out_pcs = pieces_out([(pin0, (pin1 - pin0) / max(np.hypot(*(pin1 - pin0)), 1e-9), pin1)], flat_px)
        else:
            s = cum(core)
            u = s / s[-1]
            tck, _ = splprep([core[:, 0], core[:, 1]], u=u, k=3, s=len(core) * SIGMA_PX ** 2)
            # cut each end of the curve where the anchor is ahead of it (within CUT_DEG of the tangent),
            # so the connector arc never turns back
            uh = cut_param(tck, pin0, 0.0, 0.45, -1)
            ut = cut_param(tck, pin1, 1.0, 0.55, +1)
            if ut - uh < 0.05:
                out_pcs = pieces_out([(pin0, (pin1 - pin0) / max(np.hypot(*(pin1 - pin0)), 1e-9), pin1)], flat_px)
            else:
                pcs = fit_biarcs(tck, uh, ut, tol_px)
                a0 = np.array(splev(uh, tck)); a1 = np.array(splev(ut, tck))
                d0 = np.array(splev(uh, tck, der=1)); d1 = np.array(splev(ut, tck, der=1))
                t0 = d0 / np.hypot(*d0); t1 = d1 / np.hypot(*d1)
                # end connectors: one arc from the curve's end, tangent to it, to the anchor (pad centre / node)
                head = connector(a0, -t0, pin0, w_px, ends[0][2] * 0.6)   # built outwards, then reversed
                tail = connector(a1, t1, pin1, w_px, ends[1][2] * 0.6)
                pcs = [reverse_piece(x) for x in head[::-1]] + pcs + tail
                # a track that ends on a pour runs on straight, along its tangent, POUR_EXT_PX into it
                if ends[1][0] == "pour":
                    a, t, b = pcs[-1]; te = end_tangent(a, t, b)
                    pcs.append((b, te, b + te * POUR_EXT_PX))
                if ends[0][0] == "pour":
                    a, t, b = pcs[0]
                    pcs.insert(0, (a - t * POUR_EXT_PX, t, a))
                out_pcs = pieces_out(pcs, flat_px)
        if not out_pcs:
            continue
        tracks.append({"width_px": w_px, "pieces": out_pcs, "ends": [[e[0], int(e[3])] for e in ends],
                       "anchors": [[float(e[1][0]), float(e[1][1]), float(PAD_R_PX if e[0] == "pad" else max(e[2] / 0.9, w_px / 2))]
                                   for e in ends],
                       "comp": paths[seq[0][0]]["comp"], "skeleton": core.tolist() if len(core) else []})

    # branch ends at junctions: move the pinned end onto the nearest through chain of the same node
    # (kept simple in the pilot: the node point is shared, so the branch touches the chain there)

    # pours: the local pour mask, outer rings and holes (white channels) both kept, lightly smoothed
    zones = []
    npr, plab = cv2.connectedComponents(pour.astype(np.uint8), connectivity=8)
    for c in range(1, npr):
        m = (plab == c).astype(np.uint8)
        comp = int(np.bincount(lab[m.astype(bool)]).argmax())
        zone_comp.add(comp)
        cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        for ci, cnt in enumerate(cs):
            if hier[0][ci][3] != -1 or len(cnt) < 8:
                continue
            holes_in = []
            ch = hier[0][ci][2]
            while ch != -1:
                if cv2.contourArea(cs[ch]) >= POUR_HOLE_MIN_PX and len(cs[ch]) >= 6:
                    holes_in.append(smooth_ring(cs[ch][:, 0, :].astype(float)).tolist())
                ch = hier[0][ch][0]
            zones.append({"comp": comp, "outline": smooth_ring(cnt[:, 0, :].astype(float)).tolist(), "holes": holes_in})

    n_arc = sum(p["type"] == "arc" for t in tracks for p in t["pieces"])
    n_seg = sum(p["type"] == "seg" for t in tracks for p in t["pieces"])
    json.dump({"mm_per_px": MM_PX, "origin": [ox, oy], "tracks": tracks, "zones": zones,
               "holes": holes.tolist(), "hole_comp": [hole_component(lab, x, y) for x, y in holes],
               "stats": {**stats, "chains": len(chains), "edges": len(paths), "through_joins": len(through) // 2,
                         "arcs": n_arc, "segments": n_seg, "zones": len(zones), "zone_components": len(zone_comp)}},
              open(out / "geom.json", "w"))
    print(json.dumps({"edges": len(paths), "chains": len(chains), "through_joins": len(through) // 2,
                      "arcs": n_arc, "segments": n_seg, "zones": len(zones), **stats}))


if __name__ == "__main__":
    main()
