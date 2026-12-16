"""Task 11: nets of the copper, for any region (the netlist is a parameter).  Frame: roland_mm (px fields: scan px).

Pad nets      from the region's netlist (kicad-cli kicadxml export, checked against data/netlists.lock): a pad's keys are
              the pins 5b put on it ("R12.2"; "RV1.2#1" = alternative pad of a universal footprint -> "RV1.2") and the
              wire pads ("wpad-12" -> P12.1).  A pin the netlist does not know is listed, not guessed.
Pieces        the copper graph of the board as it will be built: track elements (9c, arcs sampled), tapers, pads,
              pours, teardrops and fillets (Task 10), joined where their copper touches (vector_pieces).  Every piece
              records the raster copper components of 9a ("comp") it covers, so splits / joins made by the fit show.
Links         J jumpers (F.Cu, pad to pad) chosen here, and hand links of the curation ("nets", kind "link").
Propagation   union of pieces over links; a group takes the nets of its pads.  One net -> "net"; none -> "none";
              two or more -> "conflict" (plan item 6: never a majority vote).  kind "piece" when one piece of copper
              alone carries two nets, "extra" when the nets meet only through a link.
Equivalence   for every pair of pads (pins on the board, P#): connected in copper <=> same net in the netlist.
              opens (a net on several groups), extra connections (several nets on a group); scope and recorded
              exceptions (curation "nets" kind "exception": D2 / D5 / D6 places, the orig power corner) take pins out
              of the comparison and are listed.
J jumpers     Task 8 candidates (dashed lines, joins.json): each end -> the pad within PARAMS j_end_mm (a Roland hole,
              else a via is needed there), a second pad within j_close_mm of the end is flagged; verdict by nets on the
              copper without J: "J" (closes an open of one net, or brings a net to a bare piece), "not J" (would join
              two nets, or both ends on one copper), "unclear"; curation "nets" kind "jumper" overrides.

CLI: python -m sc.nets [--netlist-xml X] [--name synth] -> work/nets.json, work/conflicts.json (+ --frames: crops).
"""
import collections
import hashlib
import json
import math
import pathlib

import numpy as np

PARAMS = {
    "nets_j_end_mm": 0.6,         # a J end takes the pad whose centre is this close (Task 8 ends sit on hole centres)
    "nets_j_close_mm": 1.0,       # a second pad within this of a J end is flagged (plan Task 11 step 4)
    "nets_j_snap_mm": 0.3,        # a J end without a pad joins the copper element within this
    "nets_arc_step_mm": 0.1,      # arcs are sampled at this step for the copper graph
    "nets_j_pitch_mm": [9.4, 10.6],   # Task 13a: a J of this length is a drawn jumper (sheet pitch 10 mm), see
                                      # jumper_verdict
}


# ---- netlist -----------------------------------------------------------------------------------------------------

def off_board_refs(root):
    """Refs of a kicadxml export whose symbol is (on_board no): fitted by hand, no footprint and no copper."""
    return {c.get("ref") for c in root.find("components")
            if any(p.get("name") == "exclude_from_board" for p in c.findall("property"))}


def off_board_pins(xml_path):
    """{ref: {pin: net}} of the symbols with (on_board no): data/netlists.lock keeps it next to the board netlist."""
    import xml.etree.ElementTree as ET
    root = ET.parse(xml_path).getroot()
    out = {r: {} for r in sorted(off_board_refs(root))}
    for n in root.find("nets"):
        for x in n:
            if x.get("ref") in out:
                out[x.get("ref")][x.get("pin")] = n.get("name")
    return {r: dict(sorted(p.items())) for r, p in out.items()}


def read_netlist(xml_path):
    """{"nets": {name: sorted REF.PIN}, "parts": {ref: [value, footprint]}} of the board: symbols with (on_board no) are
    left out with their pins (tools/make_orig_power.canonical_netlist is this function)."""
    import xml.etree.ElementTree as ET
    root = ET.parse(xml_path).getroot()
    off = off_board_refs(root)
    nets = {n.get("name"): sorted(f"{x.get('ref')}.{x.get('pin')}" for x in n if x.get("ref") not in off)
            for n in root.find("nets")}
    only_off = sorted(k for k, pins in nets.items() if not pins)
    if only_off:
        raise ValueError(f"nets with off-board parts only: {only_off}")
    parts = {c.get("ref"): [c.findtext("value"), c.findtext("footprint")] for c in root.find("components")
             if c.get("ref") not in off}
    return {"nets": dict(sorted(nets.items())), "parts": dict(sorted(parts.items()))}


def canonical_sha(canon):
    return hashlib.sha256(json.dumps(canon, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def check_lock(canon, lock, key):
    """ValueError unless the netlist is the one locked in data/netlists.lock under `key` (Task 11 starts only so)."""
    ent = lock.get(key)
    if not isinstance(ent, dict):
        raise ValueError(f"netlists.lock: no entry {key!r}")
    sha = canonical_sha(canon)
    if sha != ent["netlist_sha256"] or len(canon["nets"]) != ent["nets"] or len(canon["parts"]) != ent["parts"]:
        raise ValueError(f"netlist {sha[:12]} ({len(canon['nets'])} nets, {len(canon['parts'])} parts) is not the "
                         f"locked {key} {ent['netlist_sha256'][:12]} ({ent['nets']}, {ent['parts']})")
    return sha


def pin_key(k):
    if k.startswith("wpad-"):
        return f"P{k[5:]}.1"
    if k.startswith("control-wpad-"):                    # Task C4-a: wire pads of control (data/control/wire_pads.json)
        return f"P{k[13:]}.1"
    return k.split("#")[0]


def pin_to_net(nets):
    return {p: n for n, ps in nets.items() for p in ps}


def pad_nets(pads, p2n):
    """{pad id: {"keys": [pins], "nets": sorted nets, "missing": [pins unknown to the netlist]}}."""
    out = {}
    for p in pads:
        keys = [pin_key(k) for k in p["keys"]]
        ns = sorted({p2n[k] for k in keys if k in p2n})
        out[p["id"]] = {"keys": keys, "nets": ns, "missing": [k for k in keys if k not in p2n]}
    return out


# ---- propagation -------------------------------------------------------------------------------------------------

class DSU:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb, key=str)] = min(ra, rb, key=str)


