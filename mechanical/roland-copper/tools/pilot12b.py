"""Task 12b/12c (.venv): fit one window of the board by rules -> adaptations/<name>.json, merged into
adaptations/adaptations.json (the list adapt.py applies to the frozen base).

usage: pilot12b.py build [--name pilot] [--window x0 y0 x1 y1] [--stop-at <window>]
           registers the window in adaptations/windows.json, then (Task 12c) builds every registered window in
           registry order in one editor from the base: a finished window's copper inside its box (1 mm in) is
           frozen, its copper outside stays editable by the window that owns the place (seam rule; such an edit
           stays in the earlier window's entry).  Each window's entries -> adaptations/<window>.json, merged ->
           adaptations/adaptations.json, adapt.py + board_extras.py -> work/t12b/cand/ (a scratch copy for DRC).
           --stop-at: only the windows up to that one (a quicker look; the merged list then holds only those)
       pilot12b.py merge        adaptations/windows.json -> adaptations/adaptations.json
       pilot12b.py install      adapt.py base + adaptations/adaptations.json -> the candidate PCB (waits for KiCad)

Every rule is a function that emits ops into a fitlib.Editor; the op id names the rule and the site, the reason
names the 12a cause.  Order: net decisions -> site rules (R51, PTA) -> vias -> cuts at non-source pads ->
narrowing (original geometry) -> links (re-use of net-less original copper first, then the router) -> narrowing
-> pruning.  Re-running gives the same files.  Net overrides read from the drawing live in
adaptations/netless_overrides.json.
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
from shapely import affinity  # noqa: E402
from shapely.ops import unary_union  # noqa: E402
from board_extras import MOVES  # noqa: E402

WORK = ROOT / "work"
T12 = WORK / "t12"
BASE = T12 / "base.kicad_pcb"
GEOM = WORK / "t12b" / "base_geom.json"
ADIR = ROOT / "adaptations"
OUT = ADIR / "adaptations.json"                 # the merged list adapt.py applies
REGISTRY = ADIR / "windows.json"                # [{name, window, file}] in fitting order
OVERRIDES_FILE = ADIR / "netless_overrides.json"
CAND = ROOT / "candidate" / "sh101-control" / "sh-101_control_board.kicad_pcb"
PILOT = (200.0, 150.0, 300.0, 222.0)
WIN = PILOT
WBOX = box(*WIN)                                # the window being fitted (set_window); read at call time


def set_window(win):
    global WIN, WBOX
    WIN = tuple(float(v) for v in win)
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


EPS = -0.006             # a rule acts on a shortfall (gap < CLEAR - EPS): it never re-fires on its own output, whose
                         # model gaps are CLEAR + SAFE minus the polygon error of a buffered track (<= 0.002).
                         # Task 12c: -0.006, not 1e-4 - pad and track shapes are inscribed polygons (a 1.7 mm pad
                         # has 32 sides: 0.004 inside the circle), so a gap the model puts at 0.4030 is 0.3988 for
                         # KiCad (J4.6 / union 606 in window e1)


def live(ed, u):
    """A live item that this window may change: not copper of an earlier window (frozen, a fixed obstacle)."""
    return u in ed.items and u not in ed.frozen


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
        at = tuple(p["at"])
        if p["ref"] in MOVES:                           # R65: the resistor moves board_extras makes in the text
            dx, dy = MOVES[p["ref"]][1]
            at = (at[0] + dx, at[1] + dy)
            shapes = {ly: affinity.translate(g, dx, dy) for ly, g in shapes.items()}
        pads.append(fl.Pad(uuid=p["uuid"], ref=p["ref"], num=p["num"], net=p["net"], at=at,
                           shapes=shapes, drill=max(p["drill"]), npth=npth))
    return pads


class Ctx:
    def __init__(self, name="pilot", win=PILOT, earlier=()):
        set_window(win)
        self.name = name
        text = BASE.read_text()
        want = (BASE.with_name(BASE.name + ".sha256")).read_text().split()[0]
        got = hashlib.sha256(text.encode()).hexdigest()
        if got != want:
            raise SystemExit(f"base sha256 {got} != {want}")
        self.base_sha = got
        self.geom = base_geom()
        self.pads = load_pads(self.geom)
        self.fps = {f["ref"]: f for f in self.geom["footprints"]}
        self.ed = fl.Editor(text, self.pads, seed="t12b" if name == "pilot" else f"t12-{name}")
        self.ed.window = name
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
        for e in earlier:                               # earlier windows' entries, as they are (frozen)
            self.ed.replay(e)

    def next_window(self, name, win):
        """Task 12c sequential build: the same editor goes on to the next registered window.  The copper the
        finished window made inside its box (1 mm in from its edges) is frozen, a fixed obstacle; copper it made
        outside (a union it re-netted whole, a link that ran out of the box) stays editable by the window that owns
        the place, and such an edit stays in the earlier window's entry (parked 12c item a, seam rule)."""
        self.freeze_done()
        set_window(win)
        self.name = name
        self.ed.window = name
        self.log = collections.defaultdict(list)
        self.links = []
        self.pieces = None
        self.pta = {}

    def freeze_done(self):
        inner = WBOX.buffer(-1.0)
        for u, op in self.ed.creator.items():
            if self.ed.ops[op].get("win") != self.name or u not in self.ed.items:
                continue
            it = self.ed.items[u]
            if inner.contains(Polygon(it.outline) if it.kind == "zone" else it.shape()):
                self.ed.frozen.add(u)

    def frame(self, ref):
        cy = self.fps[ref]["courtyard"][0]
        return Polygon(cy)

    def union_items(self, un, live=True):
        return [u for u in (self.ed.items if live else self.board.info) if self.union.get(u) == un]


def in_scope(it, margin=0.5, region=None):
    region = WBOX if region is None else region
    if it.kind == "zone":
        return Polygon(it.outline).intersects(region)
    return it.shape().intersects(region.buffer(margin))


# --- clearance model (what DRC will see, approximately) -------------------------------------------------------------

def conflicts(ed, uuids=None, pads_too=True, region=None):
    """[(gap, item uuid, other key, layer)] for live segments / vias (in `uuids` or the region) closer than CLEAR to
    copper of another net on a shared layer (two net-less items are not checked, as in KiCad)."""
    out = []
    items = ed.items
    cand = uuids if uuids is not None else [u for u, it in items.items() if it.kind != "zone"
                                            and in_scope(it, region=region)]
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
            if d < fl.CLEAR - EPS:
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


def load_overrides(cx):
    """adaptations/netless_overrides.json -> {union: (net or None, reason)} for this base."""
    d = json.loads(OVERRIDES_FILE.read_text())
    if d["base_sha256"] != cx.base_sha:
        raise SystemExit("netless_overrides.json was written for another base")
    return {o["union"]: (o["net"], o["reason"]) for o in d["overrides"]}


def topo_free_ends(ed, it, net=None):
    """Ends of segment `it` where its polyline stops: no other segment of the net (net-less: other net-less
    copper) ends there or passes through it (centre lines), and no via, pad or zone of the net covers it.  Unlike
    free_ends (copper shapes), a short last piece of a wide transferred polyline still has its free end."""
    net = it.net if net is None else net
    out = []
    for e in (it.a, it.b):
        p = Point(e)
        hit = False
        for k, g in ed.near(p, 0.05):
            if k[0] == "item":
                o = ed.items[k[1]]
                if k[1] == it.uuid or o.net != net or it.layer not in o.layers:
                    continue
                if o.kind == "segment":
                    hit = LineString([o.a, o.b]).distance(p) < 1e-3 if o.a != o.b else math.dist(o.a, e) < 1e-3
                else:
                    hit = g.distance(p) < 1e-6
            else:
                pad = ed.pads[k[1]]
                hit = k[2] == it.layer and pad.net == net and bool(net) and g.distance(p) < 1e-6
            if hit:
                break
        if not hit:
            out.append(e)
    return out


