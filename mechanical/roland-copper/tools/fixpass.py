"""Task 12c (.venv): the board-wide last window ("fix") of pilot12b's sequential build.  Kept apart from
pilot12b.py so that it can be changed and re-run without invalidating the snapshots of the windows before it.

fix_pass: (1) far pairs of every net, re-use of net-less original lanes first, then the router for pad-to-pad
pairs; (2) the pairs KiCad itself still reports unconnected after the previous build (UNCONNECTED), joined by
re-use of one lane or of a chain of lanes split by silk legends (try_reuse_chain), else the router.
"""
import json
import math
import pathlib
import re

from pilot12b import *  # noqa: F401,F403
from pilot12b import (BOARD_POLY, PieceIndex, REUSE_TOL, UNCONNECTED, _anchors, _ends_dir, _facing, _union_of,
                      comp_geom, commit_route, connect_net, fl, route_len, route_pair)
import pilot12b
from shapely.geometry import Point
from shapely.ops import unary_union


def try_reuse_chain(cx, net, ia, ib, tol=4.0, depth=4, end_tol=5.0):
    """Task 12c (fix window): a lane split by silk legends into several net-less unions (J11-Pin_5: union 38 then
    the 269 mm union 4) continues a component only as a chain.  Pieces are joined when a free end of one faces a free
    end of the next within tol (the silk-gap test, both directions within 60 degrees); the chain must start facing
    an anchor of `ia` and end facing an anchor of `ib` (an anchor's own direction may be off by up to 72 degrees
    within 2.5 mm).  The short gaps (comp -> first, piece -> piece, last -> comp) must all route; then every piece
    takes the net.  -> True if done."""
    ed = cx.ed
    tol = REUSE_TOL if tol is None else tol
    aa, ab = _anchors(cx, ia), _anchors(cx, ib)
    if not aa or not ab or getattr(cx, "pieces", None) is None:
        return False
    pieces = [P for P in cx.pieces.pieces if all(u in ed.items and not ed.items[u].net for u in P["uuids"])]
    ends = [[x for u in P["uuids"] for x in _ends_dir(ed, ed.items[u])] for P in pieces]

    def faces_anchor(es, an):
        best = None
        for f, df in es:
            for a, da in an:
                d = math.dist(f, a)
                ok = _facing(f, df, a, da, end_tol) or (d <= 2.5 and _facing(f, df, a, None, end_tol) and
                                                    (da is None or d < 1e-6 or
                                                     -(da[0] * (a[0] - f[0]) + da[1] * (a[1] - f[1])) / d >= 0.3))
                if ok and (best is None or d < best[0]):
                    best = (d, f, a)
        return best
    start = {k: faces_anchor(ends[k], aa) for k in range(len(pieces))}
    goal = {k: faces_anchor(ends[k], ab) for k in range(len(pieces))}
    start = {k: v for k, v in start.items() if v}
    goal = {k: v for k, v in goal.items() if v}
    if not start or not goal:
        return False
    from shapely import STRtree
    tree = STRtree([P["geom"] for P in pieces])

    def nxt(k):
        out = []
        for j in tree.query(pieces[k]["geom"].buffer(tol + 0.5)):
            j = int(j)
            if j == k:
                continue
            for f, df in ends[k]:
                for e, de in ends[j]:
                    if _facing(f, df, e, de, tol):
                        out.append(j)
        return sorted(set(out))
    best = None
    frontier = [[k] for k in sorted(start)]
    for _ in range(depth):
        new = []
        for path in frontier:
            if path[-1] in goal and (len(path) > 1 or True):
                L = sum(pieces[k]["len"] for k in path)
                if best is None or L > best[0]:
                    best = (L, path)
            for j in nxt(path[-1]):
                if j not in path:
                    new.append(path + [j])
        frontier = new
        if best:
            break
    if best is None:
        return False
    path = best[1]
    saved = {u: ed.items[u].net for k in path for u in pieces[k]["uuids"]}
    for u in saved:
        ed.items[u].net = net
    ed._tree = None
    try:
        parts = [ia] + [{"gs": comp_geom(ed, pieces[k]["uuids"])} for k in path] + [ib]
        for x in parts[1:-1]:
            x["g"] = unary_union([g for _, g in x["gs"]])
        sols = []
        for x, y in zip(parts, parts[1:]):
            if x["g"].distance(y["g"]) < 1e-6:
                sols.append(None)
                continue
            r = route_pair(cx, net, x["gs"], y["gs"], [0.6, 0.5, 0.4, 0.3], dry=True)
            if r is None:
                return False
            sols.append(r)
    finally:
        for u, n0 in saved.items():
            ed.items[u].net = n0
        ed._tree = None
    oid = f"CHAIN-{net}-{start[path[0]][1][0]:.1f},{start[path[0]][1][1]:.1f}"
    with ed.op(oid, "netless_multinet", start[path[0]][1]):
        for u in saved:
            ed.renet(u, net)
    for k, r in enumerate(sols):
        if r is not None:
            commit_route(cx, net, r, f"{oid}-link{k}", "netless_multinet")
    cx.log["reuse"].append({"op": oid, "net": net, "chain": [sorted({_union_of(cx, u) for u in pieces[k]["uuids"]} - {None})
                                                            for k in path],
                            "length_mm": round(best[0], 2), "parts": len(path),
                            "added_mm": round(sum(route_len(r) for r in sols if r), 2)})
    return True


