"""Task 12 (pilot 2): window boards of synth `orig` with the schematic nets, DRC with schematic parity, repairs, metrics.

python -m sc.winboard run gap4|ribbon1-12|vco [--before]     one window: board, fill, DRC (parity, refill), metrics
python -m sc.winboard all                                      the three windows, before and after the repairs

Pipeline of one window (code for any region; nothing synth-specific but default paths):
  load_items      the board copper of the whole region in Roland mm: 9c track elements (minus the 10 drop list),
                  width-step tapers, Task 10 zones (pours, teardrops, fillets), pads (Task 10 sizes) with their pins
                  (Task 11 keys), the accepted J jumpers (Task 11).
  repair.apply    data/curation.json "repairs" (sc.repair): the copper fitted to the schematic.
  connect         vector connectivity of all copper (touching copper is one piece, J joins pieces) -> the net of every
                  item from the netlist pins on its piece; two pin nets on a piece = a conflict, its items take the net
                  of the nearest pin along the copper (the meeting places are shorts to repair); a net on several
                  pieces = an open.  Copper without pins: net "N_<item>" (board-only).
  window_doc      the window rectangle grows until it holds every pad of each part that has a pad in it; Edge.Cuts =
                  that rectangle + 2 mm; copper is clipped 0.35 mm inside the edge and around the pads of parts left
                  out; every cut track end gets a PORT pad of its net (board-only footprint).  Footprints carry the
                  schematic reference, value, FPID and symbol path; pads sit where the drawing has them.  Teardrops are
                  ordinary zones of their net (no teardrop attribute; pad teardrops off), so kicad-cli --refill-zones
                  keeps them.
  KiCad           tools/build_pcb.py --board-doc (new file), the project rules (.kicad_pro / .kicad_dru of
                  sh101-synth-rb-orig), a parity copy of the schematic (symbols of parts outside the window: on_board
                  no), tools/fill_board.py (pcbnew filler), then
                  kicad-cli pcb drc --severity-all --schematic-parity --refill-zones --save-board.
  classify        every DRC item: inside the window, at a PORT, at the window edge, or "outside" (the copper that joins
                  it runs outside the window: unconnected / isolated / dangling only).
  metrics         on the refilled board read back (tools/board_copper.py): covered / extra by pixel centres and by
                  fillPoly, 1 px tolerance, 10 x 10 mm tiles, 20 worst places, board clearances against the scan.
"""
import collections
import heapq
import json
import math
import pathlib
import re
import shutil
import subprocess
import time

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon, box as shp_box
from shapely.ops import unary_union
from shapely.strtree import STRtree

from . import board as B, fit, geom, nets as N, register, report, repair

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"
REPO = geom.REPO
SCH = REPO / "sh101-synth-rb-orig" / "sh101-synth-rb-orig.kicad_sch"
CURATION = SYNTH / "data" / "curation.json"
OUT = WORK / "pilot2"
EDGE_MARGIN_MM = 2.0          # Edge.Cuts = the grown window + this
EDGE_KEEP_MM = 0.35           # copper stays this far inside Edge.Cuts (rule 0.3 + 0.05)
EXCL_PAD_MM = 0.3             # copper is cut this far around a pad of a part left out of the window
J_WIDTH_MM = 0.6              # J jumper (F.Cu)
VIA_D, VIA_DRILL = 0.8, 0.4   # ring 0.2 >= 0.15
J_END_MM = 0.6
TD_MIN_TH = 0.0254            # teardrop zones keep KiCad's teardrop min thickness (Task 10)
KICAD_CLI = B.KICAD_CLI
KICAD_PY = B.KICAD_PY


# ---------------------------------------------------------------- inputs
def _js(o):
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def _j(p):
    return json.loads(pathlib.Path(p).read_text())


def load_items(work=WORK, paths=None, curation=None):
    """The board copper of the region (Roland mm) and the documents it came from.  Task C4-d: `paths` {"tracks",
    "copper", "nets", "graph", "graph_npz"} replaces the files under `work` (control orig: work/control-c4/...);
    `curation` is the curation file of the hand J wires (default data/curation.json)."""
    ps = {"tracks": work / "tracks.json", "copper": work / "copper.json", "nets": work / "nets.json",
          "graph": work / "graph.json", "graph_npz": work / "graph.npz"}
    ps.update({k: pathlib.Path(v) for k, v in (paths or {}).items()})
    td, cd, nd = _j(ps["tracks"]), _j(ps["copper"]), _j(ps["nets"])
    for nm_, d in (("tracks", td), ("copper", cd), ("nets", nd)):
        if d.get("frame") != "roland_mm":
            raise ValueError(f"{nm_}: frame must be roland_mm")
    drop = set(cd.get("drop_elements", []))
    els = [{k: e[k] for k in ("id", "type", "start", "mid", "end", "width_mm", "comp", "chain")}
           for e in td["elements"] if e["id"] not in drop]
    tp = [dict(z, kind="taper", holes=[], priority=int(cd.get("taper_priority", {}).get(z["id"], 2)),
               clearance_mm=B.pours.PARAMS.get("pour_clear_rule_mm", 0.2)) for z in td["tapers"]]
    zs = [dict(z) for z in cd["zones"]]
    pads = []
    for p in cd["pads"]:
        q = nd["pads"].get(p["id"], {})
        pads.append(dict(p, keys=list(q.get("keys", [])), pin_nets=list(q.get("nets", []))))
    js = [j for j in nd.get("jumpers", []) if j.get("verdict") == "J"]
    cur = pathlib.Path(curation) if curation is not None else CURATION
    js += hand_wires(_j(cur) if cur.exists() else {}, pads)
    return {"elements": els, "tapers": tp, "zones": zs, "pads": pads, "jumpers": js}, ps


WIRE_HOLE_MM = 0.3            # Task 12c: a hand J wire end within this of a pad centre sits on that hole (no via)


def hand_wires(cur, pads):
    """Task 12c: J wires drawn on the page that Task 8 missed (or ended in the wrong place), given by hand as curation
    "nets" entries {"id", "kind": "link", "wire": true, "a": [x, y], "b": [x, y]} (Roland mm; sc.nets joins the
    pieces at a / b for the nets, this makes them the same F.Cu wires as the Task 11 J).  An end on a pad hole needs
    no via; any other end gets one."""
    out = []
    for e in (cur or {}).get("nets", []):
        if e.get("kind") != "link" or not e.get("wire"):
            continue
        via = []
        for k in ("a", "b"):
            q = np.asarray(e[k], float)
            if not any(np.hypot(*(q - np.asarray(p["xy"], float))) <= WIRE_HOLE_MM for p in pads):
                via.append(k)
        j = {"id": e["id"], "a": [float(v) for v in e["a"]], "b": [float(v) for v in e["b"]], "verdict": "J",
             "why": e.get("why", "hand J wire"), "layer": "F.Cu", "via_needed": via, "hand": True}
        if e.get("width_mm") is not None:          # Task C4-k: a wider J (power jumper); without it J_WIDTH_MM
            j["width_mm"] = float(e["width_mm"])
        out.append(j)
    return out


# ---------------------------------------------------------------- connectivity
class _DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def item_geoms(items):
    keys, geos = [], []
    for e in items["elements"]:
        keys.append(("e", e["id"]))
        geos.append(repair.element_poly(e))
    for kind, lst in (("t", items.get("tapers", [])), ("z", items.get("zones", []))):
        for z in lst:
            keys.append((kind, z["id"]))
            geos.append(repair.zone_poly(z))
    for p in items["pads"]:
        keys.append(("p", p["id"]))
        geos.append(Polygon(p["poly"]) if p.get("poly") else Point(*p["xy"]).buffer(float(p["d"]) / 2, quad_segs=16))
    return keys, geos


def _seed_hits(s, tree, idx):
    """Task C4-f: the copper items a seed touches: its polygon ("poly", a pad at the library place) or named items
    ("items": [(kind, id)], e.g. the elements of a bare piece that a plan gives a net)."""
    if s.get("items") is not None:
        return [idx[tuple(k)] for k in s["items"] if tuple(k) in idx]
    return tree.query(Polygon(s["poly"]), predicate="intersects").tolist()


def connect(items, seeds=None):
    """Vector connectivity and nets of every copper item -> dict (see the module doc).

    Task C4-f (control orig panel parts, default None = as before): `seeds` [{"id", "net", "poly" | "items"}] are pins
    that are not drawing pads (library pads at the library place).  A seed is not copper of the connectivity (it joins
    nothing); it gives its net to the bare pieces it touches (pieces without a drawing pin) and never changes the net
    of a piece that has one (that is reported in "seeds": foreign).  A jumper with "pin_ends" {"a"|"b": seed id} is a
    wire to that pin: that end is not snapped to copper, the wire takes the pin's net (row "net") and seeds the piece
    at its other end."""
    keys, geos = item_geoms(items)
    idx = {k: i for i, k in enumerate(keys)}
    tree = STRtree(geos)
    a, b = tree.query(geos, predicate="intersects")
    d = _DSU(len(keys))
    adj = collections.defaultdict(list)
    cen = [g.representative_point() for g in geos]
    for x, y in zip(a.tolist(), b.tolist()):
        if x < y:
            d.union(x, y)
            w = float(cen[x].distance(cen[y]))
            adj[x].append((y, w))
            adj[y].append((x, w))
    jrows = []
    sid = {s["id"]: s for s in (seeds or [])}
    wire_seeds = []                                      # Task C4-f: (item index, seed id, jumper id)
    for j in items.get("jumpers", []):
        pe = j.get("pin_ends") or {}
        if pe:                                           # Task C4-f: a wire to a pin at the library place
            cop = [e for e in ("a", "b") if e not in pe]
            ends = []
            for e in cop:
                pt = Point(*j[e])
                cand = tree.query(pt.buffer(J_END_MM), predicate="intersects").tolist()
                cand.sort(key=lambda i: (keys[i][0] != "p", geos[i].distance(pt)))
                ends.append(cand[0] if cand else None)
            pin = sid[next(iter(pe.values()))]
            if not cop or None in ends:
                jrows.append({"id": j["id"], "joined": False, "net": pin["net"], "pin": pin["id"]})
                continue
            wire_seeds.append((ends[0], pin["id"], j["id"]))
            jrows.append({"id": j["id"], "joined": True, "ends": [keys[ends[0]]], "net": pin["net"], "pin": pin["id"]})
            continue
        ends = []
        for e in ("a", "b"):
            pt = Point(*j[e])
            cand = tree.query(pt.buffer(J_END_MM), predicate="intersects").tolist()
            cand.sort(key=lambda i: (keys[i][0] != "p", geos[i].distance(pt)))
            ends.append(cand[0] if cand else None)
        if None in ends:
            jrows.append({"id": j["id"], "joined": False})
            continue
        d.union(*ends)
        w = float(np.hypot(*(np.asarray(j["a"]) - j["b"])))
        adj[ends[0]].append((ends[1], w))
        adj[ends[1]].append((ends[0], w))
        jrows.append({"id": j["id"], "joined": True, "ends": [keys[i] for i in ends]})
    group = [d.find(i) for i in range(len(keys))]
    pad_net = {}
    for p in items["pads"]:
        nets = sorted(set(p.get("pin_nets") or []))
        if len(nets) > 1:
            raise ValueError(f"pad {p['id']}: pins of two nets {nets}")
        if nets:
            pad_net[idx[("p", p["id"])]] = nets[0]
    gnets = collections.defaultdict(set)
    for i, n in pad_net.items():
        gnets[group[i]].add(n)
    src = pad_net                                       # the pins the nets spread from (drawing pads)
    seed_rows = []
    if seeds is not None:                               # Task C4-f: pins at the library place (see the doc)
        strong = {g: set(ns) for g, ns in gnets.items()}
        src = dict(pad_net)
        hits_of = {s["id"]: _seed_hits(s, tree, idx) for s in seeds}
        for i, s_id, jid in wire_seeds:
            hits_of.setdefault(s_id, []).append(i)
        for s in seeds:
            row = {"id": s["id"], "net": s["net"], "groups": [], "foreign": []}
            for i in hits_of.get(s["id"], []):
                g = group[i]
                if g in strong:
                    if s["net"] not in strong[g]:
                        row["foreign"].append({"item": "%s:%s" % keys[i], "nets": sorted(strong[g])})
                    elif g not in row["groups"]:
                        row["groups"].append(g)
                    continue
                if i in src and src[i] != s["net"]:
                    row["foreign"].append({"item": "%s:%s" % keys[i], "nets": [src[i]], "seed": True})
                    continue
                src[i] = s["net"]
                gnets[g].add(s["net"])
                if g not in row["groups"]:
                    row["groups"].append(g)
            seed_rows.append(row)
    members = collections.defaultdict(list)
    for i, g in enumerate(group):
        members[g].append(i)
    net = [None] * len(keys)
    conflicts = []
    for g, mem in members.items():
        ns = gnets.get(g, set())
        if len(ns) == 1:
            n = next(iter(ns))
            for i in mem:
                net[i] = n
        elif not ns:
            n = "N_" + min("%s:%s" % keys[i] for i in mem).replace(":", "_")
            for i in mem:
                net[i] = n
        else:                                           # nearest pin along the copper
            dist = {i: math.inf for i in mem}
            hq = []
            for i in mem:
                if i in src:
                    dist[i] = 0.0
                    net[i] = src[i]
                    heapq.heappush(hq, (0.0, i))
            while hq:
                dd, u = heapq.heappop(hq)
                if dd > dist[u]:
                    continue
                for v, w in adj[u]:
                    if v in src:
                        continue
                    if dd + w < dist[v]:
                        dist[v] = dd + w
                        net[v] = net[u]
                        heapq.heappush(hq, (dd + w, v))
            meets = []
            for u in mem:
                for v, _ in adj[u]:
                    if u < v and net[u] != net[v]:
                        inter = geos[u].intersection(geos[v])
                        c = inter.representative_point() if not inter.is_empty else cen[u]
                        meets.append({"a": "%s:%s" % keys[u], "b": "%s:%s" % keys[v], "nets": [net[u], net[v]],
                                      "xy": [round(c.x, 3), round(c.y, 3)]})
            conflicts.append({"group": g, "nets": sorted(ns), "meets": meets})
    by_net = collections.defaultdict(set)
    for i, g in enumerate(group):
        if keys[i][0] == "p" and i in pad_net:
            by_net[pad_net[i]].add(g)
    if seeds is None:
        opens = {n: sorted(gs) for n, gs in by_net.items() if len(gs) > 1}
    else:                                               # Task C4-f: a seed pin counts with its pieces (or alone)
        for r in seed_rows:
            by_net[r["net"]] |= set(r["groups"]) if r["groups"] else {"L:" + r["id"]}
        opens = {n: sorted(gs, key=str) for n, gs in by_net.items() if len(gs) > 1}
    res = {"keys": keys, "geos": geos, "tree": tree, "idx": idx, "group": group, "net": net, "pad_net": pad_net,
           "conflicts": conflicts, "opens": opens, "jumpers": jrows,
           "item_net": {"%s:%s" % k: net[i] for i, k in enumerate(keys)}}
    if seeds is not None:
        res["seeds"] = seed_rows
    return res


