"""Task 8: copper mask of the drawing -> track centre-lines with widths and zone polygons, in board mm.

Method
------
components   8-connected components of the copper mask (cv2 labels); the label is the component
             id carried by every track and zone, so Task 9 can report conflicts per source piece.
hole filling enclosed background regions smaller than HOLE_FILL_MM2 (drill holes, halftone
             pinholes) that border one component only are filled before skeletonising: a pad
             becomes a solid disc whose skeleton ends at its centre instead of a ring around the
             hole.  Zones are traced on the unfilled mask, so their holes are kept.
local width  2 * DT - WIDTH_BIAS_PX, DT = L2 distance transform of the filled mask, read at
             skeleton pixels.  2 * DT over-reads the pixel count across a track by 0.5 px on
             average (odd widths +1, even +0); the pixel count is itself within 0.25 px of the
             grey half-level width of real tracks.  px -> mm through the warp's local linear map
             J (central differences of warp.apply): a width across a polyline whose px tangent
             is t scales by |det J| / |J t|.
classify     per component, 95th percentile of the local width over its skeleton pixels
             (scale sqrt|det J| at the component centre): <= ZONE_P95_MM -> tracks, otherwise
             the whole component is one zone (a pour together with the tracks joined to it).
             Measured on the hole-filled mask: an isolated ~4 mm round pad reads as a 3.7 mm disc
             and becomes a zone (with its hole) instead of a 1.6 mm ring track.
graph        skimage skeletonize -> pixel graph on 8-neighbours, where a diagonal link is
             dropped when an orthogonal two-step path joins the same two pixels (so a thin
             corner is not a junction).  Nodes: tips (1 neighbour), dots (0) and junction
             clusters (>= 3 neighbours; touching junction pixels are one node at their centroid).
             One polyline per node-to-node path; rings without nodes are traced from any pixel.
spurs        a terminal branch (tip to junction) of length <= SPUR_K * r + SPUR_PX, r = DT at
             the junction, is removed and the graph rebuilt, until none is left.  It is rim
             noise (r + 1-3 px) or a corner fork at a square end (~1.41 r); a real branch to a
             pad is at least r + pad radius (>= 10 px) long.  At each junction the longest branch
             is always kept, so a short blob keeps one centre-line.
polylines    mapped through the warp; a node's point is computed once and written into every
             polyline that meets there (exactly equal coordinates); Douglas-Peucker DP_MM, then
             each segment longer than STEP_MM is split into equal parts <= STEP_MM.
width        median local width over a piece's pixels, leaving out the pixels within the end
             discs (r = DT at the junction or tip), where the junction or a filled pad inflates
             the DT or a square end shrinks it (all pixels if fewer than 3 remain); rounded to
             WIDTH_ROUND_MM, at least WIDTH_MIN_MM.  A piece is a whole node-to-node polyline
             unless its width steps:
cuts         the width profile (running median SMOOTH_MM) is cut where it steps by >= SPLIT_DW_MM
             into pieces >= SPLIT_MIN_MM long (bottom-up merge of CHUNK_MM chunks); the cut point
             is shared exactly by both pieces.  A track must not stick out of the copper (it would
             eat the clearance to the neighbours), so where a round cap of width w would not fit
             (DT < w/2 + bias/2 - TIP_TOL_PX):
             - a cut moves toward the wider piece until its cap fits (the narrower piece covers
               the transition);
             - a tip end is pulled back until the cap fits;
             - a junction at the narrow edge of a wide piece gets a connector piece, from the
               junction to the first pixel where the wide cap fits, of the width that fits there.
zones        cv2.findContours(RETR_CCOMP) on the unfilled component; the outer ring and each hole
             ring (through boundary pixel centres) are mapped point by point and made valid one by
             one; zone = outer minus the union of the holes (one polygon with all the holes, made
             valid, refilled holes whose rings overlap), grown by half a pixel to the pixel-edge
             outline, closed by ZONE_CLOSE_PX (pieces linked only by a 1 px neck or a diagonal
             pixel pair stay one zone), pieces < ZONE_MIN_MM2 and holes < ZONE_HOLE_MIN_MM2
             (halftone pinholes) dropped, shapely simplify DP_MM, make_valid.  Several polygons
             give several zones with the same component id.
"""
import json
import pathlib
import time
from collections import defaultdict, namedtuple

