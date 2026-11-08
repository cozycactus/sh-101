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


DRAWING = None


def drawing_ok(f, a):
    """The 052H398-1 drawing between two lane ends shows one copper piece, a silk line, or a gap at least half
    covered by silk (the silk-gap evidence of rule 1); gaps under 1 mm need no look."""
    global DRAWING
    if math.dist(f, a) <= 1.0:
        return True
    if DRAWING is None:
        import drc_triage as dt
        DRAWING = dt.Drawing()
    g = DRAWING.gap(tuple(f), tuple(a))
    # a chain junction: one piece, a silk line, or a gap at least 40 % under silk (a legend or a jumper mark over a
    # lane: 'J' at 194, 181.5 - 184.9 and the u38 / u4 junction at 218.3 - 221.5 are 45-47 %), or a break under
    # 0.6 mm on the drawing (the scan's own vectorisation break)
    return g["kind"] in ("joined", "silk") or (g["kind"] == "gap" and (g.get("silk_frac", 0) >= 0.4
                                                                       or g.get("gap_mm", 9) <= 0.6))


def try_reuse_chain(cx, net, ia, ib, tol=4.0, depth=5, end_tol=6.0, dry=False):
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
                ok = (_facing(f, df, a, da, end_tol) or (d <= 2.5 and _facing(f, df, a, None, end_tol) and
                                                     (da is None or d < 1e-6 or
                                                      -(da[0] * (a[0] - f[0]) + da[1] * (a[1] - f[1])) / d >= 0.3))) \
                    and drawing_ok(f, a)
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
                    if _facing(f, df, e, de, tol) and drawing_ok(f, e):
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
    if dry:
        return {"path": [sorted({_union_of(cx, u) for u in pieces[k]["uuids"]} - {None}) for k in path],
                "start": start[path[0]], "goal": goal[path[-1]], "len": best[0]}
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
    import time
    global T0
    T0 = time.time()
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
    import time
    print("fix: far pass done", round(time.time() - T0, 1), "s", flush=True)
    r66_rv22(cx)
    r67_plus14v(cx)
    r66_grayhill(cx)
    pairs = json.loads(UNCONNECTED.read_text()) if UNCONNECTED.exists() else []
    widths = [0.6, 0.5, 0.4, 0.3]
    for pr in pairs:
        net = pr["net"]
        print("fix: pair", net, round(time.time() - T0, 1), "s", flush=True)
        comps = [c for c in fl.components(ed, net)]
        if len(comps) < 2:
            continue
        ka = _comp_of(cx, comps, pr["items"][0]["uuid"], pr["items"][0]["pos"])
        kb = _comp_of(cx, comps, pr["items"][1]["uuid"], pr["items"][1]["pos"])
        if ka is None or kb is None or ka == kb:
            pt = [Point(i["pos"]) for i in pr["items"]]
            # (only a short pair: a pair from an earlier DRC that the model now joins by original copper - the +14V
            # lanes after their overrides - must not get a new long link)
            if ka is not None and ka == kb and 0.01 < pt[0].distance(pt[1]) <= 5.0:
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
        # the last width is 0.25 mm: the inner pins of the Grayhill S2 / S3 (S3.10, S2.10) are reached only through
        # the 1.11 mm gaps beside the switch's lugs (0.4 mm each side); the project has no track-width minimum
        got = route_pair(cx, net, ia["gs"], ib["gs"], [0.5, 0.4, 0.3, 0.25] if far else widths + [0.25], far=True,
                         oid=f"UNC-{net}-{pa.x:.1f},{pa.y:.1f}", reason="conflict")
        if got and far:
            cx.log["far_links"].append(cx.log["links"][n])
        if not got:
            got = ripup_pair(cx, net, ia, ib, pa, pb)
            if got:
                cx.log["kicad_pairs"].append({"net": net, "how": "rip-up", "at": [round(pa.x, 2), round(pa.y, 2)]})
        if not got:
            # an island with no pad and no zone that no link reaches (GNDPWR's union 34 between RV14 and RV15,
            # cut off by the slider bands) carries nothing: its net is taken back, so it dangles, net-less
            for i in (ia, ib):
                if not any(u in ed.pads for u in i["c"]):
                    # (a fragment of a zone's model fill in it stays: only its tracks and vias lose the net)
                    items = sorted(u for u in i["c"] if u in ed.items and ed.items[u].kind != "zone")
                    if not items:
                        continue
                    with ed.op(f"FIXDEAD-{net}-{pa.x:.1f},{pa.y:.1f}", "netless_multinet", (pa.x, pa.y)):
                        for u in items:
                            ed.renet(u, "")
                    cx.log["kicad_pairs"].append({"net": net, "how": "island net taken back", "items": len(items)})
                    got = True
                    break
        cx.log["kicad_pairs"].append({"net": net, "how": "link" if got else "failed",
                                      "a": [round(pa.x, 2), round(pa.y, 2)], "b": [round(pb.x, 2), round(pb.y, 2)]})
    return cx


