"""Task 6b2-route: placement and routing of the 6b-2 power block (52 SMD) on the synth `orig` board, side F.

python -m sc.power6b2 route [--out DIR]     placement (data/power-place.json "parts") -> F.Cu routing (grid router inside
                                            the block, shapely checks) -> data/power-place.json "route"
python -m sc.power6b2 check                 placement / routing checks (no KiCad)
python -m sc.power6b2 pictures [--out DIR]  scan / now / new pictures of the T1 corner after a build into DIR

R26 (2A, user 16.11): the unused Roland holes under the block (bare drawing holes: old T1, TR1, TR2, D1-D3, D5, R1, R9,
C5, C6 and neighbours) are not drilled: the Roland copper stays on B (the ring becomes a round SMD pad on B.Cu of the
same diameter and net), F is free for the parts.  Holes where J wires end, P#, MH1 and the pins of the kept parts stay.
The block is routed on F.Cu only; it meets the Roland copper (B) through existing Roland holes of the same net (kept
drilled: ready F->B transitions) or through a new via standing on Roland copper of the same net (not narrowing or
moving it; each one a line in adaptations.md).

Board hook (sc.origboard.board_doc / build): `doc_items(pp, inet)` -> tracks / vias / zones of the block and the set of
undrilled holes; `dru_rules()` -> the custom rule for the HVSSOP-8 pin gap (0.15 mm), appended to the GENERATED
.kicad_dru only (the real sh101-synth-rb-orig.kicad_dru is unchanged until the final).
"""
import collections
import heapq
import json
import math
import pathlib

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box as shp_box
from shapely.ops import unary_union

from . import origboard as O, repair, winboard as W

SYNTH = O.SYNTH
DATA = O.DATA
OUT = O.WORK / "task-6b2-route" / "orig"
POWER_PLACE = O.POWER_PLACE

CLEAR = 0.2                    # board rule (sh101-synth-rb-orig.kicad_dru "RB min clearance")
EDGE_CLEAR = 0.3               # copper to edge
HOLE_CLEAR = 0.25              # copper / hole to hole
VIA_D, VIA_DRILL = 0.6, 0.3    # net class Power via (ring 0.15)
WIDTHS = (0.25, 0.4, 0.5, 0.6, 0.8, 1.0)   # "RB track width set" + R27: 0.25 for the block's signal nets
REGION = (50.0, 258.0, 102.0, 342.0)  # the routing grid (Roland mm)
GRID = 0.05                    # router grid (mm)
MH_TRACK_R = 3.6               # no block copper under the MH1 screw head (Ø ~6 mm + margin)

HVSSOP_RULE = """
# Task 6b2-route (generated board only; move into sh101-synth-rb-orig.kicad_dru at the final): HVSSOP-8 (TI DGN) pins
# of U202 / U203 are 0.5 mm wide at 0.65 mm pitch -> 0.15 mm between neighbouring pads of the same footprint.
(rule "6b2 HVSSOP-8 pin gap"
  (condition "A.Type == 'Pad' && B.Type == 'Pad' && ((A.memberOfFootprint('U202') && B.memberOfFootprint('U202')) || (A.memberOfFootprint('U203') && B.memberOfFootprint('U203')))")
  (constraint clearance (min 0.15mm)))
"""


def _j(p):
    return json.loads(pathlib.Path(p).read_text())


def pp_load():
    return _j(POWER_PLACE)


# ---------------------------------------------------------------- the board hook
def undrilled(pp=None):
    pp = pp if pp is not None else (pp_load() if POWER_PLACE.exists() else {})
    return set(pp.get("route", {}).get("undrilled_holes", []))


def doc_items(pp=None):
    """Tracks, vias and zones of the routed block (board_doc format, F.Cu; vias through to the Roland copper)."""
    pp = pp if pp is not None else (pp_load() if POWER_PLACE.exists() else {})
    rt = pp.get("route", {})
    tracks, vias, zones = [], [], []
    for t in rt.get("tracks", []):
        pts = t["pts"]
        for k, (a, b) in enumerate(zip(pts, pts[1:])):
            tracks.append({"id": f"6b2:{t['id']}:{k}", "type": "seg", "start": [float(a[0]), float(a[1])],
                           "mid": [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], "end": [float(b[0]), float(b[1])],
                           "width_mm": float(t["w"]), "net": t["net"], "layer": "F.Cu"})
    for v in rt.get("vias", []):
        vias.append({"xy": [float(v["xy"][0]), float(v["xy"][1])], "d": float(v.get("d", VIA_D)),
                     "drill": float(v.get("drill", VIA_DRILL)), "net": v["net"], "of": "6b2:" + v["id"]})
    for z in rt.get("zones", []):
        zones.append({"id": "6b2:" + z["id"], "kind": "pour", "net": z["net"], "outline": z["outline"], "holes": [],
                      "priority": int(z.get("priority", 5)), "clearance_mm": CLEAR, "min_th": 0.1, "layer": "F.Cu",
                      "comp": None, "drop_islands": z["id"] == "gnd-pour"})   # pour islands without a pad are dropped
    return tracks, vias, zones


def dru_rules():
    return HVSSOP_RULE


# ---------------------------------------------------------------- context: the board as the build sees it
def power_refs():
    return list(_j(DATA / "variants.json")["variants"]["orig"]["power_6b2"]["refs"])


def fp_pads(f, pose):
    """Copper pads (F.Cu) of a library footprint at a pose: [{num, poly, xy, size, ...}] (roundrect taken as rect)."""
    out = []
    for q in f["pads"]:
        if q["attr"] == "npth" or "F.Cu" not in q["layers"] or q["attr"] == "pth":
            continue
        c = O.lib_xy(pose, q)
        w, h = q["size"]
        g = shp_box(-w / 2, -h / 2, w / 2, h / 2) if q["shape"] != 0 else Point(0, 0).buffer(w / 2, quad_segs=16)
        g = affinity.translate(affinity.rotate(g, -(pose["rot"] + q.get("orient", 0.0)), origin=(0, 0)), c[0], c[1])
        out.append({"num": q["num"], "xy": [float(c[0]), float(c[1])], "poly": g, "size": [w, h],
                    "rot": pose["rot"] + q.get("orient", 0.0)})
    return out


class Ctx:
    """Everything the placement and the router need, from the same inputs as sc.origboard.build."""

    def __init__(self, out_dir=None, log=print):
        out_dir = pathlib.Path(out_dir or (O.WORK / "task-6b2-route" / "ctx"))
        out_dir.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg = O.cfg_load()
        items0, _ = W.load_items()
        reps = repair.for_window(_j(W.CURATION))
        items, _ = repair.apply(items0, reps)
        p2n, _, _ = O.schematic_netlist(out_dir)
        O.prepare_items(items, dict(cfg, _p2n=p2n))
        conn = W.connect(items)
        syms = W.read_symbols()
        var = _j(DATA / "variants.json")["variants"]["orig"]
        self.pp = pp_load()
        fpids = {syms[r]["footprint"] for r in var["parts"]} | {syms[m["id"]]["footprint"] for m in var["mounting"]} | \
            {var["wire_pads"]["footprint"]} | {o["lib"] for o in cfg.get("footprint_override", {}).values()} | \
            {p["lib"] for p in self.pp.get("parts", []) if p.get("lib")} | set(LIB_OVERRIDE.values())
        self.facts = O.lib_facts(fpids, out_dir)
        doc, _ = O.board_doc(items, conn, syms, cfg, self.facts, p2n, log=None)
        self.items, self.conn, self.syms, self.p2n, self.doc = items, conn, syms, p2n, doc
        self.refs = power_refs()
        self.fpid = {r: LIB_OVERRIDE.get(r, syms[r]["footprint"]) for r in self.refs}
        rset = set(self.refs)
        reg = shp_box(*REGION).buffer(5)
        self.edge = Polygon(doc["edge_poly"])
        # Roland holes and pads on F (every pad with a drill, J ends included); bare holes (no part pin) apart
        self.holes = []
        for f in doc["footprints"]:
            if f["ref"] in rset:
                continue
            for q in f["pads"]:
                if q.get("drop") or "xy" not in q or not reg.contains(Point(*q["xy"])):
                    continue
                if q.get("drill"):
                    self.holes.append({"ref": f["ref"], "num": q["num"], "kind": f["kind"], "xy": list(q["xy"]),
                                       "d": float(q["d"]), "drill": float(q["drill"]), "net": q.get("net"),
                                       "id": q.get("id")})
        self.jwires = [t for t in doc["tracks"] if t["layer"] == "F.Cu" and not str(t["id"]).startswith("6b2:")
                       and (reg.contains(Point(*t["start"])) or reg.contains(Point(*t["end"])))]
        self.jvias = [v for v in doc["vias"] if not str(v.get("of", "")).startswith("6b2:") and reg.contains(Point(*v["xy"]))]
        jends = [Point(*t["start"]) for t in self.jwires] + [Point(*t["end"]) for t in self.jwires]
        for h in self.holes:
            h["j_end"] = any(Point(*h["xy"]).distance(e) < 0.35 for e in jends)
        # courtyards of the placed (non-block) parts
        self.courts = {}
        for f in doc["footprints"]:
            if f["ref"] in rset or f["kind"] != "part":
                continue
            fa = self.facts.get(f.get("lib") or "")
            if fa and fa.get("courtyard"):
                cp = O.courtyard_poly({"xy": f["xy"], "rot": f["rot"]}, fa["courtyard"])
                if cp.intersects(reg):
                    self.courts[f["ref"]] = cp
        mh = next(m for m in var["mounting"] if m["id"] == "MH1")
        self.mh1 = Point(*mh["xy_roland"])
        # Roland copper on B by net (inside the region)
        bn = collections.defaultdict(list)
        for t in doc["tracks"]:
            if t["layer"] == "B.Cu":
                g = repair.element_poly(t)
                if g.intersects(reg):
                    bn[t["net"]].append(g)
        for z in doc["zones"]:
            if z.get("layer", "B.Cu") == "B.Cu":
                g = repair.zone_poly(z)
                if g.intersects(reg):
                    bn[z["net"]].append(g)
        for h in self.holes:
            bn[h["net"]].append(Point(*h["xy"]).buffer(h["d"] / 2, quad_segs=16))
        for f in doc["footprints"]:                    # undrilled holes: SMD pads on B
            for q in f["pads"]:
                if q.get("layer") == "B.Cu" and not q.get("drill") and "xy" in q and reg.contains(Point(*q["xy"])):
                    bn[q.get("net")].append(Point(*q["xy"]).buffer(q["d"] / 2, quad_segs=16))
        self.bcopper = {n: unary_union(gs) for n, gs in bn.items()}
        self.nets_of = {r: {} for r in self.refs}
        for k, n in p2n.items():
            r, num = k.rsplit(".", 1)
            if r in self.nets_of:
                self.nets_of[r][num] = O.kicad_net(n)
        log and log(f"ctx: {len(self.holes)} holes, {len(self.jwires)} J wires, {len(self.courts)} courtyards near the block")

    def bare(self):
        return [h for h in self.holes if h["kind"] == "hole"]


