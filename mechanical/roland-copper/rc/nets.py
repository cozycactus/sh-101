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
unconnected  a source flagged "unconnected" (a virtual contact whose connector pin has only KiCad's
             pseudo-net "unconnected-(...)": the pins of the external S1, Task 6b) gives no net and never
             makes a multi_net; a piece whose only sources are such contacts is the conflict kind
             "contact_unconnected" (pads = those contacts) instead of "floating".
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
    return _assign(copper, pads, None)


def _assign(copper, pads, group_of):
    """assign() over groups of components.  group_of: {component: group id} (None = every component is its
    own group).  Entries carry "component" (the group id) and, when grouped, "components" (the members)
    and "union"; assigned items keep the member's own component id."""
    grp = (lambda c: c) if group_of is None else (lambda c: group_of.get(c, c))
    circles, tree = _pad_tree(pads)
    comps = defaultdict(lambda: {"parts": [], "objs": [], "members": set()})
    for t in copper.tracks:
        g = grp(t.component)
        comps[g]["parts"].append(track_geom(t))
        comps[g]["objs"].append(("track", t))
        comps[g]["members"].add(t.component)
    for z in copper.zones:
        g = grp(z.component)
        comps[g]["parts"].append(zone_geom(z))
        comps[g]["objs"].append(("zone", z))
        comps[g]["members"].add(z.component)

    def extra(cid):
        if group_of is None:
            return {}
        return {"union": cid, "components": sorted(comps[cid]["members"], key=lambda c: (c is None, c))}

    assigned, conflicts = [], []
    geoms = {}
    for cid in sorted(comps, key=lambda c: (c is None, c)):
        info = comps[cid]
        geoms[cid] = info["parts"]
        touched = set()
        for g in info["parts"]:
            touched.update(int(i) for i in tree.query(g, predicate="intersects"))
        nets = sorted({pads[i]["net"] for i in touched if pads[i]["net"] and not pads[i].get("unconnected")})
        unc = sorted(pad_id(pads[i]) for i in touched if pads[i].get("unconnected"))
        nonet = sorted(pad_id(pads[i]) for i in touched if not pads[i]["net"])
        pids = sorted(pad_id(pads[i]) for i in touched)
        whole = [g for g in info["parts"] if not g.is_empty]
        u = unary_union(whole)
        base = {"component": cid, **extra(cid), "nets": nets, "pads": pids, **_where(u),
                "geom": [_item(k, o) for k, o in info["objs"]]}
        if len(nets) == 1:
            for k, o in info["objs"]:
                assigned.append({"kind": k, "geom": _item(k, o), "net": nets[0], "component": o.component,
                                 **({"union": cid} if group_of is not None else {})})
        elif len(nets) >= 2:
            conflicts.append({**base, "kind": "multi_net"})
        elif unc:
            conflicts.append({**base, "kind": "contact_unconnected", "pads": unc})
        elif not touched:
            conflicts.append({**base, "kind": "floating"})
        if nonet:
            conflicts.append({**base, "kind": "touches_no_net_pad", "pads": nonet})

    # overlaps between different groups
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
    net_of = defaultdict(set)
    for x in assigned:
        net_of[x.get("union", x["component"])].add(x["net"])
    for (a, b), gs in sorted(found.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        inter = unary_union(gs)
        for me, other in ((a, b), (b, a)):
            conflicts.append({"component": me, **extra(me), "kind": "overlap", "with": other,
                              "nets": sorted(net_of[me]), "pads": [],
                              **_where(inter), "geom": [_item(k, o) for k, o in comps[me]["objs"]]})
    return assigned, conflicts


# ------------------------------------------------------------------ Task 9b
PIN_TOUCH_MM = 0.8         # an original pin position touches copper within this distance
TODAY_PAD_MM = 1.0         # today's pads of a replaced part this close to the copper are listed for Task 12
CLASSES = ("assigned", "multi_net", "contact_unconnected", "floating", "only_no_net_pad")


def _find(parent, x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def union_components(components, jumpers):
    """-> ({component: union id}, skipped jumpers).  Union id = smallest component id of the union.
    A jumper end that is not a component of the copper (dropped artefact, None) is skipped."""
    parent = {c: c for c in components}
    skipped = []
    for j in jumpers:
        a, b = j.get("comp_a"), j.get("comp_b")
        if a not in parent or b not in parent:
            skipped.append(j.get("id"))
            continue
        ra, rb = _find(parent, a), _find(parent, b)
        if ra != rb:
            lo, hi = sorted((ra, rb), key=lambda c: (c is None, c))
            parent[hi] = lo
    return {c: _find(parent, c) for c in components}, skipped


def assign_unions(copper, pads, contacts=(), jumpers=(), pins=None, replaced_pads=()):
    """Task 9b.  Net sources are `pads` (real pads that sit on the original holes) plus virtual connector
    `contacts` (pad-like dicts at the original contact positions).  Components joined by a jumper are one
    union and get one net.  `pins` {ref: [[x, y], ...]} are original pin positions of replaced parts and
    `replaced_pads` are today's pads of those parts: neither gives a net; both are listed as connection
    points of the union that reaches them.
    -> {"assigned", "conflicts", "unions", "skipped_jumpers"}; unions: one dict per union with id, components,
    net (None unless one net), kind (assigned/multi_net/contact_unconnected/floating/only_no_net_pad), nets, area,
    connection_points [{"ref","x","y"}], today_pads [{"ref","num","x","y","net"}]."""
    sources = list(pads) + list(contacts)
    comp_ids = sorted({t.component for t in copper.tracks} | {z.component for z in copper.zones},
                      key=lambda c: (c is None, c))
    group_of, skipped = union_components(comp_ids, jumpers)
    assigned, conflicts = _assign(copper, sources, group_of)

    geom = defaultdict(list)
    for t in copper.tracks:
        geom[group_of[t.component]].append(track_geom(t))
    for z in copper.zones:
        geom[group_of[z.component]].append(zone_geom(z))
    members = defaultdict(list)
    for c in comp_ids:
        members[group_of[c]].append(c)
    net_of = {a.get("union"): a["net"] for a in assigned}
    kinds = defaultdict(set)
    nets_of = {}
    for c in conflicts:
        if c["kind"] != "overlap":
            kinds[c["union"]].add(c["kind"])
        if c["kind"] == "multi_net":
            nets_of[c["union"]] = c["nets"]
    pin_pts = [(ref, i, Point(x, y)) for ref, lst in (pins or {}).items() for i, (x, y) in enumerate(lst)]
    unions = []
    for uid in sorted(members, key=lambda c: (c is None, c)):
        u = unary_union([g for g in geom[uid] if not g.is_empty])
        if uid in net_of:
            kind = "assigned"
        elif "multi_net" in kinds[uid]:
            kind = "multi_net"
        elif "contact_unconnected" in kinds[uid]:
            kind = "contact_unconnected"
        elif "floating" in kinds[uid]:
            kind = "floating"
        else:
            kind = "only_no_net_pad"
        cps = [{"ref": ref, "index": i, "x": round(pt.x, 3), "y": round(pt.y, 3)}
               for ref, i, pt in pin_pts if u.distance(pt) <= PIN_TOUCH_MM]
        tp = [{"ref": p["ref"], "num": p["num"], "x": p["x"], "y": p["y"], "net": p["net"]}
              for p in replaced_pads if u.distance(Point(p["x"], p["y"])) <= TODAY_PAD_MM]
        unions.append({"id": uid, "components": members[uid], "kind": kind, "net": net_of.get(uid),
                       "nets": nets_of.get(uid, [net_of[uid]] if uid in net_of else []),
                       "area": round(u.area, 4), "connection_points": cps, "today_pads": tp})
    return {"assigned": assigned, "conflicts": conflicts, "unions": unions, "skipped_jumpers": skipped}


def summarize(copper, result):
    """Every component lands in exactly one of CLASSES (by its union); areas, counts per kind."""
    comp_geoms = defaultdict(list)
    for t in copper.tracks:
        comp_geoms[t.component].append(track_geom(t))
    for z in copper.zones:
        comp_geoms[z.component].append(zone_geom(z))
    carea = {c: unary_union(g).area for c, g in comp_geoms.items()}
    cls_of = {}
    for u in result["unions"]:
        for c in u["components"]:
            cls_of[c] = u["kind"]
    comp_classes = {k: 0 for k in CLASSES}
    area_classes = {k: 0.0 for k in CLASSES}
    for c, a in carea.items():
        comp_classes[cls_of[c]] += 1
        area_classes[cls_of[c]] += a
    union_classes = {k: 0 for k in CLASSES}
    for u in result["unions"]:
        union_classes[u["kind"]] += 1
    total = sum(carea.values())
    kinds = defaultdict(int)
    kind_unions = defaultdict(set)
    for c in result["conflicts"]:
        kinds[c["kind"]] += 1
        kind_unions[c["kind"]].add(c["union"])
    return {"components": len(carea), "unions": len(result["unions"]),
            "component_classes": comp_classes, "union_classes": union_classes,
            "area_classes_mm2": {k: round(v, 1) for k, v in area_classes.items()},
            "conflict_entries": dict(kinds), "conflict_unions": {k: len(v) for k, v in kind_unions.items()},
            "area_total_mm2": round(total, 1), "area_assigned_mm2": round(area_classes["assigned"], 1),
            "assigned_share": round(area_classes["assigned"] / total, 4) if total else 0.0,
            "skipped_jumpers": result["skipped_jumpers"]}