def _ends_dir(ed, it):
    """[(free end, outward unit direction)] of a segment."""
    out = []
    for e in topo_free_ends(ed, it):
        o = it.b if e == it.a else it.a
        L = math.dist(e, o)
        if L > 1e-6:
            out.append((e, ((e[0] - o[0]) / L, (e[1] - o[1]) / L)))
    return out


def silk_gap_nets(cx, undecided, max_gap=3.0, rounds=3):
    """R58 / rule 1, the silk-gap case found automatically: a net-less union whose free end faces a free end of
    netted copper within max_gap (both outward directions within 60 degrees of the gap), where the drawing shows
    one copper piece or only silk between them (Drawing.gap: joined, silk, or a gap at least half covered by
    silk), continues that lane and takes its net.  Repeated, so a chain of pieces split by several legends follows.
    -> {union: (net, evidence)}; a union two nets claim is logged and left."""
    import drc_triage as dt
    ed = cx.ed
    region = WBOX.buffer(max_gap)
    dr = dt.Drawing()
    segs = {u: it for u, it in ed.items.items() if it.kind == "segment" and in_scope(it, max_gap)}
    netted = [(e, d, it.net) for it in segs.values() if it.net for e, d in _ends_dir(ed, it)]
    out, left = {}, set(undecided)
    for _ in range(rounds):
        claims = collections.defaultdict(dict)
        for un in sorted(left):
            for u in cx.union_items(un):
                it = segs.get(u)
                if it is None:
                    continue
                for f, df in _ends_dir(ed, it):
                    if not region.contains(Point(f)):
                        continue
                    for e, de, net in netted:
                        L = math.dist(e, f)
                        if L < 1e-6 or L > max_gap:
                            continue
                        v = ((e[0] - f[0]) / L, (e[1] - f[1]) / L)
                        if df[0] * v[0] + df[1] * v[1] < 0.5 or -(de[0] * v[0] + de[1] * v[1]) < 0.5:
                            continue
                        g = dr.gap(f, e)
                        ok = g["kind"] in ("joined", "silk") or (g["kind"] == "gap" and g.get("silk_frac", 0) >= 0.5)
                        if ok and net not in claims[un]:
                            claims[un][net] = {"free_end": [round(f[0], 2), round(f[1], 2)],
                                               "lane_end": [round(e[0], 2), round(e[1], 2)], "gap_mm": round(L, 2),
                                               "drawing": g}
        new = 0
        for un, c in sorted(claims.items()):
            if len(c) == 1:
                (net, ev), = c.items()
                out[un] = (net, ev)
                left.discard(un)
                new += 1
                for u in cx.union_items(un):
                    it = segs.get(u)
                    if it is not None:
                        netted += [(e, d, net) for e, d in _ends_dir(ed, it)]
            else:
                cx.log["silk_two_nets"].append({"union": un, "nets": sorted(c)})
        if not new:
            break
    return out


def decide_netless(cx, overrides):
    """Net-less unions with copper in the window, first rule that applies: overrides read from the drawing
    ({union: (net | None = delete, reason)}), the R49 gate (copper at a replaced part's original hole), the 12a
    triage re-net list, the silk-gap rule (silk_gap_nets); otherwise the union is kept as it is."""
    ed = cx.ed
    gate = gate_nets(cx)
    unions = collections.defaultdict(list)
    for u, it in list(ed.items.items()):
        if it.net == "" and in_scope(it) and u not in ed.frozen:
            unions[cx.union.get(u)].append(u)
    for un in [k for k in unions if any(u in ed.frozen for u in cx.union_items(k))]:
        del unions[un]                                  # an earlier window decided it
    decided = {}
    for un in sorted(k for k in unions if k is not None):
        if un in overrides:
            decided[un] = (overrides[un][0], overrides[un][1])
        elif un in gate:
            decided[un] = (gate[un], "R49 gate: copper at a replaced part's original terminal hole")
        else:
            r = cx.renet.get(un)
            if r and r["decision"] == "renet":
                decided[un] = (r["net"] or next(iter(r["candidates"])), "12a triage re-net list")
    # the silk-gap rule sees the lanes the decisions above have netted
    for un, (net, why) in decided.items():
        if net:
            for u in cx.union_items(un):
                ed.items[u].net = net                   # tentatively, for silk_gap_nets only
    try:
        inside = {cx.union.get(u) for u, it in ed.items.items() if it.net == "" and it.kind == "segment"
                  and in_scope(it, 0.0)}
        silk = silk_gap_nets(cx, [un for un in unions if un is not None and un not in decided and un in inside])
    finally:
        for un in decided:
            for u in cx.union_items(un):
                ed.items[u].net = ""
        ed._tree = None
    for un, (net, ev) in silk.items():
        decided[un] = (net, "silk gap: continues the " + net + " lane across a silk legend " + json.dumps(ev))
    for un in sorted(k for k in unions if k is not None):
        dec, why = decided.get(un, ("keep", "no net evidence"))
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


PTA = [f"RV{i}" for i in list(range(10, 22)) + [24]] + ["RV22", "RV23", "RV25"]   # Task 12c: PTL30 sites too (net-less
                                                                                # LED pins stand in for the lugs)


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
    1. net-less vias and F.Cu inside a pin band are removed; net-less B.Cu lanes are cut like foreign lanes (3)
       (R58: original pieces are cut, not deleted);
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
                if it is None or not live(ed, it.uuid):
                    continue
                if it.net == "" and (it.kind == "via" or (it.kind == "segment" and it.layer == "F.Cu")):
                    with ed.op(f"PTA-{ref}-{side}-netless", "netless_multinet", band.centroid.coords[0]):
                        ed.remove(it.uuid)              # no F.Cu or via under the slider body
                    continue
                if it.kind == "segment" and it.layer == "B.Cu" and it.net not in g["pin_nets"][side]:
                    # net-less lanes too: cut like any foreign lane (R58: the halves outside the band stay)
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
                    if it is None or it.kind != "segment" or not live(ed, it.uuid):
                        continue
                    with ed.op(f"PTA-{ref}-old-land-{pin}", "part_pinout", t["xy_board"]):
                        ed.cut_at(it.uuid, land)
        # 4
        for u, it in list(ed.items.items()):
            if it.kind == "zone" and not it.net and live(ed, u) and g["frame"].contains(Polygon(it.outline).centroid):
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
                if it is None or it.kind != "segment" or it.layer != ly or not live(ed, it.uuid):
                    continue
                if it.net == p.net and p.net:
                    continue
                d = g.distance(sh)
                if d >= fl.CLEAR - EPS or (src and d > 1e-6):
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
                if it is None or it.kind != "segment" or not live(ed, it.uuid) or g.distance(hole) >= fl.CLEAR - EPS:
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
    if not WBOX.contains(hole):
        return
    jump = [u for u, it in ed.items.items() if it.kind == "segment" and it.layer == "F.Cu" and it.net == "GNDPWR"
            and live(ed, u)
            and min(math.dist(it.a, hole.coords[0]), math.dist(it.b, hole.coords[0])) < 9.0 and WBOX.contains(Point(it.a))]
    if not jump:
        return                                          # done (an earlier window) or not in this base
    if len(jump) != 1:
        raise SystemExit(f"R51: expected one GNDPWR jumper by RV15, found {len(jump)}")
    j = ed.items[jump[0]]
    low = j.a if j.a[1] > j.b[1] else j.b
    bar = box(min(hole.x, low[0]) - 0.5, min(hole.y, low[1]) - 1.2, max(hole.x, low[0]) + 1.2, max(hole.y, low[1]) + 1.2)
    with ed.op("R51-RV15.1", "pinout", t["xy_board"]):
        for u, it in list(ed.items.items()):
            if it.net != "GNDPWR" or not live(ed, u):
                continue
            if u == j.uuid:
                ed.remove(u)
            elif it.kind == "via" and (math.dist(it.at, j.a) < 1e-3 or math.dist(it.at, j.b) < 1e-3):
                ed.remove(u)
            elif it.kind == "segment" and it.layer == "B.Cu" and bar.contains(Point(it.a)) and bar.contains(Point(it.b)):
                ed.remove(u)