def locate(conn, xy, net=None, r=0.3):
    """Global copper group at a point (of a given net, if given): the item nearest within r mm."""
    pt = Point(*xy)
    best = None
    for i in conn["tree"].query(pt.buffer(r), predicate="intersects").tolist():
        if net is not None and conn["net"][i] != net:
            continue
        dd = conn["geos"][i].distance(pt)
        if best is None or dd < best[0]:
            best = (dd, i)
    return None if best is None else conn["group"][best[1]]


# ---------------------------------------------------------------- schematic
def read_symbols(sch=SCH):
    """{ref: {"value", "footprint", "uuid" (lowest unit), "units": [...]}} of the top-level symbols on the board (not
    #power, not (on_board no): those are fitted by hand and have no footprint)."""
    txt = pathlib.Path(sch).read_text()
    out = {}
    for m in re.finditer(r"\n\t\(symbol\n(.*?)\n\t\)(?=\n)", txt, re.S):
        blk = m.group(1)
        ref = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', blk)
        if not ref or ref.group(1).startswith("#") or "\n\t\t(on_board no)" in blk:
            continue
        r = ref.group(1)
        unit = int(re.search(r"\n\t\t\(unit (\d+)\)", blk).group(1))
        uuid = re.search(r'\n\t\t\(uuid "([^"]+)"\)', blk).group(1)
        val = re.search(r'\n\t\t\(property "Value" "([^"]*)"', blk).group(1)
        fpid = re.search(r'\n\t\t\(property "Footprint" "([^"]*)"', blk).group(1)
        fields = {k: v.replace('\\"', '"') for k, v in
                  re.findall(r'\n\t\t\(property "([^"]+)" "((?:[^"\\]|\\.)*)"', blk)
                  if k not in ("Reference", "Value", "Footprint")}
        s = out.setdefault(r, {"value": val, "footprint": fpid, "uuid": uuid, "unit": unit, "units": [],
                               "fields": fields})
        s["units"].append(unit)
        if unit < s["unit"]:
            s.update(uuid=uuid, unit=unit)
    return out


def parity_schematic(refs, out, sch=SCH, off_board=False):
    """The schematic next to a window board for DRC parity.  Default: a byte-for-byte copy -- the parts outside the
    window are then "missing footprint" items, classified "outside" (classify).  off_board=True sets (on_board no) on
    the symbols outside the window instead; NOT used: KiCad then names the unnamed nets after other pins
    (Net-(Q22-C) becomes Net-(R83-Pad2)), so the pads' nets no longer match the netlist.  Returns (symbols in the
    window, symbols set off board)."""
    txt = pathlib.Path(sch).read_text()
    if not off_board:
        pathlib.Path(out).write_text(txt)
        syms = read_symbols(sch)
        return len([r for r in syms if r in refs]), 0
    keep, off = 0, 0
    parts = []
    last = 0
    for m in re.finditer(r"\n\t\(symbol\n(.*?)\n\t\)(?=\n)", txt, re.S):
        blk = m.group(1)
        ref = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', blk)
        if not ref or ref.group(1).startswith("#"):
            continue
        if ref.group(1) in refs:
            keep += 1
            continue
        if "\n\t\t(on_board yes)" not in blk:
            continue
        s, e = m.span(1)
        parts.append(txt[last:s])
        parts.append(blk.replace("\n\t\t(on_board yes)", "\n\t\t(on_board no)", 1))
        last = e
        off += 1
    parts.append(txt[last:])
    pathlib.Path(out).write_text("".join(parts))
    return keep, off


# ---------------------------------------------------------------- the window board document
def _pins(p):
    out = []
    for k in p.get("keys", []):
        ref, num = N.pin_key(k).rsplit(".", 1)
        out.append((ref, num))
    return out


def grow_window(inner, pads):
    """The window rectangle grown to hold every pad of each part that has a pad inside the given rectangle (parts
    reached only by the growth are not pulled in: their pads are left out and the copper is cut around them)."""
    rect = list(map(float, inner))
    by_ref = collections.defaultdict(list)
    for p in pads:
        for ref, _ in _pins(p):
            by_ref[ref].append(p)
    ins = [p for p in pads if rect[0] <= p["xy"][0] <= rect[2] and rect[1] <= p["xy"][1] <= rect[3]]
    refs = {ref for p in ins for ref, _ in _pins(p)}
    for q in (q for r in refs for q in by_ref[r]):
        r_ = q["d"] / 2 + 0.2
        rect = [min(rect[0], q["xy"][0] - r_), min(rect[1], q["xy"][1] - r_),
                max(rect[2], q["xy"][0] + r_), max(rect[3], q["xy"][1] + r_)]
    return rect, sorted(refs)


def window_doc(name, inner, items, conn, symbols, sheetfile=""):
    """Board document of a window (build_pcb.py --board-doc) and its context (keep rectangle, ports, parts)."""
    rect, refs = grow_window(inner, items["pads"])
    edge = [rect[0] - EDGE_MARGIN_MM, rect[1] - EDGE_MARGIN_MM, rect[2] + EDGE_MARGIN_MM, rect[3] + EDGE_MARGIN_MM]
    keep = [edge[0] + EDGE_KEEP_MM, edge[1] + EDGE_KEEP_MM, edge[2] - EDGE_KEEP_MM, edge[3] - EDGE_KEEP_MM]
    keep_box = shp_box(*keep)
    inet = conn["item_net"]
    in_pads, out_pads = [], []
    for p in items["pads"]:
        pr = _pins(p)
        if pr:
            (in_pads if pr[0][0] in refs else out_pads).append(p)
        elif rect[0] <= p["xy"][0] <= rect[2] and rect[1] <= p["xy"][1] <= rect[3]:
            in_pads.append(p)
        else:
            out_pads.append(p)
    excl = [(np.asarray(p["xy"], float), p["d"] / 2 + EXCL_PAD_MM) for p in out_pads
            if keep[0] - 2 <= p["xy"][0] <= keep[2] + 2 and keep[1] - 2 <= p["xy"][1] <= keep[3] + 2]
    excl_u = unary_union([Point(*c).buffer(r, quad_segs=16) for c, r in excl]) if excl else None
    clip_poly = keep_box if excl_u is None else keep_box.difference(excl_u)

    def keep_pt(w2):
        def f(q):
            if not (keep[0] + w2 <= q[0] <= keep[2] - w2 and keep[1] + w2 <= q[1] <= keep[3] - w2):
                return False
            return all(math.hypot(q[0] - c[0], q[1] - c[1]) > r + w2 for c, r in excl)
        return f
    tracks, ports = [], []
    for e in items["elements"]:
        bb = repair.element_poly(e).bounds
        if bb[2] < keep[0] or bb[0] > keep[2] or bb[3] < keep[1] or bb[1] > keep[3]:
            continue
        n = inet["e:" + e["id"]]
        for sub, cs, ce in repair.split_piece(e, keep_pt(e["width_mm"] / 2)):
            tracks.append(dict({k: sub[k] for k in ("id", "type", "start", "mid", "end", "width_mm")}, net=n,
                               layer="B.Cu", comp=e.get("comp")))
            for flag, key in ((cs, "start"), (ce, "end")):
                if flag:
                    ports.append({"xy": sub[key], "d": e["width_mm"], "net": n, "of": sub["id"]})
    vias = []
    for j, jr in zip(items.get("jumpers", []), conn["jumpers"]):
        if not jr.get("joined"):
            continue
        if not all(keep_pt(float(j.get("width_mm", J_WIDTH_MM)) / 2)(j[e]) and keep_pt(VIA_D / 2)(j[e]) for e in ("a", "b")):
            continue
        n = inet["%s:%s" % tuple(jr["ends"][0])]
        a, b = np.asarray(j["a"], float), np.asarray(j["b"], float)
        tracks.append({"id": j["id"], "type": "seg", "start": a.tolist(), "mid": ((a + b) / 2).tolist(),
                       "end": b.tolist(), "width_mm": float(j.get("width_mm", J_WIDTH_MM)), "net": n, "layer": "F.Cu"})
        for e, xy in (("a", a), ("b", b)):
            if e in j.get("via_needed", []):
                vias.append({"xy": xy.tolist(), "d": VIA_D, "drill": VIA_DRILL, "net": n, "of": j["id"]})
    zones = []
    for kind_key, lst in (("t", items.get("tapers", [])), ("z", items.get("zones", []))):
        for z in lst:
            zp = repair.zone_poly(z)
            if not zp.intersects(keep_box):
                continue
            n = inet["%s:%s" % (kind_key, z["id"])]
            rings = repair.poly_rings(zp.intersection(clip_poly), min_area=0.005)
            for i, q in enumerate(rings):
                k = z.get("kind", "pour")
                zones.append({"id": z["id"] if len(rings) == 1 else f"{z['id']}~{i}", "kind": k, "net": n,
                              "outline": q["outline"], "holes": q["holes"], "priority": int(z.get("priority", 1)),
                              "clearance_mm": 0 if k == "teardrop" else float(z.get("clearance_mm", 0.2)),
                              "min_th": TD_MIN_TH if k == "teardrop" else 0.1, "comp": z.get("comp")})
    fps, by_ref, missing_sym = [], collections.defaultdict(list), []
    for p in in_pads:
        pr = _pins(p)
        if pr:
            by_ref[pr[0][0]].append((pr[0][1], p))
        else:
            fps.append({"ref": "H" + p["id"].replace("_", "x"), "value": "hole", "fpid": "", "path": "",
                        "board_only": True, "xy": p["xy"], "kind": "hole",
                        "pads": [{"num": "1", "xy": p["xy"], "d": p["d"], "drill": p["drill"],
                                  "net": inet["p:" + p["id"]], "id": p["id"]}]})
    for ref, lst in sorted(by_ref.items()):
        s = symbols.get(ref)
        if s is None:
            missing_sym.append(ref)
        xy = np.mean([q["xy"] for _, q in lst], axis=0).tolist()
        fps.append({"ref": ref, "value": s["value"] if s else ref, "fpid": s["footprint"] if s else "",
                    "fields": s["fields"] if s else {},
                    "path": "/" + s["uuid"] if s else "", "board_only": s is None, "xy": xy, "kind": "part",
                    "pads": [{"num": num, "xy": q["xy"], "d": q["d"], "drill": q["drill"],
                              "net": inet["p:" + q["id"]], "id": q["id"]} for num, q in sorted(lst, key=lambda t: t[0])]})
    for k, pt in enumerate(ports):
        fps.append({"ref": f"PORT{k + 1}", "value": "port", "fpid": "", "path": "", "board_only": True,
                    "xy": pt["xy"], "kind": "port",
                    "pads": [{"num": "1", "xy": pt["xy"], "d": pt["d"], "drill": 0, "net": pt["net"], "layer": "B.Cu"}]})
    nets = sorted({t["net"] for t in tracks} | {z["net"] for z in zones} |
                  {q["net"] for f in fps for q in f["pads"]} - {None})
    doc = {"frame": "roland_mm", "task": "12", "window": name, "inner_mm": list(map(float, inner)), "grown_mm": rect,
           "edge": edge, "keep_mm": keep, "sheetfile": sheetfile, "nets": nets, "footprints": fps, "tracks": tracks,
           "vias": vias, "zones": zones}
    ctx = {"refs": refs, "ports": ports, "keep": keep, "edge": edge, "rect": rect, "missing_symbols": missing_sym,
           "out_pads": len(out_pads), "excluded_pads": len(excl)}
    return doc, ctx


