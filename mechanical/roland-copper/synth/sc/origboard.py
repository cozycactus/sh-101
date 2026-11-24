"""Task 13a: the whole synth `orig` board (052H398-2) from data/ and work/ -> work/task-13a/orig/.

python -m sc.origboard place-power        draft placement of the 6b-2 power block -> data/power-place.json
python -m sc.origboard build [--no-drc]   board document -> KiCad board (+ scan underlay copy) -> fill -> DRC
                                           (--severity-all --schematic-parity --refill-zones) -> classes, result.json
python -m sc.origboard pictures           overview and 20 mm pieces (scan / new / overlay)

Board document (tools/build_pcb.py --board):
  copper      sc.winboard.load_items (9c elements, tapers, Task 10 zones: pours / fillets / teardrops as ordinary zones,
              pads, J jumpers incl. hand wires) + data/curation.json "repairs" (sc.repair.apply); nets by
              sc.winboard.connect (touching copper is one piece; a piece takes the net of its pins).
  footprints  every part of variants.json -> orig from its library (the schematic Footprint field, or a data/build.json
              override): placed by placement.json (x, y, kicad_rot), by data/power-place.json (6b-2 block) or
              data/build.json "draft_parts"; each library pad matched to the drawing pad of its pin (Task 11 keys,
              "#k" = k-th pad of a duplicated number) and moved onto it (position / size / drill of the drawing,
              round, net of the copper); a library pad whose number already sits on a drawing pad is an unused
              alternative and is dropped; a pad without any drawing pad stays where the library puts it (schematic net).
              P# (P_wire), MH1-MH7 (MountingHole_3.2mm_M3; the drawing ring pad under it is replaced), bare drawing
              holes as board-only footprints with the net of their copper.
  edge        data/outline_mm.json -> edge polygon (estimate, O1).
  ids         every item has a stable id; UUID = uuid5(build.json uuid_namespace, "orig:<id>").
"""
import collections
import json
import math
import pathlib
import re
import shutil
import subprocess
import time

import numpy as np
from shapely.geometry import Point, Polygon, box as shp_box
from shapely.strtree import STRtree

from . import board as B, geom, nets as N, repair, winboard as W

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"
DATA = SYNTH / "data"
REPO = geom.REPO
OUT = WORK / "task-13a" / "orig"
BUILD = DATA / "build.json"
POWER_PLACE = DATA / "power-place.json"
SCH = W.SCH
LIBDIRS = {"sh-101": str(REPO / "lib" / "footprints" / "sh-101.pretty"),
           "sh101-rb": str(SYNTH / "lib" / "sh101-rb.pretty")}
KICAD_FP_DIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"


def _j(p):
    return json.loads(pathlib.Path(p).read_text())


def cfg_load(path=BUILD):
    return _j(path)


# ---------------------------------------------------------------- geometry of a placed footprint
def rot(theta_deg, xy):
    """KiCad orientation (deg, counter-clockwise on screen, y down): library xy -> board offset."""
    t = math.radians(theta_deg)
    c, s = math.cos(t), math.sin(t)
    x, y = xy
    return np.array([x * c + y * s, -x * s + y * c])


def lib_xy(pose, pad):
    """Board xy of a library pad.  pose["side"] == "B" (Task 13b-rules): KiCad's Flip(TOP_BOTTOM) mirrors y of the
    footprint before the orientation is applied (checked on KiCad 10.0.7: SolderJumper rot 270 -> pad 1 at -y)."""
    xy = pad["xy"]
    if pose.get("side") == "B":
        xy = [xy[0], -xy[1]]
    return np.asarray(pose["xy"], float) + rot(pose["rot"], xy)


def fit_pose(lib_pts, board_pts):
    """Rigid 2D fit (KiCad orientation, position) of library pad points onto board points (least squares)."""
    A = np.asarray(lib_pts, float)
    Bp = np.asarray(board_pts, float)
    ca, cb = A.mean(axis=0), Bp.mean(axis=0)
    a, b = A - ca, Bp - cb
    # board = R a ; R = [[c, s], [-s, c]]
    sc = float(np.sum(a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1]))
    ss = float(np.sum(a[:, 1] * b[:, 0] - a[:, 0] * b[:, 1]))
    th = math.degrees(math.atan2(ss, sc))
    pos = cb - rot(th, ca)
    return {"xy": pos.tolist(), "rot": th}


def courtyard_poly(pose, cy, grow=0.0):
    x0, y0, x1, y1 = cy
    pts = [lib_xy(pose, {"xy": p}) for p in ((x0 - grow, y0 - grow), (x1 + grow, y0 - grow), (x1 + grow, y1 + grow),
                                               (x0 - grow, y1 + grow))]
    return Polygon(pts)


# ---------------------------------------------------------------- KiCad helpers
def lib_facts(fpids, out_dir=OUT):
    """Library footprint facts (tools/build_pcb.py --dump-libs, KiCad Python)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    req = out_dir / "libs-req.json"
    res = out_dir / "libs.json"
    req.write_text(json.dumps({"libs": LIBDIRS, "fpids": sorted(set(fpids))}))
    B.kicad_closed()
    p = subprocess.run([B.KICAD_PY, str(SYNTH / "tools" / "build_pcb.py"), "--dump-libs", str(req), str(res)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("dump-libs failed: " + (p.stderr or p.stdout)[-3000:])
    d = _j(res)
    miss = [k for k, v in d.items() if v is None]
    if miss:
        raise RuntimeError(f"footprints not found: {miss}")
    return d


def schematic_netlist(out_dir=OUT):
    """{REF.PIN: net} of the orig schematic (kicad-cli export, the locked netlist)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    xml = out_dir / "orig-netlist.xml"
    N.export_netlist(SCH, xml)
    nl = N.read_netlist(xml)
    sha = N.check_lock(nl, _j(DATA / "netlists.lock"), "orig")
    return N.pin_to_net(nl["nets"]), nl, sha


