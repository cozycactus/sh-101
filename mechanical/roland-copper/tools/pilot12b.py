"""Task 12b (.venv): the pilot window x 200-300, y 150-222 fitted by rules -> adaptations/adaptations.json.

usage: pilot12b.py build      write adaptations/adaptations.json and work/t12b/cand/ (adapt.py on the base)
       pilot12b.py install    adapt.py base + adaptations/adaptations.json -> the candidate PCB (waits for KiCad)

Every rule is a function that emits ops into a fitlib.Editor; the op id names the rule and the site, the reason
names the 12a cause.  Order: net decisions -> site rules (PTA, R51, j11b, ...) -> cuts at non-source pads ->
narrowing (original geometry) -> links by the router -> pruning.  Re-running gives the same file.
"""
import collections
import hashlib
import json
import math
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import fitlib as fl  # noqa: E402
from shapely.geometry import LineString, Point, Polygon, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

WORK = ROOT / "work"
T12 = WORK / "t12"
BASE = T12 / "base.kicad_pcb"
GEOM = WORK / "t12b" / "base_geom.json"
OUT = ROOT / "adaptations" / "adaptations.json"
CAND = ROOT / "candidate" / "sh101-control" / "sh-101_control_board.kicad_pcb"
WIN = (200.0, 150.0, 300.0, 222.0)
WBOX = box(*WIN)
KPY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"

REPLACED = {f"RV{i}" for i in range(9, 26)} | {"S2", "S3", "SW4", "SW5", "S6", "S7", "D37"}
CONNECTORS = {"J1", "J2", "J4", "J5", "J6", "J11", "J7", "J8", "J20"}
SLIDERS = {f"RV{i}" for i in range(10, 26)}
# Controller 2026-11-07: the tile will connect to the synth board directly; J7, J8, J20 and the 16 /SWB_* nets are
# removed from the control board in Task 5h.  No adaptation is spent on them: no cut or narrowing at their pads,
# no via moved off them (j11b), no link of a /SWB_* net.  Their pads stay router keep-outs, so no new copper of
# this task crosses them; the DRC items they still cause are counted apart as "removed in 5h".
REMOVED_5H = {"J7", "J8", "J20"}


def category(ref):
    if ref in REPLACED:
        return "replaced"
    if ref in CONNECTORS:
        return "connector"
    if ref.startswith("H") and ref[1:].isdigit():
        return "mount"
    return "kept"


# --- loading -------------------------------------------------------------------------------------------------------

def base_geom():
    """pcbnew dump of the base's pads and footprints (pads do not change in Task 12)."""
    if not GEOM.exists():
        import drc_triage as dt
        GEOM.parent.mkdir(parents=True, exist_ok=True)
        pcb = dt.setup_project(GEOM.parent / "base_scratch", pcb_src=BASE)
        dt.kicad_py("dump", pcb, GEOM)
    return json.loads(GEOM.read_text())


def load_pads(geom):
    pads = []
    for p in geom["pads"]:
        shapes = {}
        for ly, rings in p["poly"].items():
            polys = [Polygon(r) for r in rings if len(r) >= 3]
            if polys:
                shapes[ly] = unary_union([q if q.is_valid else q.buffer(0) for q in polys])
        npth = p["attr"] == 3
        if not shapes and npth:
            shapes = {}
        pads.append(fl.Pad(uuid=p["uuid"], ref=p["ref"], num=p["num"], net=p["net"], at=tuple(p["at"]),
                           shapes=shapes, drill=max(p["drill"]), npth=npth))
    return pads


class Ctx:
    def __init__(self):
        text = BASE.read_text()
        want = (BASE.with_name(BASE.name + ".sha256")).read_text().split()[0]
        got = hashlib.sha256(text.encode()).hexdigest()
        if got != want:
            raise SystemExit(f"base sha256 {got} != {want}")
        self.base_sha = got
        self.geom = base_geom()
        self.pads = load_pads(self.geom)
        self.fps = {f["ref"]: f for f in self.geom["footprints"]}
        self.ed = fl.Editor(text, self.pads, seed="t12b")
        import drc_triage as dt
        self.board = dt.Board(text, self.geom, json.loads((WORK / "copper.json").read_text()),
                              json.loads((WORK / "nets.json").read_text()))
        self.union = {u: i.get("union") for u, i in self.board.info.items() if i["cls"] in ("track", "jumper", "via", "zone")}
        tri = json.loads((T12 / "triage.json").read_text())
        if tri["base_sha256"] != got:
            raise SystemExit("triage.json is not for this base")
        self.renet = {x["union"]: x for x in tri["renet"]}
        self.padcat = {p.uuid: category(p.ref) for p in self.pads}
        self.pad_by = {(p.ref, p.num): p for p in self.pads}
        self.log = collections.defaultdict(list)
        self.links = []

    def frame(self, ref):
        cy = self.fps[ref]["courtyard"][0]
        return Polygon(cy)

    def union_items(self, un, live=True):
        return [u for u in (self.ed.items if live else self.board.info) if self.union.get(u) == un]


def in_scope(it, margin=0.5):
    if it.kind == "zone":
        return Polygon(it.outline).intersects(WBOX)
    return it.shape().intersects(WBOX.buffer(margin))


# --- clearance model (what DRC will see, approximately) -------------------------------------------------------------