# ---------------------------------------------------------------- KiCad
def _kicad(args, what):
    B.kicad_closed()
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{what} failed: " + (p.stderr or p.stdout)[-3000:])
    return p


def kicad_build_doc(doc_path, board):
    board = pathlib.Path(board)
    for f in board.parent.glob(board.stem + ".kicad_*"):
        f.unlink()
    _kicad([KICAD_PY, str(SYNTH / "tools" / "build_pcb.py"), "--variant", "orig", "--board-doc", str(doc_path),
            "--out", str(board)], "build_pcb.py --board-doc")
    b = _j(board.with_name(board.stem + ".build.json"))
    from . import netcheck                       # copper of different nets touching: KiCad merges their nets
    b["net_check"] = netcheck.check(b, _j(doc_path), board.read_text())
    return b


def kicad_drc_parity(board, drc_json):
    """kicad-cli pcb drc --severity-all --schematic-parity --refill-zones --save-board (the board keeps KiCad's fill)."""
    B.kicad_closed()
    args = [KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "--schematic-parity", "--refill-zones",
            "--save-board", "-o", str(drc_json), str(board)]
    p = subprocess.run(args, capture_output=True, text=True)
    doc = _j(drc_json) if pathlib.Path(drc_json).exists() else None
    if doc is None:
        raise RuntimeError("kicad-cli drc failed: " + p.stderr[-2000:])
    return {"returncode": p.returncode, "drc": doc, "args": args[1:]}


_NET_RE = re.compile(r"\[([^\]]*)\]")


def board_uuids(board, doc):
    """{uuid: global copper key ("e:<element>", "z:<zone>", "t:<taper>", "p:<pad>") or "port"} of a saved window board
    (tracks by their integer nm ends, zones by name, pads by footprint reference and number)."""
    txt = pathlib.Path(board).read_text()
    out = {}
    ends = {}
    for t in doc["tracks"]:
        k = (tuple(int(round(v * 1e6)) for v in t["start"]), tuple(int(round(v * 1e6)) for v in t["end"]))
        ends[k] = t["id"]
    for m in re.finditer(r"\n\t\((?:segment|arc)\n\t\t\(start ([-\d.]+) ([-\d.]+)\)(?:\n\t\t\(mid [-\d. ]+\))?\n\t\t"
                         r"\(end ([-\d.]+) ([-\d.]+)\).*?\(uuid \"([^\"]+)\"\)", txt, re.S):
        k = ((int(round(float(m.group(1)) * 1e6)), int(round(float(m.group(2)) * 1e6))),
             (int(round(float(m.group(3)) * 1e6)), int(round(float(m.group(4)) * 1e6))))
        tid = ends.get(k)
        if tid:
            base = tid.split("~")[0]
            out[m.group(5)] = ("e:" + base) if base.startswith("t") or base.startswith("r.") else ("j:" + base)
    for m in re.finditer(r"\n\t\(zone\n.*?\(uuid \"([^\"]+)\"\)\n\t\t\(name \"([^\"]+)\"\)", txt, re.S):
        base = m.group(2).split("~")[0]
        out[m.group(1)] = ("t:" if re.fullmatch(r"z\d+\.\d+", base) else "z:") + base
    pads = {(f["ref"], q["num"], tuple(np.round(q["xy"], 4))): ("port" if f["kind"] == "port" else "p:" + str(q.get("id")))
            for f in doc["footprints"] for q in f["pads"]}
    for fm in re.finditer(r"\n\t\(footprint \"[^\"]*\"\n(.*?)\n\t\)(?=\n)", txt, re.S):
        blk = fm.group(1)
        ref = re.search(r'\(property "Reference" "([^"]*)"', blk).group(1)
        at = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)", blk)
        ox, oy = float(at.group(1)), float(at.group(2))
        for pm in re.finditer(r'\(pad "([^"]*)" \w+ \w+\n\t\t\t\(at ([-\d.]+) ([-\d.]+)\).*?\(uuid "([^"]+)"\)', blk, re.S):
            xy = (round(ox + float(pm.group(2)), 4), round(oy + float(pm.group(3)), 4))
            key = None
            for (r_, n_, q), v in pads.items():
                if r_ == ref and n_ == pm.group(1) and abs(q[0] - xy[0]) < 2e-3 and abs(q[1] - xy[1]) < 2e-3:
                    key = v
                    break
            if key:
                out[pm.group(4)] = key
    return out


def doc_geoms(doc):
    """{global copper key: shapely geometry of that item on the window board (clipped pieces united)}."""
    acc = collections.defaultdict(list)
    for tr in doc["tracks"]:
        base = tr["id"].split("~")[0]
        k = ("e:" + base) if (base.startswith("t") or base.startswith("r.")) else ("j:" + base)
        acc[k].append(repair.element_poly(tr))
    for z in doc["zones"]:
        base = z["id"].split("~")[0]
        k = ("t:" if re.fullmatch(r"z\d+\.\d+", base) else "z:") + base
        acc[k].append(repair.zone_poly(z))
    for f in doc["footprints"]:
        for q in f["pads"]:
            if q.get("id"):
                acc["p:" + str(q["id"])].append(Point(*q["xy"]).buffer(q["d"] / 2, quad_segs=16))
    return {k: unary_union(v) for k, v in acc.items()}


def classify(drc, ctx, conn, doc, uuids=None):
    """Every DRC item -> inside | port | edge | outside (see the module doc); counts by type and severity.

    The place of an item comes from the copper it names (uuid -> global key -> geometry on the window board): the
    nearest points of the two items, or the item itself; KiCad's "pos" only when the item is unknown and the pos lies
    on the board (an arc's pos is its centre, often far off the board).  port: the place is on a PORT pad (or names
    one); edge: within 0.6 mm of the keep rectangle; outside: an unconnected pair already joined by the region copper
    outside the window, or isolated / dangling copper whose region piece leaves the window, or a missing footprint of a
    part outside the window."""
    keep = ctx["keep"]
    ports = [(np.asarray(p["xy"], float), p["d"] / 2) for p in ctx["ports"]]
    inner = shp_box(*keep).buffer(-0.6)
    eb = shp_box(*ctx["edge"])
    dg = doc_geoms(doc)
    rows = []

    def near_port(pos):
        return any(math.hypot(pos[0] - c[0], pos[1] - c[1]) <= r + 0.1 for c, r in ports)

    def group_leaves(g):
        """Does global group g have copper outside the window keep rectangle?"""
        if g is None:
            return False
        kb = shp_box(*keep)
        for i, gg in enumerate(conn["group"]):
            if gg == g and not kb.contains(conn["geos"][i]):
                return True
        return False

    def gkey(k_):
        if k_ and k_ in conn["item_net"]:
            return conn["group"][conn["idx"][tuple(k_.split(":", 1))]]
        return None
    leaves_cache = {}
    sections = (("violations", drc.get("violations", [])), ("unconnected", drc.get("unconnected_items", [])),
                ("parity", drc.get("schematic_parity", [])))
    for sec, lst in sections:
        for v in lst:
            its = v.get("items", [])
            pos = [(it.get("pos", {}).get("x"), it.get("pos", {}).get("y")) for it in its if it.get("pos")]
            desc = [it.get("description", "") for it in its]
            keys = [(uuids or {}).get(it.get("uuid")) for it in its]
            geos = [dg.get(k_) if k_ and k_ != "port" else None for k_ in keys]
            place = None
            if len(geos) >= 2 and geos[0] is not None and geos[1] is not None:
                from shapely.ops import nearest_points
                a_, b_ = nearest_points(geos[0], geos[1])
                place = ((a_.x + b_.x) / 2, (a_.y + b_.y) / 2)
            else:
                for g_, p_ in zip(geos + [None] * len(pos), pos):
                    if p_ and p_[0] is not None and eb.contains(Point(*p_)) and (g_ is None or g_.distance(Point(*p_)) < 0.5):
                        place = p_
                        break
                if place is None:
                    g_ = next((g for g in geos if g is not None), None)
                    if g_ is not None:
                        rp = g_.representative_point()
                        place = (rp.x, rp.y)
            where = "inside"
            if "port" in keys or any("PORT" in s for s in desc) or (place and near_port(place)):
                where = "port"
            elif place and not inner.contains(Point(*place)):
                where = "edge"
            if sec == "parity" and v.get("type") == "missing_footprint":
                m = re.search(r"Missing footprint ([^ ]+)", v.get("description", ""))
                if m and m.group(1) not in ctx["refs"]:
                    where = "outside"
            gs = [gkey(k_) for k_ in keys]
            for i_, (g_, p_, s) in enumerate(zip(gs, pos, desc)):
                if g_ is None and p_ and p_[0] is not None and eb.contains(Point(*p_)):
                    m = _NET_RE.search(s)
                    gs[i_] = locate(conn, p_, m.group(1) if m else None)
            if v.get("type") == "unconnected_items" and len(gs) == 2 and gs[0] is not None and gs[0] == gs[1]:
                where = "outside"
            elif where != "port" and v.get("type") in ("isolated_copper", "track_dangling") and gs and gs[0] is not None:
                if gs[0] not in leaves_cache:
                    leaves_cache[gs[0]] = group_leaves(gs[0])
                if leaves_cache[gs[0]]:
                    where = "outside"
            rows.append({"section": sec, "type": v.get("type"), "severity": v.get("severity"), "where": where,
                         "keys": keys, "place": None if place is None else [round(place[0], 3), round(place[1], 3)],
                         "groups": gs,
                         "description": v.get("description"), "items": [{"description": s, "pos": p} for s, p in
                                                                       zip(desc, pos)]})
    summ = {"by_type": {}, "inside_errors": 0, "inside_warnings": 0, "inside_unconnected": 0, "inside_parity": 0,
            "total": len(rows)}
    for r in rows:
        d = summ["by_type"].setdefault(f"{r['section']}:{r['type']}", {})
        d[r["where"]] = d.get(r["where"], 0) + 1
        if r["where"] == "inside":
            if r["section"] == "unconnected":
                summ["inside_unconnected"] += 1
            elif r["section"] == "parity":
                summ["inside_parity"] += 1
            elif r["severity"] == "error":
                summ["inside_errors"] += 1
            else:
                summ["inside_warnings"] += 1
    return rows, summ


