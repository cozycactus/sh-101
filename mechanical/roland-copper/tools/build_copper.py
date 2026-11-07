"""Task 11 step 1 (.venv): the reviewed pipeline outputs -> work/copper.json + work/conflicts.json.

usage: build_copper.py [proj_dir]      (default: candidate/sh101-control; only its .kicad_pro is read)

Inputs (not re-run here): work/nets.json (Task 9b/6b: every copper item with its union, net or conflict kind),
work/jumpers.json (Task 10), work/board.json (today's pads), the project's design settings.

copper.json = {"tracks": [{"pts","width","net","layer":"B.Cu","union","component","kind"}],
               "zones":  [{"polygon","holes","net","layer":"B.Cu","union","component","kind"}],
               "jumpers": [{"id","a","b","width":1.0,"net","layer":"F.Cu","union","end_a","end_b"}],
               "vias": [{"at","size","drill","net","union","jumper","end"}], "meta": {...}}
Rules (R45, R46, spec part 2):
  * all transferred copper is written; an assigned union carries its net, every conflict union (floating,
    multi_net, contact_unconnected) is written with net None and listed in conflicts.json;  segmentation
    artefacts dropped by Task 9 (work/artefacts.json) are not copper and are not written;
  * track width: the scan width rounded to 0.1 mm, floored at the board's min_track_width;
  * polylines keep their ~0.25 mm bends; only collinear interior points (within SIMPLIFY_TOL) are dropped,
    so a straight run is one segment and the drawn shape is unchanged;
  * jumper net = the net of the union its two end components belong to (Task 9b joined them through this
    jumper, so both ends are always one union); None for a conflict union;
  * jumper ends (resolve_end): a net-source THT pad within SNAP_R -> the pad centre, no via; otherwise a via
    of the board's default size: a hole / curated end stays where it is when it lies on its own copper
    (depth >= KEEP_DEPTH), a dash_on_pad / extended end (and an off-copper hole end) moves to the land centre
    within SNAP_R (land_centre).
"""
import json
import math
import pathlib
import sys
from collections import Counter, defaultdict

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from assign_nets import not_source  # noqa: E402

WORK = ROOT / "work"
DEFAULT_PROJ = ROOT / "candidate" / "sh101-control"
SIMPLIFY_TOL = 0.001     # mm, an interior polyline point this close to the chord is collinear
SNAP_R = 1.0             # mm, R46: a jumper end snaps to a pad / land centre within this
LAND_CAP = 1.0           # mm, depth that counts as "deep inside" (a land is ~2 mm across; a pour is deeper)
LAND_TIE = 0.01          # mm, depths this close to the best are equal; then the point nearest the end wins
KEEP_DEPTH = 0.1         # mm, a hole / curated end this deep inside its own copper keeps its position
GRID = 0.02              # mm, land search grid
JUMPER_W = 1.0           # mm, R46
UNION_KINDS = ("floating", "multi_net", "contact_unconnected")


def _nm(v):
    return int(round(float(v) * 1e6))


def simplify(pts, tol=SIMPLIFY_TOL):
    """Drop repeated points (same nm) and every interior point that lies within tol of the chord replacing it:
    a straight run becomes one segment, bends keep their ~0.25 mm vertices."""
    q = []
    for p in pts:
        if not q or (_nm(p[0]), _nm(p[1])) != (_nm(q[-1][0]), _nm(q[-1][1])):
            q.append([p[0], p[1]])
    if len(q) <= 2:
        return q
    out, s = [q[0]], 0                  # s: index of the last kept point
    for i in range(2, len(q)):
        if all(_on_chord(q[s], q[k], q[i], tol) for k in range(s + 1, i)):
            continue                    # q[s+1 .. i-1] all on the chord q[s] -> q[i]
        out.append(q[i - 1])
        s = i - 1
    out.append(q[-1])
    return out