R38_NECK = (497.479, 208.922)     # drc_triage.neck: union 82's 0.6 mm neck between R197.2's lane and the P85 land
R38_UNION = 82


def r38_neck(cx):
    """R38 (the schematic wins): union 82 ties R197.2's lane to the original contact P85 (J6.3 today) through a
    0.6 mm neck.  The neck segment is removed and the R197 side is cut back until it is CLEAR from the P85 side;
    the P85 side takes Net-(J6-Pin_3) and the R197 side Net-(R197-Pad2).  Found by geometry (the union's segment
    through the neck midpoint), so it survives a re-run of the transfer."""
    ed = cx.ed
    mid = Point(R38_NECK)
    if not WBOX.contains(mid):
        return
    items = [u for u, it in ed.items.items() if cx.union.get(u) == R38_UNION and live(ed, u) and not it.net]
    neck = [u for u in items if ed.items[u].kind == "segment"
            and LineString([ed.items[u].a, ed.items[u].b]).distance(mid) < 0.05]
    if not neck:
        return
    p85 = Point(498.06, 210.15)                         # the P85 land (the 1.4 mm segments past the neck)
    with ed.op("R38-R197-P85", "pinout", R38_NECK):
        for u in neck:
            ed.remove(u)
        rest = [u for u in items if u in ed.items]
        parts = fl_parts(ed, rest)
        far = [c for c in parts if unary_union([ed.items[u].shape() for u in c]).distance(p85) < 1.0]
        if len(far) != 1:
            raise SystemExit(f"R38: expected one P85-side part of union 82, found {len(far)}")
        side_b = far[0]
        gb = unary_union([ed.items[u].shape() for u in side_b])
        for c in parts:
            if c is side_b:
                continue
            for u in sorted(c):
                it = ed.items[u]
                if it.kind == "segment" and it.shape().distance(gb) < fl.CLEAR - EPS:
                    ed.cut_at(u, gb.buffer(fl.CLEAR + it.w / 2 + fl.SAFE, 32))
        for u in sorted(side_b):
            ed.renet(u, "Net-(J6-Pin_3)")
        for u in sorted(u for u in ed.items if not ed.items[u].net and _union_of(cx, u) == R38_UNION):
            ed.renet(u, "Net-(R197-Pad2)")
    cx.log["r38"].append({"neck": [u[:8] for u in neck], "p85_side": len(side_b)})
    cx.log["netless"].append({"union": R38_UNION, "decision": "Net-(J6-Pin_3) / Net-(R197-Pad2)",
                              "why": "R38: the schematic wins at the neck"})     # strong: not taken back


def fl_parts(ed, uuids):
    """Connected parts (touching copper on a shared layer) of the given items: [set(uuid)]."""
    left, out = set(uuids), []
    while left:
        u0 = min(left)
        part, todo = {u0}, [u0]
        left.discard(u0)
        while todo:
            u = todo.pop()
            g = ed.items[u].shape()
            for v in sorted(left):
                if set(ed.items[v].layers) & set(ed.items[u].layers) and ed.items[v].shape().distance(g) < 1e-6:
                    left.discard(v)
                    part.add(v)
                    todo.append(v)
        out.append(part)
    return out


def via_pass(cx):
    """jumper_via (R47): a via in the window that is closer than CLEAR to copper or a pad of another net (or none),
    or closer than HOLE_CLEAR to a hole, is removed, and the F.Cu jumper that ends on it is shortened until its end
    is CLEAR + 0.6 mm clear of what the via hit; the router then puts a via back on the jumper's own copper where
    the rules allow (never on a non-source pad)."""
    ed = cx.ed
    for u, it in sorted(ed.items.items()):
        if it.kind != "via" or not WBOX.contains(Point(it.at)) or not live(ed, u):
            continue
        hit = []
        vg = Point(it.at).buffer(it.size / 2)
        for key, g in ed.near(vg, fl.CLEAR):
            if g.distance(vg) >= fl.CLEAR - EPS:
                continue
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
                if s.kind == "segment" and s.layer == "F.Cu" and live(ed, v) and \
                        (math.dist(s.a, it.at) < 1e-3 or math.dist(s.b, it.at) < 1e-3):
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
            if gap >= fl.CLEAR - EPS:
                continue
            need = fl.CLEAR - gap + fl.SAFE
            mine_ok, other_ok = live(ed, u), o is not None and o.kind == "segment" and live(ed, o.uuid)
            mine = min(need, (it.w - fl.MIN_W) / 2) if mine_ok else 0.0   # frozen copper is a fixed obstacle
            if mine_ok and other_ok and o.w > it.w:
                continue                                          # the wider one is handled from its side
            rest = need - mine
            if rest > 1e-6 and (not other_ok or (o.w - fl.MIN_W) / 2 < rest - 1e-9):
                unfixed.append((round(gap, 3), u, key))
                continue
            with ed.op(f"NARROW-{rnd}-{u[:8]}", "original_geometry", _mid(it)):
                if mine > 1e-6:
                    _narrow_near(ed, u, osh, round(it.w - 2 * mine, 3))
                if rest > 1e-6:
                    _narrow_near(ed, o.uuid, it.shape(), round(o.w - 2 * rest, 3))
            done.add(u)
            if o is not None and rest > 1e-6:
                done.add(o.uuid)        # Task 5h: only an item this op changed is done for the round; an untouched
                                        # other side keeps its next conflict (a long lane beside many short pieces)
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
REUSE_MAX_D = 120.0      # Task 12c (parked b): a pair farther apart than max_d is joined by re-use of a net-less
                         # original lane that continues both (R190-Pad2 / +14V lanes of 50-80 mm); the router is used
                         # for it only when both sides hold pads (the schematic needs the link), logged as far_links
FAR_MAX_D = 70.0
REUSE_TOL = 3.0          # a re-used net-less piece must end within this of each component it joins (R58)


def comp_geom(ed, comp):
    gs = []
    for u in sorted(comp):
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


def attempts(margin, allow_f=True):
    """[(use F.Cu, foreign zone fills hard, box margin)] in the order route_pair tries them: B.Cu only, fills hard
    then soft, box +margin then +2 margin; then F.Cu and vias in the same order (R58); last (Task 5h) a wider box,
    +3 margin, fills hard then soft - only a link that fails every narrower look gets there, so no earlier route
    changes.  (The sliders at RV24's level leave the hops under RV13 a corridor below j11's lower end, y ~216, out
    of the +8 mm box.)"""
    out = [(f, zh, m) for f in ((False, True) if allow_f else (False,)) for zh in (True, False)
           for m in (margin, margin * 2)]
    return out + [(allow_f, zh, margin * 3) for zh in (True, False)]