def conflicts(ed, uuids=None, pads_too=True, region=WBOX):
    """[(gap, item uuid, other key, layer)] for live segments / vias (in `uuids` or the region) closer than CLEAR to
    copper of another net on a shared layer (two net-less items are not checked, as in KiCad)."""
    out = []
    items = ed.items
    cand = uuids if uuids is not None else [u for u, it in items.items() if it.kind != "zone" and in_scope(it)]
    for u in cand:
        it = items.get(u)
        if it is None or it.kind == "zone":
            continue
        g = it.shape()
        for key, og in ed.near(g, fl.CLEAR):
            if key[0] == "item":
                if key[1] == u:
                    continue
                o = items[key[1]]
                if o.kind == "zone":
                    continue
                if o.net == it.net or (not o.net and not it.net):
                    continue
                shared = set(o.layers) & set(it.layers)
            else:
                if not pads_too:
                    continue
                p = ed.pads[key[1]]
                if p.ref in REMOVED_5H or key[2] not in it.layers or (p.net == it.net and p.net):
                    continue
                shared = {key[2]}
            if not shared:
                continue
            d = g.distance(og)
            if d < fl.CLEAR - 1e-4:
                out.append((round(d, 4), u, key, sorted(shared)[0]))
    return out


# --- rules -----------------------------------------------------------------------------------------------------------

def gate_nets(cx):
    """R49: copper at a replaced part's original terminal hole carries that terminal's schematic net.  -> {union:
    net} for net-less unions within 1.3 mm of a hole in the window (the land radius) (unions that two different nets claim are left
    out and logged)."""
    term = json.loads((WORK / "replaced_nets.json").read_text())["terminals"]
    claim = collections.defaultdict(set)
    for t in term:
        if not t.get("schematic_net") or not WBOX.buffer(2).contains(Point(t["xy_board"])):
            continue
        hole = Point(t["xy_board"])
        for key, g in cx.ed.near(hole, 1.3):
            if key[0] == "item":
                it = cx.ed.items[key[1]]
                if it.net == "" and cx.union.get(it.uuid) is not None:
                    claim[cx.union[it.uuid]].add(t["schematic_net"])
    out = {}
    for un, nets in claim.items():
        if len(nets) == 1:
            out[un] = next(iter(nets))
        else:
            cx.log["gate_two_nets"].append((un, sorted(nets)))
    return out


def decide_netless(cx, overrides):
    """Net-less unions with copper in the window: overrides first ({union: (net | None = delete | 'keep', why)}),
    then the R49 gate (copper at a replaced part's original hole), then the 12a triage re-net list."""
    ed = cx.ed
    gate = gate_nets(cx)
    unions = collections.defaultdict(list)
    for u, it in list(ed.items.items()):
        if it.net == "" and in_scope(it):
            unions[cx.union.get(u)].append(u)
    for un in sorted(unions, key=lambda x: (x is None, x if x is not None else 0)):
        if un is None:
            continue
        if un in overrides:
            dec, why = overrides[un]
        elif un in gate:
            dec, why = gate[un], "R49 gate: copper at a replaced part's original terminal hole"
        else:
            r = cx.renet.get(un)
            dec = (r["net"] or next(iter(r["candidates"]))) if r and r["decision"] == "renet" else "keep"
            why = "12a triage re-net list" if dec != "keep" else "no net evidence"
        if dec is None:
            with ed.op(f"DEL-u{un}", "netless_multinet", _where(ed, unions[un])):
                for u in cx.union_items(un):
                    ed.remove(u)
        elif dec != "keep":
            with ed.op(f"NET-u{un}", "netless_multinet", _where(ed, unions[un])):
                for u in cx.union_items(un):
                    ed.renet(u, dec)
        cx.log["netless"].append({"union": un, "decision": dec if dec else "delete", "why": why})


def _where(ed, uuids):
    pts = []
    for u in uuids:
        it = ed.items.get(u)
        if it is None:
            continue
        pts += [it.a, it.b] if it.kind == "segment" else ([it.at] if it.kind == "via" else it.outline[:1])
    if not pts:
        return (0, 0)
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


PTA = [f"RV{i}" for i in list(range(10, 22)) + [24]]


def pta_geometry(cx, ref):
    """Frame, pads, lugs and the two pin bands of a PTA3043 (bottom: pins 1/2 + lower lugs, top: pin 3 + upper
    lugs), from the footprint on the board."""
    fr = cx.frame(ref)
    x0, y0, x1, y1 = fr.bounds
    pads = {p.num: p for p in cx.pads if p.ref == ref and p.num}
    lugs = sorted([p for p in cx.pads if p.ref == ref and not p.net], key=lambda p: p.at[1])
    lug_r = max(max(g.bounds[2] - g.bounds[0] for g in p.shapes.values()) for p in lugs) / 2
    mid = (y0 + y1) / 2
    low = [p for p in lugs if p.at[1] > mid]
    high = [p for p in lugs if p.at[1] < mid]
    bottom = box(x0, min(p.at[1] for p in low) - lug_r - 1.0, x1, y1)
    top = box(x0, y0, x1, max(p.at[1] for p in high) + lug_r + 1.0)
    return {"frame": fr, "bbox": (x0, y0, x1, y1), "pads": pads, "lugs": lugs, "bottom": bottom, "top": top,
            "pin_nets": {"bottom": {pads["1"].net, pads["2"].net}, "top": {pads["3"].net}}}