import cv2
import numpy as np
import shapely
from scipy.ndimage import median_filter
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from shapely.geometry import Polygon
from skimage.morphology import skeletonize

from .geom import K

Track = namedtuple("Track", "pts width component", defaults=(None,))
Zone = namedtuple("Zone", "polygon holes component", defaults=((), None))
Copper = namedtuple("Copper", "tracks zones")

ZONE_P95_MM = 3.0          # brief
DP_MM = 0.05               # brief
STEP_MM = 0.25             # brief
WIDTH_ROUND_MM = 0.1       # brief
WIDTH_MIN_MM = 0.3         # controller note
WIDTH_BIAS_PX = 0.5        # 2*DT - pixel count, mean over odd / even widths
HOLE_FILL_MM2 = 1.0        # drill holes are 0.1-0.64 mm2 (r 0.17-0.45 mm)
ZONE_HOLE_MIN_MM2 = 0.05   # smaller holes in a pour are halftone pinholes (1-15 px)
ZONE_CLOSE_PX = 1.0        # closing of zone outlines (px) that rejoins pieces split at 1 px necks
ZONE_MIN_MM2 = 0.5         # zone pieces below rc.segment's MIN_AREA_MM2 are dropped
SPUR_K, SPUR_PX = 1.5, 3.0
SPLIT_DW_MM = 0.3         # a polyline is cut where its width steps by >= this ...
SPLIT_MIN_MM = 1.0        # ... into pieces >= this long
SMOOTH_MM = 0.3           # running median of the width profile before cutting
CHUNK_MM = 0.25           # initial pieces of the bottom-up merge
TIP_TOL_PX = 1.0          # a tip end is pulled back until DT >= w/2 - this
JAC_H_PX = 5.0
PRUNE_ITERS = 20

_NB = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
_TIP, _JUNCTION, _DOT, _RING = 0, 1, 2, 3


def jacobians(warp, px):
    """Local linear map of the warp at px points (M,2): (M,2,2), column c = d(mm)/d(px_c)."""
    p = np.atleast_2d(np.asarray(px, float))
    h = JAC_H_PX
    ex, ey = np.array([h, 0.0]), np.array([0.0, h])
    f = warp.apply(np.concatenate([p + ex, p - ex, p + ey, p - ey])).reshape(4, len(p), 2)
    return np.stack([(f[0] - f[1]) / (2 * h), (f[2] - f[3]) / (2 * h)], axis=2)


def _fill_small_holes(cu, lab):
    """Label map with small enclosed background regions bordered by one component given that
    component's label."""
    nb, lb, sb, _ = cv2.connectedComponentsWithStats((~cu).astype(np.uint8), connectivity=4)
    small = sb[:, 4] * K * K < HOLE_FILL_MM2
    small[0] = False                                     # label 0 of the background map = copper
    small[np.unique(np.concatenate([lb[0], lb[-1], lb[:, 0], lb[:, -1]]))] = False
    ys, xs = np.nonzero(small[lb])
    out = lab.copy()
    if not len(ys):
        return out
    H, W = cu.shape
    reg, own = [], []
    for dy, dx in _NB:
        n = lab[np.clip(ys + dy, 0, H - 1), np.clip(xs + dx, 0, W - 1)]
        ok = n > 0
        reg.append(lb[ys[ok], xs[ok]])
        own.append(n[ok])
    pairs = np.unique(np.c_[np.concatenate(reg), np.concatenate(own)], axis=0)
    r, cnt = np.unique(pairs[:, 0], return_counts=True)
    owner = np.zeros(nb, out.dtype)
    one = np.isin(pairs[:, 0], r[cnt == 1])
    owner[pairs[one, 0]] = pairs[one, 1]
    o = owner[lb[ys, xs]]
    out[ys[o > 0], xs[o > 0]] = o[o > 0]
    return out