def _ripup_steps(cx, net, ia, ib, pa, pb, victims, vnets, widths=(0.6, 0.5, 0.4, 0.3, 0.25)):
    ed = cx.ed
    with ed.op(f"RIPUP-FIX-{net}-{pa.x:.1f},{pa.y:.1f}", "conflict", (pa.x, pa.y)):
        for op in victims:
            for u in list(ed.ops[op]["add"]):
                if u in ed.items:
                    ed.remove(u)
    got = route_pair(cx, net, ia["gs"], ib["gs"], list(widths), far=True,
                     oid=f"UNC-{net}-{pa.x:.1f},{pa.y:.1f}", reason="conflict")
    for v in vnets:
        connect_net(cx, v, region=BOARD_POLY, far=True)
    return got


def ripup_pair(cx, net, ia, ib, pa, pb, margin=3.0, widths=(0.6, 0.5, 0.4, 0.3, 0.25)):
    """A KiCad pair the router cannot join because links of other nets laid by the windows block it (RV22.1 is
    ringed by J6-Pin_4's link): those links (LINK / UNC entries only - never original copper) in the gap's box
    are taken out, the pair is routed first, then the victims' nets are linked again.  Tried on a copy first;
    kept only when the pair closes and no victim net ends with more components."""
    import copy
    from shapely.geometry import box as _box
    ed = cx.ed
    bb = _box(min(pa.x, pb.x) - margin, min(pa.y, pb.y) - margin, max(pa.x, pb.x) + margin, max(pa.y, pb.y) + margin)
    victims = set()
    for key, g in ed.near(bb, 0.0):
        if key[0] != "item":
            continue
        it = ed.items[key[1]]
        op = ed.creator.get(key[1])
        if it.net and it.net != net and op and op.split("#")[0].startswith(("LINK-", "UNC-")) \
                and key[1] not in ed.base_ids:
            victims.add(op)
    if not victims:
        return False
    victims = sorted(victims)
    vnets = sorted({ed.items[u].net for op in victims for u in ed.ops[op]["add"] if u in ed.items})
    before = {v: len(fl.components(ed, v)) for v in vnets}
    ed._tree = None
    pieces, cx.pieces = cx.pieces, None
    trial = copy.deepcopy(cx)
    cx.pieces = pieces
    trial.pieces = PieceIndex(trial.ed, BOARD_POLY.buffer(3.0), lambda u: _union_of(trial, u))
    ok = _ripup_steps(trial, net, ia, ib, pa, pb, victims, vnets, widths)
    if ok:
        comps = fl.components(trial.ed, net)
        ka = [k for k, c in enumerate(comps) if any(u in c for u in ia["c"])]
        kb = [k for k, c in enumerate(comps) if any(u in c for u in ib["c"])]
        ok = bool(ka) and ka == kb and all(len(fl.components(trial.ed, v)) <= before[v] for v in vnets)
    cx.log["ripup_fix"].append({"net": net, "victims": victims, "kept": bool(ok)})
    if not ok:
        return False
    return bool(_ripup_steps(cx, net, ia, ib, pa, pb, victims, vnets, widths))


R66_P85_BOX = (497.0, 208.5, 499.6, 214.2)


def r66_rv22(cx):
    """Ruling R66 (J6-Pin_6 at RV22.1): the old P85 contact land of union 82 (net-less since its dead end was taken
    back; R38 cuts it from R197.2 anyway, and J6 sits 12 mm east of P85) lies under RV22's pin row, where
    J6-Pin_4 must pass so that RV22.1 can reach its zone.  Its pieces in R66_P85_BOX are removed; the KiCad pair
    J6-Pin_6 is then joined by the trial rip-up (J6-Pin_4 routed again, now under the pin row)."""
    from shapely.geometry import box as _box
    ed = cx.ed
    bb = _box(*R66_P85_BOX)
    gone = [u for u, it in ed.items.items() if it.kind == "segment" and not it.net and _union_of(cx, u) == 82
            and bb.contains(it.shape())]
    if gone:
        with ed.op("R66-RV22-P85-land", "pinout", (498.3, 211.0)):
            for u in sorted(gone):
                ed.remove(u)
    cx.log["r66"].append({"p85_land_removed": len(gone)})