def pta_rules(cx):
    """PTA3043 sites (rules pta_crossing, rv12_pad_crossings; 12b):
    1. net-less copper inside a pin band is removed (old lands, pieces of the original 38 mm slider's pins);
    2. the original lands of the pins (copper within 1.4 mm of each old hole) are removed, whatever their net,
       so the new pin links have room; the lanes leaving them stay;
    3. every B.Cu lane of another net (not the band's pin nets) that enters a pin band is cut over the frame's
       x-range widened by 0.7 mm, so its ends can take a via outside the frame; the router later joins the two
       ends on F.Cu round the frame end (F.Cu and vias are kept out of every frame, B.Cu of foreign nets out of
       the pin bands);
    4. the original slider's centre land (a net-less zone inside the frame) is removed."""
    ed = cx.ed
    term = {t["key"]: t for t in json.loads((WORK / "replaced_nets.json").read_text())["terminals"]}
    cx.pta = {}
    for ref in PTA:
        if ref not in cx.fps or not WBOX.contains(Point(cx.fps[ref]["at"])):
            continue
        g = pta_geometry(cx, ref)
        cx.pta[ref] = g
        x0, y0, x1, y1 = g["bbox"]
        for side in ("bottom", "top"):
            band = g[side]
            # 1 + 3
            cut_box = box(x0 - 0.7, band.bounds[1], x1 + 0.7, band.bounds[3])
            for key, geom in ed.near(band, 0.0):
                if key[0] != "item":
                    continue
                it = ed.items.get(key[1])
                if it is None:
                    continue
                if it.net == "" and it.kind in ("segment", "via"):
                    with ed.op(f"PTA-{ref}-{side}-netless", "netless_multinet", band.centroid.coords[0]):
                        ed.remove(it.uuid)
                    continue
                if it.kind == "segment" and it.layer == "B.Cu" and it.net not in g["pin_nets"][side]:
                    if LineString([it.a, it.b]).intersects(band):
                        with ed.op(f"PTA-{ref}-{side}-lanes", "part_pinout", band.centroid.coords[0]):
                            ed.cut_at(it.uuid, cut_box)
            # 2
            pins = ("1", "2") if side == "bottom" else ("3",)
            for pin in pins:
                t = term.get(f"{ref}.{pin}")
                if not t:
                    continue
                land = Point(t["xy_board"]).buffer(1.4, 32)
                for key, geom in ed.near(land, 0.0):
                    if key[0] != "item":
                        continue
                    it = ed.items.get(key[1])
                    if it is None or it.kind != "segment":
                        continue
                    with ed.op(f"PTA-{ref}-old-land-{pin}", "part_pinout", t["xy_board"]):
                        ed.cut_at(it.uuid, land)
        # 4
        for u, it in list(ed.items.items()):
            if it.kind == "zone" and not it.net and g["frame"].contains(Polygon(it.outline).centroid):
                with ed.op(f"PTA-{ref}-centre-land", "netless_multinet", Polygon(it.outline).centroid.coords[0]):
                    ed.remove(u)


def cut_at_nonsource_pads(cx):
    """part_pinout / connector_shift: copper of another net (or none) that comes within CLEAR of a pad that is not a
    net source (replaced part, connector, mounting hole, any pad without a net) is cut at the CLEAR circle round
    that pad (pad shape + CLEAR + w / 2).  Kept parts' pads are net sources: their clashes are narrowed instead,
    unless the track overlaps the pad."""
    ed = cx.ed
    for p in sorted(cx.pads, key=lambda p: (p.ref, p.num, p.at)):
        if not WBOX.buffer(2).contains(Point(p.at)) or p.ref in REMOVED_5H:
            continue
        src = cx.padcat[p.uuid] == "kept" and p.net
        for ly, sh in p.shapes.items():
            for key, g in ed.near(sh, fl.CLEAR + 0.01):
                if key[0] != "item":
                    continue
                it = ed.items.get(key[1])
                if it is None or it.kind != "segment" or it.layer != ly:
                    continue
                if it.net == p.net and p.net:
                    continue
                d = g.distance(sh)
                if src and d > 1e-6:
                    continue
                reason = {"replaced": "part_pinout", "connector": "connector_shift", "mount": "connector_shift",
                          "kept": "transfer_geometry"}[cx.padcat[p.uuid]]
                w_new = round(it.w - 2 * (fl.CLEAR - d + fl.SAFE), 3)
                if d > 1e-6 and w_new >= fl.MIN_W:          # narrowing keeps the original path
                    with ed.op(f"NARROW-{p.ref}.{p.num or 'x'}@{p.at[0]:.1f},{p.at[1]:.1f}", reason, p.at):
                        _narrow_near(ed, it.uuid, sh, w_new)
                    continue
                with ed.op(f"CUT-{p.ref}.{p.num or 'x'}@{p.at[0]:.1f},{p.at[1]:.1f}", reason, p.at):
                    ed.cut_at(it.uuid, sh.buffer(fl.CLEAR + it.w / 2 + fl.SAFE, 32))
        if p.drill > 0 and not p.shapes:                              # NPTH: hole clearance (0.4 at mounting holes)
            hole = Point(p.at).buffer(p.drill / 2, 32)
            for key, g in ed.near(hole, fl.CLEAR + 0.01):
                if key[0] != "item":
                    continue
                it = ed.items.get(key[1])
                if it is None or it.kind != "segment":
                    continue
                with ed.op(f"CUT-{p.ref}-hole", "connector_shift", p.at):
                    ed.cut_at(it.uuid, hole.buffer(fl.CLEAR + it.w / 2 + fl.SAFE, 32))