# ---------------------------------------------------------------- metrics
def window_px_box(name, inner, warp):
    if name in geom.WINDOWS:
        return tuple(geom.window(name)["box"])
    x0, y0, x1, y1 = inner
    q = fit._mm_to_px(warp, np.array([[x0, y0], [x1, y0], [x0, y1], [x1, y1]], float))
    return (int(math.floor(q[:, 0].min())), int(math.floor(q[:, 1].min())), int(math.ceil(q[:, 0].max())),
            int(math.ceil(q[:, 1].max())))


def board_gaps(cp, gz, warp, box_px, inner, n=20):
    """Narrowest copper gaps of the read-back board between different nets inside the window, each with the scan gap
    at that place (scan copper components 9a, edge to edge = (d - 1) px) and the check gap >= min(scan, 0.2) - 0.05."""
    polys = collections.defaultdict(list)
    ib = shp_box(*inner)
    for k in ("tracks", "pads"):
        for it in cp[k]:
            for q in it.get("poly", []):
                polys[it["net"]].append(Polygon(q["outline"], [h for h in q["holes"] if len(h) >= 3]).buffer(0))
    for z in cp["zones"]:
        for q in z.get("filled", []):
            polys[z["net"]].append(Polygon(q["outline"], [h for h in q["holes"] if len(h) >= 3]).buffer(0))
    U = {k: unary_union(v).intersection(ib) for k, v in polys.items() if k}
    U = {k: v for k, v in U.items() if not v.is_empty}
    ks = list(U)
    tree = STRtree([U[k] for k in ks])
    pairs = []
    for i, k in enumerate(ks):
        for j in tree.query(U[k].buffer(0.5), predicate="intersects").tolist():
            if j <= i:
                continue
            dd = U[k].distance(U[ks[j]])
            if dd < 0.5:
                from shapely.ops import nearest_points
                a, b = nearest_points(U[k], U[ks[j]])
                pairs.append((dd, k, ks[j], (a.x, a.y), (b.x, b.y)))
    pairs.sort()
    origin = np.asarray(gz["origin"], int)
    comp = gz["comp"]
    filled = gz["filled"].astype(bool)
    rows = []
    for dd, na, nb, pa, pb in pairs[:n]:
        qa, qb = fit._mm_to_px(warp, np.array([pa, pb]))
        ca = _nearest_comp(comp, filled, qa - origin)
        cb = _nearest_comp(comp, filled, qb - origin)
        scan_gap = None
        if ca and cb and ca != cb:
            c = ((qa + qb) / 2 - origin).astype(int)
            r = 25
            sub = comp[max(c[1] - r, 0):c[1] + r, max(c[0] - r, 0):c[0] + r]
            A, Bb = np.argwhere(sub == ca), np.argwhere(sub == cb)
            if len(A) and len(Bb):
                from scipy.spatial import cKDTree
                dpx = cKDTree(Bb).query(A)[0].min()
                s = float(math.sqrt(abs(np.linalg.det(warp.jacobian(np.array([qa]))[0]))))
                scan_gap = round(max(dpx - 1, 0) * s, 3)
        need = None if scan_gap is None else round(min(scan_gap, 0.2) - 0.05, 3)
        rows.append({"gap_mm": round(dd, 3), "nets": [na, nb], "xy": [round((pa[0] + pb[0]) / 2, 3),
                                                                   round((pa[1] + pb[1]) / 2, 3)],
                     "scan_gap_mm": scan_gap, "need_mm": need, "ok": dd >= (0.15 if need is None else need) - 1e-9})
    return {"pairs_below_0.5mm": len(pairs), "min_gap_mm": round(pairs[0][0], 3) if pairs else None,
            "all_ok": all(r["ok"] for r in rows), "rows": rows}


