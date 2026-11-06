"""Task 9: which electrical net does each piece of transferred copper belong to?

Rules (controller ruling R29)
-----------------------------
piece        a COPPER COMPONENT: all tracks and zones sharing a component id.  Tracks are buffered by
             width/2 (round caps), zones are polygons with holes.
touch        a piece touches a pad if any of its parts intersects the pad's copper circle,
             radius max(w, h)/2.
assignment   exactly one net among the touched numbered pads -> every track/zone of the component is
             assigned that net.  Two or more nets -> conflict "multi_net" (never majority wins); no
             pad at all -> conflict "floating".
no-net pads  a piece touching a pad whose net is "" (pot lug, switch tab: copper, no net) gets an
             additional conflict "touches_no_net_pad": in KiCad that would become a short.  The
             component keeps its assignment if it has one net; Task 12 reworks it locally.
overlap      pieces of different components whose copper overlaps (area > OVERLAP_MIN_MM2) are both
             flagged "overlap" (with = the other component); a component keeps its assignment.
artefacts    drop_artefacts() runs first: zero-length tracks are dropped and reported; a track of
             width <= ART_WIDTH_MM, length < ART_LEN_MM, with a free end (an endpoint shared with no
             other track of its component and lying in no zone of it) and no pad within ART_PAD_MM
             is a segmentation artefact and is excluded.
"""
from collections import defaultdict

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .vectorize import Copper

ART_WIDTH_MM = 0.4
ART_LEN_MM = 3.0
ART_PAD_MM = 1.0
OVERLAP_MIN_MM2 = 1e-6
KEY_NDIGITS = 4


def pad_id(p):
    return f"{p['ref']}.{p['num']}"


def pad_circle(p):
    return Point(p["x"], p["y"]).buffer(max(p["w"], p["h"]) / 2, 16)


def track_geom(t):
    return LineString(t.pts).buffer(t.width / 2, 16)


def zone_geom(z):
    return Polygon(z.polygon, [list(h) for h in z.holes])


def _length(t):
    return LineString(t.pts).length if len(t.pts) > 1 else 0.0


def _key(pt):
    return (round(float(pt[0]), KEY_NDIGITS), round(float(pt[1]), KEY_NDIGITS))


def _pad_tree(pads):
    circles = [pad_circle(p) for p in pads]
    return circles, STRtree(circles)


def drop_artefacts(copper, pads):
    """-> (Copper without zero-length tracks and artefacts, artefacts, zero_length); the last two are
    lists of dicts with component, x, y, width, length, reason."""
    circles, tree = _pad_tree(pads)

    def info(t, reason):
        pts = t.pts
        mid = LineString(pts).interpolate(0.5, normalized=True) if len(pts) > 1 else Point(pts[0])
        return {"component": t.component, "x": round(mid.x, 3), "y": round(mid.y, 3),
                "width": t.width, "length": round(_length(t), 3), "reason": reason}

    zero, live = [], []
    for t in copper.tracks:
        (zero if len(set(map(_key, t.pts))) < 2 or _length(t) == 0 else live).append(t)
    zero = [info(t, "zero-length track") for t in zero]

    ends = defaultdict(int)
    for t in live:
        ends[(t.component, _key(t.pts[0]))] += 1
        ends[(t.component, _key(t.pts[-1]))] += 1
    zones_of = defaultdict(list)
    for z in copper.zones:
        zones_of[z.component].append(zone_geom(z).buffer(1e-6))

    keep, art = [], []
    for t in live:
        thin = t.width <= ART_WIDTH_MM and _length(t) < ART_LEN_MM
        if thin:
            free = False
            for e in (t.pts[0], t.pts[-1]):
                if ends[(t.component, _key(e))] == 1 and not any(g.contains(Point(e)) for g in zones_of[t.component]):
                    free = True
            if free:
                line = LineString(t.pts)
                near = tree.query(line.buffer(ART_PAD_MM), predicate="intersects")
                if not any(circles[i].distance(line) <= ART_PAD_MM for i in near):
                    art.append(info(t, f"width {t.width} <= {ART_WIDTH_MM}, length < {ART_LEN_MM} mm, free end, "
                                       f"no pad within {ART_PAD_MM} mm"))
                    continue
        keep.append(t)
    return Copper(keep, list(copper.zones)), art, zero


def _item(kind, obj):
    if kind == "track":
        return {"kind": "track", "pts": [list(map(float, p)) for p in obj.pts], "width": obj.width}
    return {"kind": "zone", "polygon": [list(map(float, p)) for p in obj.polygon],
            "holes": [[list(map(float, p)) for p in h] for h in obj.holes]}


def _where(geom):
    pt = geom.representative_point()
    b = geom.bounds
    return {"x": round(pt.x, 3), "y": round(pt.y, 3), "bbox": [round(v, 3) for v in b],
            "area": round(geom.area, 4)}


def assign(copper, pads):
    """-> (assigned, conflicts).  assigned: {"kind","geom","net","component"} per track/zone;
    conflicts: one entry per (component, kind) with nets, pads, x, y, bbox, area, geom."""
    circles, tree = _pad_tree(pads)
    comps = defaultdict(lambda: {"parts": [], "objs": []})
    for t in copper.tracks:
        comps[t.component]["parts"].append(track_geom(t))
        comps[t.component]["objs"].append(("track", t))
    for z in copper.zones:
        comps[z.component]["parts"].append(zone_geom(z))
        comps[z.component]["objs"].append(("zone", z))

    assigned, conflicts = [], []
    geoms = {}
    for cid in sorted(comps, key=lambda c: (c is None, c)):
        info = comps[cid]
        geoms[cid] = info["parts"]
        touched = set()
        for g in info["parts"]:
            touched.update(int(i) for i in tree.query(g, predicate="intersects"))
        nets = sorted({pads[i]["net"] for i in touched if pads[i]["net"]})
        nonet = sorted(pad_id(pads[i]) for i in touched if not pads[i]["net"])
        pids = sorted(pad_id(pads[i]) for i in touched)
        whole = [g for g in info["parts"] if not g.is_empty]
        u = unary_union(whole)
        base = {"component": cid, "nets": nets, "pads": pids, **_where(u),
                "geom": [_item(k, o) for k, o in info["objs"]]}
        if len(nets) == 1:
            for k, o in info["objs"]:
                assigned.append({"kind": k, "geom": _item(k, o), "net": nets[0], "component": cid})
        elif len(nets) >= 2:
            conflicts.append({**base, "kind": "multi_net"})
        elif not touched:
            conflicts.append({**base, "kind": "floating"})
        if nonet:
            conflicts.append({**base, "kind": "touches_no_net_pad", "pads": nonet})

    # overlaps between different components
    flat = [(cid, g) for cid, gs in geoms.items() for g in gs]
    otree = STRtree([g for _, g in flat])
    found = defaultdict(list)       # (a, b) -> intersection geometries
    for i, (cid, g) in enumerate(flat):
        for j in otree.query(g, predicate="intersects"):
            j = int(j)
            if j <= i or flat[j][0] == cid:
                continue
            inter = g.intersection(flat[j][1])
            if inter.area > OVERLAP_MIN_MM2:
                found[(cid, flat[j][0])].append(inter)
    for (a, b), gs in sorted(found.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        inter = unary_union(gs)
        for me, other in ((a, b), (b, a)):
            nets = sorted({x["net"] for x in assigned if x["component"] == me})
            conflicts.append({"component": me, "kind": "overlap", "with": other, "nets": nets, "pads": [],
                              **_where(inter), "geom": [_item(k, o) for k, o in comps[me]["objs"]]})
    return assigned, conflicts