LIB_OVERRIDE = {
    # Task 6b2-route: U204 TPS26600 in the same HTSSOP-16 PowerPAD body without thermal vias (EP on F only, R26:
    # nothing new on B under the block); the board footprint keeps the schematic's name (lib_footprint_mismatch warning)
    "U204": "Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm_Mask2.66x2.46mm",
    # R29 (user, A): R209 (DC_NEG -> LDO- input) in a 1206 body: the -18V track of U203 passes between its pads (1.6 mm
    # gap), so DC_NEG reaches R209 from outside the -18V run; same value, board footprint only (schematic name kept)
    "R209": "Resistor_SMD:R_1206_3216Metric",
    # R32 (user, A of q6b2-r31-01): R203 (287k) and C206 (10p) in 0603 bodies, so R205 / C210 / C207 fit west of the
    # converter's GND path to the L203 gap (DC_NEG no longer crosses it); same values, board footprints only
    "R203": "Resistor_SMD:R_0603_1608Metric",
    "C206": "Capacitor_SMD:C_0603_1608Metric",
}


# ---------------------------------------------------------------- pictures (debug / report)
NET_COL = {"GNDPWR": (165, 165, 165), "+9V": (60, 60, 235), "/+18V MAXIMUM": (40, 170, 40), "/-18V MAXIMUM": (220, 90, 0)}