def _nearest_comp(comp, filled, q, r=4):
    x, y = int(round(q[0])), int(round(q[1]))
    sub = comp[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
    fs = filled[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
    yy, xx = np.nonzero(fs & (sub > 0))
    if not len(yy):
        return 0
    k = int(np.argmin(np.hypot(xx - (x - max(x - r, 0)), yy - (y - max(y - r, 0)))))
    return int(sub[yy[k], xx[k]])


def metrics(name, inner, board, out, doc, warp, images=True, log=print):
    gdoc = _j(WORK / "graph.json")
    gz = np.load(WORK / "graph.npz")
    cp = B.kicad_copper(board, out / f"{name}.copper.json")
    for t in cp["tracks"]:
        if t.get("id") and not re.fullmatch(r"t\d+\.\d+", t["id"]):
            t["id"] = None                              # clipped / repair pieces: no 9c chain position
    for z in cp["zones"]:
        z["teardrop"] = bool(z.get("teardrop")) or str(z.get("name") or "").startswith("td")
    want = {(tuple(int(round(v * 1e6)) for v in t["start"]), tuple(int(round(v * 1e6)) for v in t["end"])): t
             for t in doc["tracks"]}
    renets = []
    for t in cp["tracks"]:
        d0 = want.get((tuple(t["start_nm"]), tuple(t["end_nm"])))
        if d0 is not None and d0["net"] != t["net"]:
            renets.append({"id": d0["id"], "doc_net": d0["net"], "board_net": t["net"],
                           "xy": [round(v / 1e6, 3) for v in t["start_nm"]]})
    origin = np.asarray(gz["origin"], int)
    bx = window_px_box(name, inner, warp)
    H, W = gz["filled"].shape
    box_px = (max(bx[0], int(origin[0])), max(bx[1], int(origin[1])), min(bx[2], int(origin[0]) + W),
              min(bx[3], int(origin[1]) + H))                 # the region raster bounds the window
    x0, y0, x1, y1 = box_px
    sl = (slice(y0 - origin[1], y1 - origin[1]), slice(x0 - origin[0], x1 - origin[0]))
    O = gz["filled"][sl].astype(bool)
    mz = np.load(WORK / "mask.npz")
    ink = (mz["ink"][sl] | mz["restored"][sl]).astype(bool)

    def m2p(X):
        X = np.asarray(X, float)
        return fit._mm_to_px(warp, X.reshape(-1, 2)).reshape(X.shape) - (x0, y0)
    s = float(math.sqrt(abs(np.linalg.det(warp.jacobian(np.array([[(x0 + x1) / 2, (y0 + y1) / 2]]))[0]))))
    tj = _j(WORK / "tracks.json")
    manual = {m_["chain"] for m_ in tj["manual"]}
    lines = [(t.get("comp"), LineString(fit.piece_points(t, 12)), t["width_mm"]) for t in doc["tracks"]]
    chain_of = {e["id"]: e["chain"] for e in tj["elements"]}

    def chain_at(mm):
        pt = Point(*mm)
        best = min(((ln.distance(pt) - w / 2, c) for c, ln, w in lines), default=(9, None))
        return best[1] if best[0] <= 0.4 else None
    pads = [{"xy": q["xy"], "d": q["d"], "drill": q.get("drill") or 0} for f in doc["footprints"] for q in f["pads"]]
    cdoc = {"pads": pads, "zones": doc["zones"]}
    ctx = {"warp": warp, "shape": O.shape, "pads": pads, "ink": ink, "box_px": box_px,
           "pour": gz["pour"][sl].astype(bool), "chain_at": chain_at, "manual": manual, "s2": s * s}
    Nr, m = B.measure(cp, O, m2p, ctx, gdoc, cdoc, s)
    tile_rows = m.pop("tile_rows")
    (out / "tiles.json").write_text(json.dumps(tile_rows))
    m["gaps"] = board_gaps(cp, gz, warp, box_px, inner)
    m["kicad_renets"] = renets           # KiCad gave a track the net of the pad its copper reaches: a short
    m["box_px"] = list(box_px)
    m["mm_per_px"] = round(s, 6)
    m["targets"] = {"covered>=0.92": m["orig_covered"] >= 0.92, "extra<=0.10": m["extra"] <= 0.10,
                    "covered_tol1>=0.95": m["orig_covered_tol1"] >= 0.95, "extra_tol1<=0.05": m["extra_tol1"] <= 0.05,
                    "tiles>=0.85": m["tiles_10mm"]["below_0.85"] == 0,
                    "kinks_visible_0": m["kinks"]["kinks_over_0.1deg_visible"] == 0,
                    "gaps_ok": m["gaps"]["all_ok"]}
    del chain_of
    if images:
        m["images"] = {k: str(v) for k, v in B.window_images(O, Nr, box_px, out, m["places"], cdoc, m2p).items()}
    return m


# ---------------------------------------------------------------- pictures of the repairs
def repair_picture(rep, before, after, out, half_mm=2.5, S=8):
    """Scan crop around a repair: left the copper before (red outline), right after (green); the place marked."""
    warp = register.Warp.load()
    gray = cv2.medianBlur(geom.load_scan(), 3)
    pts = [rep[k] for k in ("at", "a", "b", "xy") if k in rep]
    if not pts and rep["kind"] in ("narrow", "drop", "shift"):
        ids = set(rep["elements"])
        pts = [e["mid"] for e in before["elements"] if e["id"] in ids or e.get("parent") in ids]
    c = np.mean(np.asarray(pts, float), axis=0)
    q = fit._mm_to_px(warp, np.array([c - half_mm, c + half_mm]))
    x0, y0 = np.floor(q.min(axis=0)).astype(int)
    x1, y1 = np.ceil(q.max(axis=0)).astype(int)
    crop = gray[y0:y1, x0:x1]
    big = cv2.cvtColor(cv2.resize(crop, None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC), cv2.COLOR_GRAY2BGR)
    box = shp_box(c[0] - half_mm * 1.5, c[1] - half_mm * 1.5, c[0] + half_mm * 1.5, c[1] + half_mm * 1.5)

    def draw(img, items, col):
        keys, geos = item_geoms({"elements": items["elements"], "tapers": items.get("tapers", []),
                                 "zones": items.get("zones", []), "pads": items["pads"]})
        for g in geos:
            if not g.intersects(box):
                continue
            for p in getattr(g, "geoms", [g]):
                if p.geom_type != "Polygon":
                    continue
                for ring in [p.exterior, *p.interiors]:
                    xy = (fit._mm_to_px(warp, np.asarray(ring.coords)) - (x0, y0)) * S
                    cv2.polylines(img, [np.round(xy).astype(np.int32)], True, col, 2, cv2.LINE_AA)
        mk = (fit._mm_to_px(warp, np.array([c]))[0] - (x0, y0)) * S
        cv2.drawMarker(img, (int(mk[0]), int(mk[1])), (255, 0, 0), cv2.MARKER_CROSS, 24, 2)
        return img
    left = draw(big.copy(), before, (0, 0, 230))
    right = draw(big.copy(), after, (0, 160, 0))
    for img, t in ((left, "before"), (right, "after")):
        cv2.putText(img, f"{rep['id']} {t}", (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (200, 0, 200), 2)
    pic = np.hstack([left, np.full((left.shape[0], 8, 3), 255, np.uint8), right])
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), pic)
    return out


# ---------------------------------------------------------------- scan evidence for repairs
class ScanLook:
    """What the scan shows at Roland mm points: copper (9a filled), ink (Task 7 ink + restored), or paper."""

    def __init__(self, work=WORK, warp=None):
        self.warp = warp or register.Warp.load()
        gz, mz = np.load(work / "graph.npz"), np.load(work / "mask.npz")
        self.origin = np.asarray(gz["origin"], int)
        self.cu = gz["filled"].astype(bool)
        self.ink = (mz["ink"] | mz["restored"]).astype(bool)

    def at(self, pts):
        """[(copper, ink)] booleans of each point (outside the region raster: paper)."""
        q = np.round(fit._mm_to_px(self.warp, np.asarray(pts, float).reshape(-1, 2)) - self.origin).astype(int)
        H, W_ = self.cu.shape
        ok = (q[:, 0] >= 0) & (q[:, 1] >= 0) & (q[:, 0] < W_) & (q[:, 1] < H)
        cu, ink = np.zeros(len(q), bool), np.zeros(len(q), bool)
        cu[ok] = self.cu[q[ok, 1], q[ok, 0]]
        ink[ok] = self.ink[q[ok, 1], q[ok, 0]]
        return cu, ink

    def line(self, a, b, step=0.04):
        """Fractions copper / ink / paper along a -> b, and the longest paper run (mm)."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = max(2, int(math.ceil(np.hypot(*(b - a)) / step)) + 1)
        pts = a + (b - a) * np.linspace(0, 1, n)[:, None]
        cu, ink = self.at(pts)
        paper = ~cu & ~ink
        run, best = 0, 0
        for v in paper:
            run = run + 1 if v else 0
            best = max(best, run)
        L = float(np.hypot(*(b - a)))
        return {"copper": round(float(cu.mean()), 3), "ink": round(float((ink & ~cu).mean()), 3),
                "paper": round(float(paper.mean()), 3), "paper_run_mm": round(best * L / max(n - 1, 1), 3)}

    def disc(self, c, r):
        g = np.mgrid[-r:r + 1e-9:0.04, -r:r + 1e-9:0.04].reshape(2, -1).T
        g = g[np.hypot(g[:, 0], g[:, 1]) <= r] + np.asarray(c, float)
        cu, ink = self.at(g)
        return {"copper": round(float(cu.mean()), 3), "ink": round(float((ink & ~cu).mean()), 3),
                "paper": round(float((~cu & ~ink).mean()), 3)}


def _group_geom(conn, g, clip=None):
    gs = [conn["geos"][i] for i, gg in enumerate(conn["group"]) if gg == g]
    u = unary_union(gs)
    return u if clip is None else u.intersection(clip)


def open_candidates(conn, items, opens, keep, look, clear=0.2):
    """For each open net in the window (opens: [{"net", "groups": {g: [pad ids]}}]) the shortest straight joins
    between its pieces inside the keep rectangle, with the scan along the join and the foreign copper it would pass
    (closer than width / 2 + clear).  Joins chosen by Kruskal over the joinable candidates (no foreign copper):
    "under_ink" when the scan shows no paper run over 0.12 mm (a break under the ink: an allowed repair), else
    "paper" (the copper is really apart: a question)."""
    from shapely.ops import nearest_points
    kb = shp_box(*keep)
    out = []
    widths = {}
    for e in items["elements"]:
        widths["e:" + e["id"]] = e["width_mm"]
    for o in opens:
        gl = [int(g) for g in o["groups"]]
        geo = {g: _group_geom(conn, g, kb) for g in gl}
        cands = []
        for i, ga in enumerate(gl):
            for gb in gl[i + 1:]:
                if geo[ga].is_empty or geo[gb].is_empty:
                    continue
                pa, pb = nearest_points(geo[ga], geo[gb])
                a, b = (pa.x, pa.y), (pb.x, pb.y)
                d = float(np.hypot(a[0] - b[0], a[1] - b[1]))
                # the bridge width: the narrowest track end it continues (the set, floor), 0.4 at least
                ws = []
                for gg, pt in ((ga, pa), (gb, pb)):
                    for k in conn["tree"].query(pt.buffer(0.05), predicate="intersects").tolist():
                        if conn["group"][k] == gg and conn["keys"][k][0] == "e":
                            ws.append(widths.get("e:" + conn["keys"][k][1], 0.6))
                w = min(ws) if ws else 0.6
                w = max([v for v in repair.WIDTH_SET if v <= w + 1e-9] or [0.4])
                ln = LineString([a, b]) if d > 1e-6 else Point(a)
                foreign = sorted({conn["net"][k] for k in conn["tree"].query(ln.buffer(w / 2 + clear),
                                                                              predicate="intersects").tolist()
                                  if conn["group"][k] not in (ga, gb)})
                ev = look.line(a, b) if d > 1e-6 else {"copper": 1, "ink": 0, "paper": 0, "paper_run_mm": 0}
                cands.append({"net": o["net"], "groups": [ga, gb], "a": [round(a[0], 4), round(a[1], 4)],
                              "b": [round(b[0], 4), round(b[1], 4)], "gap_mm": round(d, 3), "width_mm": w,
                              "foreign": foreign, "scan": ev,
                              "verdict": ("foreign" if foreign else
                                          "under_ink" if ev["paper_run_mm"] <= 0.12 else "paper")})
        cands.sort(key=lambda c: (c["verdict"] != "under_ink", c["gap_mm"]))
        d_ = {g: g for g in gl}

        def f(x):
            while d_[x] != x:
                x = d_[x]
            return x
        for c in cands:
            ra, rb = f(c["groups"][0]), f(c["groups"][1])
            c["chosen"] = ra != rb
            if c["chosen"]:
                d_[max(ra, rb)] = min(ra, rb)
        out.append({"net": o["net"], "groups": o["groups"], "candidates": cands})
    return out


def conflict_evidence(conn, conflicts, keep, look):
    """Scan at each meeting place of two nets inside the window: copper there (one copper on the scan: the conflict is
    not a fit contact -> a question) or ink / paper (a fit contact over the paper: cut at the place)."""
    kb = shp_box(*keep)
    rows = []
    for cf in conflicts:
        for m_ in cf["meets"]:
            if not kb.contains(Point(*m_["xy"])):
                continue
            ev = look.disc(m_["xy"], 0.15)
            rows.append(dict(m_, scan=ev, verdict="fit_contact" if ev["copper"] < 0.5 else "scan_copper"))
    return rows


BRIDGE_PAPER_MAX_MM = 3.5    # Task 12: a bridge Rev-A needs over paper is made without a question up to this long


def auto_bridges(name, items, conn, res, look, clear=0.2):
    """Task 12b: the bridges R23 allows without a question for the opens of a window (res = run() result after the
    repairs): open_candidates' Kruskal choice with no foreign copper on the straight path, under the ink or (Rev-A
    needs it) over paper up to BRIDGE_PAPER_MAX_MM, between pieces that hold no net conflict (a bridge to a conflict
    piece spreads the conflict).  -> [repair records] (ids r12b-<window>-NN, numbered by the caller)."""
    conf_groups = {g for cf in conn["conflicts"] for g in [cf["group"]]}
    opens = res["opens_in_window"]
    out = []
    for o in open_candidates(conn, items, opens, res["keep_mm"], look, clear=clear):
        for c in o["candidates"]:
            if not c.get("chosen") or c["verdict"] == "foreign":
                continue
            if c["verdict"] == "paper" and c["gap_mm"] > BRIDGE_PAPER_MAX_MM:
                continue
            if set(c["groups"]) & conf_groups:
                continue
            ink = c["verdict"] == "under_ink"
            ev = c["scan"]
            out.append({"window": name, "kind": "bridge", "frame": "roland_mm", "a": c["a"], "b": c["b"],
                        "width_mm": c["width_mm"], "comp": None, "nets": [c["net"]],
                        "what": f"new track {c['gap_mm']} mm x {c['width_mm']} mm joining two pieces of {c['net']}",
                        "why": ("R23: a break under the ink" if ink else "R23: Rev-A needs the connection (paper on the scan)")
                        + f"; scan along the join: copper {ev['copper']}, ink {ev['ink']}, paper {ev['paper']} (longest "
                        f"paper run {ev['paper_run_mm']} mm); no foreign copper within width/2 + {clear} mm; neither piece "
                        "holds a net conflict",
                        "checked": "winboard.auto_bridges (Task 12b: open_candidates on the rebuilt copper)"})
    return out


HOP_MAX_MM = 1.5             # Task 12b: one hop of a bridge chain through bare pieces (copper without pins)


def _width_at(conn, items_w, pt, groups):
    ws = [items_w.get(conn["keys"][i][0] + ":" + conn["keys"][i][1], 0.6) for i in
          conn["tree"].query(Point(*pt).buffer(0.05), predicate="intersects").tolist()
          if conn["keys"][i][0] == "e" and conn["group"][i] in groups]
    w = min(ws) if ws else 0.6
    return max([v for v in repair.WIDTH_SET if v <= w + 1e-9] or [0.4])


def bridge_chain(conn, items, ga, gb, look, area, clear=0.2):
    """Task 12b: the shortest chain of straight hops from piece ga to piece gb, through bare pieces (net "N_...":
    copper without pins, cut off by the drawing's ink) inside `area`, each hop <= HOP_MAX_MM between nearest points.
    Each hop: the scan along it, the foreign copper on it (closer than w/2 + clear, the hop's two pieces left out).
    -> [hops {"groups", "a", "b", "gap_mm", "width_mm", "foreign", "scan"}] or None."""
    from shapely.ops import nearest_points
    widths = {"e:" + e["id"]: e["width_mm"] for e in items["elements"]}
    bare = sorted({conn["group"][i] for i in conn["tree"].query(area, predicate="intersects").tolist()
                   if str(conn["net"][i]).startswith("N_")} - {ga, gb})
    nodes = [ga, gb] + bare
    geo = {g: _group_geom(conn, g) for g in nodes}
    dist = {ga: 0.0}
    prev = {}
    hq = [(0.0, ga)]
    done = set()
    while hq:
        d, u = heapq.heappop(hq)
        if u in done:
            continue
        done.add(u)
        if u == gb:
            break
        for v in nodes:
            if v in done or v == u:
                continue
            dd = geo[u].distance(geo[v])
            if dd > HOP_MAX_MM:
                continue
            if d + dd < dist.get(v, math.inf):
                dist[v] = d + dd
                prev[v] = u
                heapq.heappush(hq, (d + dd, v))
    if gb not in done:
        return None
    path = [gb]
    while path[-1] != ga:
        path.append(prev[path[-1]])
    path.reverse()
    hops = []
    for u, v in zip(path, path[1:]):
        pa, pb = nearest_points(geo[u], geo[v])
        gap = float(pa.distance(pb))
        if gap < 1e-6:
            continue
        w = _width_at(conn, widths, (pa.x, pa.y), {u, v})
        ln = LineString([(pa.x, pa.y), (pb.x, pb.y)])
        foreign = sorted({conn["net"][i] for i in conn["tree"].query(ln.buffer(w / 2 + clear),
                                                                      predicate="intersects").tolist()
                          if conn["group"][i] not in (u, v)})
        hops.append({"groups": [u, v], "a": [round(pa.x, 4), round(pa.y, 4)], "b": [round(pb.x, 4), round(pb.y, 4)],
                     "gap_mm": round(gap, 3), "width_mm": w, "foreign": foreign,
                     "scan": look.line((pa.x, pa.y), (pb.x, pb.y))})
    return hops


def unconnected_bridges(name, items, conn, res, rows, look):
    """Task 12b: bridges for the inside DRC unconnected pairs of a window: a chain of hops (bridge_chain) between the
    two pieces, every hop with no foreign copper and under the ink (paper run <= 0.12 mm); over paper (Rev-A needs it)
    only as one straight hop between the two pin pieces, up to BRIDGE_PAPER_MAX_MM (a chain over paper through a
    bare sliver -- often a letter fragment -- is weak evidence: question); no piece of a net conflict.  -> [repair records] (numbered by the caller)."""
    conf = {cf["group"] for cf in conn["conflicts"]}
    area = shp_box(*res["grown_mm"])
    out, done = [], set()
    for r in rows:
        if r["where"] != "inside" or r["section"] != "unconnected":
            continue
        gs = [conn["group"][conn["idx"][tuple(k.split(":", 1))]] for k in r["keys"] if k and k in conn["item_net"]]
        if len(gs) != 2 or gs[0] == gs[1] or tuple(sorted(gs)) in done:
            continue
        done.add(tuple(sorted(gs)))
        hops = bridge_chain(conn, items, gs[0], gs[1], look, area)
        if not hops:
            continue
        if any(h["foreign"] or set(h["groups"]) & conf for h in hops):
            continue
        paper = sum(h["gap_mm"] for h in hops if h["scan"]["paper_run_mm"] > 0.12)
        if paper > BRIDGE_PAPER_MAX_MM or (paper > 0 and len(hops) > 1):
            continue            # over paper only straight between the two pin pieces: a bare sliver is weak evidence
        net = conn["net"][conn["idx"][tuple(r["keys"][0].split(":", 1))]]
        for h in hops:
            ev = h["scan"]
            ink = ev["paper_run_mm"] <= 0.12
            out.append({"window": name, "kind": "bridge", "frame": "roland_mm", "a": h["a"], "b": h["b"],
                        "width_mm": h["width_mm"], "comp": None, "nets": [net],
                        "what": f"new track {h['gap_mm']} mm x {h['width_mm']} mm, hop {hops.index(h) + 1} of "
                                f"{len(hops)} joining two pieces of {net} (through bare copper)",
                        "why": ("R23: a break under the ink" if ink else "R23: Rev-A needs the connection (paper on "
                                "the scan)") + f"; scan along the join: copper {ev['copper']}, ink {ev['ink']}, paper "
                        f"{ev['paper']} (longest paper run {ev['paper_run_mm']} mm); no foreign copper within width/2 "
                        "+ 0.2 mm; no piece of a net conflict",
                        "checked": "winboard.unconnected_bridges (Task 12b: chain through bare pieces, KiCad "
                                   "unconnected pair inside the window)"})
    return out


def auto_cuts(name, conn, res, look, r_mm=0.12):
    """Task 12b: the cuts R23 allows without a question: a meeting place of two nets inside the window where the scan
    shows no copper (disc 0.15 mm: copper < 0.5 -- a contact of the vector fit over paper or ink, not Roland copper),
    cut there (the two track elements only, r_mm).  -> [repair records] (numbered by the caller)."""
    kb = shp_box(*res["keep_mm"])
    out, seen = [], []
    for cf in conn["conflicts"]:
        for m_ in cf["meets"]:
            if not kb.contains(Point(*m_["xy"])):
                continue
            els = [k.split(":", 1)[1] for k in (m_["a"], m_["b"]) if k.startswith("e:")]
            if not els or any(math.hypot(m_["xy"][0] - q[0], m_["xy"][1] - q[1]) < 0.3 for q in seen):
                continue
            ev = look.disc(m_["xy"], 0.15)
            if ev["copper"] >= 0.5:
                continue
            seen.append(m_["xy"])
            out.append({"window": name, "kind": "cut", "frame": "roland_mm", "at": m_["xy"], "r_mm": r_mm,
                        "elements": els, "nets": m_["nets"],
                        "what": f"cut the fit contact of {' / '.join(els)} ({r_mm * 2} mm)",
                        "why": f"R23: two nets {m_['nets']} meet where the scan shows no copper (disc 0.15 mm: copper "
                               f"{ev['copper']}, ink {ev['ink']}, paper {ev['paper']}) -- a contact of the 9c fit; cut at "
                               "the place, nothing else moved",
                        "checked": "winboard.auto_cuts (Task 12b)"})
    return out


# ---------------------------------------------------------------- questions (R23)
def _draw_geo(img, g, warp, x0, y0, S, col, th=2):
    for p in getattr(g, "geoms", [g]):
        if p.geom_type == "LineString":
            xy = (fit._mm_to_px(warp, np.asarray(p.coords)) - (x0, y0)) * S
            cv2.polylines(img, [np.round(xy).astype(np.int32)], False, col, th, cv2.LINE_AA)
            continue
        if p.geom_type != "Polygon":
            continue
        for ring in [p.exterior, *p.interiors]:
            xy = (fit._mm_to_px(warp, np.asarray(ring.coords)) - (x0, y0)) * S
            cv2.polylines(img, [np.round(xy).astype(np.int32)], True, col, th, cv2.LINE_AA)


def three_panel(conn, rect, out, marks=(), proposal=(), label="", S=6, warp=None, gray=None):
    """A question picture (R23): scan | now (copper outlined in the colour of its net, the place marked) | proposed
    (copper grey, the proposal -- shapely geometries in Roland mm -- in magenta, label on top)."""
    warp = warp or register.Warp.load()
    gray = gray if gray is not None else cv2.medianBlur(geom.load_scan(), 3)
    q = fit._mm_to_px(warp, np.array([[rect[0], rect[1]], [rect[2], rect[3]]], float))
    x0, y0 = np.floor(q.min(axis=0)).astype(int)
    x1, y1 = np.ceil(q.max(axis=0)).astype(int)
    base = cv2.cvtColor(cv2.resize(gray[y0:y1, x0:x1], None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC),
                        cv2.COLOR_GRAY2BGR)
    rb = shp_box(*rect)
    ids = [i for i, g in enumerate(conn["geos"]) if g.intersects(rb)]
    nets = sorted({conn["net"][i] for i in ids})
    rng = np.random.RandomState(7)
    col = {n: tuple(int(v) for v in rng.randint(0, 200, 3)) for n in nets}
    now, prop = base.copy(), base.copy()
    for i in ids:
        _draw_geo(now, conn["geos"][i], warp, x0, y0, S, col[conn["net"][i]])
        _draw_geo(prop, conn["geos"][i], warp, x0, y0, S, (150, 150, 150), 1)
    for g in proposal:
        _draw_geo(prop, g, warp, x0, y0, S, (200, 0, 200), 3)
    for img in (now, prop):
        for xy, t_ in marks:
            pt = (fit._mm_to_px(warp, np.array([xy]))[0] - (x0, y0)) * S
            cv2.drawMarker(img, (int(pt[0]), int(pt[1])), (0, 0, 255), cv2.MARKER_TILTED_CROSS, 22, 2)
            cv2.putText(img, t_, (int(pt[0]) + 8, int(pt[1]) + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
    seen = set()
    for i in ids:                                       # net names at their pads
        n = conn["net"][i]
        if n in seen or conn["keys"][i][0] != "p":
            continue
        seen.add(n)
        c = conn["geos"][i].centroid
        pt = (fit._mm_to_px(warp, np.array([[c.x, c.y]]))[0] - (x0, y0)) * S
        cv2.putText(now, n[:20], (int(pt[0]) + 6, int(pt[1]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col[n], 1, cv2.LINE_AA)
    for img, t_ in ((base, "scan"), (now, "now"), (prop, "proposed: " + label)):
        cv2.putText(img, t_[:60], (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 0, 200), 2)
    pad = np.full((base.shape[0], 6, 3), 255, np.uint8)
    pic = np.hstack([base, pad, now, pad, prop])
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), pic)
    return out


QPIC_MIN_MM = 13.0           # Task 12b round 1: a question picture shows at least this field
QPIC_MAX_MM = 30.0
QPIC_PANEL_PX = 760
QPIC_COLOURS = [(0, 90, 230), (0, 160, 0), (200, 0, 160), (0, 150, 200), (160, 90, 0)]   # BGR, one per net


def _fill_geo(img, g, warp, x0, y0, S, col, alpha):
    over = img.copy()
    for p in getattr(g, "geoms", [g]):
        if p.geom_type != "Polygon":
            continue
        ext = np.round((fit._mm_to_px(warp, np.asarray(p.exterior.coords)) - (x0, y0)) * S).astype(np.int32)
        cv2.fillPoly(over, [ext], col)
        for r in p.interiors:
            hole = np.round((fit._mm_to_px(warp, np.asarray(r.coords)) - (x0, y0)) * S).astype(np.int32)
            cv2.fillPoly(over, [hole], (255, 255, 255))
    cv2.addWeighted(over, alpha, img, 1 - alpha, 0, dst=img)


def question_picture(conn, items, q, out, warp=None, gray=None, proposal=(), label=""):
    """Task 12b round 1: a question picture a user can read -- scan | now | proposed over a field of at least
    QPIC_MIN_MM (grown to hold the places, the gap and the pins of the pieces in question).  The pieces in question
    (q["groups"]) are filled in the colour of their net, the rest of the copper pale grey; every pin pad of those
    pieces is labelled "ref.pad (net)"; the decision places are numbered red crosses exactly where the geometry puts
    them; the proposal is drawn in magenta on the third panel; a legend of the nets on top."""
    warp = warp or register.Warp.load()
    gray = gray if gray is not None else cv2.medianBlur(geom.load_scan(), 3)
    gs = set(q.get("groups", []))
    hi = [i for i, g in enumerate(conn["group"]) if g in gs]
    pts = [pl["xy"] for pl in q["places"]] + [pl[k] for pl in q["places"] for k in ("a", "b") if k in pl]
    c = np.mean(np.asarray(pts, float), axis=0)
    pads = [i for i in hi if conn["keys"][i][0] == "p"]
    pp = [(conn["geos"][i].centroid.x, conn["geos"][i].centroid.y) for i in pads]
    pp = [xy for xy in pp if math.hypot(xy[0] - c[0], xy[1] - c[1]) <= QPIC_MAX_MM / 2]
    allp = np.asarray(pts + pp, float)
    lo, hi_ = allp.min(0) - 1.5, allp.max(0) + 1.5
    half = max(QPIC_MIN_MM / 2, *(np.maximum(hi_ - c, c - lo)))
    half = min(half, QPIC_MAX_MM / 2)
    rect = [c[0] - half, c[1] - half, c[0] + half, c[1] + half]
    qq = fit._mm_to_px(warp, np.array([[rect[0], rect[1]], [rect[2], rect[3]]], float))
    x0, y0 = np.floor(qq.min(axis=0)).astype(int)
    x1, y1 = np.ceil(qq.max(axis=0)).astype(int)
    S = QPIC_PANEL_PX / max(x1 - x0, 1)
    base = cv2.cvtColor(cv2.resize(gray[y0:y1, x0:x1], None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC),
                        cv2.COLOR_GRAY2BGR)
    rb = shp_box(*rect)
    ids = [i for i, g in enumerate(conn["geos"]) if g.intersects(rb)]
    hs = set(hi)
    nets = sorted({conn["net"][i] for i in ids if i in hs})
    col = {n: QPIC_COLOURS[k % len(QPIC_COLOURS)] for k, n in enumerate(nets)}
    now = base.copy()
    for i in ids:
        if i not in hs:
            _fill_geo(now, conn["geos"][i], warp, x0, y0, S, (150, 150, 150), 0.35)
    for i in ids:
        if i in hs:
            _fill_geo(now, conn["geos"][i], warp, x0, y0, S, col[conn["net"][i]], 0.55)
    prop = now.copy()
    for g in proposal:
        _fill_geo(prop, g, warp, x0, y0, S, (200, 0, 200), 0.75)
    to = lambda xy: tuple(int(v) for v in (fit._mm_to_px(warp, np.array([xy]))[0] - (x0, y0)) * S)  # noqa: E731
    for img in (now, prop):
        for i in ids:
            if i in hs and conn["keys"][i][0] == "p":
                p = next((p_ for p_ in items["pads"] if p_["id"] == conn["keys"][i][1]), None)
                name = ", ".join(p.get("keys") or []) if p else ""
                name = name or conn["keys"][i][1]
                xy = conn["geos"][i].centroid
                pt = to((xy.x, xy.y))
                cv2.circle(img, pt, 5, (0, 0, 0), -1)
                cv2.putText(img, name[:18], (pt[0] + 7, pt[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 3,
                            cv2.LINE_AA)
                cv2.putText(img, name[:18], (pt[0] + 7, pt[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                            col.get(conn["net"][i], (0, 0, 0)), 1, cv2.LINE_AA)
        for k, pl in enumerate(q["places"], 1):
            pt = to(pl["xy"])
            cv2.drawMarker(img, pt, (0, 0, 255), cv2.MARKER_TILTED_CROSS, 26, 3)
            if len(q["places"]) > 1:
                cv2.putText(img, str(k), (pt[0] + 10, pt[1] + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    for img, t_ in ((base, f"scan, {2 * half:.0f} mm"), (now, "now"), (prop, "proposed: " + label)):
        cv2.rectangle(img, (0, 0), (img.shape[1], 28), (255, 255, 255), -1)
        cv2.putText(img, t_[:60], (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (120, 0, 120), 2)
    leg = np.full((26 * max(len(nets), 1) + 8, base.shape[1] * 3 + 12, 3), 255, np.uint8)
    for k, n in enumerate(nets):
        cv2.rectangle(leg, (8, 8 + 26 * k), (30, 26 + 26 * k), col[n], -1)
        cv2.putText(leg, n, (38, 24 + 26 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    sep = np.full((base.shape[0], 6, 3), 255, np.uint8)
    pic = np.vstack([leg, np.hstack([base, sep, now, sep, prop])])
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), pic)
    return out


def _nets_of(conn, keys):
    return sorted({conn["item_net"].get(k) for k in keys if k in conn["item_net"]} - {None})


def build_questions(name, items, conn, res, rows, out_dir, predicted=(), pad_fix=(), look=None, cluster_mm=1.0,
                    half_mm=2.5, S=8, log=print):
    """R23 (Task 12b rework): the places inside the window that still break the DRC goal after the allowed repairs,
    grouped by cause -> one question per group with 2-3 options and a picture scan / now / proposed.
      conflict    two schematic nets on one piece (net conflict meets, shorting items): key = the pair of nets; the scan
                  at the place tells a contact of the fit over paper ("fit_contact": a cut R23 allows) from one piece of
                  copper on the scan ("scan_copper": which net it carries is the user's call); predicted 5b pads near
                  and their pad_fix decisions are quoted.
      open        unconnected items: the gap is measured between the two copper pieces themselves (nearest points of
                  their vector geometry inside the grown window), never from KiCad's marker; a piece that holds a net
                  conflict joins that conflict's question; a J jumper is offered only when foreign copper lies on the
                  straight path (else the gap is a bridge R23 allows, made by `bridges`, and is listed as such).
      clearance   key = the pair of nets (one with the nets of a conflict joins that conflict); narrowing is offered
                  only when a narrower width of the set exists.
      fit         (Task 12b) all remaining clearances, the shorts with a bare piece (net "N_...": no pin, so no
                  schematic conflict) and the conflicts whose places are all contacts of the fit over paper / ink: one question per window, one decision (refit 9c / narrow / DRC exception).
      open_outside  the nearest points of the two whole pieces lie outside the grown window: a break of the whole
                  board (Task 13a), listed per net.
    Places with one key are one question (all places listed, the first drawn, the others marked)."""
    from shapely.ops import nearest_points
    look = look or ScanLook()
    grown = shp_box(*res["grown_mm"])
    raw = []
    for r in rows:
        if r["where"] != "inside" or not r.get("place"):
            continue
        if r["section"] == "unconnected" or (r["section"] == "violations" and r["severity"] == "error"):
            raw.append({"kind": r["type"], "xy": r["place"], "keys": [k for k in r["keys"] if k]})
    for cf in res["conflicts_in_window"]:
        for m_ in cf["meets"]:
            raw.append({"kind": "net_conflict", "xy": m_["xy"], "keys": [m_["a"], m_["b"]], "nets": m_["nets"]})
    conf_group_nets = {cf["group"]: sorted(cf["nets"]) for cf in conn["conflicts"]}
    widths = {"e:" + e["id"]: e["width_mm"] for e in items["elements"]}
    pads_by_id = {p["id"]: p for p in items["pads"]}
    fix_by_pin = {f["pin"]: f for f in pad_fix}
    groups = collections.OrderedDict()
    for x in sorted(raw, key=lambda x: (round(x["xy"][0], 3), round(x["xy"][1], 3), x["kind"], tuple(x["keys"]))):
        place = {"xy": [round(float(v), 3) for v in x["xy"]], "kind": x["kind"]}
        if x["kind"] == "unconnected_items":
            gs = [conn["group"][conn["idx"][tuple(k.split(":", 1))]] for k in x["keys"] if k in conn["item_net"]]
            if len(gs) != 2:
                continue
            cg = [g for g in gs if g in conf_group_nets]
            ga, gb = (_group_geom(conn, g) for g in gs)       # the whole pieces: the break may lie outside the window
            if ga.is_empty or gb.is_empty:
                continue
            pa, pb = nearest_points(ga, gb)
            gap = float(pa.distance(pb))
            w = max([v for v in repair.WIDTH_SET if v <= min(
                [widths.get(conn["keys"][i][0] + ":" + conn["keys"][i][1], 0.6) for i in
                 conn["tree"].query(Point(pa.x, pa.y).buffer(0.05), predicate="intersects").tolist()
                 if conn["keys"][i][0] == "e" and conn["group"][i] in gs] or [0.6]) + 1e-9] or [0.4])
            ln = LineString([(pa.x, pa.y), (pb.x, pb.y)]) if gap > 1e-6 else Point(pa.x, pa.y)
            foreign = sorted({conn["net"][i] for i in conn["tree"].query(ln.buffer(w / 2 + 0.2),
                                                                          predicate="intersects").tolist()
                              if conn["group"][i] not in gs})
            ev = look.line((pa.x, pa.y), (pb.x, pb.y)) if gap > 1e-6 else {"paper_run_mm": 0.0}
            place.update(groups=[int(g) for g in gs],
                         inside=bool(grown.contains(Point((pa.x + pb.x) / 2, (pa.y + pb.y) / 2))),
                         xy=[round((pa.x + pb.x) / 2, 3), round((pa.y + pb.y) / 2, 3)], a=[round(pa.x, 3), round(pa.y, 3)],
                         b=[round(pb.x, 3), round(pb.y, 3)], gap_mm=round(gap, 3), width_mm=w, foreign=foreign,
                         paper_run_mm=ev["paper_run_mm"], net=conn["net"][conn["idx"][tuple(x["keys"][0].split(":", 1))]])
            if cg:
                key = ("conflict", tuple(conf_group_nets[cg[0]]))
                place["note"] = "a piece of this open holds the conflict"
            elif not place["inside"]:
                key = ("open_outside", place["net"])
            elif foreign:
                key = ("open_foreign", place["net"])
            else:
                key = ("open_bridge", place["net"])
        elif x["kind"] in ("net_conflict", "shorting_items"):
            nets = sorted(x.get("nets") or _nets_of(conn, x["keys"]))
            gk = [conn["group"][conn["idx"][tuple(k.split(":", 1))]] for k in x["keys"] if k in conn["item_net"]]
            gk = [g_ for g_ in gk if g_ in conf_group_nets]
            if gk:                                   # one question per conflict group, named by all its nets
                nets = conf_group_nets[gk[0]]
            ev = look.disc(x["xy"], 0.15)
            place.update(scan=ev, verdict="fit_contact" if ev["copper"] < 0.5 else "scan_copper",
                         groups=sorted({int(conn["group"][conn["idx"][tuple(k.split(":", 1))]]) for k in x["keys"]
                                        if k in conn["item_net"]}))
            key = ("conflict", tuple(nets))
        else:
            nets = _nets_of(conn, x["keys"])
            els = [k for k in x["keys"] if k in widths]
            place.update(elements=els, widths=[widths[k] for k in els],
                         groups=sorted({int(conn["group"][conn["idx"][tuple(k.split(":", 1))]]) for k in x["keys"]
                                        if k in conn["item_net"]}))
            key = ("clearance", tuple(nets))
        g = groups.setdefault(key, {"key": key, "places": []})
        if all(math.hypot(q["xy"][0] - place["xy"][0], q["xy"][1] - place["xy"][1]) > 0.05 for q in g["places"]):
            g["places"].append(place)
    # conflicts of one copper group named by different pairs of its nets (a meeting place names two, an open of a
    # conflict piece all of them) are one question
    ck = sorted([k_ for k_ in groups if k_[0] == "conflict"], key=lambda k_: -len(k_[1]))
    for i_, big in enumerate(ck):
        if big not in groups:
            continue
        for small in ck[i_ + 1:]:
            if small in groups and set(small[1]) & set(big[1]) and (set(small[1]) <= set(big[1])):
                groups[big]["places"] += groups.pop(small)["places"]
    conf_keys = [k_ for k_ in groups if k_[0] == "conflict"]
    for k_ in [k_ for k_ in groups if k_[0] == "clearance"]:
        hit = [c_ for c_ in conf_keys if set(k_[1]) and set(k_[1]) <= set(c_[1])]
        if hit:
            for q in groups.pop(k_)["places"]:
                q["note"] = "clearance between the same nets as the conflict"
                groups[hit[0]]["places"].append(q)
    # one nature, one decision: every remaining clearance and every conflict whose places are all contacts of the
    # fit over paper / ink (the scan shows the two coppers apart) is a defect of the 9c fit -> one question per window
    fit_keys = [k_ for k_, g_ in groups.items() if k_[0] == "clearance" or
                (k_[0] == "conflict" and (any(str(n_).startswith("N_") for n_ in k_[1]) or
                                          all(q.get("verdict") == "fit_contact" or q["kind"] in
                                              ("clearance", "hole_clearance") for q in g_["places"])))]
    if fit_keys:
        merged = {"key": ("fit", ("9c fit",)), "places": []}
        for k_ in fit_keys:
            for q in groups.pop(k_)["places"]:
                q["nets"] = list(k_[1])
                merged["places"].append(q)
        groups[merged["key"]] = merged
    warp = register.Warp.load()
    gray = cv2.medianBlur(geom.load_scan(), 3)
    qs = []
    for k, g in enumerate(sorted(groups.values(), key=lambda g: (g["key"][0], g["places"][0]["xy"])), 1):
        kind, what = g["key"][0], g["key"][1]
        pl = g["places"]
        c = np.asarray(pl[0]["xy"], float)
        nets = list(what) if isinstance(what, tuple) else [what]
        near_pred = sorted({pid for q in pl for pid in predicted if pid in pads_by_id and
                            math.hypot(*(np.asarray(pads_by_id[pid]["xy"]) - q["xy"])) <= 2.0})
        pins_near = sorted({pin for pid in near_pred for pin in (pads_by_id[pid].get("keys") or [pid])})
        fixes = [fix_by_pin[p_] for p_ in pins_near if p_ in fix_by_pin]
        prop, label = [], ""
        if kind == "conflict":
            fitc = [q for q in pl if q.get("verdict") == "fit_contact"]
            prop, label = [Point(*q["xy"]).buffer(0.25) for q in (fitc or pl[:1])], "cut here"
            fx = "; ".join(f"{f['pin']}: {'оставлена' if f.get('keep') else 'сдвинута'} ({f['why'][:90]}…)" for f in fixes)
            if False:
                pass
            else:
                opts = [f"A: на скане это одна медь, а по схеме здесь две цепи ({' и '.join(nets)}). Разрезать медь "
                        "в отмеченном месте — тогда каждый вывод останется на своей цепи",
                        ("B: ошибка в месте вывода " + ", ".join(pins_near) + " (его отверстие на скане не видно, место "
                         "посчитано по соседним выводам) — укажите по фото платы, где он на самом деле")
                        if pins_near else
                        "B: медь соединяется только в нашей подгонке, на плате Roland здесь зазор — перерисовать подгонку",
                        "C: оставить как на рисунке Roland и разобрать при сверке всей платы"]
        elif kind == "open_foreign":
            q = min(pl, key=lambda q: q["gap_mm"])
            prop = [LineString([q["a"], q["b"]]).buffer(0.3), Point(*q["a"]).buffer(0.4), Point(*q["b"]).buffer(0.4)]
            label = f"J {q['gap_mm']} mm"
            c = np.asarray(q["xy"], float)
            opts = [f"A: соединить два куска цепи {what} проводом-перемычкой {q['gap_mm']} мм поверх платы (дорожкой "
                    f"нельзя: на прямом пути чужая медь — {', '.join(q['foreign'][:3])})",
                    "B: провести дорожку по нижней стороне в обход",
                    "C: не соединять здесь — сначала проверить, не порвана ли эта цепь в другом месте платы"]
        elif kind == "open_outside":
            q = min(pl, key=lambda q: q["gap_mm"])
            prop = [LineString([q["a"], q["b"]]).buffer(0.3)]
            label = f"break outside the window, {q['gap_mm']} mm"
            opts = [f"A: куски цепи {what} ближе всего друг к другу вне этого окна ({q['gap_mm']} мм) — разобрать на "
                    "всей плате, здесь ничего не делать",
                    "B: соединить проводом-перемычкой в окне", "C: оставить разрыв (так задумано)"]
        elif kind == "open_bridge":
            q = min(pl, key=lambda q: q["gap_mm"])
            prop = [LineString([q["a"], q["b"]]).buffer(q["width_mm"] / 2)]
            label = f"bridge {q['gap_mm']} mm"
            c = np.asarray(q["xy"], float)
            opts = [f"A: дорисовать медь {q['gap_mm']} мм по прямой (чужой меди на пути нет, но на скане там бумага)",
                    "B: соединить проводом-перемычкой",
                    "C: оставить разрыв (так задумано)"]
        elif kind == "fit":
            prop, label = [Point(*q["xy"]).buffer(0.2) for q in pl], "fit places"
            n_c = sum(q.get("verdict") == "fit_contact" for q in pl)
            n_n = sum(1 for q in pl if q["kind"] == "clearance" and q.get("widths") and
                      any(v < min(q["widths"]) - 1e-9 for v in repair.WIDTH_SET))
            opts = [f"A (рекомендую): в {len(pl)} местах наша подгонка дорожек легла ближе 0.2 мм к соседней меди или "
                    f"коснулась её ({n_c} касаний), хотя на скане между ними зазор — подогнать эти места заново",
                    f"B: сузить дорожку на шаг там, где можно ({n_n} мест), остальное оставить с исключением в правилах",
                    "C: оставить как есть, записав исключения в правила проверки (.kicad_dru)"]
        else:
            ws = [w for q in pl for w in q.get("widths", [])]
            w0 = min(ws) if ws else None
            narrower = [v for v in repair.WIDTH_SET if w0 is not None and v < w0 - 1e-9]
            if narrower:
                w1 = max(narrower)
                q = pl[0]
                kk = q["elements"][int(np.argmin(q["widths"]))]
                e = next(e for e in items["elements"] if "e:" + e["id"] == kk)
                prop, label = [repair.element_poly(dict(e, width_mm=w1))], f"{kk} {w0} -> {w1} mm"
                opts = [f"A: сузить {kk} с {w0} до {w1} мм (ось на месте, кромка отходит на {round((w0 - w1) / 2, 3)} мм)",
                        "B: сдвинуть подгонку 9c от соседа на недостающие сотые мм (сдвиг меди — R23)",
                        "C: оставить как у Roland — исключение DRC в .kicad_dru для этого места"]
            else:
                opts = [f"A: оставить как у Roland — исключение DRC в .kicad_dru (уже самая узкая ширина набора "
                        f"{w0} мм, сужать некуда)" if w0 else "A: оставить как у Roland — исключение DRC в .kicad_dru",
                        "B: сдвинуть подгонку 9c от соседа на недостающие сотые мм (сдвиг меди — R23)",
                        "C: уменьшить площадку / переход (если зазор у площадки)"]
        rect = [c[0] - half_mm, c[1] - half_mm, c[0] + half_mm, c[1] + half_mm]
        qid = f"q12b-{name}-{k:02d}"
        png = pathlib.Path(out_dir) / f"{qid}.png"
        marks = [(q["xy"], str(i + 1) if len(pl) > 1 else "") for i, q in enumerate(pl)
                 if rect[0] <= q["xy"][0] <= rect[2] and rect[1] <= q["xy"][1] <= rect[3]]
        qg = sorted({g_ for q_ in pl for g_ in q_.get("groups", [])})
        question_picture(conn, items, {"places": pl, "groups": qg}, png, warp=warp, gray=gray, proposal=prop,
                         label=label)
        qs.append({"id": qid, "window": name, "kind": kind, "nets": nets, "xy": [round(float(c[0]), 3),
                   round(float(c[1]), 3)], "places": pl, "predicted_pads_near": pins_near,
                   "pad_fix": [{"pin": f["pin"], "keep": bool(f.get("keep")), "id": f["id"]} for f in fixes],
                   "options": opts, "picture": B._rel(png)})
    d = pathlib.Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("q12*.png"):
        if f.stem not in {q_["id"] for q_ in qs}:
            f.unlink()
    (d / "questions.json").write_text(json.dumps(qs, indent=1, ensure_ascii=False))
    log and log(f"{name}: {len(qs)} questions ({sum(len(q_['places']) for q_ in qs)} places)")
    return qs


# ---------------------------------------------------------------- one window
def windows():
    warp = register.Warp.load()
    return {k: list(v) for k, v in fit.arc_windows(_j(WORK / "graph.json"), warp).items()}


def run(name, before=False, out_dir=None, images=True, log=print, items_docs=None):
    t0 = time.time()
    warp = register.Warp.load()
    inner = windows()[name]
    out = pathlib.Path(out_dir or OUT / name / ("before" if before else "after"))
    out.mkdir(parents=True, exist_ok=True)
    items0, docs = items_docs or load_items()
    cur = _j(CURATION)
    reps = [] if before else repair.for_window(cur)
    for r_ in reps:                                     # R23: no repair that moves Roland copper without the user
        ok_, why_ = repair.check_limits(r_)
        if not ok_:
            raise ValueError(f"repair {r_['id']}: {why_}")
    items, rep_rows = repair.apply(items0, reps)
    conn = connect(items)
    syms = read_symbols()
    board = out / f"{name}.kicad_pcb"
    doc, ctx = window_doc(name, inner, items, conn, syms, sheetfile=f"{name}.kicad_sch")
    (out / f"{name}.doc.json").write_text(json.dumps(doc))
    b = kicad_build_doc(out / f"{name}.doc.json", board)
    B.copy_rules(board)
    keep_n, off_n = parity_schematic(set(r for r in ctx["refs"]), board.with_suffix(".kicad_sch"))
    fl = B.kicad_fill(board)
    dr = kicad_drc_parity(board, out / "drc.json")
    rows, summ = classify(dr["drc"], ctx, conn, doc, board_uuids(board, doc))
    (out / "drc-classified.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    met = metrics(name, inner, board, out, doc, warp, images=images, log=log)
    win_conf = []
    kb = shp_box(*ctx["keep"])
    for cf in conn["conflicts"]:
        ms = [m_ for m_ in cf["meets"] if kb.contains(Point(*m_["xy"]))]
        if ms:
            win_conf.append({"nets": cf["nets"], "meets": ms})
    win_opens = []
    in_pads = {q["id"] for f in doc["footprints"] for q in f["pads"] if q.get("id")}
    for netn, gs in conn["opens"].items():
        gi = collections.defaultdict(list)
        for pid in in_pads:
            i = conn["idx"][("p", pid)]
            if conn["pad_net"].get(i) == netn:
                gi[conn["group"][i]].append(pid)
        if len(gi) > 1:
            win_opens.append({"net": netn, "groups": {str(g): v for g, v in gi.items()}})
    res = {"window": name, "before_repairs": before, "inner_mm": inner, "grown_mm": ctx["rect"], "edge_mm": ctx["edge"],
           "keep_mm": ctx["keep"], "box_px": met["box_px"], "parts": ctx["refs"],
           "parts_missing_symbol": ctx["missing_symbols"], "ports": len(ctx["ports"]),
           "pads_left_out_near": ctx["excluded_pads"],
           "parity_schematic": {"symbols_on_board": keep_n, "set_off_board": off_n},
           "repairs_applied": rep_rows, "build": {k: v for k, v in b.items() if k != "items"}, "fill": fl,
           "drc_returncode": dr["returncode"], "drc_args": dr["args"], "drc": summ,
           "conflicts_in_window": win_conf, "opens_in_window": win_opens,
           "metrics": met, "inputs": {k: {"path": B._rel(v), "sha256": B._sha(v)} for k, v in
                                       {**docs, "curation": CURATION, "schematic": SCH,
                                        "dru": pathlib.Path(str(B.RULES_PROJECT) + ".kicad_dru"),
                                        "pro": pathlib.Path(str(B.RULES_PROJECT) + ".kicad_pro"),
                                        "repair_code": pathlib.Path(repair.__file__),
                                        "winboard_code": pathlib.Path(__file__)}.items()},
           "time_s": round(time.time() - t0, 1)}
    (out / "result.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=_js))
    log and log(json.dumps({"window": name, "before": before, "drc": {k: summ[k] for k in summ if k != "by_type"},
                            "cov": met["orig_covered"], "extra": met["extra"], "t": res["time_s"]}))
    return res, items, conn


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "all", "questions", "repair-pictures", "bridges"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--before", action="store_true")
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args(argv)
    names = [a.name] if a.name else ["gap4", "ribbon1-12", "vco"]
    it = load_items()
    if a.cmd == "repair-pictures":                      # before / after of every repair (curation frame_png)
        reps = repair.for_window(_j(CURATION))
        after, _ = repair.apply(it[0], reps)
        for r_ in reps:
            if a.name and r_["window"] != a.name:
                continue
            repair_picture(r_, it[0], after, REPO / "mechanical" / "roland-copper" / "synth" / r_["frame_png"])
        return
    if a.cmd == "bridges":                              # Task 12b: add the allowed bridges of the windows to curation
        cur = _j(CURATION)
        reps = repair.for_window(cur)
        items, _ = repair.apply(it[0], reps)
        conn = connect(items)
        look = ScanLook()
        have = {r_["id"] for r_ in cur.get("repairs", [])}
        added = []
        for n in names:
            res = _j(OUT / n / "after" / "result.json")
            k = 0
            rows = _j(OUT / n / "after" / "drc-classified.json")
            for rec in (auto_bridges(n, items, conn, res, look) + unconnected_bridges(n, items, conn, res, rows, look)
                        + auto_cuts(n, conn, res, look)):
                k += 1
                while f"r12b-{n}-{k:02d}" in have:
                    k += 1
                ends = {tuple(rec.get("a", ())), tuple(rec.get("b", ()))}
                if rec["kind"] == "bridge" and any(r_.get("kind") == "bridge" and {tuple(r_["a"]), tuple(r_["b"])} == ends
                                                   for r_ in cur.get("repairs", []) + added):
                    continue                            # the same bridge found twice (Kruskal and the KiCad pair)
                rec = {"id": f"r12b-{n}-{k:02d}", **rec, "frame_png": f"work/pilot2/{n}/repairs/r12b-{n}-{k:02d}.png"}
                have.add(rec["id"])
                added.append(rec)
        cur.setdefault("repairs", []).extend(added)
        CURATION.write_text(json.dumps(cur, indent=1, ensure_ascii=False) + "\n")
        print(json.dumps([{k_: r_[k_] for k_ in ("id", "nets", "a", "b", "width_mm", "why")} for r_ in added],
                         indent=1, ensure_ascii=False))
        return
    if a.cmd == "questions":
        items, _ = repair.apply(it[0], repair.for_window(_j(CURATION)))
        conn = connect(items)
        pred = [p["id"] for p in _j(WORK / "copper.json")["pads"] if str(p.get("status", "")).startswith("predicted")]
        look = ScanLook()
        pf = _j(CURATION).get("pad_fix", [])
        for n in names:
            d = OUT / n / "after"
            build_questions(n, items, conn, _j(d / "result.json"), _j(d / "drc-classified.json"),
                            OUT / n / "questions", predicted=pred, pad_fix=pf, look=look)
        return
    for n in names:
        for bf in ([a.before] if a.cmd == "run" else [True, False]):
            run(n, before=bf, images=not a.no_images, items_docs=it)


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------- picture of the nets
def net_picture(items, conn, rect, out, S=4, marks=(), labels=True):
    """Scan crop of rect (Roland mm) with every copper item outlined in the colour of its net; marks: [(xy, text)]."""
    warp = register.Warp.load()
    gray = cv2.medianBlur(geom.load_scan(), 3)
    q = fit._mm_to_px(warp, np.array([[rect[0], rect[1]], [rect[2], rect[3]]], float))
    x0, y0 = np.floor(q.min(axis=0)).astype(int)
    x1, y1 = np.ceil(q.max(axis=0)).astype(int)
    big = cv2.cvtColor(cv2.resize(gray[y0:y1, x0:x1], None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC),
                       cv2.COLOR_GRAY2BGR)
    rb = shp_box(*rect)
    nets = sorted({conn["net"][i] for i, g in enumerate(conn["geos"]) if g.intersects(rb)})
    rng = np.random.RandomState(7)
    col = {n: tuple(int(v) for v in rng.randint(0, 200, 3)) for n in nets}
    for i, g in enumerate(conn["geos"]):
        if not g.intersects(rb):
            continue
        c = col[conn["net"][i]]
        for p in getattr(g, "geoms", [g]):
            if p.geom_type != "Polygon":
                continue
            for ring in [p.exterior, *p.interiors]:
                xy = (fit._mm_to_px(warp, np.asarray(ring.coords)) - (x0, y0)) * S
                cv2.polylines(big, [np.round(xy).astype(np.int32)], True, c, 2, cv2.LINE_AA)
    if labels:
        seen = set()
        for i, g in enumerate(conn["geos"]):
            n = conn["net"][i]
            if n in seen or not g.intersects(rb) or conn["keys"][i][0] != "p":
                continue
            seen.add(n)
            pt = (fit._mm_to_px(warp, np.array([[g.centroid.x, g.centroid.y]]))[0] - (x0, y0)) * S
            cv2.putText(big, n[:18], (int(pt[0]) + 6, int(pt[1]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col[n], 1,
                        cv2.LINE_AA)
    for xy, t in marks:
        pt = (fit._mm_to_px(warp, np.array([xy]))[0] - (x0, y0)) * S
        cv2.drawMarker(big, (int(pt[0]), int(pt[1])), (0, 0, 255), cv2.MARKER_TILTED_CROSS, 20, 2)
        cv2.putText(big, t, (int(pt[0]) + 8, int(pt[1]) + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
    pathlib.Path(out).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), big)
    return out