DETOUR_MAX_X = 4.0       # Task 12c (R62, review M1): a link found only by the wider look (+12 mm) is taken when its
DETOUR_MAX_ADD = 24.0    # length is at most 4 x the straight gap + 24 mm (the pilot's one such link: 20.8 mm for 9.7 mm)


def route_len(res):
    return sum(math.dist(a, b) for a, b, w, ly in res["segs"])


def detour_ok(res):
    """The bound on the wider look: route length <= DETOUR_MAX_X * straight gap + DETOUR_MAX_ADD."""
    return res["len_mm"] <= DETOUR_MAX_X * res["straight_mm"] + DETOUR_MAX_ADD


def route_pair(cx, net, ga, gb, widths, margin=4.0, oid=None, reason="conflict", allow_f=True, dry=False, far=False):
    """Route one link between two copper sets [(layer, geom)] of the same net, trying `attempts` in order, every
    width at each.  -> added uuids, or (with dry) the solution dict, or None."""
    from shapely.ops import nearest_points
    ua = unary_union([g for _, g in ga])
    ub = unary_union([g for _, g in gb])
    pa, pb = nearest_points(ua, ub)
    looks = ([(False, True, margin), (True, True, margin), (True, True, 2 * margin), (False, False, 2 * margin),
              (True, False, 2 * margin)] if far else attempts(margin, allow_f))
    for use_f, zones_hard, m in looks:
        bb = box(min(pa.x, pb.x) - m, min(pa.y, pb.y) - m, max(pa.x, pb.x) + m, max(pa.y, pb.y) + m)
        for w in widths:
            r = make_router(cx, net, bb, zones_hard=zones_hard)
            if not use_f:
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
            res.update(w=w, zones_hard=zones_hard, pa=pa, pb=pb, margin=m, len_mm=route_len(res),
                       straight_mm=pa.distance(pb), wide=m > 2 * margin + 1e-9)
            if res["wide"] and not detour_ok(res):
                # the wider look (Task 5h) is bounded: a detour longer than the bound is not taken, it is logged
                cx.log["detour_rejected"].append({"net": net, "a": [round(pa.x, 2), round(pa.y, 2)],
                                                  "b": [round(pb.x, 2), round(pb.y, 2)], "w": w,
                                                  "len_mm": round(res["len_mm"], 2),
                                                  "straight_mm": round(res["straight_mm"], 2)})
                continue
            if dry:
                return res
            return commit_route(cx, net, res, oid or f"LINK-{net}-{pa.x:.1f},{pa.y:.1f}", reason)
    if not dry:
        cx.log["link_failed"].append({"net": net, "a": [round(pa.x, 2), round(pa.y, 2)],
                                      "b": [round(pb.x, 2), round(pb.y, 2)]})
    return None


def commit_route(cx, net, res, oid, reason):
    ed = cx.ed
    pa, pb = res["pa"], res["pb"]
    with ed.op(oid, reason, ((pa.x + pb.x) / 2, (pa.y + pb.y) / 2)):
        out = [ed.add_seg(a, b, ww, ly, net) for a, b, ww, ly in res["segs"]]
        out += [ed.add_via(v, net) for v in res["vias"]]
    rec = {"net": net, "at": [round(pa.x, 2), round(pa.y, 2)], "w": res["w"],
           "vias": len(res["vias"]), "f": sum(1 for x in res["segs"] if x[3] == "F.Cu"),
           "zones_hard": res["zones_hard"], "op": oid, "margin": res.get("margin"),
           "len_mm": round(res.get("len_mm", route_len(res)), 2),
           "straight_mm": round(res.get("straight_mm", pa.distance(pb)), 2)}
    cx.log["links"].append(rec)
    if res.get("wide"):
        cx.log["wide_look"].append(rec)
    cx.links.append({"net": net, "uuids": list(out), "geom": unary_union([ed.items[u].shape() for u in out])})
    return out


def link_reason(cx, comps_pads):
    cats = {cx.padcat[u] for u in comps_pads}
    if "replaced" in cats:
        return "part_pinout"
    if "connector" in cats:
        return "connector_shift"
    return "conflict"


def netless_pieces(ed, region, min_len=2.5):
    """Connected pieces of net-less original copper (segments only, pads not followed) that lie within region and
    belong to this window (no frozen copper): [{"uuids", "len", "geom"}], pieces shorter than min_len left out.
    The walk starts only from segments in the region and gives a piece up as soon as it leaves it."""
    tree, keys, geoms = ed.tree()
    start = [keys[k][1] for k in tree.query(region) if keys[k][0] == "item"]
    segs = {u: ed.items[u] for u in start if ed.items[u].kind == "segment" and not ed.items[u].net}
    seen, out = set(), []
    for u0 in sorted(segs):
        if u0 in seen:
            continue
        piece, todo, ok = [], [u0], True
        seen.add(u0)
        while todo:
            u = todo.pop()
            piece.append(u)
            it = ed.items[u]
            if not region.contains(it.shape()) or u in ed.frozen:
                ok = False
            for k, g in ed.near(it.shape(), 1e-3):
                if k[0] != "item" or k[1] in seen:
                    continue
                o = ed.items[k[1]]
                if o.kind == "segment" and not o.net and o.layer == it.layer:
                    seen.add(k[1])
                    todo.append(k[1])
        if not ok:
            continue
        L = sum(math.dist(ed.items[u].a, ed.items[u].b) for u in piece)
        if L < min_len:
            continue
        out.append({"uuids": sorted(piece), "len": L, "geom": unary_union([ed.items[u].shape() for u in piece])})
    return out


def netless_parts(ed, uuids):
    g = unary_union([ed.items[u].shape() for u in uuids if u in ed.items])
    return list(getattr(g, "geoms", [g]))


class PieceIndex:
    """The net-less pieces of the window (+3 mm), built once per connect pass and indexed (STRtree), so re-use
    looks only at pieces near a pair; a piece that a re-use netted drops out."""

    def __init__(self, ed, region, union_of=None):
        from shapely import STRtree
        self.ed = ed
        self.pieces = netless_pieces(ed, region)
        if union_of is not None:
            # Task 12c: the parts of one transfer union that a rule cut apart (a lane cut at a slider's pin band,
            # R190-Pad2's union 42 at RV17 / RV18) are also offered whole: re-netted together, the cuts become gaps
            # of the net that the next pass hops
            by = collections.defaultdict(list)
            for P in self.pieces:
                uns = {union_of(u) for u in P["uuids"]} - {None}
                if len(uns) == 1:
                    by[next(iter(uns))].append(P)
            for un, ps in sorted(by.items()):
                if len(ps) > 1:
                    self.pieces.append({"uuids": sorted(u for P in ps for u in P["uuids"]),
                                        "len": sum(P["len"] for P in ps),
                                        "geom": unary_union([P["geom"] for P in ps]), "union": un})
        self.tree = STRtree([p["geom"] for p in self.pieces]) if self.pieces else None

    def near(self, geom, dist):
        if self.tree is None:
            return []
        out = []
        for k in self.tree.query(geom.buffer(dist)):
            P = self.pieces[int(k)]
            if all(u in self.ed.items and not self.ed.items[u].net for u in P["uuids"]):
                out.append(P)
        return out