def kicad_pairs(drc_json):
    """KiCad DRC json -> [{net, items: [{uuid, pos}]}] of its unconnected items (the input of the fix window)."""
    d = json.loads(pathlib.Path(drc_json).read_text())
    out = []
    for v in d.get("unconnected_items", []):
        m = re.search(r"\[(.*?)\]", v["items"][0]["description"])
        out.append({"net": m.group(1) if m else "", "items": [{"uuid": i.get("uuid"), "pos": [i["pos"]["x"], i["pos"]["y"]]}
                                                               for i in v["items"]]})
    return out


def _comp_of(cx, comps, uuid, pos):
    """The component (index) holding the KiCad item: by uuid (a zone island by nearness to pos), else the nearest."""
    ed = cx.ed
    pt = Point(pos)
    best = None
    for k, c in enumerate(comps):
        if uuid in c or any(x.split("#")[0] == uuid for x in c):
            g = unary_union([x for _, x in comp_geom(ed, c)] or [Point()])
            d = g.distance(pt)
            if best is None or d < best[0]:
                best = (d, k)
    if best is not None:
        return best[1]
    ds = [(unary_union([x for _, x in comp_geom(ed, c)] or [Point()]).distance(pt), k) for k, c in enumerate(comps)]
    return min(ds)[1] if ds else None


def fix_pass(cx):
    """The board-wide window (Task 12c): (1) far pairs of every net, re-use of net-less original lanes first (one
    lane may cross several windows: J11-Pin_1/2/5, R190-Pad2), then the router for pad-to-pad pairs; (2) the pairs
    KiCad itself still reports unconnected after the previous build (zone fills KiCad draws differently from the
    model, island removal), joined by re-use, else the router with every look.  Each link is logged."""
    ed = cx.ed
    ed.frozen = set()                                   # the board-wide window may edit any window's copper; its
                                                        # edits of earlier copper stay in their entries (seam rule)
    cx.pieces = PieceIndex(ed, BOARD_POLY.buffer(3.0), lambda u: _union_of(cx, u))
    nets = sorted({it.net for it in ed.items.values() if it.net} | {p.net for p in cx.pads if p.net})
    keep, pilot12b.REUSE_MAX_D = pilot12b.REUSE_MAX_D, 600.0   # a lane may run the length of the board
    try:
        for net in nets:
            if not net.startswith("/SWB_"):
                connect_net(cx, net, region=BOARD_POLY, far=True)
    finally:
        pilot12b.REUSE_MAX_D = keep
    pairs = json.loads(UNCONNECTED.read_text()) if UNCONNECTED.exists() else []
    widths = [0.6, 0.5, 0.4, 0.3]
    for pr in pairs:
        net = pr["net"]
        comps = [c for c in fl.components(ed, net)]
        if len(comps) < 2:
            continue
        ka = _comp_of(cx, comps, pr["items"][0]["uuid"], pr["items"][0]["pos"])
        kb = _comp_of(cx, comps, pr["items"][1]["uuid"], pr["items"][1]["pos"])
        if ka is None or kb is None or ka == kb:
            pt = [Point(i["pos"]) for i in pr["items"]]
            if ka is not None and ka == kb and pt[0].distance(pt[1]) > 0.01:
                # the model has them on one component (zone fill): join the two KiCad items themselves
                ga = [(ly, g) for ly in fl.LAYERS for g in [pt[0].buffer(0.3)]]
                gb = [(ly, g) for ly in fl.LAYERS for g in [pt[1].buffer(0.3)]]
                if route_pair(cx, net, ga, gb, widths, oid=f"UNC-{net}-{pt[0].x:.1f},{pt[0].y:.1f}", reason="conflict"):
                    cx.log["kicad_pairs"].append({"net": net, "how": "items", "at": [round(pt[0].x, 2), round(pt[0].y, 2)]})
            continue
        ia, ib = ({"c": comps[k], "gs": comp_geom(ed, comps[k])} for k in (ka, kb))
        ia["g"], ib["g"] = (unary_union([x for _, x in i["gs"]]) for i in (ia, ib))
        if try_reuse(cx, net, ia, ib) or try_reuse_chain(cx, net, ia, ib):
            cx.log["kicad_pairs"].append({"net": net, "how": "reuse"})
            continue
        from shapely.ops import nearest_points
        pa, pb = nearest_points(ia["g"], ib["g"])
        far = pa.distance(pb) > 30.0
        if pa.distance(pb) > pilot12b.FAR_MAX_D:
            # no router link longer than FAR_MAX_D: such a pair needs a Roland lane (re-use failed) - listed
            cx.log["kicad_pairs"].append({"net": net, "how": "too far for a new link",
                                          "a": [round(pa.x, 2), round(pa.y, 2)], "b": [round(pb.x, 2), round(pb.y, 2)]})
            continue
        n = len(cx.log["links"])
        got = route_pair(cx, net, ia["gs"], ib["gs"], [0.5, 0.4] if far else widths, far=far,
                         oid=f"UNC-{net}-{pa.x:.1f},{pa.y:.1f}", reason="conflict")
        if got and far:
            cx.log["far_links"].append(cx.log["links"][n])
        cx.log["kicad_pairs"].append({"net": net, "how": "link" if got else "failed",
                                      "a": [round(pa.x, 2), round(pa.y, 2)], "b": [round(pb.x, 2), round(pb.y, 2)]})
    return cx