def r67_plus14v(cx, width=0.6, via_cost=25.0, margin=16.0, max_len=90.0):
    """Ruling R67: the +14V group of U17 / R177 / R178 / R183 and that of U18 / C64 / J5.8 have no Roland lane
    between them that the drawing supports (union 35 ends at R190.2).  One new link, at the width the +14V
    copper mostly has (0.6 mm: 33.5 mm of the base's +14V centre line), fewer vias preferred over length
    (via cost 25 instead of 3; up to max_len), fills hard, box + 16 mm."""
    ed = cx.ed
    comps = fl.components(ed, "+14V")
    infos = []
    for c in comps:
        gs = comp_geom(ed, c)
        refs = {ed.pads[u].ref for u in c if u in ed.pads}
        infos.append({"c": c, "gs": gs, "g": unary_union([g for _, g in gs]), "refs": refs})
    a = next((i for i in infos if "U17" in i["refs"]), None)
    b = next((i for i in infos if "U18" in i["refs"]), None)
    if a is None or b is None or a is b:
        return
    orig_mr, orig_at = pilot12b.make_router, pilot12b.attempts

    def mr(*k, **kw):
        r = orig_mr(*k, **kw)
        r.via_cost = via_cost
        return r
    pilot12b.make_router = mr
    res = None
    try:
        # 0.6 mm first; if the board has changed round it, a step narrower or a wider box (still <= max_len)
        for w, m in ((width, margin), (width, margin * 1.5), (0.5, margin * 1.5), (0.4, margin * 1.5)):
            pilot12b.attempts = lambda mm, allow_f=True, m=m: [(True, True, m), (True, False, m)]
            res = route_pair(cx, "+14V", a["gs"], b["gs"], [w], dry=True)
            if res is not None and res["len_mm"] <= max_len:
                width = w
                break
    finally:
        pilot12b.make_router, pilot12b.attempts = orig_mr, orig_at
    if res is None or res["len_mm"] > max_len:
        cx.log["r67"].append({"laid": False, "len_mm": res and round(res["len_mm"], 1)})
        return
    commit_route(cx, "+14V", res, "R67-+14V-U17-U18", "conflict")
    cx.log["r67"].append({"laid": True, "len_mm": round(res["len_mm"], 1), "vias": len(res["vias"]),
                          "f_segments": sum(1 for x in res["segs"] if x[3] == "F.Cu"), "w": width})


import contextlib


@contextlib.contextmanager
def npth_hole_clearance(cx, refs=("S2", "S3")):
    """KiCad keeps copper HOLE_CLEAR (0.25 mm, min_hole_clearance) from a non-plated hole, not CLEAR: the router
    blocked the Grayhill lug holes (NPTH 1.0 mm, no copper) with 0.4 mm, closing the only exits from the inner
    pins.  Inside this context the lug holes of the given parts are blocked with HOLE_CLEAR + SAFE."""
    lugs = [p for p in cx.pads if p.ref in refs and p.npth]
    orig = pilot12b.make_router

    def mr(*k, **kw):
        r = orig(*k, **kw)
        for ly, blocks in r.blocks.items():
            for n, (g, c) in enumerate(blocks):
                for p in lugs:
                    sh = p.shapes.get(ly)
                    if sh is not None and abs(g.area - sh.area) < 1e-6 and g.distance(sh) < 1e-9 \
                            and abs(g.centroid.x - sh.centroid.x) < 1e-6 and abs(g.centroid.y - sh.centroid.y) < 1e-6:
                        blocks[n] = (g, fl.HOLE_CLEAR + fl.SAFE)
        return r
    pilot12b.make_router = mr
    try:
        yield
    finally:
        pilot12b.make_router = orig


def r66_grayhill(cx):
    """Ruling R66 (the Grayhill S2 / S3 inner pins, pin map confirmed by the datasheet audit): a pin of the inner
    pair (1, 10) whose component is not joined to the rest of its net gets new local copper out through a lug gap
    (0.3 / 0.25 mm, lug holes at the hole clearance), shortest first; if links of other nets close the gap (J11-Pin_4
    inside S3's ring) they are ripped up on a trial copy and laid again (kept only if nothing gets worse)."""
    ed = cx.ed
    for ref in ("S3", "S2"):
        for pin in ("10", "1"):
            p = next((q for q in cx.pads if q.ref == ref and q.num == pin), None)
            if p is None or not p.net:
                continue
            comps = fl.components(ed, p.net)
            own = next((c for c in comps if p.uuid in c), None)
            others = [c for c in comps if c is not own]
            if own is None or not others:
                continue
            ia = {"c": own, "gs": comp_geom(ed, own)}
            ia["g"] = unary_union([g for _, g in ia["gs"]])
            infos = []
            for c in others:
                i = {"c": c, "gs": comp_geom(ed, c)}
                i["g"] = unary_union([g for _, g in i["gs"]])
                infos.append(i)
            ib = min(infos, key=lambda i: i["g"].distance(ia["g"]))
            from shapely.ops import nearest_points
            pa, pb = nearest_points(ia["g"], ib["g"])
            if pa.distance(pb) > pilot12b.FAR_MAX_D:
                cx.log["r66_grayhill"].append({"pin": f"{ref}.{pin}", "net": p.net, "how": "too far",
                                               "gap_mm": round(pa.distance(pb), 1)})
                continue
            with npth_hole_clearance(cx):
                got = route_pair(cx, p.net, ia["gs"], ib["gs"], [0.3, 0.25], far=True,
                                 oid=f"R66-{ref}.{pin}", reason="part_pinout")
                how = "link"
                if not got:
                    got = ripup_pair(cx, p.net, ia, ib, pa, pb, margin=5.0, widths=[0.3, 0.25])
                    how = "rip-up"
            cx.log["r66_grayhill"].append({"pin": f"{ref}.{pin}", "net": p.net, "how": how if got else "failed",
                                           "gap_mm": round(pa.distance(pb), 2)})