def r51_rv15(cx):
    """R51: RV15.1 is +5V on the sheet; the copper ties the old pin-1 land to GND through the bar and jumper 12.
    The bar (GNDPWR B.Cu from the old pin-1 land to jumper 12's lower via), jumper 12 (the GNDPWR F.Cu segment)
    and its two vias are removed; RV15.1 is then linked to +5V by the router.  Found by geometry (ids change with
    every pipeline rerun): the GNDPWR F.Cu segment with an end within 1.5 mm of the bar's east end."""
    ed = cx.ed
    t = {x["key"]: x for x in json.loads((WORK / "replaced_nets.json").read_text())["terminals"]}["RV15.1"]
    hole = Point(t["xy_board"])
    jump = [u for u, it in ed.items.items() if it.kind == "segment" and it.layer == "F.Cu" and it.net == "GNDPWR"
            and min(math.dist(it.a, hole.coords[0]), math.dist(it.b, hole.coords[0])) < 9.0 and WBOX.contains(Point(it.a))]
    if len(jump) != 1:
        raise SystemExit(f"R51: expected one GNDPWR jumper by RV15, found {len(jump)}")
    j = ed.items[jump[0]]
    low = j.a if j.a[1] > j.b[1] else j.b
    bar = box(min(hole.x, low[0]) - 0.5, min(hole.y, low[1]) - 1.2, max(hole.x, low[0]) + 1.2, max(hole.y, low[1]) + 1.2)
    with ed.op("R51-RV15.1", "pinout", t["xy_board"]):
        for u, it in list(ed.items.items()):
            if it.net != "GNDPWR":
                continue
            if u == j.uuid:
                ed.remove(u)
            elif it.kind == "via" and (math.dist(it.at, j.a) < 1e-3 or math.dist(it.at, j.b) < 1e-3):
                ed.remove(u)
            elif it.kind == "segment" and it.layer == "B.Cu" and bar.contains(Point(it.a)) and bar.contains(Point(it.b)):
                ed.remove(u)


def via_pass(cx):
    """jumper_via (R47): a via in the window that is closer than CLEAR to copper or a pad of another net (or none),
    or closer than HOLE_CLEAR to a hole, is removed, and the F.Cu jumper that ends on it is shortened until its end
    is CLEAR + 0.6 mm clear of what the via hit; the router then puts a via back on the jumper's own copper where
    the rules allow (never on a non-source pad)."""
    ed = cx.ed
    for u, it in sorted(ed.items.items()):
        if it.kind != "via" or not WBOX.contains(Point(it.at)):
            continue
        hit = []
        for key, g in ed.near(Point(it.at).buffer(it.size / 2), fl.CLEAR):
            if key[0] == "item":
                o = ed.items[key[1]]
                if key[1] == u or o.kind == "zone" or (o.net == it.net and it.net) or (not o.net and not it.net):
                    continue
                if o.kind == "segment" and (math.dist(o.a, it.at) < 1e-3 or math.dist(o.b, it.at) < 1e-3):
                    continue
                hit.append(g)
            else:
                p = ed.pads[key[1]]
                if p.ref not in REMOVED_5H and (p.net != it.net or not p.net):
                    hit.append(g)
        for p in ed.pads.values():
            if p.ref in REMOVED_5H:
                continue
            if p.drill > 0 and math.dist(p.at, it.at) < p.drill / 2 + it.size / 2 + fl.HOLE_CLEAR:
                hit.append(Point(p.at).buffer(p.drill / 2))
        if not hit:
            continue
        bad = unary_union(hit)
        with ed.op(f"VIA-{it.at[0]:.1f},{it.at[1]:.1f}", "jumper_via", it.at):
            ed.remove(u)
            for v, s in list(ed.items.items()):
                if s.kind == "segment" and s.layer == "F.Cu" and (math.dist(s.a, it.at) < 1e-3 or math.dist(s.b, it.at) < 1e-3):
                    ed.cut_at(v, bad.buffer(fl.CLEAR + 0.6 + s.w / 2))


def narrow_pass(cx, rounds=4):
    """original_geometry / transfer_geometry: a segment closer than CLEAR to another net's segment or a kept pad is
    narrowed over the stretch where it is closer than CLEAR + 0.05: new width = w - 2 * (deficit + SAFE), never
    below MIN_W; when the wider one cannot take the whole deficit the other one takes the rest."""
    ed = cx.ed
    unfixed = []
    for rnd in range(rounds):
        cs = conflicts(ed)
        cs = [c for c in cs if c[0] > 1e-4]                      # overlaps are not narrowing cases
        if not cs:
            break
        done = set()
        for gap, u, key, ly in sorted(cs):
            if u in done or u not in ed.items:
                continue
            it = ed.items[u]
            if it.kind != "segment":
                continue
            if key[0] == "item":
                o = ed.items.get(key[1])
                if o is None or key[1] in done:
                    continue
                osh = o.shape()
                ow = o.w if o.kind == "segment" else 0
            else:
                o, osh, ow = None, ed.pads[key[1]].shapes[key[2]], 0
            gap = it.shape().distance(osh)
            if gap >= fl.CLEAR - 1e-4:
                continue
            need = fl.CLEAR - gap + fl.SAFE
            mine = min(need, (it.w - fl.MIN_W) / 2)
            if o is not None and o.kind == "segment" and o.w > it.w:
                continue                                          # the wider one is handled from its side
            rest = need - mine
            if rest > 1e-6 and (o is None or o.kind != "segment" or (o.w - fl.MIN_W) / 2 < rest - 1e-9):
                unfixed.append((round(gap, 3), u, key))
                continue
            with ed.op(f"NARROW-{rnd}-{u[:8]}", "original_geometry", _mid(it)):
                if mine > 1e-6:
                    _narrow_near(ed, u, osh, round(it.w - 2 * mine, 3))
                if rest > 1e-6:
                    _narrow_near(ed, o.uuid, it.shape(), round(o.w - 2 * rest, 3))
            done.add(u)
            if o is not None:
                done.add(o.uuid)
    cx.log["narrow_unfixed"] = unfixed
    return unfixed