def _graph(sk):
    """sk: bool, border rows / columns False.  Pixel graph -> (ys, xs, indptr, nbr)."""
    ys, xs = np.nonzero(sk)
    n = len(ys)
    idx = np.full(sk.shape, -1, np.int32)
    idx[ys, xs] = np.arange(n, dtype=np.int32)
    src, dst = [], []
    for dy, dx in _NB:
        j = idx[ys + dy, xs + dx]
        ok = j >= 0
        if dy and dx:
            ok &= ~(sk[ys + dy, xs] | sk[ys, xs + dx])
        src.append(np.nonzero(ok)[0])
        dst.append(j[ok])
    src, dst = np.concatenate(src), np.concatenate(dst)
    o = np.argsort(src, kind="stable")
    return ys, xs, np.searchsorted(src[o], np.arange(n + 1)), dst[o]


def _trace(ys, xs, indptr, nbr):
    """Nodes and node-to-node pixel paths of a pixel graph.
    Returns node_px (N,2) float x,y; node_kind (N,); node_of (pixels,) -1 for path pixels;
    edges [(a, b, [pixel indices from a to b])]."""
    n = len(ys)
    deg = np.diff(indptr)
    node_of = np.full(n, -1, np.int64)
    jun = np.nonzero(deg >= 3)[0]
    pos = np.full(n, -1, np.int64)
    pos[jun] = np.arange(len(jun))
    srcs = np.repeat(np.arange(n), deg)
    m = (deg[srcs] >= 3) & (deg[nbr] >= 3)
    A = coo_matrix((np.ones(m.sum()), (pos[srcs[m]], pos[nbr[m]])), shape=(len(jun), len(jun)))
    nc, cl = connected_components(A, directed=False) if len(jun) else (0, np.zeros(0, int))
    node_of[jun] = cl
    single = np.nonzero(deg <= 1)[0]
    node_of[single] = nc + np.arange(len(single))
    kind = np.r_[np.full(nc, _JUNCTION), np.where(deg[single] == 1, _TIP, _DOT)].tolist()
    isn = node_of >= 0
    cnt = np.bincount(node_of[isn], minlength=len(kind)).astype(float)
    node_px = np.c_[np.bincount(node_of[isn], xs[isn], len(kind)) / np.maximum(cnt, 1),
                    np.bincount(node_of[isn], ys[isn], len(kind)) / np.maximum(cnt, 1)]
    nb_l, ip, nd = nbr.tolist(), indptr.tolist(), node_of.tolist()
    visited = bytearray(n)
    edges, direct = [], set()
    for p in np.nonzero(isn & (deg > 0))[0].tolist():
        a = nd[p]
        for k in range(ip[p], ip[p + 1]):
            q = nb_l[k]
            if nd[q] >= 0:
                if nd[q] != a and (min(p, q), max(p, q)) not in direct:
                    direct.add((min(p, q), max(p, q)))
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
            if b < 0 or (b == a and len(path) <= 4):   # 1-2 px detour around a junction cluster
                continue
            edges.append((a, b, path))
    extra = []
    for s in np.nonzero((deg == 2) & ~isn)[0].tolist():   # rings without nodes
        if visited[s]:
            continue
        nid = len(kind) + len(extra)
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


def _node_r(node_of, dt_at, n_nodes):
    r = np.zeros(n_nodes)
    isn = node_of >= 0
    np.maximum.at(r, node_of[isn], dt_at[isn])
    return r


def _path_xy(e, xs, ys, node_px):
    a, b, path = e
    p = np.c_[xs[path], ys[path]].astype(float)
    p[0], p[-1] = node_px[a], node_px[b]
    return p