# ---------------------------------------------------------------- inputs
def prepare_items(items, cfg):
    """data/build.json rules on the copper items before connectivity: pins that are not electrical (R25 1A: RV8.3 -- its
    hole is the Roland GNDPWR ring, no part pin) lose their key, so the hole takes the net of its copper."""
    drop = set(cfg.get("pins_not_electrical", {}).keys())
    n = 0
    # footprint_override anchors with a pin number: that pin sits on that Roland hole (R25 1A: RV8.2 -> c3047_2278).
    # Normally the copper side writes it as pad_fix (Task 11 keys); while it is not in nets.json yet, the build puts the
    # key there and leaves out the predicted pads of that pin (they are no holes).
    pid = {p["id"]: p for p in items["pads"]}
    p2n = (cfg.get("_p2n") or {})
    for ref, ov in cfg.get("footprint_override", {}).items():
        for a_ in ov.get("anchors", []):
            if not re.fullmatch(r"\d+", str(a_["pin"])) or a_["hole"] not in pid:
                continue
            key = f"{ref}.{a_['pin']}"
            h = pid[a_["hole"]]
            has = key in [N.pin_key(k) for k in h.get("keys", [])]
            # Task 13b-D: the anchor may name a pad that already carries the key (a predicted pad of a universal
            # footprint, RV2 "RV2.1#2"): the other pads of that pin are still taken off it (predicted ones left out).
            for p in items["pads"]:
                if p is not h and key in [N.pin_key(k) for k in p.get("keys", [])]:
                    p["keys"] = [k for k in p["keys"] if N.pin_key(k) != key]
                    if not p["keys"]:
                        p["pin_nets"] = []
                        if str(p.get("status", "")).startswith("predicted"):
                            p["left_out"] = f"predicted pad of {key}: the pin is on {a_['hole']} (build.json anchors)"
            if has:
                continue
            h["keys"] = list(h.get("keys", [])) + [key]
            h["pin_nets"] = sorted(set(h.get("pin_nets", [])) | ({p2n[key]} if key in p2n else set()))
            h["anchor_applied"] = key
            n += 1
    gone = [p for p in items["pads"] if p.get("left_out")]
    if gone:
        items["pads"] = [p for p in items["pads"] if not p.get("left_out")]
        items.setdefault("left_out_pads", []).extend(gone)
    for p in items["pads"]:
        keys = [k for k in p.get("keys", []) if N.pin_key(k) not in drop]
        if len(keys) != len(p.get("keys", [])):
            n += 1
            p["not_electrical"] = next(N.pin_key(k) for k in p["keys"] if N.pin_key(k) in drop)
            p["keys"] = keys
            p["pin_nets"] = [] if not keys else p.get("pin_nets", [])
    return n


def _pin_of(k):
    """'RV1.2#2' -> ('RV1', '2', 2); 'R5.1' -> ('R5', '1', None)."""
    base, _, occ = k.partition("#")
    ref, num = N.pin_key(base).rsplit(".", 1)
    return ref, num, (int(occ) if occ else None)


def pad_drill_d(pad, cfg, ref=None, num=None):
    """(d, drill) of a drawing pad on the board: ribbon P# R15 (P1/P2 R25 3A), per-pin drill overrides (RV8 1.3), ring
    >= 0.15 mm."""
    d, drill = float(pad["d"]), float(pad["drill"])
    rib = cfg["ribbon"]
    key = f"{ref}.{num}" if ref else None
    if ref and ref in rib.get("override", {}):
        d, drill = rib["override"][ref]["d_mm"], rib["override"][ref]["drill_mm"]
    pd = cfg.get("pin_drill", {})
    if key in pd or ref in pd:
        drill = float(pd.get(key, pd.get(ref)))
    ring = float(cfg["pads"].get("ring_min_mm", 0.15))
    d = max(d, drill + 2 * ring)
    d = math.ceil(round(d / 0.05, 6)) * 0.05
    return round(d, 3), round(drill, 3)


# ---------------------------------------------------------------- power block and draft parts: placement
def _spot(f, target, free, taken, xs, ys, grow, pad_ok=None, rots=(0, 90)):
    """Nearest grid place (to target) where the courtyard (grown) lies in `free`, meets no taken courtyard and (for
    THT) every pad passes pad_ok(pose)."""
    cand = sorted(((math.hypot(x - target[0], y - target[1]), x, y) for x in xs for y in ys))
    for _, x, y in cand:
        for th in rots:
            pose = {"xy": [float(x), float(y)], "rot": th}
            cp = courtyard_poly(pose, f["courtyard"], grow=grow)
            if not free.contains(cp) or any(cp.intersects(t) for t in taken):
                continue
            if pad_ok is not None and not pad_ok(pose):
                continue
            return pose, cp
    return None, None