def _anchors(cx, info):
    """Where a component's original copper ends: [(point, outward direction or None)] = the free ends of its
    segments, the centres of its kept parts' pads, and the original terminal hole of every replaced part's pad
    in it (the transferred lane ran to the old hole; the new pad sits elsewhere)."""
    if not hasattr(cx, "old_hole"):
        term = json.loads((WORK / "replaced_nets.json").read_text())["terminals"]
        cx.old_hole = {}
        for t in term:
            if t.get("pin"):
                cx.old_hole.setdefault((t["ref"], str(t["pin"])), []).append(tuple(t["xy_board"]))
    ed = cx.ed
    out = []
    for u in sorted(info["c"]):
        if u in ed.items and ed.items[u].kind == "segment":
            out += _ends_dir(ed, ed.items[u])
        elif u in ed.pads:
            p = ed.pads[u]
            if cx.padcat.get(u) == "replaced":
                out += [(h, None) for h in cx.old_hole.get((p.ref, p.num), [])]
            else:
                out.append((p.at, None))
    return out


def _facing(f, df, a, da, tol):
    L = math.dist(f, a)
    if L > tol:
        return False
    if L < 1e-6:
        return True
    v = ((a[0] - f[0]) / L, (a[1] - f[1]) / L)
    if df[0] * v[0] + df[1] * v[1] < 0.5:
        return False
    return da is None or -(da[0] * v[0] + da[1] * v[1]) >= 0.5


def try_reuse(cx, net, ia, ib, tol=None):
    """R58: before routing new copper between two components of `net`, look for a piece of net-less original
    copper (>= 2.5 mm, inside the window + 3 mm) that continues both: one of its free ends faces an end of the
    first component (a lane end, a kept pad, or a replaced pad's original hole) within `tol`, another faces an end
    of the second.  If the short missing pieces can be routed (B.Cu first, as every link), the piece takes the net
    and the two pieces are added; the reuse is logged with its evidence.  -> True if done."""
    ed = cx.ed
    tol = REUSE_TOL if tol is None else tol
    aa, ab = _anchors(cx, ia), _anchors(cx, ib)
    if not aa or not ab:
        return False
    best = None
    if getattr(cx, "pieces", None) is None:
        cx.pieces = PieceIndex(ed, WBOX.buffer(3.0), lambda u: _union_of(cx, u))
    near = cx.pieces.near(ia["g"], tol + 6.0)            # + 6: an anchor may be a replaced pad's old hole
    near_b = {id(P) for P in cx.pieces.near(ib["g"], tol + 6.0)}
    for P in [P for P in near if id(P) in near_b]:
        segs = [ed.items[u] for u in P["uuids"]]
        ends = [x for it in segs for x in _ends_dir(ed, it)]
        ma = [(math.dist(f, a), f, a) for f, df in ends for a, da in aa if _facing(f, df, a, da, tol)]
        mb = [(math.dist(f, a), f, a) for f, df in ends for a, da in ab if _facing(f, df, a, da, tol)]
        if not ma or not mb:
            continue
        d1, e1, a1 = min(ma)
        mb = [m for m in mb if math.dist(m[1], e1) > 1e-6]
        if not mb:
            continue
        d2, e2, a2 = min(mb)
        if best is None or d1 + d2 < best[0]:
            best = (d1 + d2, P, d1, d2, e1, e2, a1, a2)
    if best is None:
        return False
    _, P, d1, d2, e1, e2, a1, a2 = best
    saved = {u: ed.items[u].net for u in P["uuids"]}
    for u in P["uuids"]:                                # tentatively: the piece as copper of this net
        ed.items[u].net = net
    ed._tree = None
    try:
        gp = comp_geom(ed, P["uuids"])
        widths = [0.6, 0.5, 0.4, 0.3]
        ga = unary_union([g for _, g in gp])
        ra = None if ga.distance(ia["g"]) < 1e-6 else route_pair(cx, net, ia["gs"], gp, widths, dry=True)
        rb = None if ga.distance(ib["g"]) < 1e-6 else route_pair(cx, net, gp, ib["gs"], widths, dry=True)
    finally:
        for u, n0 in saved.items():
            ed.items[u].net = n0
        ed._tree = None
    if (ra is None and ga.distance(ia["g"]) >= 1e-6) or (rb is None and ga.distance(ib["g"]) >= 1e-6):
        return False
    if ra is not None and rb is not None and ra["segs"] and rb["segs"]:
        g1 = unary_union([LineString([a, b]).buffer(w / 2) for a, b, w, ly in ra["segs"]])
        g2 = unary_union([LineString([a, b]).buffer(w / 2) for a, b, w, ly in rb["segs"]])
        if g1.distance(g2) < fl.CLEAR:                  # the two short pieces must not crowd each other
            return False
    un = sorted({cx.union.get(u) for u in P["uuids"] if cx.union.get(u) is not None})
    oid = f"REUSE-{net}-{e1[0]:.1f},{e1[1]:.1f}"
    with ed.op(oid, "netless_multinet", e1):
        for u in P["uuids"]:
            ed.renet(u, net)
    for k, r in (("a", ra), ("b", rb)):
        if r is not None:
            commit_route(cx, net, r, f"{oid}-link{k}", "netless_multinet")
    cx.log["reuse"].append({"op": oid, "net": net, "unions": un, "length_mm": round(P["len"], 2),
                            "parts": 1 if "union" not in P else len(netless_parts(ed, P["uuids"])),
                            "end_a": [round(e1[0], 2), round(e1[1], 2)], "faces_a": [round(a1[0], 2), round(a1[1], 2)],
                            "gap_a_mm": round(d1, 2), "end_b": [round(e2[0], 2), round(e2[1], 2)],
                            "faces_b": [round(a2[0], 2), round(a2[1], 2)], "gap_b_mm": round(d2, 2),
                            "added_mm": round(sum(math.dist(a, b) for r in (ra, rb) if r for a, b, w, ly in r["segs"]), 2)})
    return True