def _mid(it):
    return ((it.a[0] + it.b[0]) / 2, (it.a[1] + it.b[1]) / 2) if it.kind == "segment" else it.at


def _narrow_near(ed, u, other, w_new):
    it = ed.items[u]
    zone = other.buffer(fl.CLEAR + it.w / 2 + 0.05)
    line = LineString([it.a, it.b])
    inter = line.intersection(zone)
    if inter.is_empty:
        return [u]
    ds = [line.project(Point(c)) for g in getattr(inter, "geoms", [inter]) for c in g.coords]
    L = line.length
    t0, t1 = max(0.0, min(ds) - 0.05), min(L, max(ds) + 0.05)
    return ed.replace_seg(u, fl.narrow_parts(it.a, it.b, it.w, t0, t1, w_new))


# --- links (router) -----------------------------------------------------------------------------------------------

BOARD_POLY = box(39.4, 132.4, 562.4, 234.58)
STANDOFFS = json.loads((ROOT.parents[1] / "panels" / "standoffs.json").read_text())
POWER = {"+5V", "GNDPWR", "+14V", "-15V", "+15V", "GND", "-14V"}


def comp_geom(ed, comp):
    gs = []
    for u in comp:
        base = u.split("#")[0]
        if base in ed.items:
            it = ed.items[base]
            if it.kind == "zone":
                isl = fl.zone_fill(ed, it)
                k = int(u.split("#")[1]) if "#" in u else 0
                if k < len(isl):
                    gs.append((it.layer, isl[k]))
            else:
                for ly in it.layers:
                    gs.append((ly, it.shape()))
        elif base in ed.pads:
            for ly, g in ed.pads[base].shapes.items():
                gs.append((ly, g))
    return gs


def make_router(cx, net, bb, zones_hard=True, frames=True):
    ed = cx.ed
    r = fl.Router(bb, res=0.05, f_cost=4.0, via_cost=3.0)
    poly = bb.buffer(1.5)
    for key, g in ed.near(poly, 0.0):
        if key[0] == "item":
            it = ed.items[key[1]]
            if it.net == net and net:
                if it.kind == "via":
                    r.block_via(Point(it.at).buffer(it.drill / 2, 16), fl.HOLE_CLEAR)
                continue
            if it.kind == "zone":
                if zones_hard:
                    for isl in fl.zone_fill(ed, it):
                        if isl.intersects(poly):
                            r.block(it.layer, isl.intersection(poly.buffer(1)), fl.CLEAR)
                continue
            for ly in it.layers:
                r.block(ly, g, fl.CLEAR + fl.SAFE)
            if it.kind == "via":
                r.block_via(Point(it.at).buffer(it.drill / 2, 16), fl.HOLE_CLEAR)
        else:
            p = ed.pads[key[1]]
            if p.net != net or not p.net:
                r.block(key[2], g, fl.CLEAR + fl.SAFE)
    for p in ed.pads.values():
        if p.drill > 0 and poly.buffer(3).contains(Point(p.at)):
            hole = Point(p.at).buffer(p.drill / 2, 24)
            r.block_via(hole, fl.HOLE_CLEAR + fl.SAFE)
            if not p.shapes:                                        # NPTH (mounting holes: 0.4 like copper)
                for ly in fl.LAYERS:
                    r.block(ly, hole, fl.CLEAR + fl.SAFE)
    for ref, g in getattr(cx, "pta", {}).items():
        for side in ("bottom", "top"):
            if net not in g["pin_nets"][side] and g[side].intersects(poly):
                r.block("B.Cu", g[side], 0.0)
    if frames:
        for ref in SLIDERS:
            if ref not in cx.fps:
                continue
            fr = cx.frame(ref)
            if not fr.intersects(poly):
                continue
            own = [Point(q.at).buffer(1.3) for q in cx.pads if q.ref == ref and q.net == net and net]
            r.block("F.Cu", fr.difference(unary_union(own)) if own else fr, 0.0)
            r.block_via(fr, 0.0)
    outside = poly.difference(BOARD_POLY)
    if not outside.is_empty:
        for ly in fl.LAYERS:
            r.block(ly, outside, fl.EDGE_CLEAR + fl.SAFE)
        r.block_via(outside, fl.EDGE_CLEAR + fl.SAFE)
    for so in STANDOFFS:
        c = Point(so["x"], so["y"])
        if c.distance(poly) < 3:
            hole = c.buffer(so["d"] / 2, 32)
            for ly in fl.LAYERS:
                r.block(ly, hole, fl.CLEAR + fl.SAFE)
            r.block_via(hole, fl.CLEAR + fl.SAFE)
    return r