def _cum(p):
    return np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


def _skeleton_edges(sk, dt, stats):
    """Prune spurs from the skeleton sk (bool, padded) and return the final graph pieces."""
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
            ends = {kind[a], kind[b]}
            if ends != {_TIP, _JUNCTION}:
                continue
            j = a if kind[a] == _JUNCTION else b
            L = _cum(_path_xy(edges[i], xs, ys, node_px))[-1]
            if L <= SPUR_K * r[j] + SPUR_PX:
                cand[j].append((L, i))
        rm = []
        for j, lst in cand.items():
            lst.sort()
            if len(lst) >= deg[j]:          # every branch is short: keep the longest one
                lst = lst[:-1]
            for _, i in lst:
                a, b, path = edges[i]
                rm.extend(p for p in path if node_of[p] != j)
            pruned += len(lst)
        if not rm:
            break
        rm = np.asarray(rm)
        sk[ys[rm], xs[rm]] = False
    stats["spurs_pruned"] = pruned
    return ys, xs, node_px, kind, node_of, edges


def _perp_scale(J, p):
    """mm per px across a polyline p (px, (M,2)) under the linear map J: |det J| / |J t|."""
    det = abs(np.linalg.det(J))
    sub = p[np.unique(np.r_[np.arange(0, len(p), 6), len(p) - 1])]
    d = np.diff(sub, axis=0)
    L = np.hypot(d[:, 0], d[:, 1])
    if not len(L) or L.sum() == 0:
        return float(np.sqrt(det))
    t = d[L > 0] / L[L > 0, None]
    s = det / np.hypot(*(t @ J.T).T)
    return float(np.average(s, weights=L[L > 0]))


def _round_width(w):
    q = WIDTH_ROUND_MM
    return round(max(WIDTH_MIN_MM, round(w / q) * q), 6)


def _resample(p, step=STEP_MM):
    d = np.diff(p, axis=0)
    L = np.hypot(d[:, 0], d[:, 1])
    keep = np.r_[L > 0, True]
    keep[0] = True
    p = p[keep]
    if len(p) < 2:
        return p
    d = np.diff(p, axis=0)
    L = np.hypot(d[:, 0], d[:, 1])
    n = np.maximum(1, np.ceil(L / step - 1e-9).astype(int))
    seg = np.repeat(np.arange(len(L)), n)
    t = (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)) / n[seg]
    return np.r_[p[seg] + d[seg] * t[:, None], p[-1:]]


def _width_cuts(w, c, i0, i1, dw, minlen, chunk):
    """Cut indices of a polyline whose smoothed width profile w (px) steps.  The inner range
    i0..i1 is cut into chunks of `chunk` px; adjacent pieces are merged, closest medians first,
    while their medians differ by < dw, and pieces shorter than minlen are merged into the
    neighbour with the closer median.  Each cut is then moved (within 2 chunks) to where the
    profile crosses the mean of the two medians."""
    if i1 <= i0 or c[i1] - c[i0] < 2 * minlen:
        return []
    starts = np.unique(np.r_[i0, np.searchsorted(c, np.arange(c[i0] + chunk, c[i1] - chunk / 2, chunk))])
    segs = [[s, e] for s, e in zip(starts, np.r_[starts[1:], i1])]
    med = [float(np.median(w[s:e + 1])) for s, e in segs]

    def merge(k):
        segs[k:k + 2] = [[segs[k][0], segs[k + 1][1]]]
        med[k:k + 2] = [float(np.median(w[segs[k][0]:segs[k][1] + 1]))]
    while len(segs) > 1:
        d = np.abs(np.diff(med))
        k = int(np.argmin(d))
        if d[k] < dw:
            merge(k)
            continue
        lens = [c[e] - c[s] for s, e in segs]
        k = int(np.argmin(lens))
        if lens[k] >= minlen:
            break
        if k == 0 or (k < len(segs) - 1 and abs(med[k + 1] - med[k]) < abs(med[k - 1] - med[k])):
            merge(k)
        else:
            merge(k - 1)
    cuts = []
    for k in range(1, len(segs)):
        lo = max(segs[k - 1][0] + 1, segs[k][0] - 2 * int(chunk))
        hi = min(segs[k][1] - 1, segs[k][0] + 2 * int(chunk))
        mid = (med[k - 1] + med[k]) / 2
        j = np.arange(lo, hi + 1)
        cuts.append(int(j[np.argmin(np.abs(w[j] - mid) + 1e-3 * np.abs(j - segs[k][0]))]) if len(j) else segs[k][0])
    return cuts