def _mst(nodes, info, max_d):
    """Degrees in the Euclidean MST (Kruskal over component distances <= max_d) of the given nodes."""
    pairs = sorted((info[a]["g"].distance(info[b]["g"]), a, b) for i, a in enumerate(nodes) for b in nodes[i + 1:])
    parent = {k: k for k in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    deg = collections.Counter()
    for d, a, b in pairs:
        if d <= max_d and find(a) != find(b):
            parent[find(a)] = find(b)
            deg[a] += 1
            deg[b] += 1
    return deg


DEAD_LINK_MM = 3.0
WEAK_WHY = ("12a triage", "silk gap", "R49 gate")


def dead_ends(cx, net, info, region, max_d):
    """R60: a kept pad-less piece (no pad, no zone, inside the window, not an earlier window's copper) is linked
    only when it leads to a pad or out of the window: it reaches out when one of its ends lies within 0.5 mm of
    the window edge; it leads to a pad when it is a bridge (degree >= 2) in the distance MST of the net's
    components, after the other dead ends are taken out.  The rest is left unlinked and recorded for 12c; when
    its net came only from the 12a triage list (a one-sided drawing join), the net is taken back (net-less, as
    in the base) so that it adds no unconnected item."""
    ed = cx.ed
    inner = region.buffer(-0.5)

    def anchored(i):
        if i["pads"] or i.get("zone") or i.get("frozen") or not region.contains(i["g"]):
            return True
        ends = [e for u in i["c"] if u in ed.items and ed.items[u].kind == "segment"
                for e in topo_free_ends(ed, ed.items[u])]
        return any(not inner.contains(Point(e)) for e in ends)
    nodes = list(range(len(info)))
    floating = {k for k in nodes if not anchored(info[k])}
    dead = set()
    while True:
        alive = [k for k in nodes if k not in dead]
        deg = _mst(alive, info, max_d)
        drop = {k for k in alive if k in floating and deg[k] <= 1}
        if not drop:
            break
        dead |= drop
    # Task 12c: a dead end within DEAD_LINK_MM of live copper of its net is linked after all (a short B.Cu link
    # costs less than an unconnected item: U17A-C at 328, 175 is 1.5 mm from its lane)
    alive = [k for k in nodes if k not in dead]
    for k in sorted(dead):
        if alive and min(info[k]["g"].distance(info[j]["g"]) for j in alive) <= DEAD_LINK_MM:
            dead.discard(k)
    why = {x["union"]: x["why"] for x in cx.log.get("netless", [])}
    for k in sorted(dead, key=lambda k: info[k]["g"].bounds):
        i = info[k]
        items = sorted(u for u in i["c"] if u in ed.items)
        unions = sorted({_union_of(cx, u) for u in items} - {None})
        # Task 12c: every net this run gave a dead end is one-sided evidence for a piece that carries nothing
        # (triage list, silk gap, R49 gate): it is taken back; only a drawing override keeps its net.  A dead
        # end cut off a union the transfer netted (base net; J5-Pin_6's 3.6 mm leftover of union 109 at 424, 211)
        # carries nothing either: its net is taken back too
        weak = bool(unions) and all(un not in why or why[un].startswith(WEAK_WHY) for un in unions)
        rec = {"net": net, "uuids": items, "unions": unions, "length_mm": round(sum(
            math.dist(ed.items[u].a, ed.items[u].b) for u in items if ed.items[u].kind == "segment"), 2),
            "bbox": [round(v, 2) for v in i["g"].bounds], "net_taken_back": weak}
        if weak:
            at = _where(ed, items)
            with ed.op(f"DEADEND-{net}-{at[0]:.1f},{at[1]:.1f}", "netless_multinet", at):
                for u in items:
                    if u in ed.base_ids and ed.items[u].text is not None and \
                            fl.renet_text(ed.items[u].text, "") == fl.block_text(ed.base_items[u]):
                        ed.restore_base(u)              # the re-net is taken back: the base block as it was
                    else:
                        ed.renet(u, "")
        cx.log["dead_end"].append(rec)
    return [i for k, i in enumerate(info) if k not in dead]


def _union_of(cx, u):
    """The transfer union of a live item: its own (base block) or that of the base blocks its entry removed."""
    if u in cx.union:
        return cx.union[u]
    op = cx.ed.creator.get(u)
    if op is None:
        return None
    for b in cx.ed.ops[op]["remove"]:
        if cx.union.get(b) is not None:
            return cx.union[b]
    return None


def connect_net(cx, net, region=None, max_d=30.0, min_float_len=2.5, far=False):
    """Every component of `net` that has copper or a pad in the region is joined to the rest of the net.
    Floating pieces (no pad, no zone) of at most min_float_len inside the region are deleted, one entry each;
    longer floating pieces are original copper and stay (R58).  Candidate pairs are taken shortest first
    (Kruskal): re-use of net-less original copper first (try_reuse), then the router; a failed pair tries the
    next one.  -> the pairs that stay open."""
    region = WBOX if region is None else region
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
        pads = sorted(u for u in c if u in ed.pads)
        info.append({"c": c, "gs": gs, "g": g, "pads": pads, "inside": g.intersects(region)})
    if not any(i["inside"] for i in info):
        return []
    for i in info:
        has_zone = any(u.split("#")[0] in ed.items and ed.items[u.split("#")[0]].kind == "zone" for u in i["c"])
        i["zone"] = has_zone
        i["frozen"] = any(u in ed.frozen for u in i["c"])
        if i["pads"] or has_zone or not i["inside"] or not region.contains(i["g"]) or i["frozen"]:
            continue
        segs = [ed.items[u] for u in i["c"] if u in ed.items and ed.items[u].kind == "segment"]
        if sum(math.dist(x.a, x.b) for x in segs) <= min_float_len:
            at = _where(ed, list(i["c"]))
            with ed.op(f"DEL-stub-{net}-{at[0]:.1f},{at[1]:.1f}", "netless_multinet", at):
                for u in sorted(i["c"]):
                    if u in ed.items:
                        ed.remove(u)
            i["gone"] = True
    info = [i for i in info if not i.get("gone")]
    info = dead_ends(cx, net, info, region, max_d)
    n = len(info)
    pairs = []
    for a in range(n):
        for b in range(a + 1, n):
            if not (info[a]["inside"] or info[b]["inside"]):
                continue
            d = info[a]["g"].distance(info[b]["g"])
            if d <= REUSE_MAX_D:
                pairs.append((round(d, 4), a, b))
    pairs.sort()
    parent = {k: k for k in range(n)}

    def find2(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    widths = [0.6, 0.5, 0.4, 0.3]
    failed = []
    from shapely.ops import nearest_points
    for d, a, b in pairs:
        if find2(a) == find2(b):
            continue
        pa, pb = nearest_points(info[a]["g"], info[b]["g"])
        if not (region.buffer(1.0).contains(pa) or region.buffer(1.0).contains(pb)):
            continue                                    # a gap outside the window: Task 12c
        if d > 0.3 and try_reuse(cx, net, info[a], info[b]):
            parent[find2(a)] = find2(b)
            continue
        if d > max_d:
            # Task 12c: a far pair is routed only when both sides hold pads (the schematic needs the link: +14V
            # U17 -> U18, +5V RV16.1 -> the RV19 zone); looks at the gap's box + 4 mm (B.Cu, then F.Cu) and + 8 mm
            # (F.Cu); never a rip-up
            if not (info[a]["pads"] and info[b]["pads"]):
                continue
            if not (region.buffer(1.0).contains(pa) and region.buffer(1.0).contains(pb)) or d > FAR_MAX_D:
                continue                                # both ends in this window (a seam pair waits for the
                                                        # last, board-wide window) and at most FAR_MAX_D
            if not far:                                 # routed after the whole pass (connect_pass), so a long
                cx.__dict__.setdefault("far_nets", set()).add(net)    # link takes no room from the near ones
                continue
            n_links = len(cx.log["links"])
            if route_pair(cx, net, info[a]["gs"], info[b]["gs"], [0.5, 0.4], reason="conflict", far=True):
                parent[find2(a)] = find2(b)
                cx.log["far_links"].append(cx.log["links"][n_links])
            continue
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
    pin_nets = slider_pin_nets(cx)
    cx.pieces = PieceIndex(ed, WBOX.buffer(3.0), lambda u: _union_of(cx, u))   # once per pass (R60: indexed)
    open_ = []
    for net in link_order(nets, pin_nets, zone_nets):
        if net.startswith("/SWB_"):
            continue                                    # removed in Task 5h with J7 / J8 / J20
        n_reuse = len(cx.log["reuse"])
        open_ += connect_net(cx, net)
        if any(r.get("parts", 1) > 1 for r in cx.log["reuse"][n_reuse:]):
            open_ += connect_net(cx, net)               # the cut parts of a re-used union are linked now
    for net, pa, pb in open_:
        if ripup_wanted(cx, net, pa, pb, zone_nets):
            rip_up(cx, net, pa, pb, exclude=zone_nets)
    for net in sorted(set(getattr(cx, "far_nets", ())) & set(nets)):
        connect_net(cx, net, far=True)                  # Task 12c: the far pad-to-pad pairs, last
    cx.far_nets = set()


def slider_pin_nets(cx):
    """Nets of the pin pads (1, 2, 3) of the sliders in the window: the PTA3043 sites (cx.pta) and (Task 12c, R63)
    every other slider whose centre lies in the window, so the PTL30 sliders RV22, RV23, RV25 count too."""
    out = set()
    for g in getattr(cx, "pta", {}).values():
        out |= g["pin_nets"]["bottom"] | g["pin_nets"]["top"]
    fps = getattr(cx, "fps", {}) or {}
    for p in cx.pads:
        if p.ref in SLIDERS and p.num in ("1", "2", "3") and p.net and p.ref in fps \
                and WBOX.contains(Point(fps[p.ref]["at"])):
            out.add(p.net)
    return out


def link_order(nets, pin_nets, zone_nets):
    """The order nets are linked in, in the first pass and (Task 5h) when rip-up links its victims again: slider pin
    nets first, zone nets last within each group, then by name."""
    return sorted(nets, key=lambda n: (n not in pin_nets, n in zone_nets, n))


def ripup_wanted(cx, net, pa, pb, zone_nets):
    """Is an open gap re-tried by rip-up?  Not when it is closed already (an earlier rip-up of the same net closed it).
    A non-zone net: yes.  A zone net (zone contacts are approximate, fill model): only when one end lies on a slider
    pin pad of the net (Task 5h: a pin drop such as RV12.1 +5V, blocked by the wiper's re-join on B.Cu - the pad
    side has no zone, so the fill model does not decide it).  Zone nets are never victims (rip_up exclude)."""
    ends = (Point(pa.x, pa.y), Point(pb.x, pb.y))
    if gap_closed(cx, net, pa, pb):
        return False
    if net not in zone_nets:
        return True
    return any(p.ref in SLIDERS and p.num and p.net == net and
               any(sh.distance(e) < 0.05 for sh in p.shapes.values() for e in ends) for p in cx.pads)


def gap_closed(cx, net, pa, pb):
    """Do both ends of the gap (pa, pb) lie on one component of the net now?"""
    ends = (Point(pa.x, pa.y), Point(pb.x, pb.y))
    for c in fl.components(cx.ed, net):
        g = unary_union([x for _, x in comp_geom(cx.ed, c)] or [Point()])
        if all(g.distance(e) < 0.01 for e in ends):
            return True
    return False


def n_components(cx, net):
    return len(fl.components(cx.ed, net))


def rip_up(cx, net, pa, pb, margin=4.0, exclude=()):
    """A gap that stays open after the first pass: the links of other nets that this pass laid in its box are
    taken out, the net is linked first, then the other nets again.  Kept (Task 12c, R62 / review I1) when the
    target gap (pa, pb) is closed and no victim net ends with more components than it had before the attempt;
    other open gaps of the net (a zone net's approximate zone contacts, a far piece) do not matter, since the
    attempt does not touch them.  Otherwise everything the attempt laid is taken out and the other nets are
    linked again as before."""
    ed = cx.ed
    bb = box(min(pa.x, pb.x) - margin, min(pa.y, pb.y) - margin, max(pa.x, pb.x) + margin, max(pa.y, pb.y) + margin)
    victims = [L for L in cx.links if L["net"] != net and L["net"] not in exclude and L["geom"].intersects(bb)
               and any(u in ed.items for u in L["uuids"])]
    if not victims:
        return
    vnets = link_order({L["net"] for L in victims}, slider_pin_nets(cx), set(exclude))   # pin nets first (Task 5h)
    before = {v: n_components(cx, v) for v in vnets}

    def take_out(links):
        with ed.op("RIPUP", "conflict", (pa.x, pa.y)):
            for L in links:
                for u in L["uuids"]:
                    if u in ed.items:
                        ed.remove(u)
    take_out(victims)
    n0 = len(cx.links)
    connect_net(cx, net)
    for v in vnets:
        connect_net(cx, v)
    closed = gap_closed(cx, net, pa, pb)
    worse = sorted(v for v in vnets if n_components(cx, v) > before[v])
    rec = {"net": net, "at": [round(pa.x, 2), round(pa.y, 2)], "victims": vnets}
    if not closed or worse:
        take_out(cx.links[n0:])
        for v in vnets:
            connect_net(cx, v)
        cx.log["ripup"].append(dict(rec, kept=False, closed=closed, worse=worse))
    else:
        cx.log["ripup"].append(dict(rec, kept=True))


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
        if it.kind != "segment" or not WBOX.contains(LineString([it.a, it.b])) or not live(ed, v):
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


def prune_pass(cx, max_len=2.5):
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
            if it.kind != "segment" or not WBOX.contains(LineString([it.a, it.b])) or not live(ed, u):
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
                with ed.op(f"PRUNE-netless-{fe[0][0]:.2f},{fe[0][1]:.2f}", "netless_multinet", fe[0]):
                    for v in piece:
                        ed.remove(v)
                changed = True
                break
            chain = owner.get(u, (u, fe[0]))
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
            start = chain[1]                                # one entry per stub: revertible on its own
            with ed.op(f"PRUNE-{it.net}-{start[0]:.2f},{start[1]:.2f}", "conflict", start):
                ed.remove(u)
            taken[chain] += L
            if len(nxt) == 1:
                owner[nxt[0]] = chain
            changed = True


# --- output ----------------------------------------------------------------------------------------------------------

SCRATCH_PCB = WORK / "t12b" / "cand" / "sh-101_control_board.kicad_pcb"


def registry():
    return json.loads(REGISTRY.read_text()) if REGISTRY.exists() else []


def register(name, win):
    reg = registry()
    for r in reg:
        if r["name"] == name:
            if [float(v) for v in r["window"]] != [float(v) for v in win]:
                raise SystemExit(f"window {name} is registered as {r['window']}, not {list(win)}")
            return reg
    reg.append({"name": name, "window": [float(v) for v in win], "file": f"{name}.json"})
    REGISTRY.write_text(json.dumps(reg, indent=1) + "\n")
    return reg


def earlier_windows(name):
    """The entry lists of the windows registered before `name` (fitting order)."""
    out = []
    for r in registry():
        if r["name"] == name:
            break
        out.append(json.loads((ADIR / r["file"]).read_text()))
    return out


STOP_AT = None


def merge(reg=None):
    """adaptations/adaptations.json = the registered windows' lists, in registry order."""
    ad = []
    for r in (registry() if reg is None else reg):
        ad += json.loads((ADIR / r["file"]).read_text())
    ids = [e["id"] for e in ad]
    if len(ids) != len(set(ids)):
        raise SystemExit("two windows use the same adaptation id")
    OUT.write_text(json.dumps(ad, indent=1) + "\n")
    return ad


def write(cx, target=SCRATCH_PCB):
    """adaptations/<window>.json (this window's own entries), the merged adaptations.json, then adapt.py
    base -> target (default: a scratch copy for DRC; `install` writes the candidate, waiting while any KiCad
    process runs, as adapt.py requires)."""
    own = cx.ed.adaptations(own_only=True)
    ADIR.mkdir(parents=True, exist_ok=True)
    (ADIR / f"{cx.name}.json").write_text(json.dumps(own, indent=1) + "\n")
    ad = merge()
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
    import board_extras                         # Task 12c: standoff holes SO1-SO8, J7-row silk "49" / "56" out
    text, rep = board_extras.apply(target.read_text())
    target.write_text(text)
    print("board extras", json.dumps(rep))
    ad = ad if ad is not None else json.loads(OUT.read_text())
    reasons = collections.Counter(e["reason"] for e in ad)
    print(json.dumps({"adaptations": len(ad), "by_reason": dict(reasons)}, indent=1))
    return ad


def run_rules(cx):
    r38_neck(cx)
    decide_netless(cx, load_overrides(cx))
    r51_rv15(cx)
    pta_rules(cx)
    via_pass(cx)
    cut_at_nonsource_pads(cx)
    narrow_pass(cx)
    connect_pass(cx)
    relink_zone_nets(cx)
    narrow_pass(cx)
    prune_pass(cx)
    return cx


def relink_zone_nets(cx):
    """Task 12c: a zone's fill is split when a later link of another net is laid across it (fills soft), so a zone
    net linked early in the pass can fall apart again.  The nets that own a zone in the window are linked once more
    after the pass (only their new gaps get links; a net still whole adds nothing)."""
    nets = {it.net for it in cx.ed.items.values() if it.kind == "zone" and it.net and in_scope(it, 0.0)}
    if nets:
        connect_pass(cx, nets=nets)


def build(name="pilot", win=PILOT):
    """Task 12c: every registered window is built in registry order in one editor (Ctx.next_window), from the
    base, so a seam between windows is fitted as one board would be; each window's entries go to its own file."""
    reg = register(name, win)
    if STOP_AT:                                         # a quicker look: the windows up to STOP_AT only
        reg = reg[:[r["name"] for r in reg].index(STOP_AT) + 1]
    cx, start = None, 0
    keys = snapshot_keys(reg)
    for k in range(len(reg) - 1, -1, -1):              # the last window whose snapshot is still valid
        if reg[k]["name"] == FIX:
            continue                                    # its input (KiCad's last DRC) is outside the key
        got = load_snapshot(reg[k], keys[k])
        if got is not None:
            cx, start = got, k + 1
            print("=== snapshot after", reg[k]["name"], flush=True)
            break
    for k in range(start, len(reg)):
        r = reg[k]
        if cx is None:
            cx = Ctx(r["name"], r["window"])
        else:
            cx.next_window(r["name"], r["window"])
        report_window(cx)
        if r["name"] != FIX:
            save_snapshot(cx, r, keys[k])
    write_all(cx, reg)
    return cx


SNAP = WORK / "t12b" / "snap"


def snapshot_keys(reg):
    """A key per window: the code, the inputs and the registry up to it.  Any change makes it (and every later
    window's) stale, so a snapshot only saves re-running windows that would come out the same."""
    import hashlib as hl
    h = hl.sha256()
    for f in (ROOT / "tools" / "pilot12b.py", ROOT / "tools" / "fitlib.py", ROOT / "tools" / "board_extras.py",
              OVERRIDES_FILE, BASE.with_name(BASE.name + ".sha256")):
        h.update(f.read_bytes())
    out = []
    for r in reg:
        h.update(json.dumps(r, sort_keys=True).encode())
        out.append(h.hexdigest())
    return out


def save_snapshot(cx, r, key):
    import pickle
    SNAP.mkdir(parents=True, exist_ok=True)
    cx.ed._tree, pieces, cx.pieces = None, cx.pieces, None
    try:
        (SNAP / f"{r['name']}.pkl").write_bytes(pickle.dumps({"key": key, "cx": cx, "win": WIN}, protocol=5))
    finally:
        cx.pieces = pieces


def load_snapshot(r, key):
    import pickle
    f = SNAP / f"{r['name']}.pkl"
    if not f.exists():
        return None
    d = pickle.loads(f.read_bytes())
    if d["key"] != key:
        return None
    set_window(d["win"])
    return d["cx"]


FIX = "fix"                                             # the last, board-wide window (Task 12c)
UNCONNECTED = WORK / "t12c" / "kicad_unconnected.json"  # KiCad's unconnected pairs of the previous build


def report_window(cx):
    name = cx.name
    print("=== window", name, WIN, flush=True)
    if name == FIX:
        import fixpass                                  # outside the snapshot key: re-tried without a rebuild
        fixpass.fix_pass(cx)
        narrow_pass(cx)
        print("fix: kicad pairs", cx.log["kicad_pairs"])
        print("far links", [(x["net"], x["len_mm"], x["vias"]) for x in cx.log["far_links"]])
        (WORK / "t12b" / f"log_{name}.json").write_text(json.dumps(cx.log, indent=1, default=str))
        return cx
    run_rules(cx)
    left = conflicts(cx.ed)
    print("links", len(cx.log["links"]), "failed", len(cx.log["link_failed"]), "rip-up", cx.log["ripup"])
    for f in cx.log["link_failed"]:
        print("  failed", f)
    print("wide look (+3 margin) links", cx.log["wide_look"], "rejected detours", cx.log["detour_rejected"])
    print("far links", cx.log["far_links"])
    print("re-used net-less pieces", len(cx.log["reuse"]))
    for r in cx.log["reuse"]:
        print("  reuse", r)
    print("silk-gap nets", [x for x in cx.log["netless"] if x["why"].startswith("silk gap")])
    print("own check: conflicts left", len(left), collections.Counter(round(c[0], 1) for c in left).most_common(8))
    (WORK / "t12b").mkdir(parents=True, exist_ok=True)
    (WORK / "t12b" / f"log_{name}.json").write_text(json.dumps(cx.log, indent=1, default=str))
    return cx


def write_all(cx, reg, target=SCRATCH_PCB):
    """Every registered window's own entries -> adaptations/<window>.json, the merged list, adapt.py -> target."""
    ADIR.mkdir(parents=True, exist_ok=True)
    for r in reg:
        (ADIR / r["file"]).write_text(json.dumps(cx.ed.window_entries(r["name"]), indent=1) + "\n")
    ad = merge(reg)
    target.parent.mkdir(parents=True, exist_ok=True)
    return apply_to(target, ad)


def main(argv):
    if not argv or argv[0] not in ("build", "merge", "install", "pairs"):
        raise SystemExit(__doc__)
    if argv[0] == "build":
        name, win = "pilot", PILOT
        if "--name" in argv:
            name = argv[argv.index("--name") + 1]
        global STOP_AT
        if "--stop-at" in argv:
            STOP_AT = argv[argv.index("--stop-at") + 1]
        if "--window" in argv:
            k = argv.index("--window")
            win = tuple(float(v) for v in argv[k + 1:k + 5])
        elif name != "pilot":
            win = next((tuple(r["window"]) for r in registry() if r["name"] == name), None)
            if win is None:
                raise SystemExit("a new window needs --window x0 y0 x1 y1")
        build(name, win)
    elif argv[0] == "merge":
        merge()
    elif argv[0] == "pairs":                            # pilot12b.py pairs <drc.json>: KiCad's unconnected list
        UNCONNECTED.parent.mkdir(parents=True, exist_ok=True)
        import fixpass
        UNCONNECTED.write_text(json.dumps(fixpass.kicad_pairs(argv[1]), indent=1) + "\n")
    else:
        apply_to(CAND)


if __name__ == "__main__":
    main(sys.argv[1:])