def route_pair(cx, net, ga, gb, widths, margin=4.0, oid=None, reason="conflict", allow_f=True):
    """Route one link between two copper sets [(layer, geom)] of the same net; -> added uuids or None."""
    from shapely.ops import nearest_points
    ua = unary_union([g for _, g in ga])
    ub = unary_union([g for _, g in gb])
    pa, pb = nearest_points(ua, ub)
    for m in (margin, margin * 2):
        bb = box(min(pa.x, pb.x) - m, min(pa.y, pb.y) - m, max(pa.x, pb.x) + m, max(pa.y, pb.y) + m)
        for zones_hard in (True, False):
            for w in widths:
                r = make_router(cx, net, bb, zones_hard=zones_hard)
                if not allow_f:
                    r.block("F.Cu", bb.buffer(2), 0.0)
                for ly, g in ga:
                    if g.intersects(bb):
                        r.source_geom(ly, g.intersection(bb))
                for ly, g in gb:
                    if g.intersects(bb):
                        r.target_geom(ly, g.intersection(bb))
                res = r.solve(w)
                if res is None:
                    continue
                ed = cx.ed
                with ed.op(oid or f"LINK-{net}-{pa.x:.1f},{pa.y:.1f}", reason, ((pa.x + pb.x) / 2, (pa.y + pb.y) / 2)):
                    out = [ed.add_seg(a, b, ww, ly, net) for a, b, ww, ly in res["segs"]]
                    out += [ed.add_via(v, net) for v in res["vias"]]
                cx.log["links"].append({"net": net, "at": [round(pa.x, 2), round(pa.y, 2)], "w": w,
                                        "vias": len(res["vias"]), "f": sum(1 for s in res["segs"] if s[3] == "F.Cu"),
                                        "zones_hard": zones_hard})
                cx.links.append({"net": net, "uuids": list(out),
                                 "geom": unary_union([ed.items[u].shape() for u in out])})
                return out
    cx.log["link_failed"].append({"net": net, "a": [round(pa.x, 2), round(pa.y, 2)], "b": [round(pb.x, 2), round(pb.y, 2)]})
    return None


def link_reason(cx, comps_pads):
    cats = {cx.padcat[u] for u in comps_pads}
    if "replaced" in cats:
        return "part_pinout"
    if "connector" in cats:
        return "connector_shift"
    return "conflict"