def _piece_of(p):
    return p["piece"] if p.get("piece") is not None else f"pad:{p['id']}"


def propagate(pads, p2n, pieces=(), links=()):
    """pads [{"id", "keys", "piece"}] (piece None: the pad is its own piece), pieces: every piece id (also bare ones),
    links [{"id", "a", "b", "kind"}] between pieces.  -> {"groups": [...], "piece_group": {piece: group index},
    "pad_group", "pad_nets", "piece_nets", "counts"}."""
    pn = pad_nets(pads, p2n)
    d = DSU()
    for q in pieces:
        d.find(q)
    for p in pads:
        d.find(_piece_of(p))
    used_links = []
    for L in links:
        if L.get("a") is None or L.get("b") is None:
            continue
        d.union(L["a"], L["b"])
        used_links.append(L)
    roots = sorted({d.find(q) for q in d.p}, key=str)
    gi = {r: i for i, r in enumerate(roots)}
    groups = [{"id": i, "pieces": [], "pads": [], "nets": {}, "links": [], "status": "none", "net": None,
               "kind": None} for i in range(len(roots))]
    piece_group = {}
    for q in d.p:
        g = gi[d.find(q)]
        piece_group[q] = g
        groups[g]["pieces"].append(q)
    piece_nets = collections.defaultdict(set)
    pad_group = {}
    for p in pads:
        q = _piece_of(p)
        g = groups[piece_group[q]]
        g["pads"].append(p["id"])
        pad_group[p["id"]] = g["id"]
        for n in pn[p["id"]]["nets"]:
            g["nets"].setdefault(n, []).append(p["id"])
            piece_nets[q].add(n)
    for L in used_links:
        groups[piece_group[L["a"]]]["links"].append(L["id"])
    counts = collections.Counter()
    for g in groups:
        g["pieces"].sort(key=str)
        n = len(g["nets"])
        if n == 1:
            g["status"], g["net"] = "net", next(iter(g["nets"]))
        elif n > 1:
            g["status"] = "conflict"
            g["kind"] = "piece" if any(len(piece_nets[q]) > 1 for q in g["pieces"]) else "extra"
            counts["conflicts_" + g["kind"]] += 1
        counts[{"net": "net", "conflict": "conflicts", "none": "no_net"}[g["status"]]] += 1
    counts["groups"] = len(groups)
    return {"groups": groups, "piece_group": piece_group, "pad_group": pad_group, "pad_nets": pn,
            "piece_nets": {q: sorted(v) for q, v in piece_nets.items()}, "counts": dict(counts)}


# ---- connectivity equal to the netlist ---------------------------------------------------------------------------

def _pairs(n):
    return n * (n - 1) // 2


def equivalence(r, p2n, scope=None, exceptions=()):
    """Pairs of pads (each pin occurrence on a pad): connected in copper <=> same net.  scope(pin) -> bool limits the
    pins compared; exceptions [{"id", "pins": [...]}] take their pins out (listed in "excepted")."""
    excl = {}
    for e in exceptions:
        for k in e.get("pins", []):
            excl[k] = e["id"]
    hit = set()
    nodes = []                                     # (pad, pin, net, group)
    on_pad = set()
    for pid, info in r["pad_nets"].items():
        for k in info["keys"]:
            if k not in p2n:
                continue
            on_pad.add(k)
            if scope is not None and not scope(k):
                continue
            if k in excl:
                hit.add(excl[k])
                continue
            nodes.append((pid, k, p2n[k], r["pad_group"][pid]))
    by_net = collections.defaultdict(lambda: collections.defaultdict(list))
    by_group = collections.defaultdict(lambda: collections.defaultdict(list))
    for pid, k, n, g in nodes:
        by_net[n][g].append(pid)
        by_group[g][n].append(pid)
    pairs = collections.Counter()
    opens, extra = [], []
    for n, gs in sorted(by_net.items()):
        tot = sum(len(v) for v in gs.values())
        conn = sum(_pairs(len(v)) for v in gs.values())
        pairs["same_net_connected"] += conn
        pairs["open"] += _pairs(tot) - conn
        if len(gs) > 1:
            opens.append({"net": n, "groups": sorted(gs), "parts": [sorted(gs[g]) for g in sorted(gs)],
                          "open_pairs": _pairs(tot) - conn})
    for g, ns in sorted(by_group.items()):
        tot = sum(len(v) for v in ns.values())
        x = _pairs(tot) - sum(_pairs(len(v)) for v in ns.values())
        pairs["extra"] += x
        if len(ns) > 1:
            extra.append({"group": g, "nets": {n: sorted(v) for n, v in sorted(ns.items())}, "extra_pairs": x})
    inscope = [k for k in p2n if (scope is None or scope(k))]
    without = sorted(k for k in inscope if k not in on_pad and k not in excl)
    return {"pairs": dict(pairs, same_net_connected=pairs["same_net_connected"], open=pairs["open"],
                          extra=pairs["extra"]),
            "opens": opens, "extra": extra, "excepted": sorted(hit), "pins_without_pad": without,
            "equal": not opens and not extra}


# ---- J jumpers ---------------------------------------------------------------------------------------------------