def render(ctx, pp, path, bx=(52, 283, 100, 323), S=20, undr=None, show_b=True, labels=True, grid=True):
    import cv2
    X0, Y0, X1, Y1 = bx
    img = np.full((int((Y1 - Y0) * S), int((X1 - X0) * S), 3), 255, np.uint8)

    def P(xy):
        return int(round((xy[0] - X0) * S)), int(round((xy[1] - Y0) * S))

    def fill(g, col, outline=False, th=1):
        for p in getattr(g, "geoms", [g]):
            if p.is_empty or p.geom_type != "Polygon":
                continue
            pts = np.array([P(q) for q in p.exterior.coords], np.int32)
            if outline:
                cv2.polylines(img, [pts], True, col, th, cv2.LINE_AA)
            else:
                cv2.fillPoly(img, [pts], col)
                for h in p.interiors:
                    cv2.fillPoly(img, [np.array([P(q) for q in h.coords], np.int32)], (255, 255, 255))
    reg = shp_box(*bx)
    undr = undr if undr is not None else undrilled(pp)
    if show_b:
        for n, g in ctx.bcopper.items():
            c = NET_COL.get(n)
            col = tuple(int(255 - (255 - v) * 0.45) for v in c) if c else (232, 226, 222)
            fill(g.intersection(reg), col)
    # board edge
    fill(reg.difference(ctx.edge), (90, 90, 90))
    for r, cp in ctx.courts.items():
        fill(cp, (0, 190, 230), outline=True, th=2)
        if labels:
            c = cp.centroid
            cv2.putText(img, r, P((c.x - 1, c.y)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 120, 160), 1, cv2.LINE_AA)
    cv2.circle(img, P(ctx.mh1.coords[0]), int(4.5 * S), (0, 190, 230), 1, cv2.LINE_AA)
    for t in ctx.jwires:
        cv2.line(img, P(t["start"]), P(t["end"]), (200, 0, 200), max(1, int(t["width_mm"] * S)), cv2.LINE_AA)
    for h in ctx.holes:
        c = P(h["xy"])
        if h["id"] in undr:
            cv2.circle(img, c, int(h["d"] / 2 * S), (0, 140, 255), 1, cv2.LINE_AA)       # B only now
            continue
        cv2.circle(img, c, int(h["d"] / 2 * S), (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(img, c, max(1, int(h["drill"] / 2 * S)), (255, 255, 255), -1, cv2.LINE_AA)
    rt = pp.get("route", {})
    for t in rt.get("tracks", []):
        col = NET_COL.get(t["net"], (30, 110, 200))
        col = tuple(int(v * 0.8) for v in col)
        for a, b in zip(t["pts"], t["pts"][1:]):
            cv2.line(img, P(a), P(b), col, max(1, int(round(t["w"] * S))), cv2.LINE_AA)
    for z in rt.get("zones", []):
        if z["id"] == "gnd-pour":
            fill(Polygon(z["outline"]), (120, 120, 120), outline=True, th=2)   # pour: outline only
        else:
            fill(Polygon(z["outline"]), (30, 110, 200))
    if pp.get("parts"):
        for e in escape_polys(ctx, pp):
            fill(e["poly"], tuple(int(v * 0.8) for v in NET_COL.get(e["net"], (30, 110, 200))))
    for p in pp.get("parts", []):
        f = ctx.facts[p.get("lib") or ctx.fpid[p["ref"]]]
        pose = {"xy": p["xy"], "rot": p["rot"]}
        for q in fp_pads(f, pose):
            n = ctx.nets_of[p["ref"]].get(q["num"])
            col = NET_COL.get(n, (40, 90, 200))
            fill(q["poly"], tuple(int(v * 0.85) for v in col))
        cp = O.courtyard_poly(pose, f["courtyard"])
        fill(cp, (0, 120, 255), outline=True, th=1)
        if labels:
            cv2.putText(img, p["ref"], P((p["xy"][0] - 0.9, p["xy"][1] + 0.3)), cv2.FONT_HERSHEY_SIMPLEX, 0.32 * S / 20,
                        (0, 0, 0), 1, cv2.LINE_AA)
    for v in rt.get("vias", []):
        cv2.circle(img, P(v["xy"]), int(v.get("d", VIA_D) / 2 * S), (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(img, P(v["xy"]), int(v.get("drill", VIA_DRILL) / 2 * S), (255, 255, 255), -1, cv2.LINE_AA)
    if grid:
        for g_ in range(int(math.ceil(X0)), int(X1) + 1):
            if g_ % 5 == 0:
                cv2.line(img, P((g_, Y0)), P((g_, Y0 + 0.6)), (0, 0, 0), 1)
                cv2.putText(img, str(g_), P((g_ + 0.1, Y0 + 1.2)), 0, 0.35, (0, 0, 0), 1)
        for g_ in range(int(math.ceil(Y0)), int(Y1) + 1):
            if g_ % 5 == 0:
                cv2.line(img, P((X0, g_)), P((X0 + 0.6, g_)), (0, 0, 0), 1)
                cv2.putText(img, str(g_), P((X0 + 0.7, g_ + 0.2)), 0, 0.35, (0, 0, 0), 1)
    cv2.imwrite(str(path), img)
    return path


# ---------------------------------------------------------------- block geometry
def block_pads(ctx, pp):
    """Copper pads of the placed block on F: [{ref, num, net, poly, xy, rot, size}]."""
    out = []
    for p in pp["parts"]:
        f = ctx.facts[p.get("lib") or ctx.fpid[p["ref"]]]
        for q in fp_pads(f, {"xy": p["xy"], "rot": p["rot"]}):
            q.update(ref=p["ref"], net=ctx.nets_of[p["ref"]].get(q["num"]))
            out.append(q)
    return out


def courtyards(ctx, pp):
    return {p["ref"]: O.courtyard_poly({"xy": p["xy"], "rot": p["rot"]},
                                       ctx.facts[p.get("lib") or ctx.fpid[p["ref"]]]["courtyard"]) for p in pp["parts"]}


def escape_polys(ctx, pp, pads=None):
    """Escape stubs of fine-pitch pins (zones on F.Cu): pp["route"]["escapes"] = [{ref, pin, pts: [[dx, dy] ...] in the
    footprint frame from the pad centre, w}] -> [{ref, pin, net, poly, end (board xy)}]."""
    pose = {p["ref"]: p for p in pp["parts"]}
    pads = pads or block_pads(ctx, pp)
    pc = {(q["ref"], q["num"]): q for q in pads}
    out = []
    for e in pp.get("route", {}).get("escapes", []):
        p = pose[e["ref"]]
        q = pc[(e["ref"], str(e["pin"]))]
        f = ctx.facts[p.get("lib") or ctx.fpid[p["ref"]]]
        lq = next(x for x in f["pads"] if x["num"] == str(e["pin"]) and x["attr"] == "smd" and "F.Cu" in x["layers"])
        pts = [O.lib_xy({"xy": p["xy"], "rot": p["rot"]}, {"xy": [lq["xy"][0] + dx, lq["xy"][1] + dy]}).tolist()
               for dx, dy in [[0.0, 0.0]] + e["pts"]]
        g = LineString(pts).buffer(e.get("w", 0.25) / 2, cap_style=2, join_style=2)
        out.append({"ref": e["ref"], "pin": str(e["pin"]), "net": q["net"], "poly": g.union(Point(*pts[-1]).buffer(
            e.get("w", 0.25) / 2, quad_segs=8)), "end": pts[-1], "id": f"esc-{e['ref']}-{e['pin']}"})
    return out


def roland_f(ctx, undr):
    """Roland copper on F: drilled hole rings (with the net), J wires, J vias -> [(net, poly, what)]."""
    out = []
    for h in ctx.holes:
        if h["id"] in undr:
            continue
        out.append((h["net"], Point(*h["xy"]).buffer(h["d"] / 2, quad_segs=16), "hole:" + str(h["id"])))
    for t in ctx.jwires:
        out.append((t["net"], LineString([t["start"], t["end"]]).buffer(t["width_mm"] / 2, quad_segs=8), "J:" + t["id"]))
    for v in ctx.jvias:
        out.append((v["net"], Point(*v["xy"]).buffer(v["d"] / 2, quad_segs=16), "Jvia"))
    return out


# ---------------------------------------------------------------- the grid router (F.Cu, inside REGION)
class Grid:
    def __init__(self, ctx, res=GRID, region=REGION):
        import cv2
        self.cv2 = cv2
        self.res = res
        self.x0, self.y0, x1, y1 = region
        self.nx, self.ny = int(round((x1 - self.x0) / res)) + 1, int(round((y1 - self.y0) / res)) + 1
        self.owner = np.zeros((self.ny, self.nx), np.int32)          # 0 free, -1 never (edge), k > 0 net id
        self.nid = {}
        self.names = {}
        ins = np.zeros_like(self.owner, np.uint8)
        self._fill(ins, ctx.edge, 1)
        self.edge_dist = cv2.distanceTransform(ins, cv2.DIST_L2, 5) * res     # distance to the outside (mm)
        yy, xx = np.mgrid[0:self.ny, 0:self.nx]
        mh = np.asarray(ctx.mh1.coords[0])
        self.mh_dist = np.hypot(self.x0 + xx * res - mh[0], self.y0 + yy * res - mh[1])

    def id(self, net):
        if net not in self.nid:
            self.nid[net] = len(self.nid) + 1
            self.names[self.nid[net]] = net
        return self.nid[net]

    def P(self, xy):
        return [(xy[0] - self.x0) / self.res, (xy[1] - self.y0) / self.res]

    def xy(self, ij):
        i, j = ij
        return [round(self.x0 + j * self.res, 4), round(self.y0 + i * self.res, 4)]

    def _fill(self, arr, g, val):
        cv2 = self.cv2
        for p in getattr(g, "geoms", [g]):
            if p.is_empty or p.geom_type != "Polygon":
                continue
            pts = np.round(np.array([self.P(q) for q in p.exterior.coords]) * 16).astype(np.int32)
            cv2.fillPoly(arr, [pts], int(val), lineType=cv2.LINE_8, shift=4)
            for h in p.interiors:
                pts = np.round(np.array([self.P(q) for q in h.coords]) * 16).astype(np.int32)
                cv2.fillPoly(arr, [pts], 0, lineType=cv2.LINE_8, shift=4)

    def paint(self, g, net):
        m = np.zeros_like(self.owner, np.uint8)
        self._fill(m, g, 1)
        self.owner[m.astype(bool)] = self.id(net)

    def blocked(self, net, w, margin=0.04, clear=CLEAR):
        """Cells where a track centre (width w) of `net` may not be."""
        cv2 = self.cv2
        k = self.nid.get(net, -99)
        other = (self.owner != 0) & (self.owner != k)
        d = cv2.distanceTransform((~other).astype(np.uint8), cv2.DIST_L2, 5) * self.res
        b = d < clear + w / 2 + margin
        b |= self.edge_dist < EDGE_CLEAR + w / 2 + margin
        b |= self.mh_dist < MH_TRACK_R + w / 2
        return b, d


def astar(blocked, src, tgt, h_pts, via_ok=None, via_cost=0.0, box=None, cost=None):
    """Grid A* (8 neighbours). src / tgt: boolean masks; h_pts: [(i, j, r_cells)] for the heuristic; via_ok: extra goal
    cells at +via_cost.  -> list of (i, j) from a source cell to the goal (or None), and whether it ended on a via."""
    ny, nx = blocked.shape
    i0, j0, i1, j1 = box if box else (0, 0, ny - 1, nx - 1)
    hp = np.asarray(h_pts, float) if h_pts else None

    def h(i, j):
        if hp is None:
            return 0.0
        return max(0.0, float(np.min(np.hypot(hp[:, 0] - i, hp[:, 1] - j) - hp[:, 2])))
    dist = {}
    prev = {}
    hq = []
    si, sj = np.nonzero((src & ~blocked)[i0:i1 + 1, j0:j1 + 1])
    for a, b in zip((si + i0).tolist(), (sj + j0).tolist()):
        dist[(a, b)] = 0.0
        heapq.heappush(hq, (h(a, b), 0.0, a, b, 0))
    steps = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0), (-1, -1, 1.4142), (-1, 1, 1.4142), (1, -1, 1.4142),
             (1, 1, 1.4142)]
    while hq:
        f, g, i, j, via = heapq.heappop(hq)
        if via == 2:
            path = [(i, j)]
            while (i, j) in prev:
                i, j = prev[(i, j)]
                path.append((i, j))
            return path[::-1], True
        if g > dist.get((i, j), math.inf) + 1e-9:
            continue
        if tgt[i, j] and not src[i, j]:
            path = [(i, j)]
            while (i, j) in prev:
                i, j = prev[(i, j)]
                path.append((i, j))
            return path[::-1], False
        if via_ok is not None and via_ok[i, j]:
            heapq.heappush(hq, (g + via_cost, g + via_cost, i, j, 2))
        for di, dj, c in steps:
            a, b = i + di, j + dj
            if a < i0 or a > i1 or b < j0 or b > j1 or blocked[a, b]:
                continue
            ng = g + c * (1.0 + (cost[a, b] if cost is not None else 0.0))
            if ng < dist.get((a, b), math.inf) - 1e-9:
                dist[(a, b)] = ng
                prev[(a, b)] = (i, j)
                heapq.heappush(hq, (ng + h(a, b), ng, a, b, 0))
    return None, False


def _los(blocked, a, b):
    """Straight segment a -> b (cells) free of blocked cells (sampled every 0.25 cell)."""
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 4) + 1
    for t in np.linspace(0, 1, n + 1):
        i = int(round(a[0] + (b[0] - a[0]) * t))
        j = int(round(a[1] + (b[1] - a[1]) * t))
        if blocked[i, j]:
            return False
    return True


def smooth(path, blocked, ok_end=None):
    """String pulling: the fewest corners with clear straight segments; then only 0/45/90-degree-ish is not forced."""
    if len(path) <= 2:
        return path
    out = [path[0]]
    k = 0
    while k < len(path) - 1:
        nxt = k + 1
        for m in range(len(path) - 1, k + 1, -1):
            if _los(blocked, path[k], path[m]):
                nxt = m
                break
        out.append(path[nxt])
        k = nxt
    return out


# ---------------------------------------------------------------- the routing run
ROLAND_NETS = ("GNDPWR", "+9V", "/+18V MAXIMUM", "/-18V MAXIMUM")
NET_W = {"/DC_VIN": 0.6, "/DC_SW1": 0.6, "/DC_SW2": 0.6, "Net-(D203-A)": 0.6, "/DC_BST": 0.6, "/DC_NEG": 0.6,
         "+9V": 0.6, "Net-(D206-A2)": 0.6, "Net-(C221-Pad1)": 0.6, "GNDPWR": 0.5, "/+18V MAXIMUM": 0.5,
         "/-18V MAXIMUM": 0.5, "Net-(U202-EN)": 0.5, "Net-(U203-EN)": 0.5, "/DC_RTN": 0.5}
SIGNAL_W = 0.25               # R27 (user 16.11): 0.25 mm tracks inside the block for signals
POWER_MIN_W = 0.5              # brief: power nets >= 0.5 mm, signals >= 0.25 (board rule: 0.4 is the smallest track)
# R31 (user): the only power-net tracks under 0.5 mm, each named by net and the pad it ends on: EN of U203 to pin 5
# (0.25 mm, no current; pins 5 and 8 are both EN, the track passes between the pads of C216) and the eFuse GND link
# to R207.2 (0.4 mm, the smallest GND width of the board set; between the DC_NEG lane and the /DC_VIN column, only the
# eFuse quiescent current)
NARROW_OK = {("Net-(U203-EN)", "U203", "5"), ("GNDPWR", "R207", "2")}
VIA_COST = {"GNDPWR": 1.5, "default": 4.0}     # mm of track a new via is worth (existing Roland holes are free)


def net_order(nets):
    first = ["/DC_SW1", "/DC_SW2", "Net-(D203-A)", "/DC_VIN", "/DC_BST", "/DC_NEG", "Net-(D206-A2)", "Net-(C221-Pad1)",
             "+9V", "Net-(U202-EN)", "Net-(U203-EN)", "/+18V MAXIMUM", "/-18V MAXIMUM", "/DC_RTN"]
    rest = sorted(n for n in nets if n not in first and n != "GNDPWR")
    return [n for n in first if n in nets] + rest + (["GNDPWR"] if "GNDPWR" in nets else [])


def via_sites(ctx, G, net, blocked_d, drills):
    """Cells where a new via (VIA_D) of `net` may stand: inside the Roland copper of the same net on B (the via ring
    within it: nothing narrowed or moved), >= 0.5 mm from other B copper, F clear, drill-to-drill >= 0.25 mm."""
    cv2 = G.cv2
    bn = ctx.bcopper.get(net)
    m = np.zeros_like(G.owner, np.uint8)
    if bn is None or bn.is_empty:
        return m.astype(bool)
    G._fill(m, bn.buffer(-VIA_D / 2 - 0.02), 1)
    oth = np.zeros_like(G.owner, np.uint8)
    for n, g in ctx.bcopper.items():
        if n != net:
            G._fill(oth, g, 1)
    dob = cv2.distanceTransform((1 - oth).astype(np.uint8), cv2.DIST_L2, 5) * G.res
    ok = m.astype(bool) & (dob >= CLEAR + VIA_D / 2 + 0.05) & (blocked_d >= CLEAR + VIA_D / 2 + 0.04)
    ok &= (G.edge_dist >= EDGE_CLEAR + VIA_D / 2 + 0.05) & (G.mh_dist >= MH_TRACK_R + VIA_D / 2)
    yy, xx = np.mgrid[0:G.ny, 0:G.nx]
    for (x, y, dr) in drills:
        i, j = G.P((x, y))[::-1]
        r = (HOLE_CLEAR + VIA_DRILL / 2 + dr / 2 + 0.05) / G.res
        i0, i1, j0, j1 = int(max(0, i - r - 1)), int(min(G.ny, i + r + 2)), int(max(0, j - r - 1)), int(min(G.nx, j + r + 2))
        sub = np.hypot(yy[i0:i1, j0:j1] - i, xx[i0:i1, j0:j1] - j) < r
        ok[i0:i1, j0:j1] &= ~sub
    return ok


def _mask(G, g):
    m = np.zeros_like(G.owner, np.uint8)
    G._fill(m, g, 1)
    return m.astype(bool)


def route(ctx, pp, log=print, order=None, transit=None, max_box=8.0):
    """Route the block on F.Cu.  transit: bare Roland holes kept drilled as F->B transitions (nets of ROLAND_NETS).
    -> route dict (tracks, vias, escapes, undrilled_holes, failed)."""
    rt0 = pp.get("route", {})
    pads = block_pads(ctx, pp)
    esc = escape_polys(ctx, pp, pads)
    esc_of = {(e["ref"], e["pin"]): e for e in esc}
    boxes = [shp_box(*b) for b in pp["block_boxes"]]
    area = unary_union(boxes)
    if transit is None:                               # a bare Roland hole of a needed net, clear of the block's pads
        pu = unary_union([q["poly"] for q in pads] + [e["poly"] for e in esc])
        transit = {h["id"] for h in ctx.bare() if not h["j_end"] and h["net"] in ROLAND_NETS and area.contains(Point(*h["xy"]))
                   and Point(*h["xy"]).buffer(h["d"] / 2).distance(pu) >= 0.3}
    transit = set(transit) - set(rt0.get("no_transit", []))
    undr0 = {h["id"] for h in ctx.bare() if not h["j_end"] and h["id"] not in transit and area.contains(Point(*h["xy"]))}
    G = Grid(ctx)
    for net, g, what in roland_f(ctx, undr0):
        G.paint(g, net)
    for q in pads:
        G.paint(q["poly"], q["net"] or f"nc:{q['ref']}.{q['num']}")
    for e in esc:
        G.paint(e["poly"], e["net"])
    drills = [(h["xy"][0], h["xy"][1], h["drill"]) for h in ctx.holes if h["id"] not in undr0] + \
             [(v["xy"][0], v["xy"][1], v["drill"]) for v in ctx.jvias]
    tracks, vias, failed = [], [], []
    for t in rt0.get("fixed", []):                    # hand tracks (kept as they are)
        tracks.append(dict(t, fixed=True))
        G.paint(LineString(t["pts"]).buffer(t["w"] / 2, quad_segs=8), t["net"])
    for v in rt0.get("fixed_vias", []):
        vias.append(dict(v, fixed=True))
        G.paint(Point(*v["xy"]).buffer(VIA_D / 2, quad_segs=16), v["net"])
        drills.append((v["xy"][0], v["xy"][1], VIA_DRILL))
    by_net = collections.defaultdict(list)
    gref = set(rt0.get("gnd_route_refs", [])) if "gnd_route_refs" in rt0 else None
    for q in pads:
        if q["net"] and not q["net"].startswith("unconnected-"):
            if q["net"] == "GNDPWR" and gref is not None and q["ref"] not in gref:
                continue
            by_net[q["net"]].append(q)
    roland_rings = collections.defaultdict(list)
    for h in ctx.holes:
        if h["id"] not in undr0 and h["net"] in ROLAND_NETS:
            roland_rings[h["net"]].append(h)
    used_holes = set()
    nlist = [n for n in (order or net_order(set(by_net))) if n not in set(rt0.get("skip_nets", []))]
    for net in nlist:
        w = NET_W.get(net, SIGNAL_W)
        widths = [w] + ([POWER_MIN_W] if w > POWER_MIN_W else [])
        for wi, w in enumerate(widths):
            ok, res = _route_net(ctx, G, net, w, by_net[net], esc_of, roland_rings.get(net, []), drills, max_box,
                                 [t for t in tracks if t["net"] == net], vias, guides=rt0.get("guides", {}).get(net),
                                 anchors=rt0.get("anchors", {}).get(net))
            if ok or wi == len(widths) - 1:
                break
        tracks += res["tracks"]
        vias += res["vias"]
        used_holes |= res["holes"]
        for v in res["vias"]:
            drills.append((v["xy"][0], v["xy"][1], VIA_DRILL))
        if not ok:
            failed.append({"net": net, "w": w, "why": res["why"]})
        log and log(f"  {net:28s} w {w}  {'ok' if ok else 'FAILED: ' + res['why']}  tracks {len(res['tracks'])} vias {len(res['vias'])}")
    return {"tracks": tracks, "vias": vias, "failed": failed, "used_holes": sorted(used_holes), "transit": sorted(transit),
            "grid": G}


def _route_net(ctx, G, net, w, pads, esc_of, rings, drills, max_box, fixed_tracks, all_vias, guides=None, anchors=None):
    """One net: the pads (or their escape ends) joined into a tree; a ROLAND_NETS net also reaches the Roland copper
    (an existing hole ring of the net, else a new via on its copper).  Paints what it lays."""
    blocked, dmap = G.blocked(net, w)
    near = CLEAR + w / 2 + 0.45
    cost = np.clip((near - dmap) / 0.45, 0.0, 1.0) * 0.8          # up to +80 % next to other copper
    out = {"tracks": [], "vias": [], "holes": set(), "why": ""}
    terms = []
    for q in pads:
        e = esc_of.get((q["ref"], q["num"]))
        g = q["poly"].union(e["poly"]) if e else q["poly"]
        m = _mask(G, g) & ~blocked
        c = e["end"] if e else q["xy"]
        terms.append({"name": f"{q['ref']}.{q['num']}", "mask": m, "c": c, "g": g})
    for k_, xy_ in enumerate(anchors or []):           # external ends (lanes leaving the module): like a pad
        g = Point(*xy_).buffer(0.15)
        terms.append({"name": f"anchor{k_}@{xy_[0]:.1f},{xy_[1]:.1f}", "mask": _mask(G, g) & ~blocked, "c": list(xy_), "g": g})
    if any(not t["mask"].any() for t in terms):
        out["why"] = "no free cell at " + ",".join(t["name"] for t in terms if not t["mask"].any())
        return False, out
    tree = np.zeros_like(blocked)
    for t in fixed_tracks:
        tree |= _mask(G, LineString(t["pts"]).buffer(t["w"] / 2)) & ~blocked
    roland = net in ROLAND_NETS
    vsite = None
    if roland:
        rm = np.zeros_like(blocked)
        for h in rings:
            rm |= _mask(G, Point(*h["xy"]).buffer(h["d"] / 2)) & ~blocked
        for v in all_vias:
            if v["net"] == net:
                rm |= _mask(G, Point(*v["xy"]).buffer(VIA_D / 2)) & ~blocked
        vsite = via_sites(ctx, G, net, dmap, drills)
    lay = []

    def lay_path(path, end_via):
        pts = smooth(path, blocked)
        xy = [G.xy(p) for p in pts]
        if len(xy) >= 2 and not (len(xy) == 2 and xy[0] == xy[1]):
            tr = {"id": f"{net}#{len(lay)}", "net": net, "w": w, "pts": xy}
            out["tracks"].append(tr)
            g = LineString(xy).buffer(w / 2, quad_segs=8)
            G.paint(g, net)
            lay.append(g)
        if end_via:
            v = {"id": f"v{len(all_vias) + len(out['vias'])}", "net": net, "xy": xy[-1], "d": VIA_D, "drill": VIA_DRILL}
            out["vias"].append(v)
            G.paint(Point(*xy[-1]).buffer(VIA_D / 2, quad_segs=16), net)
            drills.append((xy[-1][0], xy[-1][1], VIA_DRILL))
        return pts

    def window(*cs):
        a = np.array([G.P(c)[::-1] for c in cs])
        r = max_box / G.res
        return (int(max(0, a[:, 0].min() - r)), int(max(0, a[:, 1].min() - r)), int(min(G.ny - 1, a[:, 0].max() + r)),
                int(min(G.nx - 1, a[:, 1].max() + r)))

    def tmask(t):
        return t["mask"]
    gmask = np.zeros_like(blocked)
    for gd in guides or []:                         # hand waypoints: a chain laid first (start at a pad of the net)
        pts_ = [tuple(x) for x in gd]
        cur = _mask(G, Point(*pts_[0]).buffer(0.12)) & ~blocked
        if not cur.any():
            out["why"] = f"guide start {pts_[0]} blocked"
            return False, out
        for q_ in pts_[1:]:
            tg = _mask(G, Point(*q_).buffer(0.12)) & ~blocked
            if not tg.any():
                out["why"] = f"guide point {q_} blocked"
                return False, out
            path, _ = astar(blocked, cur, tg, [(*G.P(q_)[::-1], 0.0)], box=window(pts_[0], q_), cost=cost)
            if path is None:
                out["why"] = f"guide {pts_[0]} -> {q_} no way"
                return False, out
            lay_path(path, False)
            gmask = (gmask | (_mask(G, lay[-1]) & ~blocked)) if lay else (gmask | tg)
            cur = tg
    if gmask.any():                                  # the guide is one more terminal (it must touch the pads' tree)
        terms.append({"name": "guide", "mask": gmask, "c": list(guides[0][0]), "g": None})
    if net == "GNDPWR":
        # each pad: to the nearest GND (a ring of a Roland GND hole, laid GND copper, a new via on Roland GND)
        tree |= rm
        for t in sorted(terms, key=lambda t: t["c"][0]):
            if (t["mask"] & tree).any():
                tree |= t["mask"]
                continue
            hp = []
            path, isv = astar(blocked, t["mask"], tree, hp, via_ok=vsite, via_cost=VIA_COST["GNDPWR"] / G.res,
                              box=window(t["c"]), cost=cost)
            if path is None:
                path, isv = astar(blocked, t["mask"], tree, hp, via_ok=vsite, via_cost=VIA_COST["GNDPWR"] / G.res,
                                  box=window(t["c"]) if False else None)
            if path is None:                               # left to the GND pour on F (checked by KiCad DRC)
                out.setdefault("gnd_by_pour", []).append(t["name"])
                continue
            pts = lay_path(path, isv)
            tree |= t["mask"]
            for g in lay[-1:]:
                tree |= _mask(G, g) & ~blocked
            if isv:
                vsite &= ~_mask(G, Point(*G.xy(pts[-1])).buffer(VIA_D + 0.3))
                tree |= _mask(G, Point(*G.xy(pts[-1])).buffer(VIA_D / 2)) & ~blocked
            _hit_rings(G, rings, pts, out)
        return True, out
    # other nets: a tree over the pads (Prim, nearest first), then (Roland nets) one way to the Roland copper
    roland_joined = []
    if terms:
        tree |= terms[0]["mask"]
        done = [terms[0]]
        rest = terms[1:]
        while rest:
            rest.sort(key=lambda t: min(math.hypot(t["c"][0] - d["c"][0], t["c"][1] - d["c"][1]) for d in done))
            t = rest.pop(0)
            if (t["mask"] & tree).any():
                tree |= t["mask"]
                done.append(t)
                continue
            hp = [(*G.P(d["c"])[::-1], 0.0) for d in done]
            path, _ = astar(blocked, t["mask"], tree, hp, box=window(t["c"], *[d["c"] for d in done]), cost=cost)
            if path is None:
                path, _ = astar(blocked, t["mask"], tree, hp, cost=cost)
            if path is None and roland:                      # a pad of a Roland net may join through the Roland copper
                path, isv = astar(blocked, t["mask"], rm, [(*G.P(h["xy"])[::-1], h["d"] / 2 / G.res) for h in rings],
                                  via_ok=vsite, via_cost=VIA_COST["default"] / G.res, cost=cost)
                if path is not None:
                    pts = lay_path(path, isv)
                    _hit_rings(G, rings, pts, out)
                    roland_joined.append(t["name"])
                    done.append(t)
                    continue
            if path is None:
                out["why"] = f"{t['name']}: no way to {','.join(d['name'] for d in done)}"
                return False, out
            lay_path(path, False)
            tree |= t["mask"] | (_mask(G, lay[-1]) & ~blocked) if lay else t["mask"]
            done.append(t)
    if roland:
        if (tree & rm).any() or roland_joined:
            return True, out
        hp = [(*G.P(h["xy"])[::-1], h["d"] / 2 / G.res) for h in rings]
        path, isv = astar(blocked, tree, rm, hp, via_ok=vsite, via_cost=VIA_COST["default"] / G.res, cost=cost)
        if path is None:
            out["why"] = "no way to the Roland copper"
            return False, out
        pts = lay_path(path, isv)
        _hit_rings(G, rings, pts, out)
    return True, out


def _hit_rings(G, rings, pts, out):
    if not pts:
        return
    end = Point(*G.xy(pts[-1]))
    for h in rings:
        if end.distance(Point(*h["xy"])) <= h["d"] / 2 + 1e-6:
            out["holes"].add(h["id"])


# ---------------------------------------------------------------- placement checks
def check_place(ctx, pp, undr=None, pad_clear=0.25):
    """Courtyards inside the board, off the placed courtyards, MH1's disc (r 4.5) and each other; pads off the kept
    Roland F copper (rings, J wires) by pad_clear.  -> list of problems."""
    probs = []
    cy = courtyards(ctx, pp)
    keep = ctx.mh1.buffer(4.5)
    inner = ctx.edge.buffer(-0.3)
    undr = undr if undr is not None else {h["id"] for h in ctx.bare() if not h["j_end"]}
    rf = roland_f(ctx, undr)
    refs = list(cy)
    for i, r in enumerate(refs):
        g = cy[r]
        if not inner.contains(g):
            probs.append(f"{r}: courtyard off the board (edge 0.3)")
        if g.intersection(keep).area > 1e-4:
            probs.append(f"{r}: courtyard in the MH1 disc ({g.intersection(keep).area:.2f} mm2)")
        for o, og in ctx.courts.items():
            if o != "MH1" and g.intersection(og).area > 1e-4:
                probs.append(f"{r}: courtyard overlaps {o} ({g.intersection(og).area:.2f} mm2)")
        for r2 in refs[i + 1:]:
            a = g.intersection(cy[r2]).area
            if a > 1e-4:
                probs.append(f"{r}: courtyard overlaps {r2} ({a:.2f} mm2)")
    for q in block_pads(ctx, pp):
        for net, g, what in rf:
            if net != q["net"] and q["poly"].distance(g) < pad_clear:
                probs.append(f"{q['ref']}.{q['num']}: pad {q['poly'].distance(g):.2f} mm from {what} ({net})")
    return probs


def legalize(ctx, pp, fixed=(), iters=400, gap=0.02, log=None):
    """Push overlapping courtyards apart (axis-aligned rectangles; minimal translation), off the placed courtyards,
    off MH1's disc (r 4.5) and inside the board (edge 0.3).  Moves pp["parts"] in place; returns remaining problems."""
    fixed = set(fixed)
    def rect(p):
        b = O.courtyard_poly({"xy": p["xy"], "rot": p["rot"]}, ctx.facts[p.get("lib") or ctx.fpid[p["ref"]]]["courtyard"]).bounds
        return list(b)
    obst = [list(g.bounds) for r, g in ctx.courts.items() if r != "MH1"]
    mh = np.asarray(ctx.mh1.coords[0])
    inner = ctx.edge.buffer(-0.3)
    for it in range(iters):
        moved = False
        R = {p["ref"]: rect(p) for p in pp["parts"]}
        for i, p in enumerate(pp["parts"]):
            if p["ref"] in fixed:
                continue
            a = R[p["ref"]]
            push = np.zeros(2)
            others = [R[q["ref"]] for q in pp["parts"] if q is not p] + obst
            for b in others:
                ox = min(a[2], b[2]) - max(a[0], b[0])
                oy = min(a[3], b[3]) - max(a[1], b[1])
                if ox > -gap and oy > -gap:
                    ca, cb = (a[0] + a[2]) / 2, (b[0] + b[2]) / 2
                    da, db = (a[1] + a[3]) / 2, (b[1] + b[3]) / 2
                    if ox < oy:
                        push[0] += (ox + gap) * (1 if ca >= cb else -1) * 0.5
                    else:
                        push[1] += (oy + gap) * (1 if da >= db else -1) * 0.5
            # MH1 disc: nearest point of the rectangle to the centre
            nx, ny = min(max(mh[0], a[0]), a[2]), min(max(mh[1], a[1]), a[3])
            d = math.hypot(nx - mh[0], ny - mh[1])
            if d < 4.5 + gap:
                v = np.array([nx - mh[0], ny - mh[1]]) if d > 1e-6 else np.array([(a[0] + a[2]) / 2 - mh[0], (a[1] + a[3]) / 2 - mh[1]])
                v = v / (np.linalg.norm(v) + 1e-9)
                push += v * (4.5 + gap - d)
            g = shp_box(*a)
            if not inner.contains(g):
                c = g.centroid
                q = inner.exterior.interpolate(inner.exterior.project(c))
                if not inner.contains(c):
                    push += np.array([q.x - c.x, q.y - c.y]) * 1.0
                else:
                    out = g.difference(inner)
                    oc = out.centroid
                    push += np.array([c.x - oc.x, c.y - oc.y]) / (np.hypot(c.x - oc.x, c.y - oc.y) + 1e-9) * 0.05
            if np.linalg.norm(push) > 1e-6:
                p["xy"] = [round(p["xy"][0] + float(push[0]), 3), round(p["xy"][1] + float(push[1]), 3)]
                moved = True
        if not moved:
            break
    return check_place(ctx, pp)


def route_iter(ctx, pp, tries=4, log=print, order=None, shuffle=0):
    """route() with re-ordering: nets that failed go first on the next try; the try with the fewest failures wins."""
    order = order or net_order({q["net"] for q in block_pads(ctx, pp) if q["net"] and not q["net"].startswith("unconnected-")})
    best = None
    for k in range(tries):
        log and log(f"-- try {k + 1}: {len(order)} nets")
        rt = route(ctx, pp, log=log, order=order)
        if best is None or len(rt["failed"]) < len(best["failed"]):
            best = rt
        if not rt["failed"]:
            break
        bad = [f["net"] for f in rt["failed"]]
        if shuffle:                                       # keep the first `shuffle` nets (lanes), shuffle the rest
            import random
            rnd = random.Random(k)
            head, tail = order[:shuffle], [n for n in order[shuffle:] if n not in bad]
            rnd.shuffle(tail)
            order = head + [n for n in bad if n not in head] + tail
        else:
            order = bad + [n for n in order if n not in bad]
    return best


# ---------------------------------------------------------------- simulated-annealing placement of a module
def _rect(f, xy, rot, grow=0.0):
    x0, y0, x1, y1 = f["courtyard"]
    pts = np.array([O.lib_xy({"xy": xy, "rot": rot}, {"xy": [x, y]}) for x, y in ((x0, y0), (x1, y1))])
    return np.array([pts[:, 0].min() - grow, pts[:, 1].min() - grow, pts[:, 0].max() + grow, pts[:, 1].max() + grow])


def _ov(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def anneal(ctx, pp, refs, region_box, fixed=(), iters=20000, seed=1, step=1.0, net_w=None, anchors=None, T0=3.0,
           keep_circles=(), log=None, grow=0.2, extra_rects=()):
    """Place `refs` inside region_box [x0, y0, x1, y1]: cost = weighted half-perimeter wire length of their nets
    (+ anchors {net: [(x, y)]}) + 50 x overlap area of the grown courtyards (each other, placed courtyards, extra_rects,
    MH1's disc r 4.5) + 50 x area outside the box + 20 per pad centre within (r + 0.9) of a kept Roland F ring
    (keep_circles: [(x, y, r)]).  Moves: shift, rotate 90, swap.  Courtyards are axis-aligned (rotations of 90)."""
    import random
    rnd = random.Random(seed)
    net_w = net_w or {}
    anchors = anchors or {}
    fixed = set(fixed)
    parts = {p["ref"]: p for p in pp["parts"]}
    mov = [r for r in refs if r not in fixed]
    facts = {r: ctx.facts[parts[r].get("lib") or ctx.fpid[r]] for r in parts}
    RB = np.asarray(region_box, float)
    obst = [np.array(g.bounds) for r, g in ctx.courts.items() if r != "MH1"] + [np.asarray(e, float) for e in extra_rects]
    obst = [o for o in obst if _ov(o, RB + np.array([-3, -3, 3, 3])) > 0]
    mh = np.asarray(ctx.mh1.coords[0])
    kc = np.asarray(keep_circles, float).reshape(-1, 3)
    nets = collections.defaultdict(list)
    for r in parts:
        for num, n in ctx.nets_of[r].items():
            if n and n != "GNDPWR" and not n.startswith("unconnected-"):
                nets[n].append((r, num))
    lpad = {r: [(q["num"], q["xy"]) for q in facts[r]["pads"] if q["attr"] == "smd" and "F.Cu" in q["layers"]]
            for r in parts}
    rel = [n for n in nets if any(r in refs for r, _ in nets[n])]
    pad_of = {}

    def pads(r):
        p = parts[r]
        return {num: O.lib_xy({"xy": p["xy"], "rot": p["rot"]}, {"xy": xy}) for num, xy in lpad[r]}
    P_ = {r: pads(r) for r in parts}
    R_ = {r: _rect(facts[r], parts[r]["xy"], parts[r]["rot"], grow) for r in parts}

    def hpwl(n):
        pts = [P_[r][k] for r, k in nets[n] if k in P_[r]] + [np.asarray(a, float) for a in anchors.get(n, [])]
        if len(pts) < 2:
            return 0.0
        a = np.array(pts)
        return float((a[:, 0].max() - a[:, 0].min()) + (a[:, 1].max() - a[:, 1].min())) * net_w.get(n, 1.0)
    nets_of_ref = {r: [n for n in rel if any(rr == r for rr, _ in nets[n])] for r in parts}

    def pen(r):
        a = R_[r]
        out = (a[2] - a[0]) * (a[3] - a[1]) - _ov(a, RB)
        s = 50.0 * out
        for o in obst:
            s += 50.0 * _ov(a, o)
        for o in parts:
            if o != r:
                s += 25.0 * _ov(a, R_[o])
        nx, ny = min(max(mh[0], a[0]), a[2]), min(max(mh[1], a[1]), a[3])
        d = math.hypot(nx - mh[0], ny - mh[1])
        if d < 4.5 + grow:
            s += 50.0 * (4.5 + grow - d) * 3
        if len(kc):
            for xy in P_[r].values():
                dd = np.hypot(kc[:, 0] - xy[0], kc[:, 1] - xy[1]) - kc[:, 2]
                s += 20.0 * float(np.sum(dd < 0.9))
        return s

    def total():
        return sum(hpwl(n) for n in rel) + sum(pen(r) for r in refs)
    cur = total()
    best = (cur, {r: (list(parts[r]["xy"]), parts[r]["rot"]) for r in refs})
    for it in range(iters):
        T = T0 * (1 - it / iters) + 0.01
        r = rnd.choice(mov)
        olds = {r: (list(parts[r]["xy"]), parts[r]["rot"])}
        kind = rnd.random()
        if kind < 0.7:
            s = step * (0.2 + T / T0)
            parts[r]["xy"] = [olds[r][0][0] + rnd.gauss(0, s), olds[r][0][1] + rnd.gauss(0, s)]
        elif kind < 0.85:
            parts[r]["rot"] = (olds[r][1] + rnd.choice((90, 180, 270))) % 360
        else:
            r2 = rnd.choice(mov)
            if r2 == r:
                continue
            olds[r2] = (list(parts[r2]["xy"]), parts[r2]["rot"])
            parts[r]["xy"], parts[r2]["xy"] = list(olds[r2][0]), list(olds[r][0])
        affected = set(olds)
        aff_nets = set(n for k in affected for n in nets_of_ref[k])
        before = sum(hpwl(n) for n in aff_nets) + sum(pen(k) for k in affected)
        save = {k: (P_[k], R_[k]) for k in affected}
        olds_after = {k: (list(parts[k]["xy"]), parts[k]["rot"]) for k in affected}
        for k in affected:                                     # 'before' must use the old state
            parts[k]["xy"], parts[k]["rot"] = olds[k]
        before = sum(hpwl(n) for n in aff_nets) + sum(pen(k) for k in affected)
        for k in affected:
            parts[k]["xy"], parts[k]["rot"] = olds_after[k]
            P_[k] = pads(k)
            R_[k] = _rect(facts[k], parts[k]["xy"], parts[k]["rot"], grow)
        after = sum(hpwl(n) for n in aff_nets) + sum(pen(k) for k in affected)
        # pair overlaps are counted twice (once per part) in pen(); that is fine for the delta
        d = after - before
        if d <= 0 or rnd.random() < math.exp(-d / T):
            cur += d
            if cur < best[0] - 1e-9:
                best = (cur, {k: (list(parts[k]["xy"]), parts[k]["rot"]) for k in refs})
        else:
            for k in affected:
                parts[k]["xy"], parts[k]["rot"] = olds[k]
                P_[k], R_[k] = save[k]
        if log and it % 10000 == 0:
            log(f"   anneal {it}: cost {cur:.1f} best {best[0]:.1f}")
    for k, (xy, rt_) in best[1].items():
        parts[k]["xy"] = [round(xy[0], 3), round(xy[1], 3)]
        parts[k]["rot"] = rt_
    return best[0]


# ---------------------------------------------------------------- the result -> data/power-place.json
POUR_BOXES = [  # local GND pour on F.Cu (Roland mm): converter area, lanes, corner, area right of MH1
    (84.35, 265.95, 98.45, 298.15), (72.8, 295.55, 84.4, 298.6), (81.45, 298.0, 84.35, 303.6),
    (81.45, 303.0, 101.2, 319.6), (55.0, 295.55, 72.8, 316.9), (63.9, 316.0, 77.0, 321.5), (72.0, 304.6, 81.45, 308.3),
    (84.3, 297.9, 94.6, 302.3),   # R28b/R29: strip under the converter down to D8.2 (Roland GND hole); /DC_VIN passes
                                  # south of D8.2 (R29), so the converter's GND reaches Roland GND through D8.2
    (75.8, 298.0, 81.5, 304.7)]   # R31: strip west of the /DC_VIN column (DC_NEG lane moved to x 75.5) -> eFuse GND link


def pour_outline(ctx):
    g = unary_union([shp_box(*b) for b in POUR_BOXES]).intersection(ctx.edge.buffer(-EDGE_CLEAR - 0.05))
    g = g.difference(ctx.mh1.buffer(MH_TRACK_R))
    g = g.buffer(0)
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda p: p.area)
    return [[round(x, 4), round(y, 4)] for x, y in list(g.exterior.coords)[:-1]]


def finalize(ctx, pp, rt, status="разводка 6b2-route"):
    """Undrilled holes (R26): bare Roland holes (no part pin, no J end) under a block courtyard or within 0.5 mm of block
    copper, unless used as a transition (F->B) by a block track.  Escapes become F.Cu zones, the GND pour a zone."""
    pads = block_pads(ctx, pp)
    esc = escape_polys(ctx, pp, pads)
    cop = [q["poly"] for q in pads] + [e["poly"] for e in esc]
    cop += [LineString(t["pts"]).buffer(t["w"] / 2) for t in rt["tracks"]]
    cop += [Point(*v["xy"]).buffer(v.get("d", VIA_D) / 2) for v in rt["vias"]]
    cu = unary_union(cop).buffer(0.5)
    cy = unary_union(list(courtyards(ctx, pp).values()))
    used = set(rt.get("used_holes", []))
    undr = []
    for h in ctx.bare():
        if h["j_end"] or h["id"] in used:
            continue
        ring = Point(*h["xy"]).buffer(h["d"] / 2)
        if ring.intersects(cy) or ring.intersects(cu):
            undr.append(h["id"])
    merged = collections.defaultdict(list)                 # one zone per (part, net): KiCad flags same-net zones that overlap
    for e in esc:
        merged[(e["ref"], e["net"])].append(e)
    zones = []
    esc_tracks = []                                        # R27: escapes are ordinary tracks (0.25 mm), not zones
    pose = {p["ref"]: p for p in pp["parts"]}
    for e in pp.get("route", {}).get("escapes", []):
        p = pose[e["ref"]]
        f = ctx.facts[p.get("lib") or ctx.fpid[p["ref"]]]
        lq = next(x for x in f["pads"] if x["num"] == str(e["pin"]) and x["attr"] == "smd" and "F.Cu" in x["layers"])
        pts = [O.lib_xy({"xy": p["xy"], "rot": p["rot"]}, {"xy": [lq["xy"][0] + dx, lq["xy"][1] + dy]}).tolist()
               for dx, dy in [[0.0, 0.0]] + e["pts"]]
        net = ctx.nets_of[e["ref"]].get(str(e["pin"]))
        if net in SHARED_NETS:                             # GND strip pin 5 -> EP: a zone (track widths of RB apply)
            g = LineString(pts).buffer(e.get("w", 0.25) / 2, cap_style=2, join_style=2)
            zones.append({"id": f"esc-{e['ref']}-{e['pin']}", "net": net, "priority": 6,
                          "outline": [list(map(float, q)) for q in list(g.exterior.coords)[:-1]]})
            continue
        esc_tracks.append({"id": f"esc-{e['ref']}-{e['pin']}", "net": net, "w": SIGNAL_W,
                           "pts": [[round(x, 4), round(y, 4)] for x, y in pts]})
    zones.append({"id": "gnd-pour", "net": "GNDPWR", "outline": pour_outline(ctx), "priority": 3})
    all_tr = join_tees([{k: t[k] for k in ("id", "net", "w", "pts")} for t in rt["tracks"]] + esc_tracks)
    route = {"tracks": all_tr,
             "vias": [{k: v[k] for k in ("id", "net", "xy", "d", "drill")} for v in rt["vias"]],
             "zones": zones, "undrilled_holes": sorted(undr), "transitions": sorted(used),
             "escapes": pp.get("route", {}).get("escapes", []), "guides": pp.get("route", {}).get("guides", {}),
             "gnd_route_refs": pp.get("route", {}).get("gnd_route_refs", []), "failed": rt.get("failed", [])}
    return route


MODULES = {  # where each part of the block sits (report / pictures)
    "converter (над D8, x 84-98, y 266-298)": ["U201", "L201", "L202", "D202", "C205", "C202", "R201", "C203", "R202", "C204",
                                             "R203", "C206", "R204", "R206", "C207", "R205", "C210", "C208", "D203",
                                             "L203", "C209", "C201"],
    "LDO+ / LDO- (угол T1, над медью GND Roland)": ["U202", "R208", "C211", "C212", "C213", "C214", "R210", "R211",
                                                   "D204", "U203", "R209", "C215", "C216", "C217", "C218", "R212",
                                                   "R213", "D205", "R207"],
    "eFuse (справа от MH1, x 81-101, y 303-320)": ["U204", "F201", "D206", "C220", "R214", "R215", "R216", "R217", "C219",
                                                  "C221", "L204"],
}


def save(ctx, placement, route, status="разводка 6b2-route", path=POWER_PLACE):
    """placement {ref: [x, y, rot]} + route -> data/power-place.json (draft_parts of 13a kept)."""
    old = pp_load() if path.exists() else {}
    mod = {r: m for m, rs in MODULES.items() for r in rs}
    parts = []
    for r in sorted(placement, key=lambda r: (list(MODULES).index(mod[r]), r)):
        x, y, rot = placement[r][:3]
        e = {"ref": r, "fpid": ctx.syms[r]["footprint"], "side": "F", "xy": [round(float(x), 3), round(float(y), 3)],
             "rot": float(rot), "where": mod[r]}
        if r in LIB_OVERRIDE:
            e["lib"] = LIB_OVERRIDE[r]
        parts.append(e)
    doc = {"frame": "roland_mm", "task": "6b2-route", "status": status,
           "what": "блок питания 6b-2 (52 SMD) на стороне F: расстановка и разводка F.Cu (Task 6b2-route); "
                   "R26 (2A): неиспользуемые отверстия Roland под блоком не сверлятся (медь Roland на B остаётся)",
           "modules": MODULES, "parts": parts, "draft_parts": old.get("draft_parts", []), "route": route,
           "rules": {"clearance_mm": CLEAR, "track_widths_mm": NET_W, "signal_w_mm": 0.4, "via": [VIA_D, VIA_DRILL],
                     "escape_w_mm": 0.25, "gnd": "местная заливка GND на F (зона gnd-pour) + via на медь GND Roland "
                                                 "+ отверстия GND Roland (C4.2, D8.2 ...)"},
           "inputs": {O.B._rel(p_): O.B._sha(p_) for p_ in (DATA / "variants.json", DATA / "placement.json",
                                                           O.BUILD, O.SCH)}}
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    return doc


# ---------------------------------------------------------------- pictures after a build (scan / B.Cu now / F.Cu block)
PIECES = [("T1-corner", 64.0, 306.0, 11.0), ("eFuse", 91.0, 311.0, 10.0), ("converter", 91.4, 282.0, 16.5)]


def pictures(out_dir=OUT, ctx=None):
    """work/task-6b2-route/pictures/: overview of the block (x 54-102, y 264-336) and pieces: scan 300 dpi | B.Cu of the
    built board after the fill (Roland copper; undrilled holes as copper only) | F.Cu of the block (pads, tracks, vias,
    escapes, GND pour outline, courtyards) over B.Cu shown light."""
    import cv2
    from . import origpics as OP, register, geom, board as Bd
    out_dir = pathlib.Path(out_dir)
    pic = out_dir.parent / "pictures"
    pic.mkdir(parents=True, exist_ok=True)
    doc = _j(out_dir / "orig.doc.json")
    facts = _j(out_dir / "libs.json")
    cp = Bd.kicad_copper(out_dir / "orig.kicad_pcb", out_dir / "orig.copper.json")
    warp = register.Warp.load()
    gray = cv2.medianBlur(geom.load_scan(), 3)
    ctx = ctx or Ctx()
    pp = pp_load()
    res = {}
    for name, cx, cy, half in [("overview", 78.0, 300.0, 24.0)] + PIECES:
        fr = OP.Frame([cx - half, cy - half, cx + half, cy + half], warp, pad_px=0)
        S = 2 if name == "overview" else 4
        a, b_, c_, m = OP.panels(gray, cp, doc, facts, fr, S, labels=(name != "overview"),
                                 special={p["ref"] for p in pp["parts"]})
        f_path = pic / f"_f-{name}.png"
        render(ctx, pp, f_path, bx=(cx - half, cy - half, cx + half, cy + half), S=a.shape[1] / (2 * half), labels=True)
        f_img = cv2.imread(str(f_path))
        f_img = cv2.resize(f_img, (a.shape[1], a.shape[0]))
        f_path.unlink()
        sep = np.full((a.shape[0], 8, 3), 255, np.uint8)
        trip = np.hstack([a, sep, b_, sep, f_img])
        trip = OP._title(trip, f"{name}: x {cx - half:.0f}-{cx + half:.0f}, y {cy - half:.0f}-{cy + half:.0f} mm Roland | scan | "
                               f"B.Cu now (Roland copper, block courtyards orange) | F.Cu block (approx. warp-free)")
        p_ = pic / f"{name}.png"
        cv2.imwrite(str(p_), trip)
        res[name] = str(p_)
    (pic / "pictures.json").write_text(json.dumps(res, indent=1))
    return res


SHARED_NETS = ("GNDPWR", "+9V", "/+18V MAXIMUM", "/-18V MAXIMUM")


def block_nets(pp=None):
    """Nets that exist only inside the block (board names), from power-place parts and the locked netlist."""
    pp = pp if pp is not None else pp_load()
    return sorted({t["net"] for t in pp.get("route", {}).get("tracks", [])} - set(SHARED_NETS))


def patch_generated_dru(path, pp=None):
    """R27 (user 16.11): 0.25 mm tracks allowed for the block's own nets -- in the GENERATED .kicad_dru only: the RB
    track-width-set assertion skips those nets, a block rule allows 0.25 (and the RB set); plus the HVSSOP-8 rule."""
    path = pathlib.Path(path)
    t = path.read_text()
    nets = block_nets(pp)
    cond = " || ".join("A.NetName == '%s'" % n for n in nets) or "false"
    old = """(condition "A.Type == 'Track' || A.Type == 'Arc'")"""
    if nets and t.count(old) == 1:
        t = t.replace(old, '(condition "(A.Type == \'Track\' || A.Type == \'Arc\') && !(%s)")' % cond)
        t += ("\n# Task 6b2-route, R27 (user 16.11.2026): 0.25 mm tracks inside the power block (its own nets only); "
              "move into sh101-synth-rb-orig.kicad_dru at the final.\n"
              '(rule "6b2 block track width"\n  (condition "(A.Type == \'Track\' || A.Type == \'Arc\') && (%s)")\n'
              "  (constraint track_width (min 0.25mm)))\n" % cond +
              '(rule "6b2 block track width set"\n  (condition "(A.Type == \'Track\' || A.Type == \'Arc\') && (%s)")\n'
              "  (constraint assertion \"A.Width == 0.25mm || A.Width == 0.4mm || A.Width == 0.5mm || A.Width == 0.6mm || "
              "A.Width == 0.8mm || A.Width == 1mm\"))\n" % cond)
    t += HVSSOP_RULE
    path.write_text(t)


def join_tees(tracks):
    """KiCad joins tracks only at their end points: a track that ends on the middle of another track of its net gets
    that point inserted into the other track (and its end moved onto the line), so the T is a real junction."""
    import copy
    tracks = copy.deepcopy(tracks)
    by_net = collections.defaultdict(list)
    for t in tracks:
        by_net[t["net"]].append(t)
    for net, ts in by_net.items():
        for a in ts:
            for end in (0, -1):
                e = np.asarray(a["pts"][end], float)
                for b in ts:
                    if b is a:
                        continue
                    pts = [np.asarray(q, float) for q in b["pts"]]
                    if any(np.hypot(*(e - q)) < 1e-3 for q in pts):
                        continue
                    hit = None
                    for k in range(len(pts) - 1):
                        p0, p1 = pts[k], pts[k + 1]
                        d = p1 - p0
                        L2 = float(d @ d)
                        if L2 < 1e-12:
                            continue
                        s = float((e - p0) @ d) / L2
                        if 0.0 < s < 1.0:
                            proj = p0 + s * d
                            if np.hypot(*(e - proj)) <= b["w"] / 2 + 1e-6:
                                hit = (k, proj)
                                break
                    if hit:
                        k, proj = hit
                        q = [round(float(proj[0]), 4), round(float(proj[1]), 4)]
                        b["pts"].insert(k + 1, q)
                        if end == 0:
                            a["pts"].insert(0, q)
                        else:
                            a["pts"].append(q)
                        break
    return tracks


def gnd_groups(ctx, pp, route):
    """Simulated GND pour on F (outline minus other copper + 0.2) united with the block's GND copper -> groups;
    each: (polygon, GND pads, connected to Roland GND?)."""
    undr = set(route["undrilled_holes"])
    pads = block_pads(ctx, {**pp, "route": route})
    other, gnd = [], []
    for q in pads:
        (gnd if q["net"] == "GNDPWR" else other).append(q["poly"])
    for t in route["tracks"]:
        (gnd if t["net"] == "GNDPWR" else other).append(LineString(t["pts"]).buffer(t["w"] / 2))
    for v in route["vias"]:
        (gnd if v["net"] == "GNDPWR" else other).append(Point(*v["xy"]).buffer(v["d"] / 2))
    for z in route["zones"]:
        if z["id"] != "gnd-pour":
            (gnd if z["net"] == "GNDPWR" else other).append(Polygon(z["outline"]))
    rg = []
    for net, g, what in roland_f(ctx, undr):
        (rg if net == "GNDPWR" else other).append(g)
    pour = Polygon(next(z for z in route["zones"] if z["id"] == "gnd-pour")["outline"])
    fill = pour.difference(unary_union(other).buffer(CLEAR + 0.02)).buffer(-0.06).buffer(0.06)
    rgu = unary_union(rg) if rg else Point(0, 0).buffer(0)
    vias = unary_union([Point(*v["xy"]).buffer(v["d"] / 2) for v in route["vias"] if v["net"] == "GNDPWR"])
    U = unary_union([fill] + gnd + rg)
    out = []
    for p in getattr(U, "geoms", [U]):
        names = [f"{q['ref']}.{q['num']}" for q in pads if q["net"] == "GNDPWR" and q["poly"].intersects(p)]
        out.append({"poly": p, "pads": names, "roland": p.intersects(rgu) or p.intersects(vias)})
    return out


def gnd_links(ctx, pp, route, log=print, widths=(0.5, 0.4), any_group=True):
    """Join every GND group that holds a block pad but no Roland GND (via/ring) to one that has it: a GND track on F
    (or a new via on Roland GND copper).  Updates route in place."""
    for it in range(30):
        groups = [g for g in gnd_groups(ctx, pp, route) if g["pads"]]
        bad = [g for g in groups if not g["roland"]]
        if not bad:
            return []
        g0 = max(bad, key=lambda g: len(g["pads"]))
        ok = False
        for w in widths:
            G = Grid(ctx)
            undr = set(route["undrilled_holes"])
            for net, g, what in roland_f(ctx, undr):
                G.paint(g, net)
            for q in block_pads(ctx, pp):
                G.paint(q["poly"], q["net"] or "nc")
            for t in route["tracks"]:
                G.paint(LineString(t["pts"]).buffer(t["w"] / 2), t["net"])
            for v in route["vias"]:
                G.paint(Point(*v["xy"]).buffer(v["d"] / 2), v["net"])
            for z in route["zones"]:
                if z["id"] != "gnd-pour":
                    G.paint(Polygon(z["outline"]), z["net"])
            blocked, dmap = G.blocked("GNDPWR", w)
            src = _mask(G, g0["poly"]) & ~blocked
            tgt = np.zeros_like(blocked)
            for g in groups:
                if g is not g0 and (g["roland"] or any_group):
                    tgt |= _mask(G, g["poly"]) & ~blocked
            drills = [(h["xy"][0], h["xy"][1], h["drill"]) for h in ctx.holes if h["id"] not in undr] + \
                     [(v["xy"][0], v["xy"][1], v["drill"]) for v in route["vias"]]
            vs = via_sites(ctx, G, "GNDPWR", dmap, drills)
            path, isv = astar(blocked, src, tgt, [], via_ok=vs, via_cost=VIA_COST["GNDPWR"] / G.res)
            if path is None:
                continue
            pts = smooth(path, blocked)
            xy = [G.xy(p) for p in pts]
            if len(xy) >= 2:
                route["tracks"].append({"id": f"GNDPWR#link{it}", "net": "GNDPWR", "w": w, "pts": xy})
            if isv:
                route["vias"].append({"id": f"vg{it}", "net": "GNDPWR", "xy": xy[-1], "d": VIA_D, "drill": VIA_DRILL})
            log and log(f"  GND link {it}: {g0['pads']} -> {'via' if isv else 'GND'} w {w}, {len(xy)} pts")
            ok = True
            break
        if not ok:
            log and log(f"  GND link: no way for {g0['pads']}")
            return [g["pads"] for g in bad]
    return ["?"]


def net_components(ctx, pp, route, net):
    """Copper of one net (block pads, tracks, vias, zones; Roland F rings for shared nets) -> touching groups."""
    items = [q["poly"] for q in block_pads(ctx, pp) if q["net"] == net]
    items += [LineString(t["pts"]).buffer(t["w"] / 2) for t in route["tracks"] if t["net"] == net]
    items += [Point(*v["xy"]).buffer(v["d"] / 2) for v in route["vias"] if v["net"] == net]
    items += [Polygon(z["outline"]) for z in route["zones"] if z["net"] == net and z["id"] != "gnd-pour"]
    if net in SHARED_NETS:
        items += [g for n, g, w in roland_f(ctx, set(route["undrilled_holes"])) if n == net]
    u = unary_union([g.buffer(0.001) for g in items])
    return list(getattr(u, "geoms", [u]))


def net_links(ctx, pp, route, net, log=print, widths=None):
    """Join the copper groups of a block net that the router left apart (a track between the nearest groups)."""
    widths = widths or ([NET_W[net], POWER_MIN_W] if NET_W.get(net, SIGNAL_W) >= 0.5 else [SIGNAL_W])
    pads_all = block_pads(ctx, pp)
    for it in range(10):
        comps = [c_ for c_ in net_components(ctx, pp, route, net)
                 if any(q["poly"].intersects(c_) for q in pads_all if q["net"] == net)]
        if len(comps) <= 1:
            return True
        comps.sort(key=lambda g: -g.area)
        src_g, tgt_g = comps[1], comps[0]
        done = False
        for w in widths:
            G = Grid(ctx)
            undr = set(route["undrilled_holes"])
            for n_, g, what in roland_f(ctx, undr):
                G.paint(g, n_)
            for q in pads_all:
                G.paint(q["poly"], q["net"] or "nc")
            for t in route["tracks"]:
                G.paint(LineString(t["pts"]).buffer(t["w"] / 2), t["net"])
            for v in route["vias"]:
                G.paint(Point(*v["xy"]).buffer(v["d"] / 2), v["net"])
            for z in route["zones"]:
                if z["id"] != "gnd-pour":
                    G.paint(Polygon(z["outline"]), z["net"])
            blocked, dmap = G.blocked(net, w)
            path, _ = astar(blocked, _mask(G, src_g) & ~blocked, _mask(G, tgt_g) & ~blocked, [])
            if path is None:
                continue
            xy = [G.xy(p) for p in smooth(path, blocked)]
            if len(xy) < 2:
                xy = xy * 2
            route["tracks"].append({"id": f"{net}#fix{it}", "net": net, "w": w, "pts": xy})
            log and log(f"  {net}: joined a group of {len(comps)} with a {w} mm track ({len(xy)} pts)")
            done = True
            break
        if not done:
            log and log(f"  {net}: groups stay apart ({len(comps)})")
            return False
    return False