def connect_net(cx, net, region=WBOX, max_d=30.0, min_float_len=2.5):
    """Every component of `net` that has copper or a pad in the region is joined to the rest of the net:
    floating pieces (no pad) shorter than min_float_len are deleted, floating leaves of the distance MST are
    deleted, then candidate pairs are routed shortest first (Kruskal; a failed route tries the next pair)."""
    ed = cx.ed
    comps = fl.components(ed, net)
    if len(comps) <= 1:
        return []
    info = []
    for c in comps:
        gs = comp_geom(ed, c)
        if not gs:
            continue
        g = unary_union([x for _, x in gs])
        pads = [u for u in c if u in ed.pads]
        info.append({"c": c, "gs": gs, "g": g, "pads": pads, "inside": g.intersects(region)})
    if not any(i["inside"] for i in info):
        return []
    # floating pieces: short ones go
    for i in info:
        if not i["pads"] and i["inside"] and region.contains(i["g"]):
            segs = [ed.items[u] for u in i["c"] if u in ed.items and ed.items[u].kind == "segment"]
            if not any(ed.items[u.split('#')[0]].kind == "zone" for u in i["c"] if u.split('#')[0] in ed.items) \
                    and sum(math.dist(s.a, s.b) for s in segs) < min_float_len:
                with ed.op(f"DEL-stub-{net}", "netless_multinet", _where(ed, list(i["c"]))):
                    for u in i["c"]:
                        if u in ed.items:
                            ed.remove(u)
                i["gone"] = True
    info = [i for i in info if not i.get("gone")]
    n = len(info)
    pairs = []
    for a in range(n):
        for b in range(a + 1, n):
            if not (info[a]["inside"] or info[b]["inside"]):
                continue
            d = info[a]["g"].distance(info[b]["g"])
            if d <= max_d:
                pairs.append((round(d, 4), a, b))
    pairs.sort()
    # floating leaves of the Euclidean MST are not worth a link
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    deg = collections.Counter()
    for d, a, b in pairs:
        if find(a) != find(b):
            parent[find(a)] = find(b)
            deg[a] += 1
            deg[b] += 1
    for k, i in enumerate(info):
        has_zone = any(u.split("#")[0] in ed.items and ed.items[u.split("#")[0]].kind == "zone" for u in i["c"])
        if not i["pads"] and i["inside"] and deg[k] <= 1 and region.contains(i["g"]) and not has_zone:
            with ed.op(f"DEL-leaf-{net}", "netless_multinet", _where(ed, [u for u in i["c"] if u in ed.items])):
                for u in i["c"]:
                    if u.split("#")[0] in ed.items and "#" not in u:
                        ed.remove(u)
            i["gone"] = True
    keep = [k for k in range(n) if not info[k].get("gone")]
    parent = {k: k for k in keep}

    def find2(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    w0 = 0.6
    widths = [w0, 0.5, 0.4, 0.3]
    failed = []
    from shapely.ops import nearest_points
    for d, a, b in pairs:
        if a not in parent or b not in parent or find2(a) == find2(b):
            continue
        pa, pb = nearest_points(info[a]["g"], info[b]["g"])
        if not (region.buffer(1.0).contains(pa) or region.buffer(1.0).contains(pb)):
            continue                                    # a gap outside the window: Task 12c
        reason = link_reason(cx, info[a]["pads"] + info[b]["pads"])
        got = route_pair(cx, net, info[a]["gs"], info[b]["gs"], widths, reason=reason)
        if got:
            parent[find2(a)] = find2(b)
        else:
            failed.append((a, b, pa, pb))
    return [(net, pa, pb) for a, b, pa, pb in failed if find2(a) != find2(b)]


def connect_pass(cx, nets=None):
    ed = cx.ed
    if nets is None:
        nets = set()
        for u, it in ed.items.items():
            if it.net and it.kind != "zone" and in_scope(it, 0.0):
                nets.add(it.net)
        for p in cx.pads:
            if p.net and WBOX.contains(Point(p.at)):
                nets.add(p.net)
    zone_nets = {it.net for it in ed.items.values() if it.kind == "zone" and it.net}
    pin_nets = set()
    for g in getattr(cx, "pta", {}).values():
        pin_nets |= g["pin_nets"]["bottom"] | g["pin_nets"]["top"]
    open_ = []
    for net in sorted(nets, key=lambda n: (n not in pin_nets, n in zone_nets, n)):
        if net.startswith("/SWB_"):
            continue                                    # removed in Task 5h with J7 / J8 / J20
        open_ += connect_net(cx, net)
    for net, pa, pb in open_:
        if net not in zone_nets:                        # zone contacts are approximate (fill model): no rip-up
            rip_up(cx, net, pa, pb, exclude=zone_nets)


def rip_up(cx, net, pa, pb, margin=4.0, exclude=()):
    """A gap that stays open after the first pass: the links of other nets that this pass laid in its box are
    taken out, the net is linked first, then the other nets again.  Kept only if nothing is left open;
    otherwise everything the attempt laid is taken out and the other nets are linked again as before."""
    ed = cx.ed
    bb = box(min(pa.x, pb.x) - margin, min(pa.y, pb.y) - margin, max(pa.x, pb.x) + margin, max(pa.y, pb.y) + margin)
    victims = [L for L in cx.links if L["net"] != net and L["net"] not in exclude and L["geom"].intersects(bb)
               and any(u in ed.items for u in L["uuids"])]
    if not victims:
        return
    vnets = sorted({L["net"] for L in victims})

    def take_out(links):
        with ed.op("RIPUP", "conflict", (pa.x, pa.y)):
            for L in links:
                for u in L["uuids"]:
                    if u in ed.items:
                        ed.remove(u)
    take_out(victims)
    n0 = len(cx.links)
    left = connect_net(cx, net)
    for v in vnets:
        left += connect_net(cx, v)
    if left:
        take_out(cx.links[n0:])
        for v in vnets:
            connect_net(cx, v)
        cx.log["ripup"].append({"net": net, "at": [round(pa.x, 2), round(pa.y, 2)], "kept": False,
                                "victims": vnets})
    else:
        cx.log["ripup"].append({"net": net, "at": [round(pa.x, 2), round(pa.y, 2)], "kept": True,
                                "victims": vnets})


def free_ends(ed, it):
    """Ends of a live segment that touch no other copper of its net (net-less: no other net-less copper), no pad
    of its net and no zone outline of its net, on its layer."""
    out = []
    for e in (it.a, it.b):
        p = Point(e)
        hit = False
        for key, g in ed.near(p, 1e-3):
            if key[0] == "item":
                o = ed.items[key[1]]
                if key[1] == it.uuid or it.layer not in o.layers or o.net != it.net:
                    continue
                hit = True
                break
            pad = ed.pads[key[1]]
            if key[2] == it.layer and pad.net == it.net and it.net:
                hit = True
                break
        if not hit:
            out.append(e)
    return out


def _netless_piece(ed, u, max_len):
    """uuids of the net-less copper connected to segment u if all of it lies in the window, touches no pad and
    is at most max_len long; else None."""
    seen, todo, total = {u}, [u], 0.0
    while todo:
        v = todo.pop()
        it = ed.items[v]
        if it.kind != "segment" or not WBOX.contains(LineString([it.a, it.b])):
            return None
        total += math.dist(it.a, it.b)
        if total > max_len:
            return None
        for k, g in ed.near(it.shape(), 1e-3):
            if k[0] == "pad":
                if k[2] == it.layer:
                    return None
                continue
            o = ed.items[k[1]]
            if k[1] not in seen and not o.net and it.layer in o.layers:
                seen.add(k[1])
                todo.append(k[1])
    return sorted(seen)


def prune_pass(cx, max_len=3.0):
    """Dangling stubs inside the window (cut leftovers, debris): a segment with a free end is removed when the
    length already removed from that stub plus its own stays within max_len; repeated until nothing changes.
    Longer dead ends (original copper with no evidence) stay as they are."""
    ed = cx.ed
    taken = collections.Counter()
    owner = {}
    changed = True
    while changed:
        changed = False
        for u, it in sorted(ed.items.items()):
            if it.kind != "segment" or not WBOX.contains(LineString([it.a, it.b])):
                continue
            fe = free_ends(ed, it)
            if not fe:
                continue
            if not it.net:
                # net-less copper goes only as a whole short piece: a long net-less line can still carry the net
                # KiCad propagates onto it from a pad far away (union 4 -> S7.3), and trimming it moves the
                # ratsnest end
                piece = _netless_piece(ed, u, max_len)
                if piece is None:
                    continue
                with ed.op("PRUNE-netless", "netless_multinet", fe[0]):
                    for v in piece:
                        ed.remove(v)
                changed = True
                break
            chain = owner.get(u, u)
            L = math.dist(it.a, it.b)
            if taken[chain] + L > max_len:
                continue
            other = it.b if fe[0] == it.a else it.a
            # a leaf only: everything of its net that touches it touches it at the other end (a via or a link that
            # lands in the middle of the segment keeps it)
            touch = []
            for k, g in ed.near(it.shape(), 1e-3):
                if k[0] == "item":
                    o = ed.items[k[1]]
                    if k[1] == u or o.net != it.net or it.layer not in o.layers:
                        continue
                elif not (k[2] == it.layer and ed.pads[k[1]].net == it.net and it.net):
                    continue
                touch.append(g)
            if any(g.distance(Point(other)) > 1e-3 for g in touch):
                continue
            nxt = [k[1] for k, g in ed.near(Point(other), 1e-3) if k[0] == "item" and k[1] != u
                   and ed.items[k[1]].kind == "segment" and ed.items[k[1]].net == it.net]
            with ed.op(f"PRUNE-{it.net or 'netless'}", "netless_multinet" if not it.net else "conflict", fe[0]):
                ed.remove(u)
            taken[chain] += L
            if len(nxt) == 1:
                owner[nxt[0]] = chain
            changed = True


# --- output ----------------------------------------------------------------------------------------------------------

SCRATCH_PCB = WORK / "t12b" / "cand" / "sh-101_control_board.kicad_pcb"


def write(cx, target=SCRATCH_PCB):
    """adaptations/adaptations.json, then adapt.py base -> target (default: a scratch copy for DRC; `install`
    writes the candidate, waiting while any KiCad process runs, as adapt.py requires)."""
    import adapt
    ad = cx.ed.adaptations()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ad, indent=1) + "\n")
    target.parent.mkdir(parents=True, exist_ok=True)
    return apply_to(target, ad)