def jumper_ends(j, pads, params=None):
    """j {"a": xy, "b": xy} (mm); pads [{"id", "xy", "hole", "piece"}].  Per end: the pad within j_end_mm (nearest),
    "via" (no Roland hole there: no pad, or a pad without a hole), "close_pads" (other pads within j_close_mm)."""
    P = dict(PARAMS, **(params or {}))
    xy = np.array([p["xy"] for p in pads], float).reshape(-1, 2)
    out = {}
    for end in ("a", "b"):
        q = np.asarray(j[end], float)
        d = np.hypot(*(xy - q).T) if len(xy) else np.array([])
        order = np.argsort(d)
        pad = pads[int(order[0])] if len(order) and d[order[0]] <= P["nets_j_end_mm"] else None
        close = [pads[int(i)]["id"] for i in order if d[i] <= P["nets_j_close_mm"]
                 and (pad is None or pads[int(i)]["id"] != pad["id"])]
        out[end] = {"pad": pad["id"] if pad else None, "piece": pad.get("piece") if pad else None,
                    "dist_mm": round(float(d[order[0]]), 3) if len(order) else None,
                    "via": pad is None or not pad.get("hole"), "close_pads": close}
    return out


def jumper_verdict(j, base, pitch=None):
    """j {"piece_a", "piece_b", "length_mm"}; base: propagate() without J.  -> {"verdict": "J" | "not J" |
    "unclear", "why"}.
    Task 13a (class rule): a J drawn at the jumper pitch of the sheet (length within PARAMS nets_j_pitch_mm: Roland's
    10 mm wire jumpers; every one on synth checked by eye, work/task-13a/jsheets/) is taken also where the nets alone
    could not decide it, as long as it brings no new net together: between two bare pieces, and to a conflict whose
    nets already hold the other end's net(s) (nets(A) within nets(B) or the reverse).  Shorter dashed lines (partial
    J, dashed part outlines and trimmer arrows of 7.8-7.9 mm) keep the old rule (only by nets)."""
    lo, hi = pitch or PARAMS["nets_j_pitch_mm"]
    drawn = lo <= float(j.get("length_mm") or 0.0) <= hi
    a, b = j.get("piece_a"), j.get("piece_b")
    if a is None or b is None:
        return {"verdict": "unclear", "why": "an end on no copper"}
    ga, gb = base["piece_group"].get(a), base["piece_group"].get(b)
    if ga is None or gb is None:
        return {"verdict": "unclear", "why": "an end on an unknown piece"}
    if ga == gb:
        return {"verdict": "not J", "why": "both ends on one copper"}
    A, B = base["groups"][ga], base["groups"][gb]
    if "conflict" in (A["status"], B["status"]):
        na, nb = set(A["nets"]), set(B["nets"])
        if drawn and (na <= nb or nb <= na):
            return {"verdict": "J", "why": "drawn J (pitch) adds no net to the conflict of "
                                           + " / ".join(sorted(na | nb))}
        return {"verdict": "unclear", "why": "an end on a conflict"}
    if A["net"] and B["net"]:
        if A["net"] == B["net"]:
            return {"verdict": "J", "why": f"closes an open of {A['net']}"}
        return {"verdict": "not J", "why": f"would join {A['net']} and {B['net']}"}
    if A["net"] or B["net"]:
        return {"verdict": "J", "why": f"a bare piece gets {A['net'] or B['net']}"}
    if drawn:
        return {"verdict": "J", "why": "drawn J (pitch) between two bare pieces"}
    return {"verdict": "unclear", "why": "no net on either end"}


# ---- vector copper graph -----------------------------------------------------------------------------------------

def arc_points(start, mid, end, step=PARAMS["nets_arc_step_mm"]):
    s, m, e = (np.asarray(v, float) for v in (start, mid, end))
    ax, ay = s
    bx, by = m
    cx, cy = e
    dd = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(dd) < 1e-12:
        return np.array([s, e])
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / dd
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / dd
    c = np.array([ux, uy])
    r = float(np.hypot(*(s - c)))
    t0, t1, tm = (math.atan2(*(v - c)[::-1]) for v in (s, e, m))
    sweep = (t1 - t0) % (2 * math.pi)
    if (tm - t0) % (2 * math.pi) > sweep:                 # the mid point is on the other way round
        sweep -= 2 * math.pi
    n = max(int(math.ceil(abs(sweep) * r / step)), 2)
    t = t0 + np.linspace(0, sweep, n + 1)
    return np.c_[c[0] + r * np.cos(t), c[1] + r * np.sin(t)]


def element_geoms(elements, pads=(), zones=(), params=None):
    """{id: shapely geometry} for track elements (seg / arc + width_mm), pads (xy, d) and zones (outline, holes)."""
    from shapely.geometry import LineString, Point, Polygon
    P = dict(PARAMS, **(params or {}))
    geo = {}
    for e in elements:
        pts = (arc_points(e["start"], e["mid"], e["end"], P["nets_arc_step_mm"]) if e["type"] == "arc"
               else np.array([e["start"], e["end"]], float))
        w = float(e["width_mm"])
        geo[e["id"]] = (LineString(pts) if len(pts) > 1 and np.ptp(pts, axis=0).any() else Point(pts[0])).buffer(w / 2)
    for p in pads:
        geo[p["id"]] = Point(p["xy"]).buffer(float(p["d"]) / 2)
    for z in zones:
        poly = Polygon(z["outline"], [h for h in z.get("holes", []) if len(h) >= 3])
        geo[z["id"]] = poly if poly.is_valid else poly.buffer(0)
    return geo


def vector_pieces(elements, pads=(), zones=(), params=None, geoms=None):
    """{element id: piece index}: elements whose copper touches are one piece (KiCad connects overlapping copper)."""
    from shapely.strtree import STRtree
    geo = geoms or element_geoms(elements, pads, zones, params)
    ids = list(geo)
    tree = STRtree([geo[i] for i in ids])
    a, b = tree.query([geo[i] for i in ids], predicate="intersects")
    d = DSU()
    for i in range(len(ids)):
        d.find(i)
    for x, y in zip(a, b):
        if x != y:
            d.union(int(x), int(y))
    roots = {}
    out = {}
    for i, k in enumerate(ids):
        out[k] = roots.setdefault(d.find(i), len(roots))
    return out