def _on_chord(a, b, c, tol):
    dx, dy = c[0] - a[0], c[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return False
    t = ((b[0] - a[0]) * dx + (b[1] - a[1]) * dy) / L2
    if t < 0 or t > 1:
        return False
    return abs((b[0] - a[0]) * dy - (b[1] - a[1]) * dx) / math.sqrt(L2) <= tol


def track_width(w, min_w):
    return max(round(round(w * 10) / 10, 1), min_w)


def board_rules(proj_dir):
    pro = next(pathlib.Path(proj_dir).glob("*.kicad_pro"))
    p = json.loads(pro.read_text())
    default = next(c for c in p["net_settings"]["classes"] if c["name"] == "Default")
    return {"min_track_width": p["board"]["design_settings"]["rules"]["min_track_width"],
            "via_size": default["via_diameter"], "via_drill": default["via_drill"], "project": pro.name}


def source_pads(pads):
    """Pads that sit on original holes (Task 9b net sources): not connectors, mounting holes, replaced parts."""
    return [p for p in pads if p.get("num") and not not_source(p["ref"])]


def land_centre(geom, p, radius=SNAP_R, cap=LAND_CAP, step=GRID):
    """The point of geom within radius of p that lies deepest inside geom (depth capped at cap; ties go to
    the point nearest p).  A land -> its centre; a pour point >= cap inside -> p itself.  None: no copper."""
    p = (float(p[0]), float(p[1]))
    if geom.distance(Point(p)) > radius:
        return None
    if geom.contains(Point(p)) and geom.boundary.distance(Point(p)) >= cap:
        return p
    r = np.arange(-radius, radius + step / 2, step)
    gx, gy = np.meshgrid(p[0] + r, p[1] + r)
    gx, gy = gx.ravel(), gy.ravel()
    keep = np.hypot(gx - p[0], gy - p[1]) <= radius
    gx, gy = gx[keep], gy[keep]
    ins = shapely.contains_xy(geom, gx, gy)
    if not ins.any():
        return None
    gx, gy = gx[ins], gy[ins]
    depth = np.minimum(shapely.distance(geom.boundary, shapely.points(gx, gy)), cap)
    best = depth.max()
    sel = depth >= best - LAND_TIE
    d = np.hypot(gx[sel] - p[0], gy[sel] - p[1])
    k = int(np.argmin(d))
    return (round(float(gx[sel][k]), 4), round(float(gy[sel][k]), 4))


def resolve_end(p, flag, geom, pads):
    """One jumper end -> {"at", "via", "how" (pad / kept / land), "pad", "shift", "flag"}.
    pads: net-source pads (source_pads)."""
    pt = Point(float(p[0]), float(p[1]))
    best = None
    for q in pads:
        d = math.hypot(q["x"] - pt.x, q["y"] - pt.y)
        if d <= SNAP_R and (best is None or d < best[0]):
            best = (d, q)
    if best:
        d, q = best
        return {"at": [q["x"], q["y"]], "via": False, "how": "pad", "pad": f"{q['ref']}.{q['num']}",
                "shift": round(d, 4), "flag": flag}
    if flag in ("hole", "curated") and geom.contains(pt) and geom.boundary.distance(pt) >= KEEP_DEPTH:
        return {"at": [float(p[0]), float(p[1])], "via": True, "how": "kept", "pad": None, "shift": 0.0,
                "flag": flag}
    c = land_centre(geom, (pt.x, pt.y))
    if c is None:
        raise ValueError(f"jumper end {p} ({flag}): no copper of its component within {SNAP_R} mm")
    return {"at": [c[0], c[1]], "via": True, "how": "land", "pad": None,
            "shift": round(math.hypot(c[0] - pt.x, c[1] - pt.y), 4), "flag": flag}


def jumper_net(j, union_of, net_of):
    ua, ub = union_of[j["comp_a"]], union_of[j["comp_b"]]
    if ua != ub:
        raise ValueError(f"jumper {j.get('id')}: ends in different unions {ua} / {ub}")
    return ua, net_of[ua]


def _key(g):
    if "pts" in g:
        return ("t", len(g["pts"]), _nm(g["pts"][0][0]), _nm(g["pts"][0][1]), _nm(g["pts"][-1][0]),
                _nm(g["pts"][-1][1]), _nm(g["width"]))
    return ("z", len(g["polygon"]), _nm(g["polygon"][0][0]), _nm(g["polygon"][0][1]), len(g["holes"]))


def copper_items(nets, copper_geom):
    """(tracks, zones) from nets.json: assigned items with their net, conflict unions' items with None.
    The component of a conflict item (nets.json keeps it only per union) is looked up in copper_geom.json."""
    comp_of = defaultdict(set)
    for t in copper_geom["tracks"]:
        if len(t["pts"]) > 1:
            comp_of[_key(t)].add(t["component"])
    for z in copper_geom["zones"]:
        comp_of[_key(z)].add(z["component"])
    tracks, zones = [], []
    seen = set()

    def add(g, net, union, comp, kind):
        if g["kind"] == "track":
            tracks.append({"pts": g["pts"], "width": g["width"], "net": net, "layer": "B.Cu", "union": union,
                           "component": comp, "kind": kind})
        else:
            zones.append({"polygon": g["polygon"], "holes": g["holes"], "net": net, "layer": "B.Cu",
                          "union": union, "component": comp, "kind": kind})
    for a in nets["assigned"]:
        add(a["geom"], a["net"], a["union"], a["component"], "assigned")
        seen.add(a["union"])
    conflict_unions = set()
    for c in nets["conflicts"]:
        if c["kind"] not in UNION_KINDS:
            continue
        if c["union"] in seen or c["union"] in conflict_unions:
            raise ValueError(f"union {c['union']} listed twice")
        conflict_unions.add(c["union"])
        for g in c["geom"]:
            cand = comp_of[_key(g)] & set(c["components"])
            if len(cand) != 1:
                raise ValueError(f"union {c['union']}: item component not found ({sorted(cand)})")
            add(g, None, c["union"], cand.pop(), c["kind"])
    every = {u["id"] for u in nets["unions"]}
    if seen | conflict_unions != every:
        raise ValueError(f"unions neither assigned nor a conflict: {sorted(every - seen - conflict_unions)}")
    return tracks, zones


def component_geoms(tracks, zones):
    """{component: shapely geometry of its written tracks and zones}"""
    g = defaultdict(list)
    for t in tracks:
        g[t["component"]].append(LineString(t["pts"]).buffer(t["width"] / 2, 16))
    for z in zones:
        g[z["component"]].append(Polygon(z["polygon"], [list(h) for h in z["holes"]]))
    return {c: unary_union(v) for c, v in g.items()}


def build(nets, jumpers, pads, rules, copper_geom):
    tracks, zones = copper_items(nets, copper_geom)
    for t in tracks:
        t["width"] = track_width(t["width"], rules["min_track_width"])
        t["pts"] = simplify(t["pts"])
        if len(t["pts"]) < 2:
            raise ValueError(f"track of union {t['union']} collapsed to a point")
    union_of = {c: u["id"] for u in nets["unions"] for c in u["components"]}
    net_of = {u["id"]: u["net"] for u in nets["unions"]}
    kind_of = {u["id"]: u["kind"] for u in nets["unions"]}
    cgeom = component_geoms(tracks, zones)
    src = source_pads(pads)
    out_j, vias = [], []
    for j in jumpers:
        union, net = jumper_net(j, union_of, net_of)
        ends = {}
        for e in "ab":
            r = resolve_end(j[e], j[f"flag_{e}"], cgeom[j[f"comp_{e}"]], src)
            if r["how"] == "pad":
                pad = next(q for q in src if f"{q['ref']}.{q['num']}" == r["pad"])
                r["pad_net"] = pad["net"]
            ends[e] = r
            if r["via"]:
                vias.append({"at": r["at"], "size": rules["via_size"], "drill": rules["via_drill"], "net": net,
                             "union": union, "jumper": j["id"], "end": e})
        out_j.append({"id": j["id"], "a": ends["a"]["at"], "b": ends["b"]["at"], "width": JUMPER_W, "net": net,
                      "layer": "F.Cu", "union": union, "kind": kind_of[union], "comp_a": j["comp_a"],
                      "comp_b": j["comp_b"], "end_a": ends["a"], "end_b": ends["b"]})
    meta = {"rules": rules, "simplify_tol_mm": SIMPLIFY_TOL, "snap_r_mm": SNAP_R, "keep_depth_mm": KEEP_DEPTH,
            "land_cap_mm": LAND_CAP, "jumper_width_mm": JUMPER_W,
            "source": "work/nets.json (assigned + conflict unions), work/jumpers.json, work/board.json"}
    return {"tracks": tracks, "zones": zones, "jumpers": out_j, "vias": vias, "meta": meta}


def pad_shape(p):
    return Point(p["x"], p["y"]).buffer(max(p["w"], p["h"]) / 2, 16)


def union_shapes(cu, via_size):
    """{union: [shapely geometry of every written item: B.Cu tracks / zones, F.Cu jumpers, vias]}"""
    g = defaultdict(list)
    for t in cu["tracks"]:
        g[t["union"]].append(LineString(t["pts"]).buffer(t["width"] / 2, 16))
    for z in cu["zones"]:
        g[z["union"]].append(Polygon(z["polygon"], [list(h) for h in z["holes"]]))
    for j in cu["jumpers"]:
        g[j["union"]].append(LineString([j["a"], j["b"]]).buffer(j["width"] / 2, 16))
    for v in cu["vias"]:
        g[v["union"]].append(Point(v["at"]).buffer(via_size / 2, 16))
    return g


def conflicts(nets, cu, pads):
    """R45: one entry per conflict union: kind, union, components, nets, area (B.Cu, as nets.json), bbox, x, y,
    today_pads (every pad of today's board the union's written copper touches: ref, pin, net, x, y), jumpers,
    item counts."""
    shapes = union_shapes(cu, cu["meta"]["rules"]["via_size"])
    ps = [pad_shape(p) for p in pads]
    tree = shapely.STRtree(ps)
    out = []
    for c in nets["conflicts"]:
        if c["kind"] not in UNION_KINDS:
            continue
        u = c["union"]
        whole = unary_union(shapes[u])
        hit = sorted({int(i) for i in tree.query(whole, predicate="intersects")})
        out.append({"kind": c["kind"], "union": u, "components": c["components"], "nets": c["nets"],
                    "area": c["area"], "bbox": c["bbox"], "x": c["x"], "y": c["y"],
                    "today_pads": [{"ref": pads[i]["ref"], "pin": pads[i]["num"], "net": pads[i]["net"],
                                    "x": pads[i]["x"], "y": pads[i]["y"]} for i in hit],
                    "jumpers": [j["id"] for j in cu["jumpers"] if j["union"] == u],
                    "tracks": sum(1 for t in cu["tracks"] if t["union"] == u),
                    "segments": sum(len(t["pts"]) - 1 for t in cu["tracks"] if t["union"] == u),
                    "zones": sum(1 for z in cu["zones"] if z["union"] == u)})
    return out


def summarize(entries):
    s = {}
    for c in entries:
        k = s.setdefault(c["kind"], {"count": 0, "area": 0.0})
        k["count"] += 1
        k["area"] = round(k["area"] + float(c.get("area", 0.0)), 4)
    return s


def main():
    proj = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PROJ
    nets = json.loads((WORK / "nets.json").read_text())
    jumpers = json.loads((WORK / "jumpers.json").read_text())
    board = json.loads((WORK / "board.json").read_text())
    geom = json.loads((WORK / "copper_geom.json").read_text())
    rules = board_rules(proj)
    cu = build(nets, jumpers, board["pads"], rules, geom)
    entries = conflicts(nets, cu, board["pads"])
    (WORK / "copper.json").write_text(json.dumps(cu))
    (WORK / "conflicts.json").write_text(json.dumps({"conflicts": entries, "summary": summarize(entries)}, indent=1))
    segs = sum(len(t["pts"]) - 1 for t in cu["tracks"])
    raw = sum(len(a["geom"]["pts"]) - 1 for a in nets["assigned"] if a["geom"]["kind"] == "track") + sum(
        len(g["pts"]) - 1 for c in nets["conflicts"] if c["kind"] in UNION_KINDS for g in c["geom"]
        if g["kind"] == "track")
    rep = {"rules": rules, "tracks": len(cu["tracks"]), "segments": segs, "segments_before_simplify": raw,
           "zones": len(cu["zones"]), "jumpers": len(cu["jumpers"]), "vias": len(cu["vias"]),
           "tracks_netless": sum(1 for t in cu["tracks"] if t["net"] is None),
           "zones_netless": sum(1 for z in cu["zones"] if z["net"] is None),
           "jumpers_netless": sum(1 for j in cu["jumpers"] if j["net"] is None),
           "widths": dict(sorted(Counter(t["width"] for t in cu["tracks"]).items())),
           "jumper_ends": dict(Counter(f"{j[f'end_{e}']['flag']}->{j[f'end_{e}']['how']}"
                                       for j in cu["jumpers"] for e in "ab")),
           "max_end_shift": max(j[f"end_{e}"]["shift"] for j in cu["jumpers"] for e in "ab"),
           "conflicts": summarize(entries)}
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