def apply_to(target, ad=None):
    import adapt
    import time
    if "candidate" in target.parts:
        for _ in range(900):                    # another plan's kicad-cli renders come and go; adapt.py refuses
            if not adapt.kicad_running():       # to write candidate/ while any KiCad process runs
                break
            time.sleep(2)
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "adapt.py"), str(BASE), str(OUT), str(target)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(r.stderr)
    print(r.stdout.strip())
    ad = ad if ad is not None else json.loads(OUT.read_text())
    reasons = collections.Counter(e["reason"] for e in ad)
    print(json.dumps({"adaptations": len(ad), "by_reason": dict(reasons)}, indent=1))
    return ad


def build():
    cx = Ctx()
    decide_netless(cx, OVERRIDES)
    r51_rv15(cx)
    pta_rules(cx)
    via_pass(cx)
    cut_at_nonsource_pads(cx)
    narrow_pass(cx)
    connect_pass(cx)
    narrow_pass(cx)
    prune_pass(cx)
    left = conflicts(cx.ed)
    print("links", len(cx.log["links"]), "failed", len(cx.log["link_failed"]), "rip-up", cx.log["ripup"])
    for f in cx.log["link_failed"]:
        print("  failed", f)
    print("own check: conflicts left", len(left), collections.Counter(round(c[0], 1) for c in left).most_common(8))
    write(cx)
    return cx


SILK_GAP = "one trace on the drawing, split only where a silk legend crosses it"
OVERRIDES = {
    # J2-Pin_4 runs from C61.2 along the bottom: y 216.3 -> under the P42-P48 row (union 611, between the "42" and
    # "48" legends) -> y 215 (495) -> jumper j11 up to the land at (250.3, 204.6) -> y 206.3 under the VR13 / VR14
    # legends (531, 527) -> the J2-Pin_4 lane by RV14 (x 275) -> P60.
    611: ("Net-(J2-Pin_4)", SILK_GAP + " (\"42\" / \"48\" contact legends)"),
    495: ("Net-(J2-Pin_4)", SILK_GAP + " (\"48\" legend; jumper j11)"),
    531: ("Net-(J2-Pin_4)", SILK_GAP + " (\"VR13\" legend)"),
    527: ("Net-(J2-Pin_4)", SILK_GAP + " (\"VR13\" / \"VR14\" legends)"),
    # the +5V lane from VR12 runs on under the "S4" legend (445) -> jumper 10 -> the Y land by VR13 (414) -> y 205.4
    # under the VR13 / VR14 legends (505) -> the +5V lane at x 275 (to RV15 / P61)
    445: ("+5V", SILK_GAP + " (\"S4\" legend)"),
    414: ("+5V", SILK_GAP + " (jumper 10, Y land by VR13)"),
    505: ("+5V", SILK_GAP + " (\"VR13\" / \"VR14\" legends)"),
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("build", "install"):
        raise SystemExit(__doc__)
    if sys.argv[1] == "build":
        build()
    else:
        apply_to(CAND)