def fit_contacts(geo, comp_of):
    """Board elements of two different copper components whose copper touches (a short made by the fit, or a pad /
    track drawn wider than the gap): [{"a", "b", "comps", "area_mm2"}]."""
    from shapely.strtree import STRtree
    ids = [k for k in geo if comp_of.get(k)]
    tree = STRtree([geo[i] for i in ids])
    a, b = tree.query([geo[i] for i in ids], predicate="intersects")
    out = []
    for x, y in zip(a, b):
        if x >= y:
            continue
        i, j = ids[int(x)], ids[int(y)]
        ci, cj = int(comp_of[i]), int(comp_of[j])
        if ci == cj:
            continue
        out.append({"a": i, "b": j, "comps": [ci, cj], "area_mm2": round(geo[i].intersection(geo[j]).area, 4)})
    return out


def _nearest_label(lab, xy, tol):
    x, y = int(round(xy[0])), int(round(xy[1]))
    r = int(math.ceil(tol))
    H, W = lab.shape
    y0, y1, x0, x1 = max(y - r, 0), min(y + r + 1, H), max(x - r, 0), min(x + r + 1, W)
    sub = lab[y0:y1, x0:x1]
    yy, xx = np.nonzero(sub)
    if not len(yy):
        return 0
    d = np.hypot(xx + x0 - xy[0], yy + y0 - xy[1])
    k = int(np.argmin(d))
    return int(sub[yy[k], xx[k]]) if d[k] <= tol else 0


# ---- the region --------------------------------------------------------------------------------------------------

def _sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def _rel(p):
    p = pathlib.Path(p).resolve()
    try:
        return str(p.relative_to(pathlib.Path(__file__).resolve().parents[4]))
    except ValueError:
        return str(p)


def export_netlist(sch, out_xml):
    import subprocess
    cli = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
    subprocess.run([cli, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out_xml), str(sch)],
                   check=True, capture_output=True)
    return out_xml


def board_copper(graph, copper, tracks):
    """Elements, pads and zones of the board (Task 9c / 10 output) for the copper graph; dropped elements left out."""
    drop = set(copper.get("drop_elements", []))
    els = [e for e in tracks["elements"] if e["id"] not in drop]
    zones = [dict(z, comp=int(z["comp"]) if z.get("comp") not in (None, "") else None) for z in copper["zones"]]
    zones += [dict(t, kind="taper", holes=[]) for t in tracks.get("tapers", [])]
    gp = {p["id"]: p for p in graph["pads"]}
    pads = []
    for p in copper["pads"]:
        q = gp[p["id"]]
        pads.append({"id": p["id"], "xy": p["xy"], "d": p["d"], "drill": p.get("drill"), "comp": p.get("comp"),
                     "hole": q.get("hole"), "status": q["status"], "keys": list(q["pins"]) + list(q["wires"]),
                     "px": q["px"], "pin_status": q.get("pin_status", [])})
    return els, pads, zones


def evaluate(pads, pieces, p2n, links=(), scope=None, exceptions=()):
    r = propagate(pads, p2n, pieces=pieces, links=links)
    return r, equivalence(r, p2n, scope=scope, exceptions=exceptions)


def probe(r, pins_a, pins_b, p2n_pad, nets=None):
    """Are any of pins_a connected to any of pins_b on this copper?  p2n_pad: {pin: [pad ids]}; "net:NAME" in a list =
    every pin of that net (nets: the netlist's nets) except the pins of the other list.  -> bool / None (no pad)."""
    def expand(lst, other):
        out = []
        for k in lst:
            out += [q for q in nets.get(k[4:], []) if q not in other] if k.startswith("net:") and nets else [k]
        return out
    A, B = expand(pins_a, pins_b), expand(pins_b, pins_a)
    ga = {r["pad_group"][p] for k in A for p in p2n_pad.get(k, [])}
    gb = {r["pad_group"][p] for k in B for p in p2n_pad.get(k, [])}
    if not ga or not gb:
        return None
    return bool(ga & gb)


