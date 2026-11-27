"""Copper mask -> skeleton graph -> chains through junctions (pilot 1 smooth.py, graph half).  Works in window px.

graph     hole-filled track mask -> skeleton -> pixel graph with spur pruning (rc.vectorize internals).  A spur
          whose tip lies within PAD_R_PX of a drill hole is a branch to a pad and is never pruned; every pruned spur
          is written to the journal (tip, junction, length) so Task 9a can check them.
chains    at a junction of degree 3-4 (not on a pad) the two branches that are most nearly opposite
          (angle >= THROUGH_DEG, widths within THROUGH_DW) are joined into one chain, so a track running through a T
          stays one smooth curve; the third branch ends on it.
ends      each chain end is "pad" (node on a drill hole: pinned to the hole centre, trimmed PAD_TRIM x PAD_R_PX),
          "pour" (a tip touching a pour: runs on into it) or "node" (pinned to the junction, trimmed 0.9 x DT there).
width     median of 2*DT - 0.5 px over the interior pixels of each edge, median over the chain's edges.
(fill_small / skeleton_edges / chains above serve sc.window, Task 1; they are unchanged.)

Task 9a — topology of a whole region (any board of page 8; region frame = a bool mask + its origin in scan px):

build(copper, origin, pads, review, ink_left, added) -> graph (scan px)
  holes     enclosed paper < HOLE_FILL_PX (drill dots, halftone pinholes) and paper blobs holding a pad centre up to
            PAD_HOLE_FILL_MM2 are filled (fill_holes); copper = the joined mask of Task 8.
  pours     region_pours: sc.pours.local_pours (a POUR_DISC_MM disc fits, decision R6), but only where the disc also
            fits off the pad centres (a 2 mm pad is a pad).  Each pour is a forced node like a pad: the skeleton of the
            filled copper inside it is contracted into the pour node, so a track entering a pour ends there ("pour"
            end, on the pour edge) and is never a spur; a tip edge from a pour is a spur by the same rule (r = the
            copper's inscribed radius at the pour edge).
  pads      protected nodes.  Each pad: centre (scan px) and position tolerance tol_px.  Radius r_pad = the inscribed
            radius of the filled copper at the centre, clipped to PAD_R_MIN_MM..PAD_R_MAX_MM; capture radius
            r_cap = r_pad + tol_px.  Its copper component is the one at the centre ("centre") or, if the centre is
            not copper (a pad hidden under ink), the nearest copper within r_cap ("nearest"); none -> an isolated
            pad node.  Every skeleton pixel of that component within r_cap (nearest pad wins) belongs to the pad
            node, so the shape of the pad is the mask's (a ribbon finger, an oval), and a track running through a
            pad is split there: a pad is never passed through.
  spurs     rc.vectorize's rule (tip - junction edge with L <= SPUR_K * r_junction + SPUR_PX, the longest branch of
            a junction kept), iterated; a tip within r_cap + 1 px of a pad of its own component is never pruned.
            Every pruned spur is written to the journal (tip, junction, path, length, threshold,
            reason, iteration, nearest pad); to_pad is checked again independently from the path pixels and pad
            discs (must be False).
  cleanup   junction nodes left with degree 2 are dissolved, with degree 1 become tips.
  chains    at a junction of degree 3-4 (pads and pours are never through-joined) the two branches that are most
            nearly opposite (angle >= THROUGH_DEG between their directions out of the node, read beyond the node
            radius, and |w1 - w2| / max <= THROUGH_DW) are one chain; at a degree-4 node two pairs may join; every
            other branch ends there (end kind "junction", on_chain = the chains passing through).
  nets      early nets = 8-connected components of the filled copper (pours included); final nets are Task 11.
  contested Task 8 review places (ink pieces left ink that would join two copper groups): each piece's copper
            components (contested merges) and every node / edge / chain within CONTEST_MM of it are marked with the
            review id: their topology changes if the place is decided "copper".  Nothing else depends on it.
run(...) / python -m sc.graph: the synth board (defaults) or any region (--joins, --holes-mm, --placement, --wire-pads,
            --ribbon, --outline, --name) -> work/graph.json ("frame": "roland_mm", px kept), graph.npz, spurs.json,
            pictures.
"""
import math
from collections import defaultdict

import cv2
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from skimage.morphology import skeletonize

import sc  # noqa: F401  (puts rc on sys.path)
from rc.vectorize import PRUNE_ITERS, SPUR_K, SPUR_PX, _JUNCTION, _TIP, _graph, _node_r, _path_xy, _trace  # noqa: E402
from rc.vectorize import _DOT, _RING  # noqa: E402

from . import geom, pours  # noqa: E402

THROUGH_DEG = 145.0
THROUGH_DW = 0.35
PAD_TRIM = 0.8
PAD_R_PX = 9.0                  # a skeleton node within this of a hole centre belongs to that hole
HOLE_FILL_PX = 70               # enclosed paper blobs below this are drill dots / pinholes
POUR_TOUCH_PX = 2.5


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


def skeleton_edges(sk, dt, pads):
    """Spur pruning with pad protection.  sk, dt, pads in the 1-px padded frame.  Returns the graph and the journal
    of pruned spurs [{"tip": [x, y], "junction": [x, y], "len_px"}] (padded frame)."""
    journal = []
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
                cand[j].append((L, i, tip))
        rm = []
        for j, lst in cand.items():
            lst.sort()
            if len(lst) >= deg[j]:
                lst = lst[:-1]
            for L, i, tip in lst:
                a, b, path = edges[i]
                rm.extend(q for q in path if node_of[q] != j)
                journal.append({"tip": node_px[tip].tolist(), "junction": node_px[j].tolist(), "len_px": round(L, 2)})
        if not rm:
            break
        rm = np.asarray(rm)
        sk[ys[rm], xs[rm]] = False
    return ys, xs, node_px, kind, node_of, edges, journal