def _tracks(sk, dt, labf, warp, stats):
    ys, xs, node_px, kind, node_of, edges = _skeleton_edges(sk, dt, stats)
    xs0, ys0 = xs - 1, ys - 1                           # remove the 1 px padding
    node_px = node_px - 1.0
    dt_at = dt[ys, xs]
    r = _node_r(node_of, dt_at, len(kind))
    node_mm = warp.apply(node_px) if len(node_px) else np.zeros((0, 2))
    paths = [_path_xy(e, xs0, ys0, node_px) for e in edges]
    pieces = []                                         # [mm polyline, width, component]
    n_split = n_trim = n_conn = 0
    if paths:
        flat = warp.apply(np.concatenate(paths))
        mm_paths = np.split(flat, np.cumsum([len(p) for p in paths])[:-1])
        Js = jacobians(warp, np.array([p[len(p) // 2] for p in paths]))
        for (a, b, path), p, q, J in zip(edges, paths, mm_paths, Js):
            q[0], q[-1] = node_mm[a], node_mm[b]
            c = _cum(p)
            dtp = dt_at[path]
            w = 2 * dtp - WIDTH_BIAS_PX
            sc = float(np.sqrt(abs(np.linalg.det(J))))
            inner = np.nonzero((c >= r[a]) & (c <= c[-1] - r[b]))[0]
            cuts = []
            if len(inner) >= 3:
                sm = median_filter(w, size=2 * int(round(SMOOTH_MM / sc / 2)) + 1, mode="nearest")
                cuts = _width_cuts(sm, c, inner[0], inner[-1], SPLIT_DW_MM / sc, SPLIT_MIN_MM / sc,
                                   max(2.0, CHUNK_MM / sc))
            n_split += len(cuts)
            comp = int(labf[ys0[path[len(path) // 2]], xs0[path[len(path) // 2]]])
            bounds = [0] + cuts + [len(path) - 1]
            wpx = []
            for s, e in zip(bounds[:-1], bounds[1:]):
                sel = np.arange(s, e + 1)
                keep = sel[(c[sel] >= r[a]) & (c[sel] <= c[-1] - r[b])]
                wpx.append(float(np.median(w[keep] if len(keep) >= 3 else w[sel])))

            def fits(i, wp):                           # a round cap of width wp centred at pixel i is on copper
                return dtp[i] >= wp / 2 + WIDTH_BIAS_PX / 2 - TIP_TOL_PX
            # a cut moves toward the wider piece until that piece's cap fits; the narrower piece
            # covers the transition
            for k in range(1, len(bounds) - 1):
                j, wide = bounds[k], max(wpx[k - 1], wpx[k])
                step = -1 if wpx[k - 1] > wpx[k] else 1
                lo, hi = bounds[k - 1] + 1, bounds[k + 1] - 1      # both pieces keep >= 2 pixels
                while lo <= j + step <= hi and not fits(j, wide):
                    j += step
                bounds[k] = j
            # a junction can sit at the narrow edge of a wide piece: the stretch from the junction
            # to the first pixel where the piece's cap fits becomes a connector of the width
            # whose cap fits at the junction
            for end in (0, -1):
                node, i0 = (a, 0) if end == 0 else (b, len(path) - 1)
                if kind[node] != _JUNCTION or fits(i0, wpx[end]):
                    continue
                w_fit = 2 * (dtp[i0] + TIP_TOL_PX) - WIDTH_BIAS_PX
                other = bounds[1] if end == 0 else bounds[-2]
                rng = range(1, other) if end == 0 else range(len(path) - 2, other, -1)
                j = next((i for i in rng if fits(i, wpx[end])), None)
                if j is None:
                    wpx[end] = min(wpx[end], w_fit)
                elif end == 0:
                    bounds.insert(1, j)
                    wpx.insert(0, min(w_fit, wpx[0]))
                else:
                    bounds.insert(len(bounds) - 1, j)
                    wpx.append(min(w_fit, wpx[-1]))
                n_conn += 1
            for k, (s, e) in enumerate(zip(bounds[:-1], bounds[1:])):
                s0, e0 = s, e
                # a tip end is pulled back until its round cap (radius w/2) fits in the copper
                if s == 0 and kind[a] == _TIP:
                    while s < e - 1 and not fits(s, wpx[k]):
                        s += 1
                if e == len(path) - 1 and kind[b] == _TIP:
                    while e > s + 1 and not fits(e, wpx[k]):
                        e -= 1
                n_trim += (s != s0) + (e != e0)
                pieces.append([q[s:e + 1].copy(), _round_width(wpx[k] * _perp_scale(J, p[s:e + 1])), comp])
        lines = shapely.linestrings(np.concatenate([t[0] for t in pieces]),
                                    indices=np.repeat(np.arange(len(pieces)), [len(t[0]) for t in pieces]))
        for t, g in zip(pieces, shapely.simplify(lines, DP_MM, preserve_topology=False)):
            s = shapely.get_coordinates(g)
            s[0], s[-1] = t[0][0], t[0][-1]
            t[0] = _resample(s)
    # isolated single-pixel skeletons: a round dot, as a zero-length track
    for k in np.nonzero(kind == _DOT)[0]:
        pix = int(np.nonzero(node_of == k)[0][0])
        J = jacobians(warp, node_px[k:k + 1])[0]
        w = (2 * dt_at[pix] - WIDTH_BIAS_PX) * np.sqrt(abs(np.linalg.det(J)))
        pieces.append([np.r_[node_mm[k:k + 1], node_mm[k:k + 1]], _round_width(w), int(labf[ys0[pix], xs0[pix]])])
    stats.update(dots=int((kind == _DOT).sum()), rings=int((kind == _RING).sum()), polylines=len(edges),
                 width_cuts=n_split, tips_pulled_back=n_trim, junction_connectors=n_conn)
    return [Track(t[0].tolist(), t[1], t[2]) for t in pieces]


def _zone(comp_mask, x0, y0, warp, cid):
    m = np.pad(comp_mask.astype(np.uint8), 1)
    cnts, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return []
    hier = hier[0]
    off = np.array([x0 - 1.0, y0 - 1.0])
    half_px = 0.5 * float(np.sqrt(abs(np.linalg.det(jacobians(warp, [[x0 + m.shape[1] / 2, y0 + m.shape[0] / 2]])[0]))))
    out = []
    for i, c in enumerate(cnts):
        if hier[i][3] >= 0 or len(c) < 3:
            continue
        shell = _polygons(shapely.make_valid(Polygon(warp.apply(c.reshape(-1, 2) + off))))
        # each hole is its own polygon and they are subtracted as a union: rings through boundary
        # pixel centres of two holes split by a 1 px copper line overlap, and one polygon with
        # overlapping holes made valid would fill them back in
        holes = [p for h, hc in enumerate(cnts) if hier[h][3] == i and len(hc) >= 3
                 for p in _polygons(shapely.make_valid(Polygon(warp.apply(hc.reshape(-1, 2) + off))))]
        g = shapely.union_all(shell)
        if holes:
            g = g.difference(shapely.union_all(holes))
        # rings run through boundary pixel centres: grow by half a pixel to the pixel-edge outline;
        # the extra grow / shrink (a closing) rejoins pieces whose only link was a 1 px neck or a
        # diagonal pixel pair, which have no area in the ring representation
        g = g.buffer(half_px, join_style="mitre", mitre_limit=2.0)
        eps = 2 * half_px * ZONE_CLOSE_PX                 # round closing: a convex outline is unchanged
        g = g.buffer(eps, quad_segs=4).buffer(-eps, quad_segs=4)
        for p in _polygons(g):
            if p.area < ZONE_MIN_MM2:
                continue
            p = Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area >= ZONE_HOLE_MIN_MM2])
            for q in _polygons(shapely.make_valid(p.simplify(DP_MM, preserve_topology=True))):
                out.append(Zone(np.asarray(q.exterior.coords)[:-1].tolist(),
                                [np.asarray(h.coords)[:-1].tolist() for h in q.interiors], cid))
    return out


def _polygons(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [p for q in getattr(g, "geoms", []) for p in _polygons(q)]


def vectorize(copper, warp, stats=None):
    """copper: bool mask at drawing resolution; warp: object with .apply(px (M,2)) -> mm (M,2).
    Returns Copper(tracks=[Track(pts, width, component)], zones=[Zone(polygon, holes, component)])
    in board mm.  `stats`, if a dict, receives diagnostics (per-component table, timings)."""
    stats = {} if stats is None else stats
    t0 = time.time()
    cu = np.asarray(copper, bool)
    n, lab, st, cen = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
    labf = _fill_small_holes(cu, lab)
    filled = labf > 0
    dt = cv2.distanceTransform(np.pad(filled, 1).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    sk = skeletonize(np.pad(filled, 1))
    stats["t_prep_s"] = time.time() - t0
    # classify
    ys, xs = np.nonzero(sk)
    sl = labf[ys - 1, xs - 1]
    scale = np.sqrt(np.abs(np.linalg.det(jacobians(warp, cen[1:])))) if n > 1 else np.zeros(0)
    o = np.argsort(sl, kind="stable")
    groups = np.split((2 * dt[ys, xs] - WIDTH_BIAS_PX)[o], np.searchsorted(sl[o], np.arange(1, n + 1))[:-1])[1:] \
        if n > 1 else []
    comps = []
    is_track = np.zeros(n, bool)
    for i in range(1, n):
        g = groups[i - 1]
        p95 = float(np.percentile(g, 95) * scale[i - 1]) if len(g) else 0.0
        is_track[i] = p95 <= ZONE_P95_MM
        comps.append({"id": i, "area_mm2": float(st[i, 4] * K * K), "p95_width_mm": p95,
                      "kind": "tracks" if is_track[i] else "zone",
                      "bbox_px": [int(v) for v in st[i, :4]]})
    stats["components"] = comps
    t1 = time.time()
    tracks = _tracks(sk & np.pad(is_track[labf], 1), dt, labf, warp, stats)
    stats["t_tracks_s"] = time.time() - t1
    t2 = time.time()
    zones = []
    for i in np.nonzero(~is_track)[0]:
        if i == 0:
            continue
        x, y, w, h = st[i, :4]
        zones += _zone(lab[y:y + h, x:x + w] == i, x, y, warp, int(i))
    stats["t_zones_s"] = time.time() - t2
    stats["t_total_s"] = time.time() - t0
    return Copper(tracks, zones)


def to_dict(c, ndigits=5):
    def r(pts):
        return [[round(float(x), ndigits), round(float(y), ndigits)] for x, y in pts]
    return {"tracks": [{"pts": r(t.pts), "width": t.width, "component": t.component} for t in c.tracks],
            "zones": [{"polygon": r(z.polygon), "holes": [r(h) for h in z.holes], "component": z.component}
                      for z in c.zones]}


def save(c, path, meta=None):
    d = to_dict(c)
    if meta is not None:
        d["meta"] = meta
    pathlib.Path(path).write_text(json.dumps(d))