def run(name="synth", netlist_xml=None, schematic=None, lock_key="orig", graph_json=None, copper_json=None,
        tracks_json=None, joins_json=None, curation=None, lock=None, out_dir=None, log=print):
    synth = pathlib.Path(__file__).resolve().parents[1]
    repo = synth.parents[2]
    work = synth / "work"
    out = pathlib.Path(out_dir or work)
    out.mkdir(parents=True, exist_ok=True)
    graph_json = pathlib.Path(graph_json or work / "graph.json")
    copper_json = pathlib.Path(copper_json or work / "copper.json")
    tracks_json = pathlib.Path(tracks_json or work / "tracks.json")
    joins_json = pathlib.Path(joins_json or work / "joins.json")
    curation = pathlib.Path(curation or synth / "data" / "curation.json")
    lock = pathlib.Path(lock or synth / "data" / "netlists.lock")
    schematic = pathlib.Path(schematic or repo / "sh101-synth-rb-orig" / "sh101-synth-rb-orig.kicad_sch")
    if netlist_xml is None:
        netlist_xml = export_netlist(schematic, out / f"nets-{name}-netlist.xml")
    canon = read_netlist(netlist_xml)
    sha = check_lock(canon, json.loads(lock.read_text()), lock_key)
    p2n = pin_to_net(canon["nets"])
    G = json.loads(graph_json.read_text())
    C = json.loads(copper_json.read_text())
    T = json.loads(tracks_json.read_text())
    J = json.loads(joins_json.read_text())
    cur = json.loads(curation.read_text()) if curation.exists() else {}
    cn = cur.get("nets", [])

    els, pads, zones = board_copper(G, C, T)
    geo = element_geoms(els, pads, zones)
    comp_of = {e["id"]: e.get("comp") for e in els}
    comp_of.update({z["id"]: z.get("comp") for z in zones})
    comp_of.update({p["id"]: p.get("comp") for p in pads})
    # a piece of copper = a copper component of the drawing (9a raster, joins of Task 8); every element of 9c / 10
    # carries its comp.  The vector copper is checked against it: touching elements of two comps ("fit contacts")
    # and comps whose elements fall apart ("fit splits") are listed, they do not change the nets.
    for p in pads:
        p["piece"] = int(p["comp"]) if p.get("comp") else None          # comp 0 / None: no copper, own piece
    vp = {k: (int(c_) if c_ else f"pad:{k}") for k, c_ in comp_of.items()}
    pieces = sorted({n["comp"] for n in G["nets"] if n["comp"]} | {q for q in vp.values() if isinstance(q, int)})
    pieces += sorted(f"pad:{p['id']}" for p in pads if p["piece"] is None)
    vec = vector_pieces(els, pads, zones, geoms=geo)
    piece_comps = collections.defaultdict(set)
    comp_vec = collections.defaultdict(set)
    for k, q in vec.items():
        if comp_of.get(k):
            piece_comps[q].add(int(comp_of[k]))
            comp_vec[int(comp_of[k])].add(q)
    split_comps = {c_: len(v) for c_, v in comp_vec.items() if len(v) > 1}
    contacts = fit_contacts(geo, comp_of)

    # ---- J candidates on the copper without J
    base = propagate(pads, p2n, pieces=pieces)
    from shapely.geometry import Point
    from shapely.strtree import STRtree
    gids = list(geo)
    tree = STRtree([geo[i] for i in gids])
    snap = PARAMS["nets_j_snap_mm"]

    comp_lab, comp_org = None, None
    gnpz = graph_json.with_suffix(".npz")
    if gnpz.exists():
        z = np.load(gnpz)
        comp_lab, comp_org = z["comp"], np.asarray(z["origin"], float)

    def piece_at(xy, xy_px=None):
        """The copper component at a point: the raster of 9a (scan px) when given, else the board elements (mm)."""
        if xy_px is not None and comp_lab is not None:
            from .geom import MM_PX
            c_ = _nearest_label(comp_lab, np.asarray(xy_px, float) - comp_org, snap / MM_PX)
            if c_:
                return c_
        hit = tree.query(Point(xy).buffer(snap), predicate="intersects")
        qs = [vp[gids[int(h)]] for h in hit if isinstance(vp[gids[int(h)]], int)]
        return qs[0] if qs else None

    over = {e["jumper"]: e for e in cn if e.get("kind") == "jumper"}
    jumpers = []
    for j in J.get("jumpers", []):
        if j["class"] != "J":
            continue
        jid = f"J-{int(round(j['a'][0]))}-{int(round(j['a'][1]))}"
        q = {"a": j["mm_a"], "b": j["mm_b"]}
        ends = jumper_ends(q, pads)
        for e in ("a", "b"):
            if ends[e]["piece"] is None:
                ends[e]["piece"] = piece_at(q[e], j[e])
        rec = {"id": jid, "a": j["mm_a"], "b": j["mm_b"], "a_px": j["a"], "b_px": j["b"],
               "length_mm": j["length_mm"], "evidence": j["evidence"], "ends": ends,
               "piece_a": ends["a"]["piece"], "piece_b": ends["b"]["piece"], "layer": "F.Cu"}
        jumpers.append(rec)
    # verdicts by rounds: a J accepted in one round may give the next J's bare end its net (never through a conflict)
    acc, rnd = [], 0
    while True:
        rnd += 1
        cur_r = propagate(pads, p2n, pieces=pieces,
                          links=[{"id": j["id"], "a": j["piece_a"], "b": j["piece_b"], "kind": "jumper"} for j in acc])
        new = []
        for rec in jumpers:
            if rec in acc:
                continue
            rec.update(jumper_verdict(rec, cur_r), round=rnd)
            if rec["verdict"] == "J":
                new.append(rec)
        if not new:
            break
        acc += new
    for rec in acc:
        rec["verdict"] = "J"
    for rec in jumpers:
        jid, ends = rec["id"], rec["ends"]
        if jid in over:
            rec.update(auto_verdict=rec["verdict"], verdict=over[jid]["decision"], why=over[jid]["why"],
                       curation=over[jid]["id"])
        rec["via_needed"] = [e for e in ("a", "b") if ends[e]["via"]]
        rec["flag_close_pads"] = {e: ends[e]["close_pads"] for e in ("a", "b") if ends[e]["close_pads"]}
    links = [{"id": j["id"], "a": j["piece_a"], "b": j["piece_b"], "kind": "jumper"} for j in jumpers
             if j["verdict"] == "J"]
    links += [{"id": e["id"], "a": piece_at(e["a"]), "b": piece_at(e["b"]), "kind": "link"} for e in cn
              if e.get("kind") == "link"]

    exceptions = []
    for e in cn:
        if e.get("kind") != "exception":
            continue
        e = dict(e, pins=list(e.get("pins", [])))
        for nn in e.get("nets", []):                     # every pin of a net
            e["pins"] += [k for k in canon["nets"].get(nn, []) if k not in e["pins"]]
        if e.get("box"):                                  # every pin on a pad inside the box (roland_mm)
            x0, y0, x1, y1 = e["box"]
            e["pins"] += [pin_key(k) for p in pads if x0 <= p["xy"][0] <= x1 and y0 <= p["xy"][1] <= y1
                          for k in p["keys"] if pin_key(k) not in e["pins"]]
        exceptions.append(e)
    placed = {pin_key(k) for p in pads for k in p["keys"]}
    r, eq = evaluate(pads, pieces, p2n, links=links, scope=lambda k: k in placed, exceptions=exceptions)

    for e in exceptions:                                  # the excepted pins on their own: listed, not counted
        pe = set(e["pins"])
        q = equivalence(r, p2n, scope=lambda k, pe=pe: k in pe and k in placed)
        e["copper"] = {"opens": q["opens"], "extra": q["extra"], "pairs": q["pairs"]}

    # ---- D2 / D5 / D6 places: is the copper as on the sheet or as in Rev-A?
    pin_pads = collections.defaultdict(list)
    for p in pads:
        for k in p["keys"]:
            pin_pads[pin_key(k)].append(p["id"])
            if "#" in k:                                  # one alternative pad of a universal footprint
                pin_pads[k].append(p["id"])
    places = []
    for e in cn:
        if e.get("kind") != "place":
            continue
        res = {}
        for side in ("sheet", "reva"):
            tests = []
            for t in e.get(side, []):
                c_ = probe(r, t["a"], t["b"], pin_pads, canon["nets"])
                tests.append({"a": t["a"], "b": t["b"], "connected": c_, "expect": t.get("expect", True),
                              "holds": None if c_ is None else c_ == t.get("expect", True)})
            res[side] = tests
        hs = [t["holds"] for t in res["sheet"]]
        hr = [t["holds"] for t in res["reva"]]
        verdict = ("as on the sheet" if hs and all(h is True for h in hs) and not all(h is True for h in hr)
                   else "as in Rev-A" if hr and all(h is True for h in hr) and not all(h is True for h in hs)
                   else "unclear")
        places.append({"id": e["id"], "what": e.get("what"), "tests": res, "copper": verdict,
                       "answer": e.get("answer"), "at": e.get("at"), "note": e.get("note")})

    # ---- documents
    pad_doc = {p["id"]: {"piece": p["piece"], "keys": r["pad_nets"][p["id"]]["keys"],
                         "nets": r["pad_nets"][p["id"]]["nets"],
                         "net": r["groups"][r["pad_group"][p["id"]]]["net"], "xy": p["xy"], "status": p["status"]}
               for p in pads}
    piece_doc = []
    for q in pieces:
        g = r["groups"][r["piece_group"][q]]
        piece_doc.append({"id": q, "group": g["id"], "status": g["status"], "net": g["net"],
                          "vector_pieces": len(comp_vec.get(q, ())),
                          "pads": [p for p in g["pads"] if pad_doc[p]["piece"] == q]})
    el_doc = {k: {"piece": q, "net": r["groups"][r["piece_group"][q]]["net"]} for k, q in vp.items()}
    fit_doc = []
    for c in contacts:
        na = r["groups"][r["piece_group"][c["comps"][0]]]["net"] if c["comps"][0] in r["piece_group"] else None
        nb = r["groups"][r["piece_group"][c["comps"][1]]]["net"] if c["comps"][1] in r["piece_group"] else None
        fit_doc.append(dict(c, nets=[na, nb], short=bool(na and nb and na != nb)))
    inputs = {k: {"path": _rel(p), "sha256": _sha(p)} for k, p in
              (("graph_json", graph_json), ("copper_json", copper_json), ("tracks_json", tracks_json),
               ("joins_json", joins_json), ("curation", curation), ("netlists_lock", lock),
               ("schematic", schematic), ("nets_code", pathlib.Path(__file__)))}

    def at(pids):
        return [pad_doc[p]["xy"] for p in pids]

    conflicts = []
    for g in r["groups"]:
        if g["status"] != "conflict":
            continue
        conflicts.append({"id": "cf-" + "-".join(str(q) for q in g["pieces"])[:40],
                          "group": g["id"], "kind": g["kind"], "links": g["links"],
                          "pieces": g["pieces"],
                          "nets": {n: [{"pad": p, "keys": pad_doc[p]["keys"], "xy": pad_doc[p]["xy"],
                                        "status": pad_doc[p]["status"]} for p in v] for n, v in g["nets"].items()}})
    exc_pins = {k: e["id"] for e in exceptions for k in e["pins"]}
    for c in conflicts:
        left = {n for n, v in c["nets"].items() if any(k not in exc_pins for q in v for k in q["keys"])}
        c["excepted_by"] = sorted({exc_pins[k] for v in c["nets"].values() for q in v for k in q["keys"]
                                   if k in exc_pins})
        c["open_after_exceptions"] = len(left) > 1
    none_pieces = []
    by_piece = collections.defaultdict(list)
    for k, q in vp.items():
        by_piece[q].append(k)
    for q in pieces:
        g = r["groups"][r["piece_group"][q]]
        if g["status"] == "none":
            ks = by_piece.get(q, [])
            none_pieces.append({"piece": q, "elements": len(ks), "tracks": sum(k.startswith("t") for k in ks),
                                "pads": [p for p in g["pads"]],
                                "area_mm2": round(sum(geo[k].area for k in ks), 3)})
    counts = dict(r["counts"], pads=len(pads), pieces=len(pieces), elements=len(vp),
                  nets_in_netlist=len(canon["nets"]), nets_on_copper=len({g["net"] for g in r["groups"] if g["net"]}),
                  conflicts_after_exceptions=sum(c["open_after_exceptions"] for c in conflicts),
                  opens=len(eq["opens"]), open_pairs=eq["pairs"]["open"], extra=len(eq["extra"]),
                  extra_pairs=eq["pairs"]["extra"], same_net_connected_pairs=eq["pairs"]["same_net_connected"],
                  jumpers=len(jumpers), jumpers_J=sum(j["verdict"] == "J" for j in jumpers),
                  vector_pieces=len(set(vec.values())), comps_split_by_fit=len(split_comps),
                  fit_contacts=len(fit_doc), fit_shorts=sum(c["short"] for c in fit_doc),
                  pins_without_pad=len(eq["pins_without_pad"]))
    head = {"frame": "roland_mm", "task": "11", "region": name,
            "netlist": {"path": _rel(netlist_xml), "sha256": sha, "lock": lock_key, "nets": len(canon["nets"]),
                        "parts": len(canon["parts"])},
            "inputs": inputs, "params": PARAMS}
    nets_doc = dict(head, counts=counts, groups=[{k: g[k] for k in ("id", "status", "kind", "net", "pieces",
                                                                      "links")} | {"nets": sorted(g["nets"])}
                                                  for g in r["groups"]],
                    pieces=piece_doc, pads=pad_doc, elements=el_doc,
                    jumpers=[{k: j[k] for k in ("id", "a", "b", "verdict", "why", "layer", "via_needed",
                                                "flag_close_pads", "piece_a", "piece_b")} for j in jumpers
                             if j["verdict"] == "J"],
                    notes={"pieces": "piece = a copper component of the drawing (9a comp: Task 8 joined copper, hole-"
                                     "filled); every board element (tracks 9c, tapers, pads, pours, teardrops, fillets "
                                     "of Task 10) carries its comp; vector_pieces = how many touching-copper pieces "
                                     "the board elements of that comp form (> 1: the fit split it)",
                           "groups": "pieces joined by J jumpers / hand links; status net | conflict | none",
                           "elements": "every copper element id -> piece and net (Task 13a writes these nets)"})
    conf_doc = dict(head, counts=counts, conflicts=conflicts, opens=eq["opens"], extra=eq["extra"],
                    excepted=eq["excepted"], exceptions=exceptions, pins_without_pad=eq["pins_without_pad"],
                    no_net=sorted(none_pieces, key=lambda x: -x["area_mm2"]), places=places, jumpers=jumpers,
                    comps_split_by_fit=split_comps, fit_contacts=fit_doc,
                    missing_pins=sorted({k for v in r["pad_nets"].values() for k in v["missing"]}))
    stem = "" if name == "synth" else f"-{name}"
    (out / f"nets{stem}.json").write_text(json.dumps(nets_doc, indent=0, ensure_ascii=False, default=_js))
    (out / f"conflicts{stem}.json").write_text(json.dumps(conf_doc, indent=1, ensure_ascii=False, default=_js))
    log and log(f"nets {name}: {json.dumps(counts)}")
    return nets_doc, conf_doc, {"r": r, "eq": eq, "pads": pads, "geo": geo, "vp": vp, "base": base}