def chains(track, holes, pour, comp_lab):
    """track: bool mask of track copper (hole-filled, pours removed); holes (N, 2) window px; pour: bool mask;
    comp_lab: labels of the hole-filled copper (component id per pixel).
    Returns (chains, stats, journal); chain = {"pts" (M, 2) px, "width_px", "ends": [end, end], "comp"},
    end = {"kind": "pad"|"pour"|"node", "xy" px, "r" trim px, "ref" hole index or node index}."""
    padded = np.pad(track, 1)
    dt = cv2.distanceTransform(padded.astype(np.uint8), cv2.DIST_L2, 5)
    sk = skeletonize(padded)
    ys, xs, node_px, kind, node_of, edges, journal = skeleton_edges(sk, dt, holes + 1.0)
    for j in journal:
        j["tip"] = [j["tip"][0] - 1, j["tip"][1] - 1]
        j["junction"] = [j["junction"][0] - 1, j["junction"][1] - 1]
    xs0, ys0 = xs - 1, ys - 1
    node_px = node_px - 1.0
    dt_at = dt[ys, xs]
    r_node = np.zeros(len(kind))
    isn = node_of >= 0
    np.maximum.at(r_node, node_of[isn], dt_at[isn])
    pour_dist = cv2.distanceTransform((~pour).astype(np.uint8), cv2.DIST_L2, 5)

    paths = []
    for (a, b, path) in edges:
        p = np.c_[xs0[path], ys0[path]].astype(float)
        p[0], p[-1] = node_px[a], node_px[b]
        mid = path[len(path) // 2]
        paths.append({"a": a, "b": b, "p": p, "w": 2 * dt_at[path] - 0.5, "comp": int(comp_lab[ys0[mid], xs0[mid]])})

    node_hole = {}
    for k in range(len(kind)):
        if len(holes):
            d = np.hypot(*(holes - node_px[k]).T)
            j = int(np.argmin(d))
            if d[j] <= max(PAD_R_PX, r_node[k]):
                node_hole[k] = j

    inc = defaultdict(list)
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
        sel = (c >= r_node[e["a"]]) & (c <= c[-1] - r_node[e["b"]])
        return float(np.median(e["w"][sel] if sel.sum() >= 3 else e["w"]))

    widths = [width(i) for i in range(len(paths))]
    through = {}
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

    seen = set()
    seqs = []
    for i in range(len(paths)):
        if i in seen:
            continue
        cur, end, guard = i, 0, 0
        while (cur, end) in through and guard < 1000:
            nxt = through[(cur, end)]
            if nxt[0] == i:
                break
            cur, end = nxt[0], 1 - nxt[1]
            guard += 1
        seq, e_idx, e_end, guard = [], cur, end, 0
        while guard < 1000:
            seq.append((e_idx, e_end))
            seen.add(e_idx)
            nxt = through.get((e_idx, 1 - e_end))
            if nxt is None or nxt[0] in seen:
                break
            e_idx, e_end = nxt[0], nxt[1]
            guard += 1
        seqs.append(seq)

    out = []
    for seq in seqs:
        pts, ws = [], []
        first_node = last_node = None
        for n_i, (i, end) in enumerate(seq):
            e = paths[i]
            p, na, nb = (e["p"], e["a"], e["b"]) if end == 0 else (e["p"][::-1], e["b"], e["a"])
            if n_i == 0:
                first_node = na
            last_node = nb
            pts.append(p if n_i == 0 else p[1:])
            ws.append(widths[i])
        ends = []
        for node in (first_node, last_node):
            if node in node_hole:
                ends.append({"kind": "pad", "xy": holes[node_hole[node]].tolist(), "r": PAD_TRIM * PAD_R_PX,
                             "ref": int(node_hole[node])})
            elif kind[node] == _TIP and pour_dist[int(round(node_px[node][1])), int(round(node_px[node][0]))] <= POUR_TOUCH_PX:
                ends.append({"kind": "pour", "xy": node_px[node].tolist(), "r": 0.0, "ref": int(node)})
            else:
                ends.append({"kind": "node", "xy": node_px[node].tolist(), "r": float(r_node[node] * 0.9), "ref": int(node)})
        out.append({"pts": np.concatenate(pts), "width_px": float(np.median(ws)), "ends": ends,
                    "comp": paths[seq[0][0]]["comp"]})
    stats = {"spurs_pruned": len(journal), "edges": len(paths), "chains": len(seqs), "through_joins": len(through) // 2}
    return out, stats, journal


# ==== Task 9a: topology of a region ================================================================================

PARAMS = {
    "graph_through_deg": 145.0,          # plan: branches >= 145 deg ...
    "graph_through_dw": 0.35,            # ... and widths within 35 % are one chain
    "graph_spur_k": 1.5,                 # rc.vectorize SPUR_K, SPUR_PX: tip edge L <= k * r_junction + px is a spur
    "graph_spur_px": 3.0,
    "graph_prune_iters": 20,
    "graph_hole_fill_px": 70,            # enclosed paper below this is a drill dot / pinhole (rc HOLE_FILL_MM2 ~ 1 mm2)
    "graph_pad_hole_fill_mm2": 2.0,      # paper blob holding a pad centre: filled up to this
    "graph_pad_r_min_mm": 0.5,           # pad radius = inscribed radius at the centre, clipped
    "graph_pad_r_max_mm": 1.1,
    "graph_pad_protect_px": 1.0,         # a tip within r_cap + this of a pad of its component is never pruned
    "graph_pour_disc_mm": 2.0,           # R6: pour where a 2 mm disc fits (sc.pours.local_pours)
    "graph_pour_pad_core_mm": 0.6,       # a pour's disc must also fit with its centre this far from every pad
    "graph_contest_mm": 1.0,             # review place -> marks edges / nodes within this
    "graph_pin_merge_mm": 0.45,          # part pin -> existing pad (sc.place MATCH_TOL)
    "graph_wire_merge_mm": 0.6,          # wire pad -> Roland hole (sc.place WIRE_PAD_EXCL)
    "graph_tol_hole_mm": 0.15,           # position tolerance: Roland drill dot (plan: p95 <= 0.15 mm)
    "graph_tol_pin_mm": 0.3,             # part pin without a Roland hole (5b prediction, grid, scan peak)
    "graph_tol_ribbon_tick_mm": 0.5,     # ribbon pad from its printed tick (R13: +-0.5 mm)
}

K_PAD = 4
K_POUR = 5
BRANCH_SPAN_PX = 15.0
KIND_NAME = {_TIP: "tip", _JUNCTION: "junction", _DOT: "dot", _RING: "ring", K_PAD: "pad", K_POUR: "pour"}


def fill_holes(cu, pads_loc=(), params=None):
    """Hole-filled copper.  Enclosed paper (4-connected, not touching the border) below graph_hole_fill_px, and any
    enclosed paper blob holding a pad centre (within 1 px) up to graph_pad_hole_fill_mm2.
    -> (filled, n_small, n_pad)"""
    P = dict(PARAMS, **(params or {}))
    n, lab, st, _ = cv2.connectedComponentsWithStats((~cu).astype(np.uint8), connectivity=4)
    border = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    small = st[:, 4] < P["graph_hole_fill_px"]
    padf = np.zeros(n, bool)
    lim = P["graph_pad_hole_fill_mm2"] / geom.MM_PX ** 2
    H, W = cu.shape
    for x, y in np.asarray(pads_loc, float).reshape(-1, 2):
        xi, yi = int(round(x)), int(round(y))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                yy, xx = yi + dy, xi + dx
                if 0 <= yy < H and 0 <= xx < W and not cu[yy, xx] and st[lab[yy, xx], 4] <= lim:
                    padf[lab[yy, xx]] = True
    sel = small | padf
    sel[border] = False
    out = cu | (sel[lab] & ~cu)
    return out, int((small & ~padf & sel).sum()), int((padf & sel).sum())


def region_pours(filled, pads_loc=(), params=None):
    """Pours of a region (R6: where a graph_pour_disc_mm disc fits, sc.pours.local_pours: opening + small slivers),
    but an opened piece counts only if the disc also fits with its centre graph_pour_pad_core_mm or more from every
    pad centre: a round pad of 2 mm or a pad with a fat neck is a pad, not a pour (synth: 2.07 mm disc, pads up to
    2.2 mm; without this 217 of 364 "pours" held a single pad, median 5.8 mm2)."""
    P = dict(PARAMS, **(params or {}))
    r = P["graph_pour_disc_mm"] / 2 / geom.MM_PX
    k = 2 * int(round(r)) + 1
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    f8 = filled.astype(np.uint8)
    wide = cv2.morphologyEx(f8, cv2.MORPH_OPEN, se).astype(bool)
    core = cv2.erode(f8, se).astype(bool)
    pc = np.zeros(filled.shape, np.uint8)
    rc_ = int(round(P["graph_pour_pad_core_mm"] / geom.MM_PX))
    for x, y in np.asarray(pads_loc, float).reshape(-1, 2):
        cv2.circle(pc, (int(round(x)), int(round(y))), rc_, 1, -1)
    free = core & ~pc.astype(bool)
    n, lab = cv2.connectedComponents(wide.astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lab[free])] = True
    keep[0] = False
    wide = keep[lab]
    rest = filled & ~wide
    n, lab, st, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), connectivity=8)
    near = cv2.dilate(wide.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    small = st[:, 4] * geom.MM_PX ** 2 < pours.SLIVER_MM2
    small[0] = False
    touch = np.zeros(n, bool)
    touch[np.unique(lab[near & rest])] = True
    return wide | (small & touch)[lab]


def merge_pads(holes, pins, wires, params=None):
    """One pad per drill point.  holes [{"id", "px", "status"}] (Roland holes, measured); wires [{"id", "px", "status",
    "tol_mm"}] (wire / ribbon pads): onto the nearest hole within graph_wire_merge_mm, else a pad of its own;
    pins [{"id", "px", "hole", "status", "kind"}] (part pins of the 5b placement): onto their hole (or the nearest pad)
    within graph_pin_merge_mm, else a pad of their own, status "predicted/<kind>".  -> [{"id", "px", "status",
    "tol_px", "hole", "wires", "pins", "pin_status", "wire_status"}] (px of the hole, else of the wire pad, else of the
    pin)."""
    P = dict(PARAMS, **(params or {}))
    mm = 1 / geom.MM_PX
    out, by_hole = [], {}
    for h in holes:
        p = {"id": h["id"], "px": [float(v) for v in h["px"]], "status": h.get("status", "hole"),
             "tol_px": P["graph_tol_hole_mm"] * mm, "hole": h["id"], "wires": [], "pins": [], "pin_status": [],
             "wire_status": []}
        by_hole[h["id"]] = p
        out.append(p)

    def nearest(xy, lim_px, only_holes=False):
        best, bd = None, lim_px
        for p in out:
            if only_holes and p["hole"] is None:
                continue
            d = math.dist(p["px"], xy)
            if d <= bd:
                best, bd = p, d
        return best

    for w in wires:
        p = nearest(w["px"], P["graph_wire_merge_mm"] * mm, only_holes=True)
        if p is None:
            p = {"id": w["id"], "px": [float(v) for v in w["px"]], "status": f"wire/{w.get('status')}",
                 "tol_px": w.get("tol_mm", P["graph_tol_hole_mm"]) * mm, "hole": None, "wires": [], "pins": [],
                 "pin_status": [], "wire_status": []}
            out.append(p)
        p["wires"].append(w["id"])
        p["wire_status"].append(w.get("status"))
    for q in pins:
        p = by_hole.get(q.get("hole"))
        if p is not None and math.dist(p["px"], q["px"]) > P["graph_pin_merge_mm"] * mm:
            p = None
        if p is None:
            p = nearest(q["px"], P["graph_pin_merge_mm"] * mm)
        if p is None:
            p = {"id": q["id"], "px": [float(v) for v in q["px"]], "status": f"predicted/{q.get('kind')}",
                 "tol_px": P["graph_tol_pin_mm"] * mm, "hole": None, "wires": [], "pins": [], "pin_status": [],
                 "wire_status": []}
            out.append(p)
        p["pins"].append(q["id"])
        p["pin_status"].append(f"{q.get('status')}/{q.get('kind')}")
    return out


def _trace_forced(ys, xs, indptr, nbr, forced, forced_kinds):
    """rc.vectorize._trace with forced nodes: pixels with forced[i] = k >= 0 all belong to node k (a pad or a pour),
    whose kind is forced_kinds[k].  Returns node_px (centroids; NaN for a forced node without pixels), kind,
    node_of, edges [(a, b, path)]."""
    n_forced = len(forced_kinds)
    n = len(ys)
    deg = np.diff(indptr)
    isf = forced >= 0
    node_of = np.full(n, -1, np.int64)
    node_of[isf] = forced[isf]
    jun = np.nonzero((deg >= 3) & ~isf)[0]
    pos = np.full(n, -1, np.int64)
    pos[jun] = np.arange(len(jun))
    srcs = np.repeat(np.arange(n), deg)
    m = (pos[srcs] >= 0) & (pos[nbr] >= 0)
    A = coo_matrix((np.ones(m.sum()), (pos[srcs[m]], pos[nbr[m]])), shape=(len(jun), len(jun)))
    nc, cl = connected_components(A, directed=False) if len(jun) else (0, np.zeros(0, int))
    node_of[jun] = n_forced + cl
    single = np.nonzero((deg <= 1) & ~isf)[0]
    node_of[single] = n_forced + nc + np.arange(len(single))
    kind = list(forced_kinds) + [_JUNCTION] * nc + np.where(deg[single] == 1, _TIP, _DOT).tolist()
    isn = node_of >= 0
    nn = len(kind)
    cnt = np.bincount(node_of[isn], minlength=nn).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        node_px = np.c_[np.bincount(node_of[isn], xs[isn], nn) / cnt, np.bincount(node_of[isn], ys[isn], nn) / cnt]
    nb_l, ip, nd = nbr.tolist(), indptr.tolist(), node_of.tolist()
    visited = bytearray(n)
    edges, direct = [], set()
    for p in np.nonzero(isn & (deg > 0))[0].tolist():
        a = nd[p]
        for k in range(ip[p], ip[p + 1]):
            q = nb_l[k]
            if nd[q] >= 0:
                if nd[q] != a and (min(a, nd[q]), max(a, nd[q])) not in direct:
                    direct.add((min(a, nd[q]), max(a, nd[q])))
                    edges.append((a, nd[q], [p, q]))
                continue
            if visited[q]:
                continue
            path, prev, cur = [p, q], p, q
            visited[q] = 1
            while True:
                k0 = ip[cur]
                nxt = nb_l[k0] if nb_l[k0] != prev else nb_l[k0 + 1]
                path.append(nxt)
                if nd[nxt] >= 0 or visited[nxt]:
                    break
                visited[nxt] = 1
                prev, cur = cur, nxt
            b = nd[nxt]
            if b < 0 or (b == a and len(path) <= 4):
                continue
            edges.append((a, b, path))
    extra = []
    for s in np.nonzero((deg == 2) & ~isn)[0].tolist():   # rings without nodes
        if visited[s]:
            continue
        nid = nn + len(extra)
        extra.append((xs[s], ys[s]))
        visited[s] = 1
        path, prev, cur = [s], s, nb_l[ip[s]]
        while cur != s and not visited[cur]:
            visited[cur] = 1
            path.append(cur)
            k0 = ip[cur]
            prev, cur = cur, (nb_l[k0] if nb_l[k0] != prev else nb_l[k0 + 1])
        path.append(s)
        edges.append((nid, nid, path))
    if extra:
        node_px = np.r_[node_px, np.asarray(extra, float)]
        kind += [_RING] * len(extra)
    return node_px, np.asarray(kind), node_of, edges


def branch_dir(p, r, w, span=BRANCH_SPAN_PX):
    """Unit direction of a branch leaving its node at p[0]: the chord between the points at arc length r + w and
    r + w + span (r node radius, w branch width), clipped to the branch; the skeleton within about one width of a
    junction bends towards the other branches (pilot end_dir read at r .. r + 10 px: 136 deg for a drawn 146 deg;
    this chord: within 2 deg on drawn stars 140-160 deg, widths 4-8 px)."""
    c = cum(p)
    s0, s1 = r + w, r + w + span
    if c[-1] < s1:
        s1 = c[-1]
        s0 = max(min(s0, s1 - 3.0), 0.0)
    a = np.array([np.interp(s0, c, p[:, 0]), np.interp(s0, c, p[:, 1])])
    b = np.array([np.interp(s1, c, p[:, 0]), np.interp(s1, c, p[:, 1])])
    d = b - a
    n = np.hypot(*d)
    if n < 1e-9:
        d, n = p[-1] - p[0], np.hypot(*(p[-1] - p[0]))
    return d / n if n > 0 else np.array([1.0, 0.0])


def _disc_window(c, r, shape):
    x0, x1 = max(int(math.floor(c[0] - r)), 0), min(int(math.ceil(c[0] + r)) + 1, shape[1])
    y0, y1 = max(int(math.floor(c[1] - r)), 0), min(int(math.ceil(c[1] + r)) + 1, shape[0])
    if x0 >= x1 or y0 >= y1:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    return (slice(y0, y1), slice(x0, x1)), np.hypot(xx - c[0], yy - c[1])


def _pads_setup(pads, loc, filled, comp, pour_lab, P):
    """Radius, component and capture region of every pad.  Returns (padlab, prot) rasters: padlab = pad index of
    each captured pixel (-1 none), prot = pad index whose protection disc covers a pixel of its component."""
    H, W = filled.shape
    mm = 1 / geom.MM_PX
    dtf = cv2.distanceTransform(np.pad(filled, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
    padlab = np.full((H, W), -1, np.int32)
    prot = np.full((H, W), -1, np.int32)
    best = np.full((H, W), np.inf)
    bestp = np.full((H, W), np.inf)
    for i, p in enumerate(pads):
        c = loc[i]
        xi, yi = int(round(c[0])), int(round(c[1]))
        inside = 0 <= xi < W and 0 <= yi < H
        r0 = float(dtf[yi, xi]) if inside else 0.0
        r_pad = min(max(r0, P["graph_pad_r_min_mm"] * mm), P["graph_pad_r_max_mm"] * mm)
        r_cap = r_pad + float(p.get("tol_px", 0.0))
        p.update(r_pad_px=round(r_pad, 3), r_cap_px=round(r_cap, 3), comp=None, comp_by=None, gap_px=None,
                 pour=None, inside=bool(inside))
        win = _disc_window(c, r_cap + P["graph_pad_protect_px"], (H, W))
        if win is None:
            continue
        sl, d = win
        cw = comp[sl]
        if inside and comp[yi, xi] > 0:
            cid, by, gap = int(comp[yi, xi]), "centre", 0.0
        else:
            cand = (cw > 0) & (d <= r_cap)
            if not cand.any():
                continue
            k = np.argmin(np.where(cand, d, np.inf))
            cid, by, gap = int(cw.ravel()[k]), "nearest", float(d.ravel()[k])
        p.update(comp=cid, comp_by=by, gap_px=round(gap, 2))
        pl = pour_lab[sl]
        inpour = pl[(d <= r_pad) & (pl > 0)]
        if len(inpour):
            p["pour"] = int(np.bincount(inpour).argmax())
        own = cw == cid
        cap = own & (d <= r_cap) & (d < best[sl])
        padlab[sl][cap] = i
        best[sl][cap] = d[cap]
        pr = own & (d <= r_cap + P["graph_pad_protect_px"]) & (d < bestp[sl])
        prot[sl][pr] = i
        bestp[sl][pr] = d[pr]
    return padlab, prot


def build(copper, origin=(0, 0), pads=(), pour=None, review=(), ink_left=None, added=None, params=None):
    """Topology of a region.  copper: bool mask (region frame, [0, 0] = scan px origin); pads: [{"id", "px" (scan px),
    "tol_px", "status", ...}] (extra keys kept); review: Task 8 review items [{"id", "pieces": [[x, y]], "at"}] with
    ink_left (the ink pieces left ink, region frame); added: Task 8 joint / accepted pixels (optional, marks edges
    over them).  Everything returned is in scan px (global) except the rasters (region frame)."""
    P = dict(PARAMS, **(params or {}))
    ox, oy = (float(origin[0]), float(origin[1]))
    copper = np.asarray(copper, bool)
    H, W = copper.shape
    mm = 1 / geom.MM_PX
    pads = [dict(p) for p in pads]
    loc = np.array([[p["px"][0] - ox, p["px"][1] - oy] for p in pads], float).reshape(-1, 2)
    filled, n_small, n_padfill = fill_holes(copper, loc, P)
    if pour is None:
        pour = region_pours(filled, loc, P)
    pour = np.asarray(pour, bool) & filled
    _, comp = cv2.connectedComponents(filled.astype(np.uint8), connectivity=8)
    npour, plab = cv2.connectedComponents(pour.astype(np.uint8), connectivity=8)
    padlab, prot = _pads_setup(pads, loc, filled, comp, plab, P)
    npad = len(pads)
    forced = padlab.copy()
    fp = (forced < 0) & pour
    forced[fp] = npad + plab[fp] - 1                    # pour k -> node npad + k - 1
    fkinds = [K_PAD] * npad + [K_POUR] * (npour - 1)

    pp = lambda a, v: np.pad(a, 1, constant_values=v)   # noqa: E731  (padded frame for the skeleton)
    sk = skeletonize(pp(filled, False))
    dt = cv2.distanceTransform(pp(filled, False).astype(np.uint8), cv2.DIST_L2, 5)
    forced_p, prot_p, comp_p = pp(forced, -1), pp(prot, -1), pp(comp, 0)
    journal, kept = [], {"pad": 0}
    for it in range(P["graph_prune_iters"] + 1):
        ys, xs, indptr, nbr = _graph(sk)
        node_px, kind, node_of, edges = _trace_forced(ys, xs, indptr, nbr, forced_p[ys, xs], fkinds)
        if it == P["graph_prune_iters"]:
            break
        r = _node_r(node_of, dt[ys, xs], len(kind))
        deg = np.zeros(len(kind), int)
        tip_pix = {}
        for i in np.nonzero(node_of >= 0)[0]:
            tip_pix.setdefault(int(node_of[i]), int(i))
        cand = defaultdict(list)
        kept = {"pad": 0}
        for i, (a, b, path) in enumerate(edges):
            deg[a] += 1
            deg[b] += 1
            ks = {int(kind[a]), int(kind[b])}
            if ks != {_TIP, _JUNCTION} and ks != {_TIP, K_POUR}:
                continue
            j, t = (a, b) if kind[a] != _TIP else (b, a)
            q = tip_pix[t]
            ty, tx = ys[q], xs[q]
            if prot_p[ty, tx] >= 0:
                kept["pad"] += 1
                continue
            pth = _path_xy(edges[i], xs, ys, node_px)
            L = float(np.sum(np.hypot(*np.diff(pth, axis=0).T)))
            # at a pour the node radius is the copper's at the pour edge (the pour's own skeleton is not a radius)
            rj = r[j] if kind[j] == _JUNCTION else float(dt[ys[path[0]], xs[path[0]]] if a == j else
                                                          dt[ys[path[-1]], xs[path[-1]]])
            thr = P["graph_spur_k"] * rj + P["graph_spur_px"]
            if L <= thr:
                cand[j].append((L, i, t, thr, rj))
        rm = []
        for j, lst in cand.items():
            lst.sort()
            if kind[j] == _JUNCTION and len(lst) >= deg[j]:
                lst = lst[:-1]
            for L, i, t, thr, rj in lst:
                a, b, path = edges[i]
                rm.extend(q for q in path if node_of[q] != j)
                pth = _path_xy(edges[i], xs, ys, node_px)
                if a != t:
                    pth = pth[::-1]                     # tip first
                q = tip_pix[t]
                at = "junction" if kind[j] == _JUNCTION else "pour edge"
                journal.append({"tip_px": [float(xs[q] - 1 + ox), float(ys[q] - 1 + oy)],
                                "junction_px": (pth[-1] - 1 + (ox, oy)).round(2).tolist(),
                                "at": at, "path_px": (pth - 1 + (ox, oy)).round(2).tolist(),
                                "len_px": round(L, 2), "threshold_px": round(float(thr), 2),
                                "r_junction_px": round(float(rj), 2), "iteration": it,
                                "reason": f"spur at a {at}: tip edge {L:.1f} px <= {P['graph_spur_k']} x r "
                                          f"{rj:.1f} + {P['graph_spur_px']} px",
                                "comp": int(comp_p[ys[q], xs[q]])})
        if not rm:
            break
        rm = np.asarray(rm)
        sk[ys[rm], xs[rm]] = False
    final_sk = sk[1:-1, 1:-1].copy()

    # ---- graph in global scan px
    nn = len(kind)
    r_node = _node_r(node_of, dt[ys, xs], nn)
    gx, gy = xs - 1 + ox, ys - 1 + oy
    npx = node_px - 1 + np.array([ox, oy])
    for i in range(npad):
        npx[i] = pads[i]["px"]
        r_node[i] = pads[i]["r_cap_px"]
    r_node[npad:npad + npour - 1] = 0.0                 # an edge at a pour starts on the pour edge
    E = []
    for a, b, path in edges:
        p = np.c_[gx[path], gy[path]].astype(float)
        if kind[a] != K_POUR:
            p[0] = npx[a]
        if kind[b] != K_POUR:
            p[-1] = npx[b]
        E.append({"a": int(a), "b": int(b), "pix": np.asarray(path), "p": p})

    # cleanup: dissolve degree-2 junctions, degree-1 junctions become tips
    kind = kind.copy()
    alive = [True] * len(E)
    inc = defaultdict(list)
    for i, e in enumerate(E):
        inc[e["a"]].append(i)
        inc[e["b"]].append(i)
    dissolved = 0
    for nid in range(nn):
        if kind[nid] != _JUNCTION:
            continue
        lst = [i for i in inc[nid] if alive[i]]
        if len(lst) == 1 and E[lst[0]]["a"] != E[lst[0]]["b"]:
            kind[nid] = _TIP
        elif len(lst) == 0:
            kind[nid] = _DOT
        elif len(lst) == 2 and lst[0] != lst[1]:
            e1, e2 = E[lst[0]], E[lst[1]]
            p1 = e1["p"] if e1["b"] == nid else e1["p"][::-1]
            x1 = e1["pix"] if e1["b"] == nid else e1["pix"][::-1]
            a1 = e1["a"] if e1["b"] == nid else e1["b"]
            p2 = e2["p"] if e2["a"] == nid else e2["p"][::-1]
            x2 = e2["pix"] if e2["a"] == nid else e2["pix"][::-1]
            b2 = e2["b"] if e2["a"] == nid else e2["a"]
            if a1 == nid or b2 == nid:
                continue
            new = {"a": a1, "b": b2, "p": np.r_[p1, p2[1:]], "pix": np.r_[x1, x2[1:]]}
            alive[lst[0]] = alive[lst[1]] = False
            E.append(new)
            alive.append(True)
            inc[a1].append(len(E) - 1)
            inc[b2].append(len(E) - 1)
            kind[nid] = _DOT
            dissolved += 1
    E = [e for e, al in zip(E, alive) if al]

    pour_of = {npad + k - 1: k for k in range(1, npour)}

    # edges: widths, comps, pad stubs
    def cum(p):
        return np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    deg = np.zeros(nn, int)
    for e in E:
        deg[e["a"]] += 1
        deg[e["b"]] += 1
    # width: 2 DT - 0.5 of the filled copper, read only where the inscribed disc does not reach a pour (it widens
    # there) and away from the end nodes
    dtf = cv2.distanceTransform(pp(filled, False).astype(np.uint8), cv2.DIST_L2, 5)[ys, xs]
    dpour = cv2.distanceTransform(pp(~pour, True).astype(np.uint8), cv2.DIST_L2, 5)[ys, xs]
    wpx = 2 * dtf - 0.5
    clear = dpour > dtf + 1.0
    for i, e in enumerate(E):
        c = cum(e["p"])
        e["len"] = float(c[-1])
        sel = (c >= r_node[e["a"]]) & (c <= c[-1] - r_node[e["b"]])
        w, ok = wpx[e["pix"]], clear[e["pix"]]
        for m_ in (sel & ok, ok, sel, np.ones(len(w), bool)):
            if m_.sum() >= 3 or (m_ is not sel and m_.all()):
                break
        e["width"] = float(np.median(w[m_])) if m_.any() else float(np.median(w))
        mid = e["pix"][len(e["pix"]) // 2]
        e["comp"] = int(comp[ys[mid] - 1, xs[mid] - 1])
        e["id"] = i
        e["pad_pour"] = bool({int(kind[e["a"]]), int(kind[e["b"]])} == {K_PAD, K_POUR}
                             and e["len"] <= r_node[e["a"] if kind[e["a"]] == K_PAD else e["b"]] + 2.0)
        e["pad_stub"] = bool({int(kind[e["a"]]), int(kind[e["b"]])} == {K_PAD, _TIP}
                             and e["len"] <= P["graph_spur_k"] * r_node[e["a"] if kind[e["a"]] == K_PAD else e["b"]]
                             + P["graph_spur_px"])
        if added is not None:
            e["over_joins_px"] = int(np.asarray(added, bool)[ys[e["pix"]] - 1, xs[e["pix"]] - 1].sum())

    # through-joins and chains
    inc = defaultdict(list)
    for i, e in enumerate(E):
        inc[e["a"]].append((i, 0))
        inc[e["b"]].append((i, 1))

    def dir_at(i, end):
        e = E[i]
        p = e["p"] if end == 0 else e["p"][::-1]
        return branch_dir(p, r_node[e["a"] if end == 0 else e["b"]], e["width"])

    through, jstat = {}, {"deg3": 0, "deg4": 0, "deg5_plus": 0, "joined_pairs": 0, "no_pair": 0}
    through_at, pair_cand = {}, {}
    for nid, lst in inc.items():
        if kind[nid] != _JUNCTION:
            continue
        dg = len(lst)
        if dg >= 5:
            jstat["deg5_plus"] += 1
            continue
        if dg < 3:
            continue
        jstat[f"deg{dg}"] += 1
        best, allp = [], []
        for x in range(dg):
            for y in range(x + 1, dg):
                (i, ei), (j, ej) = lst[x], lst[y]
                if i == j:
                    continue
                ang = math.degrees(math.acos(float(np.clip(dir_at(i, ei) @ dir_at(j, ej), -1, 1))))
                wi, wj = E[i]["width"], E[j]["width"]
                dw = abs(wi - wj) / max(wi, wj, 1e-9)
                allp.append((ang, dw, i, j))
                if ang >= P["graph_through_deg"] and dw <= P["graph_through_dw"]:
                    best.append((ang, x, y, dw))
        if allp:
            a_, d_, i_, j_ = max(allp)
            pair_cand[nid] = {"edges": [int(i_), int(j_)], "angle": round(a_, 2), "dw": round(d_, 3)}
        best.sort(reverse=True)
        used, npair = set(), 0
        for ang, x, y, dw in best:
            if x in used or y in used:
                continue
            used |= {x, y}
            through[lst[x]] = lst[y]
            through[lst[y]] = lst[x]
            through_at[(lst[x], lst[y])] = (nid, round(ang, 2), round(dw, 3))
            npair += 1
        jstat["joined_pairs"] += npair
        if not npair:
            jstat["no_pair"] += 1

    seen, seqs = set(), []
    for i in range(len(E)):
        if i in seen:
            continue
        cur, end, guard = i, 0, 0
        while (cur, end) in through and guard < 10000:
            nxt = through[(cur, end)]
            if nxt[0] == i:
                break
            cur, end = nxt[0], 1 - nxt[1]
            guard += 1
        seq, e_idx, e_end, guard, closed = [], cur, end, 0, False
        while guard < 10000:
            seq.append((e_idx, e_end))
            seen.add(e_idx)
            nxt = through.get((e_idx, 1 - e_end))
            if nxt is None:
                break
            if nxt[0] in seen:
                closed = nxt[0] == seq[0][0]
                break
            e_idx, e_end = nxt[0], nxt[1]
            guard += 1
        seqs.append((seq, closed))

    chains_out, chain_of_edge, passes = [], {}, defaultdict(list)
    for cid, (seq, closed) in enumerate(seqs):
        nodes_seq, ws, pts = [], [], []
        for n_i, (i, end) in enumerate(seq):
            e = E[i]
            p, na, nb = (e["p"], e["a"], e["b"]) if end == 0 else (e["p"][::-1], e["b"], e["a"])
            if n_i == 0:
                nodes_seq.append(na)
            nodes_seq.append(nb)
            pts.append(p if n_i == 0 else p[1:])
            ws.append((e["width"], e["len"]))
            chain_of_edge[i] = cid
        for nid in nodes_seq[1:-1]:
            passes[nid].append(cid)
        if closed:
            passes[nodes_seq[0]].append(cid)
        w = np.array(ws)
        chains_out.append({"id": cid, "edges": [[int(i), int(end)] for i, end in seq], "nodes": nodes_seq,
                           "closed": bool(closed), "pts": np.concatenate(pts),
                           "width_px": float(np.median(w[:, 0])) if len(w) else 0.0,
                           "comp": E[seq[0][0]]["comp"]})

    def end_of(nid, cid):
        kd = int(kind[nid])
        e = {"node": int(nid)}
        if kd == K_PAD:
            e.update(kind="pad", pad=pads[nid]["id"])
        elif kd == _JUNCTION:
            e.update(kind="junction", on_chain=sorted(set(c for c in passes.get(nid, []) if c != cid)))
        elif kd == K_POUR:
            e.update(kind="pour", pour=pour_of[nid])
        else:
            e.update(kind=KIND_NAME.get(kd, "node"))
        return e

    for ch in chains_out:
        ch["ends"] = [] if ch["closed"] else [end_of(ch["nodes"][0], ch["id"]), end_of(ch["nodes"][-1], ch["id"])]
        one = E[ch["edges"][0][0]] if len(ch["edges"]) == 1 else None
        # role for 9b / 10: a pad stub is the skeleton of the pad's own shape, a pad - pour contact is a pad sitting
        # in a pour; neither is a track
        ch["role"] = "pad_stub" if one and one["pad_stub"] else "pad_pour" if one and one["pad_pour"] else "track"

    # ---- spurs: independent "to pad" check, nearest pad
    if npad:
        tree = cKDTree(np.array([p["px"] for p in pads], float))
        rmax = max(p["r_cap_px"] for p in pads)
    for s in journal:
        path = np.asarray(s["path_px"], float)
        s["to_pad"], s["nearest_pad"], s["nearest_pad_dist_px"], s["near_pad"] = False, None, None, False
        if not npad:
            continue
        d, j = tree.query(s["tip_px"])
        s["nearest_pad"], s["nearest_pad_dist_px"] = pads[int(j)]["id"], round(float(d), 2)
        for k in set(tree.query_ball_point(path, rmax + 0.5)[0] if len(path) == 1 else
                     [q for lst in tree.query_ball_point(path, rmax + 0.5) for q in lst]):
            p = pads[k]
            dd = float(np.min(np.hypot(*(path - p["px"]).T)))
            if dd <= p["r_cap_px"] and p["comp"] in (s["comp"], None):
                s["to_pad"] = True
        s["near_pad"] = bool(d <= pads[int(j)]["r_cap_px"] + 1.0 * mm)
    for k, s in enumerate(journal):
        s["id"] = f"spur-{k + 1}"

    # ---- contested places (Task 8 review)
    contested, c_edges, c_nodes = [], defaultdict(list), defaultdict(list)
    if review:
        il = np.zeros((H, W), bool) if ink_left is None else np.asarray(ink_left, bool)
        _, ilab = cv2.connectedComponents(il.astype(np.uint8), connectivity=8)
        cr = P["graph_contest_mm"] * mm
        for q in review:
            pm = np.zeros((H, W), bool)
            pts = q.get("pieces") or [q["at"]]
            for x, y in pts:
                win = _disc_window((x - ox, y - oy), 2.0, (H, W))
                if win is None:
                    continue
                sl, d = win
                labs = ilab[sl][(d <= 2.0) & (ilab[sl] > 0)]
                if len(labs):
                    pm |= np.isin(ilab, np.unique(labs))
                else:
                    pm[sl] |= d <= 3.0
            if not pm.any():
                continue
            yy, xx = np.nonzero(pm)
            near = cv2.dilate(pm.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
            comps = sorted(int(c) for c in np.unique(comp[near & filled]) if c > 0)
            ptree = cKDTree(np.c_[xx + ox, yy + oy].astype(float))
            ids_e = sorted({i for i, e in enumerate(E)
                            if np.isfinite(ptree.query(e["p"], distance_upper_bound=cr)[0]).any()})
            for i in ids_e:
                c_edges[i].append(q["id"])
            ids_n = [int(n) for n in range(nn) if kind[n] != _DOT and np.isfinite(npx[n]).all()
                     and np.isfinite(ptree.query(npx[n], distance_upper_bound=cr)[0])]
            for n in ids_n:
                c_nodes[n].append(q["id"])
            contested.append({"id": q["id"], "at_px": [float(v) for v in q.get("at", pts[0])], "comps": comps,
                              "piece_px": int(pm.sum()), "edges": ids_e, "nodes": ids_n,
                              "chains": sorted({chain_of_edge[i] for i in ids_e})})

    # ---- assemble
    used_nodes = sorted({n for e in E for n in (e["a"], e["b"])} | set(range(npad + npour - 1)))
    for ch in chains_out:
        ch["contested"] = sorted({r for i, _ in ch["edges"] for r in c_edges.get(i, [])})
    nodes = []
    remap = {}
    for n in used_nodes:
        remap[n] = len(nodes)
        kd = int(kind[n])
        rec = {"id": len(nodes), "kind": KIND_NAME[kd],
               "px": [round(float(v), 3) for v in npx[n]] if np.isfinite(npx[n]).all() else None,
               "r_px": round(float(r_node[n]), 3), "deg": int(deg[n]),
               "pad": pads[n]["id"] if kd == K_PAD else None, "pour": pour_of.get(n) if kd == K_POUR else
               (pads[n]["pour"] if kd == K_PAD else None), "contested": c_nodes.get(n, [])}
        if kd == K_PAD:
            rec["comp"] = pads[n]["comp"]
        elif kd == K_POUR:
            v = comp[plab == pour_of[n]]
            rec["comp"] = int(np.bincount(v).argmax()) if len(v) else 0
        else:
            x, y = node_px[n] - 1
            rec["comp"] = int(comp[int(round(y)), int(round(x))]) if 0 <= round(y) < H and 0 <= round(x) < W else 0
        nodes.append(rec)
    thr = {}
    for (u, v), (nid, ang, dw) in through_at.items():
        thr.setdefault(nid, []).append({"edges": [int(u[0]), int(v[0])], "angle": ang, "dw": dw})
    for n, lst in thr.items():
        nodes[remap[n]]["through"] = lst
    for n, c in pair_cand.items():
        nodes[remap[n]]["widest_pair"] = c          # the most nearly opposite pair (joined or not), for review
    edges_out = [{"id": i, "a": remap[e["a"]], "b": remap[e["b"]], "path_px": e["p"].round(3).tolist(),
                  "len_px": round(e["len"], 3), "width_px": round(e["width"], 3), "comp": e["comp"],
                  "pad_stub": e["pad_stub"], "pad_pour": e["pad_pour"], "chain": chain_of_edge.get(i),
                  "contested": c_edges.get(i, []),
                  **({"over_joins_px": e["over_joins_px"]} if "over_joins_px" in e else {})}
                 for i, e in enumerate(E)]
    for ch in chains_out:
        ch["nodes"] = [remap[n] for n in ch["nodes"]]
        for e in ch["ends"]:
            e["node"] = remap[e["node"]]
        ch["pts_px"] = ch.pop("pts").round(3).tolist()
    for c in contested:
        c["nodes"] = [remap[n] for n in c["nodes"] if n in remap]
    for i, p in enumerate(pads):
        p["node"] = remap[i]
        p["deg"] = int(deg[i])

    ncomp = int(comp.max())
    area = np.bincount(comp.ravel(), minlength=ncomp + 1)
    nets = {}
    for c in range(1, ncomp + 1):
        nets[c] = {"comp": c, "area_px": int(area[c]), "pads": [], "edges": 0, "pours": []}
    ys_c, xs_c = np.nonzero(comp)
    for p in pads:
        if p["comp"]:
            nets[p["comp"]]["pads"].append(p["id"])
    for e in E:
        if e["comp"]:
            nets[e["comp"]]["edges"] += 1
    for k in range(1, npour):
        v = comp[plab == k]
        if len(v):
            nets[int(np.bincount(v).argmax())]["pours"].append(k)
    for c in contested:
        for cc in c["comps"]:
            nets[cc].setdefault("contested", []).append(c["id"])
    bb = {}
    if len(ys_c):
        o = np.argsort(comp[ys_c, xs_c], kind="stable")
        lab_s = comp[ys_c, xs_c][o]
        cuts = np.searchsorted(lab_s, np.arange(1, ncomp + 2))
        for c in range(1, ncomp + 1):
            s0, s1 = cuts[c - 1], cuts[c]
            if s1 > s0:
                xx, yy = xs_c[o][s0:s1], ys_c[o][s0:s1]
                bb[c] = [float(xx.min() + ox), float(yy.min() + oy), float(xx.max() + ox), float(yy.max() + oy)]
    for c, n in nets.items():
        n["bbox_px"] = bb.get(c)
    pours_out = []
    for k in range(1, npour):
        m = plab == k
        v = comp[m]
        yy, xx = np.nonzero(m)
        pours_out.append({"id": k, "comp": int(np.bincount(v).argmax()) if len(v) else 0, "area_px": int(m.sum()),
                          "bbox_px": [float(xx.min() + ox), float(yy.min() + oy), float(xx.max() + ox),
                                      float(yy.max() + oy)],
                          "pads": [p["id"] for p in pads if p["pour"] == k], "node": remap.get(npad + k - 1),
                          "deg": int(deg[npad + k - 1])})

    kinds = defaultdict(int)
    for n in nodes:
        kinds[n["kind"]] += 1
    pad_stat = defaultdict(int)
    for p in pads:
        pad_stat["total"] += 1
        pad_stat["on_copper" if p["comp"] else "no_copper"] += 1
        pad_stat[f"comp_by_{p['comp_by']}"] += 1
        pad_stat["with_branches" if p["deg"] else "no_branches"] += 1
        if p["pour"]:
            pad_stat["in_pour"] += 1
    stats = {"nodes": len(nodes), "node_kinds": dict(kinds), "edges": len(edges_out), "chains": len(chains_out),
             "closed_chains": sum(c["closed"] for c in chains_out),
             "pads": dict(pad_stat), "protected_pads": sum(1 for p in pads if p["comp"]),
             "spurs_pruned": len(journal), "spurs_pruned_to_pad": sum(s["to_pad"] for s in journal),
             "spurs_pruned_near_pad": sum(s["near_pad"] for s in journal),
             "spur_candidates_kept": kept, "through_joins": len(through) // 2, "junctions": jstat,
             "dissolved_deg2_junctions": dissolved, "pad_stubs": sum(e["pad_stub"] for e in edges_out),
             "pad_pour_contacts": sum(e["pad_pour"] for e in edges_out),
             "holes_filled": {"small": n_small, "pad": n_padfill}, "early_nets": len(nets),
             "early_nets_with_pads": sum(1 for n in nets.values() if n["pads"]), "pours": len(pours_out),
             "contested_places": len(contested), "contested_edges": len(c_edges),
             "contested_chains": sum(1 for c in chains_out if c["contested"]), "prune_iterations": it}
    return {"frame": "scan_px", "origin": [ox, oy], "shape": [H, W], "params": P, "pads": pads, "nodes": nodes,
            "edges": edges_out, "chains": chains_out, "spurs": journal, "contested": contested,
            "nets": list(nets.values()), "pours": pours_out, "stats": stats,
            "skeleton": final_sk, "filled": filled, "pour": pour, "comp": comp}


# ---- whole-region run: python -m sc.graph [--name synth ...] -------------------------------------------------------

def _sha(p):
    import hashlib
    import pathlib
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def _rel(p):
    import pathlib
    p = pathlib.Path(p).resolve()
    try:
        return str(p.relative_to(geom.REPO))
    except ValueError:
        return str(p)


def load_pads(holes_mm, placement, wire_pads, ribbon=None, polygon=None, mm_to_px=None, params=None, pad_fix=None,
              holes_drop=None):
    """Pads of a region from the Task 4 / 5b / 3b files (paths or dicts; placement and wire_pads may be None).
    holes: work/holes_mm.json (src_px); pins: data/placement.json (x, y in roland_mm -> scan px by mm_to_px); wire
    pads: data/wire_pads_mm.json (src_px; a scan_px file with src_xy, as data/control/wire_pads.json, also works).
    Ribbon pads (group "control_<a>_<b>", R13): position from ribbon (data/control/pair_mm.json "contacts":
    synth_pad_px, drill dot where seen, else tick end + mean offset) if given, else the pad's own point; tolerance
    0.15 mm (drill dot / ring centre on the scan) or 0.5 mm (tick).  polygon: region edge (scan px) — points outside
    by more than 2 px are left out.
    pad_fix (Task 12b, curation "pad_fix"): [{"id", "pin": "R199.1", "to_hole": "<holes_mm id>" | "to_px": [x, y]
    | "keep": true | "drop": true, "why"}] -- a 5b prediction (no drill hole seen) put on a drill hole / ring seen
    on the scan, confirmed where it is, or dropped; a moved pin gets kind "pad_fix" (its hole is "to_hole").  An
    entry whose pin is not a pin of the placement raises ValueError.  -> (holes, pins, wires for merge_pads, extra
    info per wire pad id; info["_pad_fix"] = the entries applied)"""
    import json
    import pathlib
    P = dict(PARAMS, **(params or {}))
    rd = lambda v: v if isinstance(v, dict) else json.loads(pathlib.Path(v).read_text())   # noqa: E731
    H = rd(holes_mm)
    PL = rd(placement) if placement is not None else {"frame": "roland_mm", "parts": []}
    WP = rd(wire_pads) if wire_pads is not None else {"frame": "roland_mm", "pads": []}
    for name, d, ok in (("holes_mm", H, ("roland_mm",)), ("placement", PL, ("roland_mm",)),
                        ("wire_pads", WP, ("roland_mm", "scan_px"))):
        if d.get("frame") not in ok:
            raise ValueError(f"{name}: frame {d.get('frame')!r}, need {' or '.join(ok)}")
    poly = None if polygon is None else np.asarray(polygon, np.float32).reshape(-1, 1, 2)

    def inside(xy):
        return poly is None or cv2.pointPolygonTest(poly, (float(xy[0]), float(xy[1])), True) >= -2.0
    holes = [{"id": h["id"], "px": h["src_px"], "status": f"hole/{h.get('src')}", "board": h.get("board")}
             for h in H["holes"] if inside(h["src_px"])]
    rib = {}
    if ribbon is not None:
        R = rd(ribbon)
        for c in R["contacts"]:
            rib[c["roland_no"]] = c
    wires, info = [], {}
    for w in WP["pads"]:
        xy, tol = w.get("src_px", w.get("src_xy")), None
        st = w.get("coordinate_status")
        if str(w.get("group", "")).startswith("control_"):
            c = rib.get(w.get("roland_no"))
            if c is not None and c.get("synth_pad_px") is not None:
                xy = c["synth_pad_px"]
                dot = str(c.get("synth_pad_status", "")).startswith("scan")
                st = "ribbon_drill_dot" if dot else "ribbon_tick_estimate"
                tol = P["graph_tol_hole_mm"] if dot else P["graph_tol_ribbon_tick_mm"]
            elif st == "scan":
                st, tol = "ribbon_scan", P["graph_tol_hole_mm"]
            else:
                st, tol = "ribbon_tick", P["graph_tol_ribbon_tick_mm"]
            info[w["id"]] = {"roland_no": w.get("roland_no"), "group": w.get("group"),
                             "own_point_px": w.get("src_px", w.get("src_xy")),
                             "target_drill_mm": 1.5, "target_d_mm": 2.2,
                             "target_note": "R15: A9AAT ribbon, drill 1.5 mm, pad 2.2 mm (preliminary); shape here: "
                                            "the mask's"}
        else:
            meth = w.get("coordinate_method", "")
            tol = (P["graph_tol_ribbon_tick_mm"] if st == "ambiguous" else
                   P["graph_tol_pin_mm"] if "interpolation" in meth else P["graph_tol_hole_mm"])
            info[w["id"]] = {"roland_no": w.get("roland_no"), "group": w.get("group")}
        if inside(xy):
            wires.append({"id": w["id"], "px": [float(v) for v in xy], "status": st, "tol_mm": tol})
    fixes = {}
    hole_px = {h["id"]: h["src_px"] for h in H["holes"]}
    # Task 13a, curation "holes_drop": [{"id", "hole": "<holes_mm id>", "why"}] -- a Task 3a hole that is no drill hole
    # (a dot on a paper gap, no copper ring on the 400 ppi scan): no pad (its ring would join the copper on both sides)
    drop_holes = {}
    for f in holes_drop or []:
        if f["hole"] not in hole_px or f["hole"] in drop_holes:
            raise ValueError(f"holes_drop {f.get('id')!r}: unknown or repeated hole {f['hole']}")
        drop_holes[f["hole"]] = f
    holes = [h for h in holes if h["id"] not in drop_holes]
    for f in pad_fix or []:
        if f["pin"] in fixes:
            raise ValueError(f"pad_fix {f.get('id')!r}: pin {f['pin']} fixed twice")
        if "to_hole" in f and f["to_hole"] not in hole_px:
            raise ValueError(f"pad_fix {f.get('id')!r}: no hole {f['to_hole']}")
        fixes[f["pin"]] = f
    applied = []
    pins, skipped = [], []
    for prt in PL["parts"]:
        nums = defaultdict(list)
        for pin in prt["pins"]:
            nums[str(pin["num"])].append(pin)
        for num, alts in nums.items():
            # a universal footprint has several pads per pin number: the pads matched to a hole (no hole_owner,
            # dev <= graph_pin_merge_mm) are the pin; the other alternatives are not used
            good = [q for q in alts if "hole_owner" not in q and q.get("dev") is not None
                    and q["dev"] <= P["graph_pin_merge_mm"]]
            use = good if (len(alts) > 1 and good) else alts
            for q in alts:
                if q not in use:
                    skipped.append(f"{prt['ref']}.{num}")
            for k, pin in enumerate(use):
                pid = f"{prt['ref']}.{num}" + (f"#{k + 1}" if len(use) > 1 else "")
                xy = mm_to_px([pin["x"], pin["y"]])[0]
                f = fixes.get(pid)
                if f is not None and f.get("drop"):
                    applied.append(dict(f, from_px=[float(xy[0]), float(xy[1])]))
                    continue
                if f is not None and ("to_hole" in f or "to_px" in f):
                    to = hole_px[f["to_hole"]] if "to_hole" in f else f["to_px"]
                    applied.append(dict(f, from_px=[float(xy[0]), float(xy[1])], to=[float(v) for v in to]))
                    pins.append({"id": pid, "px": [float(to[0]), float(to[1])], "hole": f.get("to_hole"),
                                 "status": prt["status"], "kind": "pad_fix", "dev_mm": pin.get("dev")})
                    continue
                if f is not None:
                    applied.append(dict(f, from_px=[float(xy[0]), float(xy[1])]))
                if not inside(xy):
                    continue
                matched = "hole_owner" not in pin and pin.get("hole") is not None
                kind = pin.get("kind") if matched else "unmatched"
                pins.append({"id": pid,
                             "px": [float(xy[0]), float(xy[1])],
                             "hole": pin.get("hole") if pin.get("kind") == "hole" and matched else None,
                             "status": prt["status"], "kind": kind, "dev_mm": pin.get("dev")})
    info["_skipped_alternative_pins"] = skipped
    missing = sorted(set(fixes) - {f["pin"] for f in applied})
    if missing:
        raise ValueError(f"pad_fix: pins not in the placement: {missing}")
    info["_pad_fix"] = applied
    info["_holes_drop"] = [dict(f, from_px=[float(v) for v in hole_px[h]]) for h, f in drop_holes.items()]
    return holes, pins, wires, info


def _simplify(p, eps=0.3):
    if len(p) <= 2:
        return p
    q = cv2.approxPolyDP(np.asarray(p, np.float32).reshape(-1, 1, 2), eps, False)[:, 0, :].astype(float)
    q[0], q[-1] = p[0], p[-1]
    return q


PALETTE = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40), (148, 103, 189), (140, 86, 75),
           (227, 119, 194), (23, 190, 207), (188, 189, 34), (0, 90, 160)]


def overlay(g, gray, box=None, scale=2):
    """Picture of a graph (scan px box, default the region): scan grey dimmed, filled copper light, pours darker,
    edges by chain (palette), pads (green: branches, orange: on copper without branches, red: no copper; ring =
    capture radius), junctions (blue: through-joined, black: no pair), pruned spurs red, contested places magenta."""
    ox, oy = g["origin"]
    H, W = g["shape"]
    if box is None:
        box = (int(ox), int(oy), int(ox) + W, int(oy) + H)
    x0, y0, x1, y1 = box
    sl = (slice(int(y0 - oy), int(y1 - oy)), slice(int(x0 - ox), int(x1 - ox)))
    v = cv2.cvtColor(gray[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR).astype(float) * 0.55 + 115
    f = g["filled"][sl]
    v[f] = v[f] * 0.45 + np.array([150, 200, 245]) * 0.55
    pm = g["pour"][sl]
    v[pm] = v[pm] * 0.5 + np.array([90, 150, 220]) * 0.5
    v = cv2.resize(v.astype(np.uint8), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)

    def tp(q):
        return (int(round((q[0] - x0 + 0.5) * scale - 0.5)), int(round((q[1] - y0 + 0.5) * scale - 0.5)))

    def visible(pts):
        pts = np.asarray(pts)
        return ((pts[:, 0] >= x0 - 5) & (pts[:, 0] <= x1 + 5) & (pts[:, 1] >= y0 - 5) & (pts[:, 1] <= y1 + 5)).any()
    lw = max(1, scale // 2)
    for e in g["edges"]:
        p = np.asarray(e["path_px"])
        if not visible(p):
            continue
        col = PALETTE[(e["chain"] or 0) % len(PALETTE)]
        cv2.polylines(v, [np.array([tp(q) for q in p], np.int32)], False, col, lw, cv2.LINE_AA)
    for s in g["spurs"]:
        p = np.asarray(s["path_px"])
        if visible(p):
            cv2.polylines(v, [np.array([tp(q) for q in p], np.int32)], False, (0, 0, 255), lw, cv2.LINE_AA)
    for n in g["nodes"]:
        if n["kind"] == "junction" and n["px"] is not None and visible([n["px"]]):
            cv2.circle(v, tp(n["px"]), max(2, scale), (200, 80, 0) if n.get("through") else (0, 0, 0), -1)
    for p in g["pads"]:
        if not visible([p["px"]]):
            continue
        col = (0, 0, 230) if not p["comp"] else (0, 160, 0) if p["deg"] or p["pour"] else (0, 140, 255)
        cv2.circle(v, tp(p["px"]), max(2, int(round(p["r_cap_px"] * scale))), col, lw, cv2.LINE_AA)
        if str(p["status"]).startswith(("predicted", "wire/ribbon")):
            cv2.circle(v, tp(p["px"]), max(1, scale), col, -1)
    for c in g["contested"]:
        if visible([c["at_px"]]):
            cv2.circle(v, tp(c["at_px"]), int(10 * scale), (255, 0, 255), lw + 1, cv2.LINE_AA)
    return v


def crop_png(g, gray, at, path, half=40, scale=6):
    ox, oy = g["origin"]
    H, W = g["shape"]
    x, y = int(round(at[0])), int(round(at[1]))
    box = (max(x - half, int(ox)), max(y - half, int(oy)), min(x + half, int(ox) + W), min(y + half, int(oy) + H))
    a = cv2.cvtColor(cv2.medianBlur(gray, 3)[box[1]:box[3], box[0]:box[2]], cv2.COLOR_GRAY2BGR)
    a = cv2.resize(a, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    cv2.imwrite(str(path), np.hstack([a, np.full((a.shape[0], 6, 3), 255, np.uint8), overlay(g, gray, box, scale)]))


def _graph_step(joined, origin, pads, review, ink_left, added, params):
    return build(joined, origin=origin, pads=pads, review=review, ink_left=ink_left, added=added, params=params)


def run(name="synth", joins_npz=None, joins_json=None, holes_mm=None, placement=None, wire_pads=None, ribbon=None,
        outline=None, out_dir=None, cache_dir=None, images=True, log=print, curation=None):
    """curation (Task C4-c): the curation file whose "pad_fix" / "holes_drop" the pads take (control orig:
    data/control/curation.json).  None (the default) keeps the old rule: data/curation.json for synth, none else."""
    import json
    import pathlib
    import sys
    from . import mask as sm
    from . import pipeline, register
    from .euro import similarity_matrix
    synth = pathlib.Path(__file__).resolve().parents[1]
    work = synth / "work"
    joins_npz = pathlib.Path(joins_npz or work / "joins.npz")
    joins_json = pathlib.Path(joins_json or work / "joins.json")
    holes_mm = pathlib.Path(holes_mm or work / "holes_mm.json")
    placement = pathlib.Path(placement or synth / "data" / "placement.json")
    wire_pads = pathlib.Path(wire_pads or synth / "data" / "wire_pads_mm.json")
    ribbon = pathlib.Path(ribbon) if ribbon else (synth / "data" / "control" / "pair_mm.json" if name == "synth"
                                                  else None)
    outline = pathlib.Path(outline or synth / "data" / "outline.json")
    out = pathlib.Path(out_dir or work)
    out.mkdir(parents=True, exist_ok=True)

    z = np.load(joins_npz)
    if str(z["frame"]) != "scan_px" or str(z["scan_sha256"]) != geom.SCAN_SHA256:
        raise ValueError(f"{joins_npz}: frame / scan SHA mismatch")
    origin = tuple(int(v) for v in z["origin"])
    J = json.loads(joins_json.read_text())
    if list(J["origin"]) != list(origin):
        raise ValueError("joins.json and joins.npz origins differ")
    review = [{"id": q["id"], "pieces": q.get("pieces"), "at": q["at"]} for q in J["review"] if not q.get("resolved")]
    reg = sm.outline_region(outline, name=name)
    warp = register.load_warp()
    A, t = similarity_matrix(warp)
    Ai = np.linalg.inv(A)
    mm_to_px = lambda q: (np.asarray(q, float).reshape(-1, 2) - t) @ Ai.T          # noqa: E731
    if curation is None:
        cur_p = synth / "data" / "curation.json"
        cur_d = json.loads(cur_p.read_text()) if name == "synth" and cur_p.exists() else {}
    else:
        cur_p = pathlib.Path(curation)
        cur_d = json.loads(cur_p.read_text())
    pad_fix = cur_d.get("pad_fix", [])
    holes, pins, wires, info = load_pads(holes_mm, placement, wire_pads, ribbon, reg["polygon"], mm_to_px,
                                         pad_fix=pad_fix, holes_drop=cur_d.get("holes_drop", []))
    hd_applied = info.pop("_holes_drop", [])
    log and log(f"graph: holes_drop {len(hd_applied)} ({', '.join(f['hole'] for f in hd_applied)})")
    pads = merge_pads(holes, pins, wires)
    skipped = info.pop("_skipped_alternative_pins", [])
    pad_fix_applied = info.pop("_pad_fix", [])
    log and log(f"graph: pad_fix {len(pad_fix_applied)} (moved "
                f"{sum('to' in f for f in pad_fix_applied)}, kept {sum(bool(f.get('keep')) for f in pad_fix_applied)}, "
                f"dropped {sum(bool(f.get('drop')) for f in pad_fix_applied)})")
    log and log(f"graph: pads {len(pads)} (holes {len(holes)}, wire pads {len(wires)}, pins {len(pins)}, "
                f"alternative pads of universal footprints skipped {len(skipped)})")
    for p in pads:
        for w in p["wires"]:
            if w in info:
                p.setdefault("wire_info", {})[w] = info[w]
    g = pipeline.step(f"graph-{name}", {"joined": z["joined"], "origin": origin, "pads": pads, "review": review,
                                        "ink_left": z["rejected_left"], "added": z["added"], "params": PARAMS},
                      _graph_step, cache_dir=cache_dir, log=log, code_deps=(sys.modules[__name__], pours, geom))

    # ---- roland_mm document
    mmv = lambda q: np.round(warp.apply(np.asarray(q, float).reshape(-1, 2)), 4)    # noqa: E731
    s_mm = float(np.sqrt(abs(np.linalg.det(A))))                                    # mm per px
    r4 = lambda v: round(float(v), 4)                                               # noqa: E731
    inputs = {k: {"path": _rel(p), "sha256": _sha(p)} for k, p in
              (("joins_npz", joins_npz), ("joins_json", joins_json), ("holes_mm", holes_mm), ("placement", placement),
               ("wire_pads", wire_pads), ("outline", outline), ("warp", register.WARP_JSON),
               ("params", synth / "data" / "params.json"), ("graph_code", pathlib.Path(__file__)))}
    if ribbon:
        inputs["ribbon"] = {"path": _rel(ribbon), "sha256": _sha(ribbon)}
    inputs["scan"] = {"path": _rel(geom.SCAN), "sha256": geom.SCAN_SHA256}
    pads_doc = []
    for p in g["pads"]:
        d = {k: p[k] for k in ("id", "status", "hole", "wires", "pins", "pin_status", "wire_status", "comp",
                               "comp_by", "pour", "node", "deg", "inside")}
        d.update(xy=mmv(p["px"])[0].tolist(), px=[r4(v) for v in p["px"]], tol_mm=r4(p["tol_px"] * s_mm),
                 r_pad_mm=r4(p["r_pad_px"] * s_mm), r_cap_mm=r4(p["r_cap_px"] * s_mm),
                 gap_mm=None if p["gap_px"] is None else r4(p["gap_px"] * s_mm))
        if p.get("wire_info"):
            d["wire_info"] = p["wire_info"]
        pads_doc.append(d)
    nodes_doc = [dict(n, xy=None if n["px"] is None else mmv(n["px"])[0].tolist(), r_mm=r4(n["r_px"] * s_mm))
                 for n in g["nodes"]]
    edges_doc = []
    for e in g["edges"]:
        p = _simplify(np.asarray(e["path_px"]))
        d = {k: e[k] for k in e if k != "path_px"}
        d.update(pts=mmv(p).tolist(), px=np.round(p, 2).tolist(), len_mm=r4(e["len_px"] * s_mm),
                 width_mm=r4(e["width_px"] * s_mm))
        edges_doc.append(d)
    chains_doc = []
    for c in g["chains"]:
        d = {k: c[k] for k in ("id", "role", "edges", "nodes", "closed", "ends", "comp", "contested")}
        d.update(width_px=round(c["width_px"], 3), width_mm=r4(c["width_px"] * s_mm),
                 len_mm=r4(sum(g["edges"][i]["len_px"] for i, _ in c["edges"]) * s_mm))
        chains_doc.append(d)
    nets_doc = [dict(n, area_mm2=r4(n["area_px"] * s_mm ** 2),
                     bbox=None if n["bbox_px"] is None else mmv(np.reshape(n["bbox_px"], (2, 2))).ravel().tolist())
                for n in g["nets"]]
    pours_doc = [dict(q, area_mm2=r4(q["area_px"] * s_mm ** 2)) for q in g["pours"]]
    cont_doc = [dict(c, xy=mmv(c["at_px"])[0].tolist()) for c in g["contested"]]
    spurs_doc = [dict(s, tip=mmv(s["tip_px"])[0].tolist(), junction=mmv(s["junction_px"])[0].tolist(),
                      len_mm=r4(s["len_px"] * s_mm), threshold_mm=r4(s["threshold_px"] * s_mm),
                      nearest_pad_dist_mm=None if s["nearest_pad_dist_px"] is None
                      else r4(s["nearest_pad_dist_px"] * s_mm)) for s in g["spurs"]]
    head = {"frame": "roland_mm", "frame_px": "scan_px (px, *_px fields; sc.register warp -> roland_mm)",
            "task": "9a", "region": name, "origin_px": list(origin), "shape_px": g["shape"], "inputs": inputs,
            "params": PARAMS}
    doc = dict(head, stats=dict(g["stats"], skipped_alternative_pins=skipped), pads=pads_doc, nodes=nodes_doc,
               edges=edges_doc, chains=chains_doc,
               nets=nets_doc, pours=pours_doc, contested=cont_doc,
               spurs={"file": _rel(out / ("spurs.json" if name == "synth" else f"spurs-{name}.json")),
                      "count": len(spurs_doc), "to_pad": g["stats"]["spurs_pruned_to_pad"]},
               notes={"edges": "pts = the skeleton path in roland_mm (Douglas-Peucker 0.3 px), px = the same in scan "
                               "px; full pixel paths in graph.npz (edge_ptr, edge_px)",
                      "ends": "chain ends: pad (protected node), junction (on_chain = chains passing through), tip "
                              "(free end), pour (runs on into a pour), ring/dot",
                      "nets": "early nets = 8-connected components of the hole-filled joined copper (Task 8 "
                              "joined); final nets are Task 11; J jumpers (jlayer) are not copper here",
                      "contested": "Task 8 review places left open: comps = the copper groups the piece would join; "
                                   "edges / nodes / chains within graph_contest_mm carry the review id",
                      "pads": "status: hole/<src> (Roland drill dot), wire/<coordinate status>, predicted/<pin kind>"
                              " (5b, no Roland hole); pins / wires = what sits on the pad; comp_by centre | nearest "
                              "(centre not copper: hidden pad) | null (no copper within r_cap)"})
    stem = "graph" if name == "synth" else f"graph-{name}"
    (out / f"{stem}.json").write_text(json.dumps(doc, indent=0, ensure_ascii=False))
    (out / ("spurs.json" if name == "synth" else f"spurs-{name}.json")).write_text(
        json.dumps(dict(head, count=len(spurs_doc), to_pad=g["stats"]["spurs_pruned_to_pad"], spurs=spurs_doc),
                   indent=0, ensure_ascii=False))
    ptr = np.cumsum([0] + [len(e["path_px"]) for e in g["edges"]])
    np.savez_compressed(out / f"{stem}.npz", frame="scan_px", origin=np.array(origin), scan_sha256=geom.SCAN_SHA256,
                        skeleton=g["skeleton"], filled=g["filled"], pour=g["pour"], comp=g["comp"].astype(np.int32),
                        edge_ptr=ptr, edge_px=np.concatenate([np.asarray(e["path_px"]) for e in g["edges"]])
                        if g["edges"] else np.zeros((0, 2)))
    if images:
        gray = geom.load_scan()
        cv2.imwrite(str(out / f"{stem}-overview.png"), overlay(g, gray, scale=2))
        frag = out / f"{stem}-frag"
        frag.mkdir(exist_ok=True)
        for f_ in frag.glob("*.png"):
            f_.unlink()
        for nm, at, half, sc_ in fragments(g):
            crop_png(g, gray, at, frag / f"{nm}.png", half=half, scale=sc_)
    return g, doc


def fragments(g, n_each=4):
    """Places to look at: the VCO window, ribbon groups (pads whose wire info names a group), the IC13 rows, and
    evenly spread samples of pruned spurs near a pad, contested places, pad stubs and junctions left without a pair
    whose most nearly opposite branches are within 10 deg of the rule."""
    out = []
    ox, oy = g["origin"]
    H, W = g["shape"]
    inb = lambda q: ox <= q[0] < ox + W and oy <= q[1] < oy + H                  # noqa: E731
    for nm, at, half, sc_ in (("vco", (2900, 2385), 230, 3), ("ic13", (2770, 2400), 60, 5)):
        if inb(at):
            out.append((nm, at, half, sc_))
    groups = defaultdict(list)
    for p in g["pads"]:
        for w in (p.get("wire_info") or {}).values():
            if str(w.get("group", "")).startswith("control_"):
                groups[w["group"]].append(p["px"])
    for gr, pts in sorted(groups.items()):
        P_ = np.asarray(pts)
        half = int((P_[:, 0].max() - P_[:, 0].min()) / 2 + 40)
        out.append((f"ribbon-{gr}", P_.mean(axis=0) + (0, 30), half, 4 if half < 150 else 3))

    def spread(items, k):
        return [items[int(i)] for i in np.linspace(0, len(items) - 1, k).round()] if len(items) > k else items
    for s in spread(sorted([s for s in g["spurs"] if s["near_pad"]], key=lambda s: s["nearest_pad_dist_px"]), 6):
        out.append((s["id"], s["tip_px"], 22, 7))
    for c in spread(g["contested"], n_each):
        out.append((c["id"], c["at_px"], 30, 6))
    for e in spread([e for e in g["edges"] if e["pad_stub"]], n_each):
        out.append((f"pad-stub-{e['id']}", e["path_px"][0], 22, 7))
    nj = [n for n in g["nodes"] if n["kind"] == "junction" and not n.get("through") and n.get("widest_pair")
          and n["widest_pair"]["angle"] >= g["params"]["graph_through_deg"] - 10]
    for n in spread(nj, n_each):
        out.append((f"junction-{n['id']}", n["px"], 22, 7))
    return out


def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Task 9a: copper topology of a board region of page 8")
    ap.add_argument("--name", default="synth")
    for k in ("joins-npz", "joins-json", "holes-mm", "placement", "wire-pads", "ribbon", "outline", "out"):
        ap.add_argument(f"--{k}")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--curation", default=None, help="curation whose pad_fix / holes_drop the pads take (Task C4-c; "
                                                     "default: data/curation.json for synth, none else)")
    a = ap.parse_args(argv)
    g, doc = run(a.name, a.joins_npz, a.joins_json, a.holes_mm, a.placement, a.wire_pads, a.ribbon, a.outline, a.out,
                 images=not a.no_images, curation=a.curation)
    print(json.dumps(doc["stats"], ensure_ascii=False))


if __name__ == "__main__":
    main()
