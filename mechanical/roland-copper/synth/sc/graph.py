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
"""
import math
from collections import defaultdict

import cv2
import numpy as np
from skimage.morphology import skeletonize

import sc  # noqa: F401  (puts rc on sys.path)
from rc.vectorize import PRUNE_ITERS, SPUR_K, SPUR_PX, _JUNCTION, _TIP, _graph, _node_r, _path_xy, _trace  # noqa: E402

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