def _js(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError(type(o))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="synth")
    ap.add_argument("--netlist-xml")
    ap.add_argument("--schematic")
    ap.add_argument("--lock-key", default="orig")
    ap.add_argument("--graph")
    ap.add_argument("--copper")
    ap.add_argument("--tracks")
    ap.add_argument("--joins")
    ap.add_argument("--curation")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    run(a.name, a.netlist_xml, a.schematic, a.lock_key, a.graph, a.copper, a.tracks, a.joins, a.curation,
        out_dir=a.out)


if __name__ == "__main__":
    main()


# ---- frames for the hand review ----------------------------------------------------------------------------------

NET_COLORS = [(40, 40, 230), (230, 120, 20), (30, 170, 30), (200, 40, 200), (20, 200, 220), (120, 60, 160),
              (0, 120, 255), (150, 150, 0)]


def meeting_places(mask, markers, min_px=1):
    """Geodesic split of one copper piece among its nets: watershed from the pads of each net (markers: 1..K) inside
    `mask`; the boundary pixels between regions of different nets, grouped -> [{"at": (x, y) px, "len_px", "nets":
    (i, j)}], shortest first (a narrow meeting is the likely short: a bridge, a mis-placed pad)."""
    from scipy import ndimage as ndi
    from skimage.segmentation import watershed
    lab = watershed(np.zeros(mask.shape, np.uint8), markers.astype(np.int32), mask=mask)
    out = []
    for dy, dx in ((0, 1), (1, 0)):
        a = lab[:lab.shape[0] - dy, :lab.shape[1] - dx]
        b = lab[dy:, dx:]
        m = (a > 0) & (b > 0) & (a != b)
        if dy:
            bd = np.zeros_like(lab, bool)
            bd[:-1][m] = True
        else:
            bd = np.zeros_like(lab, bool)
            bd[:, :-1][m] = True
        out.append((bd, a, b, m))
    bd = out[0][0] | out[1][0]
    cl, n = ndi.label(bd, np.ones((3, 3)))
    res = []
    for i in range(1, n + 1):
        yy, xx = np.nonzero(cl == i)
        if len(yy) < min_px:
            continue
        pairs = collections.Counter()
        for y, x in zip(yy, xx):
            nb = {int(v) for v in lab[max(y - 1, 0):y + 2, max(x - 1, 0):x + 2].ravel() if v}
            if len(nb) >= 2:
                pairs[tuple(sorted(nb))[:2]] += 1
        res.append({"at": (float(xx.mean()), float(yy.mean())), "len_px": int(len(yy)),
                    "nets": pairs.most_common(1)[0][0] if pairs else None})
    res.sort(key=lambda r: r["len_px"])
    return res, lab