def place_power(cfg=None, log=print):
    """Draft placement of the 6b-2 power block (variants.json -> orig.power_6b2) on side F in the T1 corner: no overlap
    with the courtyards of the placed parts (C4, D8, C1, RV1 ...), the drawing pads (+ pad_clear_mm), the J wires and a
    disc around MH1 (screw head / washer); constructive: the biggest part first, then each part near the placed parts
    it shares nets with.  Also the draft places of R162 and JP1 (Rev-A parts Roland never had, D2/D6): THT R162 away
    from all copper, SMD JP1 on F near its pins.  Unrouted.  -> data/power-place.json (status "черновик 13a")."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    cfg = cfg or cfg_load()
    pw = cfg["power_block"]
    var = _j(DATA / "variants.json")["variants"]["orig"]
    refs = list(var["power_6b2"]["refs"])
    drafts = cfg["draft_parts"]
    syms = W.read_symbols()
    p2n, _, _ = schematic_netlist()
    placement = _j(DATA / "placement.json")
    placed = {p["ref"]: p for p in placement["parts"]}
    fpid = {r: (cfg_override_fpid(cfg, r) or syms[r]["footprint"]) for r in list(placed) + refs + list(drafts)}
    facts = lib_facts(set(fpid.values()))
    courts = []
    for r_, p in placed.items():
        f = facts[fpid[r_]]
        if f["courtyard"] is not None:
            courts.append(courtyard_poly({"xy": [p["x"], p["y"]], "rot": p["kicad_rot"]}, f["courtyard"]))
    items, _ = W.load_items()
    pads = unary_union([Point(*p["xy"]).buffer(p["d"] / 2 + pw["pad_clear_mm"]) for p in items["pads"]])
    jw = unary_union([LineString([j["a"], j["b"]]).buffer(W.J_WIDTH_MM / 2 + pw["pad_clear_mm"])
                      for j in items.get("jumpers", [])])
    mh = next(m for m in var["mounting"] if m["id"] == pw["keepout"]["id"])
    keep = Point(*mh["xy_roland"]).buffer(pw["keepout"]["r_mm"])
    area = shp_box(*pw["area_mm"])
    # the courtyard: inside the area, off MH1's disc and the other courtyards; the pads: off the drawing pads (all
    # holes are PTH, on F.Cu too) and the F.Cu J wires.  A part body may stand over a bare Roland hole.
    edge = Polygon(_j(DATA / "outline_mm.json")["edge"]["polygon_mm"]).buffer(-pw["edge_keep_mm"])
    free_f = area.intersection(edge).difference(unary_union([keep] + [c for c in courts if c.intersects(area)]))
    over = shp_box(*pw["overflow_area_mm"])
    free_o = over.intersection(edge).difference(unary_union([keep] + [c for c in courts if c.intersects(over)]))
    from shapely.prepared import prep
    from shapely import affinity
    copper_f = prep(unary_union([pads, jw]))
    copper_b = prep(unary_union([repair.element_poly(e) for e in items["elements"]] +
                                [repair.zone_poly(z) for z in items.get("tapers", []) + items.get("zones", [])])
                    .buffer(pw["pad_clear_mm"]))

    def pads_ok(pose, f):
        for q in f["pads"]:
            if q["attr"] == "npth":
                continue
            c = lib_xy(pose, q)
            w, h = q["size"]
            if q["attr"] == "pth":
                g = Point(*c).buffer(max(w, h) / 2)
            else:
                g = shp_box(-w / 2, -h / 2, w / 2, h / 2)
                g = affinity.translate(affinity.rotate(g, -(pose["rot"] + q.get("orient", 0.0)), origin=(0, 0)),
                                       c[0], c[1])
            if "B.Cu" in q["layers"] or q["attr"] == "pth":
                if copper_b.intersects(g):                 # copper on B.Cu (a lead hole, a thermal via, a back pad)
                    return False                           # must not land on Roland copper
            if copper_f.intersects(g):
                return False
        return True
    nets_of = {r: {p2n[k] for k in p2n if k.rsplit(".", 1)[0] == r} for r in refs + list(drafts)}
    size = {r: (lambda c: (c[2] - c[0]) * (c[3] - c[1]))(facts[fpid[r]]["courtyard"]) for r in refs}
    power_nets = set(pw.get("common_nets", []))
    order = sorted(refs, key=lambda r: (-round(size[r], 1), r))       # the biggest first
    step = pw["grid_mm"]

    def grid(b):
        return np.arange(b[0], b[2] + 1e-9, step), np.arange(b[1], b[3] + 1e-9, step)
    out, taken = [], []
    for r in order:
        f = facts[fpid[r]]
        anchor = [np.asarray(o["xy"]) for o in out if (nets_of[r] & nets_of[o["ref"]]) - power_nets]
        tgt = np.mean(anchor, axis=0) if anchor else np.asarray(pw["start_mm"], float)
        okf = (lambda ps, f=f: pads_ok(ps, f))
        pose, cp = _spot(f, tgt, free_f, taken, *grid(pw["area_mm"]), pw["courtyard_gap_mm"] / 2, pad_ok=okf)
        where = "угол T1"
        if pose is None:
            pose, cp = _spot(f, tgt, free_o, taken, *grid(pw["overflow_area_mm"]), pw["courtyard_gap_mm"] / 2, pad_ok=okf)
            where = "вне угла T1 (не поместилась)"
        if pose is None:                                       # nowhere near: anywhere on the board, 1 mm grid
            eb = edge.bounds
            pose, cp = _spot(f, tgt, edge.difference(unary_union([keep] + courts)), taken,
                             np.arange(eb[0], eb[2], 1.0), np.arange(eb[1], eb[3], 1.0), pw["courtyard_gap_mm"] / 2,
                             pad_ok=okf)
            where = "далеко от угла T1 (нет места с медью B.Cu)"
        if pose is None:
            raise RuntimeError(f"power block: no place for {r}")
        taken.append(cp)
        out.append({"ref": r, "fpid": fpid[r], "side": "F", "xy": [round(v, 3) for v in pose["xy"]], "rot": pose["rot"],
                    "where": where})
        log and log(f"{r} {fpid[r].split(':')[1]} -> {out[-1]['xy']} rot {pose['rot']} {where}")
    # draft parts R162 / JP1
    keys_xy = {}
    for p in items["pads"]:
        for k in p.get("keys", []):
            keys_xy[N.pin_key(k)] = p["xy"]
    dout = []
    for r, dd in drafts.items():
        f = facts[fpid[r]]
        tgt = np.mean([keys_xy[k] for k in dd["near"] if k in keys_xy], axis=0)
        box = shp_box(tgt[0] - dd["search_mm"], tgt[1] - dd["search_mm"], tgt[0] + dd["search_mm"], tgt[1] + dd["search_mm"])
        free = box.intersection(edge).difference(unary_union([keep] + [c for c in courts + taken if c.intersects(box)]))

        def pad_ok(pose, f=f):
            return pads_ok(pose, f) and all(not copper_b.intersects(Point(*lib_xy(pose, q)).buffer(max(q["size"]) / 2))
                                            for q in f["pads"] if q["attr"] == "pth")
        xs_ = np.arange(box.bounds[0], box.bounds[2] + 1e-9, step)
        ys_ = np.arange(box.bounds[1], box.bounds[3] + 1e-9, step)
        pose, cp = _spot(f, tgt, free, taken, xs_, ys_, pw["courtyard_gap_mm"] / 2, pad_ok=pad_ok)
        if pose is None:
            raise RuntimeError(f"draft part {r}: no place near {dd['near']}")
        taken.append(cp)
        dout.append({"ref": r, "fpid": fpid[r], "side": "F", "xy": [round(v, 3) for v in pose["xy"]],
                     "rot": pose["rot"], "near": dd["near"], "why": dd["why"]})
        log and log(f"draft {r} -> {dout[-1]['xy']} rot {pose['rot']}")
    doc = {"frame": "roland_mm", "task": "13a", "status": "черновик 13a",
           "what": "черновая расстановка блока питания 6b-2 (52 SMD) на стороне F в углу T1 и черновые места R162, JP1; "
                   "без разводки (отдельная задача)",
           "rules": {k: pw[k] for k in ("area_mm", "overflow_area_mm", "edge_keep_mm", "keepout", "pad_clear_mm",
                                        "courtyard_gap_mm", "grid_mm", "start_mm")},
           "summary": {k: sum(o["where"] == k for o in out) for k in sorted({o["where"] for o in out})},
           "avoid": "courtyard расставленных деталей (C4, D8, C1, RV1 и др.), площадки рисунка + pad_clear_mm, провода J, "
                    "круг у MH1; R162 (THT) — ещё и вся медь B.Cu",
           "parts": out, "draft_parts": dout,
           "inputs": {B._rel(p_): B._sha(p_) for p_ in (DATA / "variants.json", DATA / "placement.json", BUILD, SCH)}}
    POWER_PLACE.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    return doc


def cfg_override_fpid(cfg, ref):
    o = cfg.get("footprint_override", {}).get(ref)
    return o["lib"] if o else None


# ---------------------------------------------------------------- the board document
def kicad_net(name):
    """KiCad's own name of a netlist net: a '/' inside an automatic name (a pin name such as ~{SHDN}/SS1) is written
    '{slash}' on the board (the netlist .xml shows it unescaped); hierarchical names (/CPU_Vcc) stay."""
    if name.startswith(("Net-(", "unconnected-(")):
        return name.replace("/", "{slash}")
    return name


def board_doc(items, conn, symbols, cfg, facts, p2n, log=print):
    var = _j(DATA / "variants.json")["variants"]["orig"]
    placement = {p["ref"]: p for p in _j(DATA / "placement.json")["parts"]}
    pp = _j(POWER_PLACE) if POWER_PLACE.exists() else {}
    power = {p["ref"]: p for p in pp.get("parts", [])}
    drafts = {p["ref"]: p for p in pp.get("draft_parts", [])}
    inet = conn["item_net"]
    stats = collections.Counter()
    notes = []
    # MH1-MH7 replace the drawing ring pads under them
    mh = var["mounting"]
    mh_drop = set()
    for m in mh:
        for p in items["pads"]:
            if not p.get("keys") and math.hypot(p["xy"][0] - m["xy_roland"][0], p["xy"][1] - m["xy_roland"][1]) \
                    <= cfg["mounting"]["replace_drawing_pad_within_mm"]:
                mh_drop.add(p["id"])
                notes.append({"what": "MH replaces drawing pad", "mh": m["id"], "pad": p["id"], "d": p["d"],
                              "net": inet["p:" + p["id"]]})
    # drawing pads by pin
    by_pin = collections.defaultdict(list)
    bare = []
    for p in items["pads"]:
        if p["id"] in mh_drop:
            continue
        ks = p.get("keys", [])
        if not ks:
            bare.append(p)
            continue
        for k in ks:
            ref, num, occ = _pin_of(k)
            by_pin[(ref, num)].append((occ, p))
    fps = []
    used_pads = set()

    def part_fp(ref, fpid_lib, pose, side="F", board_fpid=None, extra=None):
        f = facts[fpid_lib]
        s = symbols.get(ref)
        lib_by_num = collections.defaultdict(list)
        for q in f["pads"]:
            if q["num"] and q["attr"] in ("pth", "smd", "conn"):
                lib_by_num[q["num"]].append(q)
        specs = []
        for num, lps in lib_by_num.items():
            dps = by_pin.get((ref, num), [])
            assign = {}
            if dps and all(o is not None for o, _ in dps):
                for o, p in dps:
                    if 1 <= o <= len(lps):
                        assign[lps[o - 1]["i"]] = p
            else:
                free_l = list(lps)
                for _, p in dps:
                    if not free_l:
                        break
                    q = min(free_l, key=lambda q_: float(np.hypot(*(lib_xy(pose, q_) - p["xy"]))))
                    assign[q["i"]] = p
                    free_l.remove(q)
            for q in lps:
                p = assign.get(q["i"])
                if p is not None:
                    d, drill = pad_drill_d(p, cfg, ref, num) if q["attr"] == "pth" else (None, None)
                    sp = {"i": q["i"], "num": num, "xy": p["xy"], "net": inet["p:" + p["id"]], "id": p["id"]}
                    if q["attr"] == "pth":
                        sp.update(d=d, drill=drill, shape=cfg["pads"]["shape"])
                    dev = float(np.hypot(*(lib_xy(pose, q) - p["xy"])))
                    sp["dev_mm"] = round(dev, 3)
                    specs.append(sp)
                    used_pads.add(p["id"])
                    stats["pads_on_drawing"] += 1
                elif assign:
                    specs.append({"i": q["i"], "num": num, "drop": True})
                    stats["pads_dropped_alternative"] += 1
                else:
                    xy = lib_xy(pose, q).tolist()
                    specs.append({"i": q["i"], "num": num, "net": p2n.get(f"{ref}.{num}"), "xy": xy,
                                  "no_drawing_pad": True})
                    stats["pads_library_place"] += 1
        rec = {"ref": ref, "value": s["value"] if s else ref, "fields": s["fields"] if s else {},
               "fpid": board_fpid or (s["footprint"] if s else fpid_lib), "lib": fpid_lib,
               "path": "/" + s["uuid"] if s else "", "board_only": s is None, "xy": [float(v) for v in pose["xy"]],
               "rot": float(pose["rot"]), "side": side, "kind": "part", "pads": specs}
        if extra:
            rec.update(extra)
        return rec

    for ref in var["parts"]:
        s = symbols[ref]
        ov = cfg.get("footprint_override", {}).get(ref)
        lib = ov["lib"] if ov else s["footprint"]
        extra = {}
        if ref in placement:
            p = placement[ref]
            pose = {"xy": [p["x"], p["y"]], "rot": p["kicad_rot"]}
            extra["placed_by"] = "placement.json"
        elif ref in power:
            pose = {"xy": power[ref]["xy"], "rot": power[ref]["rot"]}
            extra["placed_by"] = "power-place.json (%s)" % pp.get("status", "")
            if power[ref].get("lib") and power[ref]["lib"] in facts:   # Task 6b2-route: geometry of this library
                lib, ov = power[ref]["lib"], {"board_fpid": s["footprint"]}   # footprint, board fpid = schematic
        elif ref in drafts:
            pose = {"xy": drafts[ref]["xy"], "rot": drafts[ref]["rot"]}
            extra["placed_by"] = "power-place.json draft_parts (черновик 13a)"
            dp = cfg.get("draft_parts", {}).get(ref, {}).get("pose")      # Task 13b-rules: data/build.json decides
            if dp:                                                           # place, rotation and side (JP1: side B)
                pose = {"xy": dp["xy"], "rot": dp["rot"], "side": dp.get("side", "F")}
                extra["placed_by"] = "data/build.json draft_parts pose (13b-rules, R35 A)"
        else:
            raise ValueError(f"{ref}: no place")
        if ov and ov.get("anchors"):
            pid = {p["id"]: p for p in items["pads"]}
            an = [a_ for a_ in ov["anchors"] if a_["hole"] in pid]
            if len(an) >= 2:
                pose = fit_pose([a_["lib_xy"] for a_ in an], [pid[a_["hole"]]["xy"] for a_ in an])
                extra["placed_by"] = "fit to the Roland holes (build.json footprint_override anchors)"
                extra["fit_dev_mm"] = [round(float(np.hypot(*(lib_xy(pose, {"xy": a_["lib_xy"]}) - pid[a_["hole"]]["xy"]))), 3)
                                       for a_ in an]
        fps.append(part_fp(ref, lib, pose, side=pose.get("side", "F"), board_fpid=(ov or {}).get("board_fpid"), extra=extra))
    # P# wire pads
    wp = {w["ref"]: w for w in var["wire_pads"]["pads"]}
    for ref in sorted(wp, key=lambda r: int(r[1:])):
        dps = by_pin.get((ref, "1"), [])
        if dps:
            pose = {"xy": dps[0][1]["xy"], "rot": 0.0}
        else:
            pose = {"xy": wp[ref]["xy_roland"], "rot": 0.0}
        fps.append(part_fp(ref, var["wire_pads"]["footprint"], pose))
    # MH
    for m in mh:
        fps.append(part_fp(m["id"], symbols[m["id"]]["footprint"], {"xy": m["xy_roland"], "rot": 0.0}))
    # bare drawing holes (and pins the build says are not electrical): board-only footprints with their copper's net
    from . import power6b2                          # Task 6b2-route: R26 (2A) holes under the block are not drilled
    undr = power6b2.undrilled(pp)
    for p in bare:
        d, drill = float(p["d"]), float(p["drill"])
        why = "hole"
        if p["id"] in undr and not p.get("not_electrical"):
            fps.append({"ref": "H" + p["id"].replace("_", "x").replace(".", "_").replace("#", "_"),
                        "value": "hole not drilled (R26)", "fpid": "", "path": "", "board_only": True, "xy": p["xy"],
                        "kind": "hole", "pads": [{"num": "1", "xy": p["xy"], "d": round(d, 3), "drill": 0, "layer": "B.Cu",
                                                  "net": inet["p:" + p["id"]], "id": p["id"]}]})
            stats["bare_holes_not_drilled"] += 1
            continue
        if p.get("not_electrical"):
            ne = cfg["pins_not_electrical"][p["not_electrical"]]
            drill = float(ne.get("drill_mm", drill))
            d = max(d, drill + 2 * float(cfg["pads"]["ring_min_mm"]))
            why = ne["what"]
        fps.append({"ref": "H" + p["id"].replace("_", "x").replace(".", "_").replace("#", "_"), "value": why,
                    "fpid": "", "path": "", "board_only": True, "xy": p["xy"], "kind": "hole",
                    "pads": [{"num": "1", "xy": p["xy"], "d": round(d, 3), "drill": drill,
                              "net": inet["p:" + p["id"]], "id": p["id"]}]})
        stats["bare_holes"] += 1
    unused = [p["id"] for p in items["pads"] if p.get("keys") and p["id"] not in used_pads and p["id"] not in mh_drop]
    # copper
    tracks = []
    for e in items["elements"]:
        tracks.append({"id": e["id"], "type": e["type"], "start": e["start"], "mid": e["mid"], "end": e["end"],
                       "width_mm": e["width_mm"], "net": inet["e:" + e["id"]], "layer": "B.Cu", "comp": e.get("comp"),
                       "chain": e.get("chain")})
    vias = []
    jv = cfg.get("j_wire_via", {})                  # Task 13b-D (D6): via of a J wire end without a hole
    via_d, via_drill = float(jv.get("d_mm", W.VIA_D)), float(jv.get("drill_mm", W.VIA_DRILL))
    detours = cfg.get("j_wire_detours", {})          # Task 13b-D (D5): bend points of a J wire around foreign F.Cu
    for j, jr in zip(items.get("jumpers", []), conn["jumpers"]):
        if not jr.get("joined"):
            stats["jumpers_not_joined"] += 1
            continue
        n_ = inet["%s:%s" % tuple(jr["ends"][0])]
        a, b = np.asarray(j["a"], float), np.asarray(j["b"], float)
        pts = [a] + [np.asarray(p, float) for p in detours.get(j["id"], {}).get("via_mm", [])] + [b]
        for k, (p, q) in enumerate(zip(pts[:-1], pts[1:])):
            tracks.append({"id": "J:" + j["id"] + (f"~{k}" if k else ""), "type": "seg", "start": p.tolist(),
                           "mid": ((p + q) / 2).tolist(), "end": q.tolist(), "width_mm": W.J_WIDTH_MM, "net": n_,
                           "layer": "F.Cu"})
        if len(pts) > 2:
            stats["jumpers_detoured"] += 1
        for e_, xy in (("a", a), ("b", b)):
            if e_ in j.get("via_needed", []):
                vo = jv.get("override", {}).get(j["id"], {})          # per wire (13b-D, 24.11: J-2178-2364 0.95 / 0.5)
                vias.append({"xy": xy.tolist(), "d": float(vo.get("d_mm", via_d)),
                             "drill": float(vo.get("drill_mm", via_drill)), "net": n_, "of": j["id"]})
    zones = []
    for kk, lst in (("t", items.get("tapers", [])), ("z", items.get("zones", []))):
        for z in lst:
            k = z.get("kind", "pour")
            zones.append({"id": z["id"], "kind": k, "net": inet["%s:%s" % (kk, z["id"])], "outline": z["outline"],
                          "holes": z.get("holes", []), "priority": int(z.get("priority", 1)),
                          "clearance_mm": 0 if k == "teardrop" else float(z.get("clearance_mm", 0.2)),
                          "min_th": W.TD_MIN_TH if k == "teardrop" else 0.1, "comp": z.get("comp")})
    t6, v6, z6 = power6b2.doc_items(pp)               # Task 6b2-route: F.Cu tracks, vias, zones of the block
    tracks += t6
    vias += v6
    zones += z6
    for lst in (tracks, zones, vias, [q for f in fps for q in f["pads"]]):
        for it in lst:
            if it.get("net"):
                it["net"] = kicad_net(it["net"])
    edge = _j(DATA / "outline_mm.json")["edge"]["polygon_mm"]
    if np.allclose(edge[0], edge[-1]):
        edge = edge[:-1]
    nets = sorted(({t["net"] for t in tracks} | {z["net"] for z in zones} |
                   {q.get("net") for f in fps for q in f["pads"]}) - {None})
    libs = dict(LIBDIRS)
    doc = {"frame": "roland_mm", "task": "13a", "variant": "orig", "uuid_ns": cfg["uuid_namespace"],
           "sheetfile": "orig.kicad_sch", "libs": libs, "edge_poly": [[float(x), float(y)] for x, y in edge],
           "nets": nets, "footprints": fps, "tracks": tracks, "vias": vias, "zones": zones}
    stats["predicted_pads_left_out"] = len(items.get("left_out_pads", []))
    ctx = {"stats": dict(stats), "mh_replaced": notes, "drawing_pads_unused": unused,
           "left_out_pads": [{"id": p["id"], "why": p["left_out"]} for p in items.get("left_out_pads", [])]}
    return doc, ctx


# ---------------------------------------------------------------- KiCad run
def write_project(board, cfg, exclusions=()):
    """Rules (.kicad_pro / .kicad_dru of sh101-synth-rb-orig), DRC exclusions (data/build.json), fp-lib-table and a
    byte copy of the schematic next to the generated board."""
    B.copy_rules(board)
    pro = board.with_suffix(".kicad_pro")
    d = _j(pro)
    d.setdefault("board", {}).setdefault("design_settings", {})["drc_exclusions"] = [list(e) for e in exclusions]
    pro.write_text(json.dumps(d, indent=2) + "\n")
    rows = "".join(f'  (lib (name "{k}")(type "KiCad")(uri "{v}")(options "")(descr ""))\n' for k, v in LIBDIRS.items())
    (board.parent / "fp-lib-table").write_text(f"(fp_lib_table\n  (version 7)\n{rows})\n")
    shutil.copyfile(SCH, board.with_suffix(".kicad_sch"))


def footprint_uuid(board_txt, ref):
    m = re.search(r'\n\t\(footprint "[^"]*"\n(.*?)\n\t\)(?=\n)', board_txt, re.S)
    for m in re.finditer(r'\n\t\(footprint "[^"]*"\n(.*?)\n\t\)(?=\n)', board_txt, re.S):
        blk = m.group(1)
        if re.search(r'\(property "Reference" "%s"' % re.escape(ref), blk):
            u = re.search(r'\n\t\t\(uuid "([^"]+)"\)', blk).group(1)
            at = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)", blk)
            return u, (int(round(float(at.group(1)) * 1e6)), int(round(float(at.group(2)) * 1e6)))
    return None, None


def exclusions_for(board, cfg):
    """data/build.json "drc_exclusions" -> KiCad exclusion keys "<type>|x|y|<footprint uuid>|<nil>" + comment."""
    txt = pathlib.Path(board).read_text()
    nil = "00000000-0000-0000-0000-000000000000"
    out = []
    for e in cfg.get("drc_exclusions", []):
        u, at = footprint_uuid(txt, e["ref"])
        if u is None:
            continue
        out.append([f"{e['type']}|{at[0]}|{at[1]}|{u}|{nil}", f"{e['ref']}: {e['why']}"])
    return out


def kicad_build(doc, board, touch_cfg=None):
    """touch_cfg: net_touches settings instead of data/build.json (tests whose nets are scan pieces, not Rev-A)."""
    board = pathlib.Path(board)
    board.parent.mkdir(parents=True, exist_ok=True)
    for f in board.parent.glob(board.stem + ".kicad_*"):
        f.unlink()
    dp = board.with_name(board.stem + ".doc.json")
    dp.write_text(json.dumps(doc))
    B.kicad_closed()
    p = subprocess.run([B.KICAD_PY, str(SYNTH / "tools" / "build_pcb.py"), "--board", str(dp), "--out", str(board)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("build_pcb.py --board failed: " + (p.stderr or p.stdout)[-3000:])
    b = _j(board.with_name(board.stem + ".build.json"))
    from . import netcheck                       # copper of different nets touching: KiCad merges their nets
    b["net_check"] = netcheck.check(b, doc, board.read_text(), cfg=touch_cfg)
    return b


def drc(board, out_json, refill=True, parity=True, save=True):
    B.kicad_closed()
    args = [B.KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all"] + (["--schematic-parity"] if parity else []) \
        + (["--refill-zones"] if refill else []) + (["--save-board"] if save else []) + ["-o", str(out_json), str(board)]
    t0 = time.time()
    p = subprocess.run(args, capture_output=True, text=True)
    if not pathlib.Path(out_json).exists():
        raise RuntimeError("kicad-cli drc failed: " + p.stderr[-2000:])
    return {"returncode": p.returncode, "args": args[1:], "time_s": round(time.time() - t0, 1)}


# ---------------------------------------------------------------- DRC classes
_NET = re.compile(r"\[([^\]]*)\]")


def classify(drc_doc, doc, cfg):
    """DRC items by class: shorts / clearance / edge / holes / other errors, unconnected by net (with places), parity,
    warnings; items of the 6b-2 power block and the draft parts apart."""
    power_refs = set(_j(DATA / "variants.json")["variants"]["orig"]["power_6b2"]["refs"]) | set(cfg.get("draft_parts", {}))
    parea = shp_box(*cfg["power_block"]["area_mm"]).buffer(1.0)
    from . import power6b2                       # Task 6b2-route: items on nets of the block itself count as power
    bnets = {kicad_net(n) for n in power6b2.block_nets()} if POWER_PLACE.exists() else set()

    def is_power(v):
        for it in v.get("items", []):
            dsc = it.get("description", "")
            if "'6b2:" in dsc:                       # Task 6b2-route: the block's own tracks / zones (GND pour)
                return True
            if any(re.search(r"\b%s\b" % re.escape(r), dsc) for r in power_refs):
                return True
        return False

    import uuid as _u
    from shapely.ops import nearest_points
    ns = _u.UUID(doc["uuid_ns"])
    geo_of = {}
    tr = {t["id"]: t for t in doc["tracks"]}
    zn = {z["id"]: z for z in doc["zones"]}
    for t in doc["tracks"]:
        geo_of[str(_u.uuid5(ns, f"orig:track:{t['id']}/1"))] = ("track", t["id"])
    for z in doc["zones"]:
        geo_of[str(_u.uuid5(ns, f"orig:zone:{z['id']}/1"))] = ("zone", z["id"])
    padxy = {}
    for f in doc["footprints"]:
        for q in f["pads"]:
            if "xy" in q and not q.get("drop"):
                padxy[(f["ref"], str(q["num"]))] = (q["xy"], q.get("d") or 0.6)
    edge_box = Polygon(doc["edge_poly"]).buffer(5)
    gcache = {}

    def geom_of(it):
        k = geo_of.get(it.get("uuid"))
        if k is not None:
            if k not in gcache:
                gcache[k] = repair.element_poly(tr[k[1]]) if k[0] == "track" else repair.zone_poly(zn[k[1]])
            return gcache[k]
        m = re.search(r"pad (\S+) \[[^\]]*\] of (\S+)", it.get("description", ""))
        if m and (m.group(2), m.group(1)) in padxy:
            xy, d = padxy[(m.group(2), m.group(1))]
            return Point(*xy).buffer(max(d, 0.1) / 2)
        return None

    def place(v):
        its = v.get("items", [])
        gs = [geom_of(it) for it in its]
        if len(gs) >= 2 and gs[0] is not None and gs[1] is not None:
            a_, b_ = nearest_points(gs[0], gs[1])
            return [round((a_.x + b_.x) / 2, 3), round((a_.y + b_.y) / 2, 3)]
        for it, g in zip(its, gs):
            p_ = it.get("pos")
            if p_ and edge_box.contains(Point(p_["x"], p_["y"])) and (g is None or g.distance(Point(p_["x"], p_["y"])) < 0.5):
                return [round(p_["x"], 3), round(p_["y"], 3)]
        g = next((g for g in gs if g is not None), None)
        if g is not None:
            rp = g.representative_point()
            return [round(rp.x, 3), round(rp.y, 3)]
        ps = [(it["pos"]["x"], it["pos"]["y"]) for it in its if it.get("pos")]
        return [round(float(np.mean([p[0] for p in ps])), 3), round(float(np.mean([p[1] for p in ps])), 3)] if ps else None
    rows = []
    for sec, key in (("violations", "violations"), ("unconnected", "unconnected_items"), ("parity", "schematic_parity")):
        for v in drc_doc.get(key, []):
            nets = sorted({m for it in v.get("items", []) for m in _NET.findall(it.get("description", ""))})
            pl = place(v)
            grp = "power" if is_power(v) or (set(nets) & bnets) or (pl is not None and parea.contains(Point(*pl)) and any(
                re.search(r"\bof (%s)\b" % "|".join(map(re.escape, power_refs)), d_) for d_ in
                [it.get("description", "") for it in v.get("items", [])])) else "main"
            rows.append({"section": sec, "type": v["type"], "severity": v.get("severity"),
                         "excluded": bool(v.get("excluded")), "group": grp, "place": pl, "nets": nets,
                         "description": v.get("description"),
                         "items": [it.get("description") for it in v.get("items", [])]})
    summ = {"errors": 0, "warnings": 0, "unconnected": 0, "parity": 0, "excluded": 0, "by_type": {},
            "power": collections.Counter()}
    for r in rows:
        k = f"{r['section']}:{r['type']}:{r['severity']}"
        summ["by_type"][k] = summ["by_type"].get(k, 0) + 1
        if r["excluded"]:
            summ["excluded"] += 1
            continue
        if r["group"] == "power":
            summ["power"][r["section"] if r["section"] != "violations" else r["severity"]] += 1
        if r["section"] == "unconnected":
            summ["unconnected"] += 1
        elif r["section"] == "parity":
            summ["parity"] += 1
        elif r["severity"] == "error":
            summ["errors"] += 1
        else:
            summ["warnings"] += 1
    summ["power"] = dict(summ["power"])
    return rows, summ


def courtyard_overlaps(board, out_json):
    """All courtyard overlaps of the board (KiCad's DRC report stops at 199 per type): pairs of footprints whose
    courtyards on the same side share area > 0.001 mm2."""
    B.kicad_closed()
    p = subprocess.run([B.KICAD_PY, str(SYNTH / "tools" / "build_pcb.py"), "--courtyards", str(board), str(out_json)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("courtyards failed: " + (p.stderr or p.stdout)[-2000:])
    rows = _j(out_json)
    pairs = []
    for side in ("F", "B"):
        geo, refs = [], []
        for r in rows:
            for poly in r[side]:
                if len(poly) >= 3:
                    g = Polygon(poly).buffer(0)
                    if g.area > 0:
                        geo.append(g)
                        refs.append(r["ref"])
        if not geo:
            continue
        tree = STRtree(geo)
        a, b = tree.query(geo, predicate="intersects")
        seen = set()
        for i, j in zip(a.tolist(), b.tolist()):
            if i >= j or refs[i] == refs[j]:
                continue
            k = (side, *sorted((refs[i], refs[j])))
            if k in seen:
                continue
            ar = geo[i].intersection(geo[j]).area
            if ar > 1e-3:
                seen.add(k)
                c = geo[i].intersection(geo[j]).representative_point()
                pairs.append({"side": side, "refs": list(k[1:]), "area_mm2": round(ar, 3), "xy": [round(c.x, 2), round(c.y, 2)]})
    return pairs


def drc_classes(rows, courtyard_pairs=()):
    """The DRC list for Task 13b: classes with places (Roland mm) and nets; the power block / draft parts apart."""
    act = re.compile(r"actual ([\d.]+) mm")
    out = {"main": collections.defaultdict(list), "power": collections.defaultdict(list)}
    for r in rows:
        if r["excluded"]:
            continue
        sec, t = r["section"], r["type"]
        if sec == "violations" and r["severity"] != "error":
            continue
        if t == "clearance":
            its = " ".join(r["items"])
            if re.search(r"Track \[[^\]]*\] on F\.Cu", its):
                k = "clearance: J wire (F.Cu)"
            elif "F.Cu" in its:
                k = "clearance: SMD (F.Cu)"
            elif re.search(r"\[N_", its):
                k = "clearance: copper without pins (N_*)"
            elif "pad" in its:
                k = "clearance: pad - copper"
            else:
                k = "clearance: copper - copper"
        elif t == "shorting_items":
            k = "short (two nets on one copper)"
        elif t in ("copper_edge_clearance", "edge_clearance", "silk_edge_clearance"):
            k = "edge"
        elif t in ("hole_clearance", "hole_to_hole", "drill_out_of_range", "holes_co_located", "annular_width"):
            k = "holes: " + t
        elif sec == "unconnected":
            k = "unconnected"
        elif sec == "parity":
            k = "parity: " + t
        else:
            k = t
        m = act.search(r["description"] or "")
        out[r["group"]][k].append({"place": r["place"], "nets": r["nets"], "actual_mm": float(m.group(1)) if m else None,
                                   "items": r["items"]})
    res = {}
    for g, d in out.items():
        res[g] = {}
        for k, lst in sorted(d.items()):
            ent = {"n": len(lst), "items": lst}
            if k == "unconnected":
                by = collections.defaultdict(list)
                for it in lst:
                    by[" / ".join(it["nets"]) or "?"].append(it["place"])
                ent["by_net"] = {n: {"n": len(v), "places": v} for n, v in sorted(by.items(), key=lambda t: -len(t[1]))}
            if k.startswith("short"):
                by = collections.defaultdict(list)
                for it in lst:
                    by[" | ".join(sorted(it["nets"]))].append(it["place"])
                ent["by_pair"] = {n: {"n": len(v), "places": v} for n, v in sorted(by.items(), key=lambda t: -len(t[1]))}
            res[g][k] = ent
    res["main"]["courtyards_overlap (all pairs)"] = {"n": len(courtyard_pairs), "items": list(courtyard_pairs)}
    return res


# ---------------------------------------------------------------- scan underlay (a separate copy of the board)
def scan_underlay(board, out_board, mm_per_px=0.1, layer="User.1"):
    """The page-8 scan resampled into Roland mm (Task 4 warp) as a reference image on `layer` in a COPY of the board."""
    import base64
    import cv2
    from . import fit, register
    warp = register.Warp.load()
    txt = pathlib.Path(board).read_text()
    edge = np.asarray(_j(DATA / "outline_mm.json")["edge"]["polygon_mm"], float)
    x0, y0 = edge.min(axis=0) - 2
    x1, y1 = edge.max(axis=0) + 2
    w, h = int(math.ceil((x1 - x0) / mm_per_px)), int(math.ceil((y1 - y0) / mm_per_px))
    gray = geom.load_scan()
    step = 20                                                    # the warp on a coarse grid, then linear
    gx = np.arange(0, w + step, step)
    gy = np.arange(0, h + step, step)
    GX, GY = np.meshgrid(gx, gy)
    mmpts = np.c_[x0 + (GX.ravel() + 0.5) * mm_per_px, y0 + (GY.ravel() + 0.5) * mm_per_px]
    px = fit._mm_to_px(warp, mmpts).reshape(GY.shape + (2,)).astype(np.float32)
    mapx = cv2.resize(px[..., 0], (gx[-1] + 1, gy[-1] + 1), interpolation=cv2.INTER_LINEAR)[:h, :w]
    mapy = cv2.resize(px[..., 1], (gx[-1] + 1, gy[-1] + 1), interpolation=cv2.INTER_LINEAR)[:h, :w]
    img = cv2.remap(gray, mapx, mapy, cv2.INTER_LINEAR, borderValue=255)
    ok, png = cv2.imencode(".png", img)
    data = bytearray(png.tobytes())
    # pHYs: pixels per metre = 1000 / mm_per_px (KiCad reads the PPI from the PNG)
    import struct
    import zlib
    ppm = int(round(1000.0 / mm_per_px))
    chunk = b"pHYs" + struct.pack(">IIB", ppm, ppm, 1)
    phys = struct.pack(">I", 9) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xffffffff)
    data = bytes(data[:33]) + phys + bytes(data[33:])
    b64 = base64.b64encode(data).decode()
    lines = "\n\t\t\t".join(f'"{b64[i:i + 76]}"' for i in range(0, len(b64), 76))
    import uuid as _u
    uid = _u.uuid5(_u.UUID(cfg_load()["uuid_namespace"]), "orig:scan-underlay")
    cx, cy = x0 + w * mm_per_px / 2, y0 + h * mm_per_px / 2
    blk = (f'\t(image\n\t\t(at {cx:.6f} {cy:.6f})\n\t\t(layer "{layer}")\n\t\t(scale 1)\n\t\t(locked yes)\n'
           f'\t\t(uuid "{uid}")\n\t\t(data\n\t\t\t{lines}\n\t\t)\n\t)\n')
    t = txt.rstrip()
    assert t.endswith(")")
    out_board = pathlib.Path(out_board)
    out_board.write_text(t[:-1] + blk + ")\n")
    return {"px": [w, h], "mm_per_px": mm_per_px, "origin_mm": [float(x0), float(y0)], "layer": layer,
            "bytes": len(data)}


# ---------------------------------------------------------------- the run
def counts(doc, ctx):
    k = collections.Counter(f["kind"] for f in doc["footprints"])
    sch = [f for f in doc["footprints"] if f.get("path")]
    return {"footprints": len(doc["footprints"]), "schematic_objects": len(sch),
            "parts": sum(1 for f in sch if not re.fullmatch(r"(P\d+|MH\d+)", f["ref"])),
            "wire_pads_P": sum(1 for f in sch if re.fullmatch(r"P\d+", f["ref"])),
            "mounting_MH": sum(1 for f in sch if re.fullmatch(r"MH\d+", f["ref"])),
            "board_only_holes": k.get("hole", 0),
            "J_refs": sorted(f["ref"] for f in doc["footprints"] if re.fullmatch(r"J\d+", f["ref"])),
            "H_refs": sorted(f["ref"] for f in doc["footprints"] if re.fullmatch(r"H[1-7]", f["ref"])),
            "tracks_B": sum(1 for t in doc["tracks"] if t["layer"] == "B.Cu"),
            "tracks_F_J": sum(1 for t in doc["tracks"] if t["layer"] == "F.Cu"),
            "arcs": sum(1 for t in doc["tracks"] if t["type"] == "arc"), "vias": len(doc["vias"]),
            "zones": dict(collections.Counter(z["kind"] for z in doc["zones"])), "nets": len(doc["nets"]),
            **ctx["stats"]}


def build(out_dir=OUT, run_drc=True, underlay=True, log=print):
    t0 = time.time()
    cfg = cfg_load()
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    items0, docs = W.load_items()
    cur = _j(W.CURATION)
    reps = repair.for_window(cur)
    for r_ in reps:
        ok_, why_ = repair.check_limits(r_)
        if not ok_:
            raise ValueError(f"repair {r_['id']}: {why_}")
    items, rep_rows = repair.apply(items0, reps)
    p2n, nl, nl_sha = schematic_netlist(out_dir)
    n_ne = prepare_items(items, dict(cfg, _p2n=p2n))
    conn = W.connect(items)
    syms = W.read_symbols()
    var = _j(DATA / "variants.json")["variants"]["orig"]
    fpids = {syms[r]["footprint"] for r in var["parts"]} | {syms[m["id"]]["footprint"] for m in var["mounting"]} | \
        {var["wire_pads"]["footprint"]} | {o["lib"] for o in cfg.get("footprint_override", {}).values()} | \
        {p["lib"] for p in (_j(POWER_PLACE).get("parts", []) if POWER_PLACE.exists() else []) if p.get("lib")}
    facts = lib_facts(fpids, out_dir)
    doc, ctx = board_doc(items, conn, syms, cfg, facts, p2n, log=log)
    board = out_dir / "orig.kicad_pcb"
    b = kicad_build(doc, board)
    write_project(board, cfg, exclusions_for(board, cfg))
    from . import power6b2                           # Task 6b2-route: HVSSOP-8 pin gap, GENERATED .kicad_dru only
    power6b2.patch_generated_dru(board.with_suffix(".kicad_dru"))
    shutil.copyfile(board, out_dir / "orig.built.kicad_pcb")          # as built (before fill), for the tests
    res = {"task": "13a", "board": B._rel(board), "counts": counts(doc, ctx), "build": {k: v for k, v in b.items()
                                                                                         if k != "items"},
           "prepare_items": n_ne, "anchors_applied": [p["anchor_applied"] for p in items["pads"] if p.get("anchor_applied")], "repairs_applied": len(rep_rows), "mh_replaced": ctx["mh_replaced"],
           "drawing_pads_unused": ctx["drawing_pads_unused"], "left_out_pads": ctx["left_out_pads"],
           "conflicts": [{"nets": c["nets"], "meets": c["meets"][:6]} for c in conn["conflicts"]],
           "opens": {k: len(v) for k, v in conn["opens"].items()},
           "netlist_sha256": nl_sha}
    if underlay:
        res["underlay"] = scan_underlay(board, out_dir / "orig-scan.kicad_pcb")
        for ext in (".kicad_pro", ".kicad_dru", ".kicad_sch"):
            shutil.copyfile(board.with_suffix(ext), (out_dir / "orig-scan").with_suffix(ext))
    if run_drc:
        fl = B.kicad_fill(board)
        res["fill"] = fl
        dr = drc(board, out_dir / "drc.json")
        rows, summ = classify(_j(out_dir / "drc.json"), doc, cfg)
        (out_dir / "drc-classified.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        res["drc"] = {**dr, **summ}
        cy = courtyard_overlaps(board, out_dir / "courtyards.json")
        (out_dir / "courtyard-overlaps.json").write_text(json.dumps(cy, indent=1))
        pw_refs = set(var["power_6b2"]["refs"]) | {r for r, v in cfg.get("draft_parts", {}).items()   # 13b-D: a draft
                                                    if not v.get("roland_place")}   # part on its Roland place (R162) is Roland
        res["courtyard_overlaps"] = {"pairs": len(cy), "with_power_or_draft": sum(1 for c in cy if set(c["refs"]) & pw_refs),
                                     "kicad_reported": summ["by_type"].get("violations:courtyards_overlap:error", 0)}
        capped = {k.split(":")[1]: v for k, v in summ["by_type"].items() if v >= 199}
        res["drc"]["kicad_cap_199"] = capped
        cls = drc_classes(rows, cy)
        (out_dir / "drc-13b.json").write_text(json.dumps(cls, indent=1, ensure_ascii=False))
        res["drc"]["classes"] = {g: {k: v["n"] for k, v in d.items()} for g, d in cls.items()}
        res["drc"]["errors_real"] = summ["errors"] - summ["by_type"].get("violations:courtyards_overlap:error", 0) + len(cy)
    res["inputs"] = {k: {"path": B._rel(v), "sha256": B._sha(v)} for k, v in
                     {**docs, "curation": W.CURATION, "schematic": SCH, "placement": DATA / "placement.json",
                      "variants": DATA / "variants.json", "outline": DATA / "outline_mm.json", "build": BUILD,
                      "power_place": POWER_PLACE, "dru": pathlib.Path(str(B.RULES_PROJECT) + ".kicad_dru"),
                      "pro": pathlib.Path(str(B.RULES_PROJECT) + ".kicad_pro"),
                      "build_pcb": SYNTH / "tools" / "build_pcb.py", "origboard": pathlib.Path(__file__)}.items()
                     if pathlib.Path(v).exists()}
    res["time_s"] = round(time.time() - t0, 1)
    (out_dir / "result.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=W._js))
    log and log(json.dumps({k: res[k] for k in ("counts",)}, ensure_ascii=False))
    if "drc" in res:
        log and log(json.dumps({k: res["drc"][k] for k in ("errors", "warnings", "unconnected", "parity", "excluded",
                                                           "power", "time_s")}))
    return res, doc, items, conn


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["place-power", "build", "pictures"])
    ap.add_argument("--no-drc", action="store_true")
    ap.add_argument("--no-underlay", action="store_true")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    if a.cmd == "place-power":
        place_power()
    elif a.cmd == "build":
        build(pathlib.Path(a.out), run_drc=not a.no_drc, underlay=not a.no_underlay)
    else:
        from . import origpics
        origpics.all_pictures(pathlib.Path(a.out))


if __name__ == "__main__":
    main()