def frame(gray, comp_lab, origin, box, pads, path, piece=None, lab=None, net_names=(), jumpers=(), scale=4,
          title=""):
    """Scan (median-3) | overlay: the piece coloured by the net region (watershed), other copper grey, pads (circle,
    label = pins), J lines.  box in scan px."""
    import cv2
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    ox, oy = (int(v) for v in origin)
    x0, y0 = max(x0, ox), max(y0, oy)
    x1, y1 = min(x1, ox + comp_lab.shape[1]), min(y1, oy + comp_lab.shape[0])
    g = cv2.medianBlur(gray, 3)[y0:y1, x0:x1]
    left = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    v = left.astype(float) * 0.5 + 120
    sl = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
    cl = comp_lab[sl]
    v[cl > 0] = v[cl > 0] * 0.5 + np.array([170, 170, 170]) * 0.5
    if piece is not None and lab is not None:
        L = lab[sl]
        for k in range(1, int(L.max()) + 1):
            m = L == k
            v[m] = v[m] * 0.35 + np.array(NET_COLORS[(k - 1) % len(NET_COLORS)]) * 0.65
    v = cv2.resize(v.astype(np.uint8), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    left = cv2.resize(left, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)

    def tp(q):
        return (int(round((q[0] - x0 + 0.5) * scale)), int(round((q[1] - y0 + 0.5) * scale)))
    for j in jumpers:
        cv2.line(v, tp(j[0]), tp(j[1]), (255, 0, 0), 2, cv2.LINE_AA)
    for p in pads:
        q = p["px"]
        if not (x0 - 3 <= q[0] <= x1 + 3 and y0 - 3 <= q[1] <= y1 + 3):
            continue
        col = p.get("color", (0, 0, 0))
        cv2.circle(v, tp(q), 3 * scale, col, 2, cv2.LINE_AA)
        if str(p.get("status", "")).startswith("predicted"):
            cv2.circle(v, tp(q), scale, col, -1)
        cv2.putText(v, p.get("label", ""), (tp(q)[0] + 3 * scale, tp(q)[1] - 2), cv2.FONT_HERSHEY_SIMPLEX,
                    0.35 + 0.05 * scale, col, 1, cv2.LINE_AA)
    h = v.shape[0]
    legend = np.full((18 * (len(net_names) + 1) + 6, v.shape[1] * 2 + 6, 3), 255, np.uint8)
    cv2.putText(legend, title, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    for i, n in enumerate(net_names):
        cv2.putText(legend, f"{i + 1}: {n}", (4, 32 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    NET_COLORS[i % len(NET_COLORS)], 1, cv2.LINE_AA)
    img = np.vstack([np.hstack([left, np.full((h, 6, 3), 255, np.uint8), v]), legend])
    cv2.imwrite(str(path), img)
    return path


def conflict_frames(conf_doc, graph_dir, out_dir, gray=None, half_px=45, scale=5, max_places=3, log=print):
    """Crops of every conflict: the meeting places of its nets (watershed inside the piece from the pads of each
    net), shortest first; one overview of the piece.  -> {group id: [{"png", "at_px", "len_px", "nets"}]}."""
    from . import geom
    graph_dir = pathlib.Path(graph_dir)
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    gray = geom.load_scan() if gray is None else gray
    z = np.load(graph_dir / "graph.npz")
    comp_lab, org = z["comp"], np.asarray(z["origin"], int)
    G = json.loads((graph_dir / "graph.json").read_text())
    gp = {p["id"]: p for p in G["pads"]}
    all_pads = []
    res = {}
    for c in conf_doc["conflicts"]:
        names = sorted(c["nets"])
        pads_l = []
        for i, n in enumerate(names):
            for q in c["nets"][n]:
                p = gp[q["pad"]]
                pads_l.append({"px": p["px"], "label": f"{i + 1}:" + ",".join(q["keys"]),
                               "color": NET_COLORS[i % len(NET_COLORS)], "status": p["status"], "net": i + 1,
                               "comp": p["comp"]})
        comps = [q for q in c["pieces"] if isinstance(q, int)]
        mask = np.isin(comp_lab, comps)
        markers = np.zeros(comp_lab.shape, np.int32)
        for p in pads_l:
            x, y = int(round(p["px"][0] - org[0])), int(round(p["px"][1] - org[1]))
            if 0 <= y < mask.shape[0] and 0 <= x < mask.shape[1]:
                yy, xx = np.ogrid[-2:3, -2:3]
                sub = markers[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3]
                mk = mask[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3]
                sub[mk] = p["net"]
        ys, xs = np.nonzero(mask)
        if not len(ys):
            continue
        sy, sx = slice(max(ys.min() - 2, 0), ys.max() + 3), slice(max(xs.min() - 2, 0), xs.max() + 3)
        places, lab_c = meeting_places(mask[sy, sx], markers[sy, sx])
        lab = np.zeros(comp_lab.shape, np.int32)
        lab[sy, sx] = lab_c
        others = [{"px": p["px"], "label": ",".join(p["pins"] + p["wires"]), "color": (90, 90, 90),
                   "status": p["status"]} for p in G["pads"]]
        recs = []
        for k, mp in enumerate(places[:max_places]):
            ax, ay = mp["at"][0] + sx.start + org[0], mp["at"][1] + sy.start + org[1]
            box = (ax - half_px, ay - half_px, ax + half_px, ay + half_px)
            pth = out_dir / f"{c['id']}-{k}.png"
            frame(gray, comp_lab, org, box, pads_l + others, pth, piece=comps, lab=lab, net_names=names,
                  scale=scale, title=f"{c['id']} meeting {k}: {mp['len_px']} px, nets "
                                     f"{mp['nets']}  at px ({ax:.0f}, {ay:.0f})")
            recs.append({"png": str(pth), "at_px": [round(ax, 1), round(ay, 1)], "len_px": mp["len_px"],
                         "nets": [names[i - 1] for i in mp["nets"]] if mp["nets"] else None})
        x0, y0 = xs.min() + org[0] - 15, ys.min() + org[1] - 15
        x1, y1 = xs.max() + org[0] + 15, ys.max() + org[1] + 15
        sc_ = max(1, min(4, int(900 / max(x1 - x0, y1 - y0, 1))))
        pth = out_dir / f"{c['id']}-all.png"
        frame(gray, comp_lab, org, (x0, y0, x1, y1), pads_l, pth, piece=comps, lab=lab, net_names=names, scale=sc_,
              title=f"{c['id']}: {len(places)} meeting places")
        res[c["id"]] = recs
    return res
