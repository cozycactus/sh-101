"""Task 10: the copper of a region beyond the arcs (pours, fillets, teardrops, pads) and the FILLED window board.

python -m sc.board copper [--box x0 y0 x1 y1] [--out work/copper.json]      region copper (default: the whole region)
python -m sc.board window vco [--out work/win-vco]                          window board -> KiCad fill -> metrics

region_copper(box=None) -> copper document ("frame": "roland_mm"; inputs: graph.json / graph.npz (9a: hole-filled
    copper, pours R6, copper components), tracks.json (9c), footprints (5b), the Task 4 warp):
    pads      one per graph pad: round, size by the drawing (inscribed copper radius, rounded up to 0.05 mm, ring >= 0.15
              mm), drill of the Rev-A pin; ribbon pads (R13/R15) drill 1.5 / pad 2.2, the rest of Roland's 1.2 mm finger
              is a fillet by the mask (each one a row of sh101-synth-rb-orig/adaptations.md).
    zones     pour      the 9a pour raster (disc 2 mm + corners < 1.5 mm2), every white channel a hole, sigma 1.2 px;
                        clearance = the measured scan gap (sc.pours.zone_clearance), never below the rule 0.2 mm;
              teardrop  curved flare at every track end on a pad outside a pour, sized to the scan (sc.teardrops);
              fillet    scan copper the arcs, tapers, pads, pours and teardrops leave uncovered, thick and touching its
                        own copper (sc.pours.fillet_mask): rounded joins, corners cut by R >= 1.5 w, pad fingers, rings
                        and hooks (the 100 9c "not a track" chains), each with an overlap into its own copper.
    drop_elements  9c fallback chains (one straight piece, "manual") whose piece lies mostly off the scan copper: the
              piece is left out and the copper comes back as a fillet by the scan (chains listed in "fallback").
    Nets are the early nets of 9a (copper components "C<comp>"); final nets are Task 11.

run_window(name) -> metrics on the filled board: tools/build_pcb.py (window mode: tracks.json + copper.json, arcs in
    integer nm), the rules of sh101-synth-rb-orig (.kicad_pro / .kicad_dru copied next to the board), the pcbnew zone
    filler (tools/fill_board.py; keeps the own teardrops) + kicad-cli DRC; a copy refilled by kicad-cli
    `pcb drc --refill-zones --save-board` (KiCad 10.0.7 then replaces the own teardrops by its own) is measured too;
    tools/board_copper.py (KiCad's own copper polygons)
    -> covered / extra on the scan px window (sc.report.coverage; O = 9a hole-filled scan copper), with 1 px tolerance,
    10 x 10 mm tiles, G1 kinks of the read-back arcs, DRC by type, the largest misses / extras, pictures.
"""
import json
import math
import pathlib
import shutil
import subprocess
import time

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon

from . import fit, geom, pours, register, report, teardrops
from .graph import _rel, _sha

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"
REPO = geom.REPO
KICAD_PY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
RULES_PROJECT = REPO / "sh101-synth-rb-orig" / "sh101-synth-rb-orig"
RIBBON_D, RIBBON_DRILL = 2.2, 1.5            # R15
DRILL_DEFAULT = 0.8
RING_MIN = 0.15
SIZE_STEP = 0.05
FALLBACK_OFF_MAX = 0.25                      # 9c fallback piece: share off the scan copper (1 px) above this -> fillet
EDGE_MARGIN_MM = 2.0


# ---------------------------------------------------------------- pads
def ribbon_of(pad):
    for v in (pad.get("wire_info") or {}).values():
        if str(v.get("group", "")).startswith("control_"):
            return v
    return None


def pad_size(pad, fp_pads, params=None):
    """(diameter, drill, why) of a window pad: ribbon -> R15; else the drawing's inscribed copper radius, rounded up
    to 0.05 mm, with drill of the Rev-A pin (default 0.8) and an annular ring >= 0.15 mm."""
    if ribbon_of(pad):
        return RIBBON_D, RIBBON_DRILL, "R15: ribbon pad drill 1.5 / pad 2.2 (A9AAT)"
    drills = [fp_pads[p.split("#")[0]]["drill"] for p in pad.get("pins", []) if p.split("#")[0] in fp_pads]
    drill = max(drills) if drills else DRILL_DEFAULT
    why = "Rev-A pin drill" if drills else ("wire pad, drill %.1f (P_wire provisional)" % DRILL_DEFAULT
                                            if pad.get("wires") else "no pin: drill %.1f" % DRILL_DEFAULT)
    d = 2 * float(pad.get("r_pad_mm") or 0.8)
    d = max(d, drill + 2 * RING_MIN)
    d = math.ceil(round(d / SIZE_STEP, 6)) * SIZE_STEP
    return round(d, 2), round(drill, 3), why


def load_fp_pads(path=WORK / "place" / "footprints.json"):
    doc = json.loads(pathlib.Path(path).read_text())
    return {f"{fp['ref']}.{p['num']}": {"drill": p["drill"], "size": p["size"]}
            for fp in doc["footprints"] for p in fp["pads"]}


# ---------------------------------------------------------------- region
class Region:
    """A crop of the 9a region raster with the px <-> Roland mm maps."""

    def __init__(self, gz, warp, box_mm=None, margin_mm=3.0):
        self.warp = warp
        origin = np.asarray(gz["origin"], float)
        H, W = gz["filled"].shape
        if box_mm is None:
            x0, y0, x1, y1 = 0, 0, W, H
        else:
            b = box_mm
            q = fit._mm_to_px(warp, np.array([[b[0] - margin_mm, b[1] - margin_mm], [b[2] + margin_mm, b[1] - margin_mm],
                                              [b[0] - margin_mm, b[3] + margin_mm], [b[2] + margin_mm, b[3] + margin_mm]]))
            q = q - origin
            x0, y0 = max(int(math.floor(q[:, 0].min())), 0), max(int(math.floor(q[:, 1].min())), 0)
            x1, y1 = min(int(math.ceil(q[:, 0].max())) + 1, W), min(int(math.ceil(q[:, 1].max())) + 1, H)
        self.crop = (x0, y0, x1, y1)
        self.off = origin + (x0, y0)                       # global scan px of crop (0, 0)
        sl = (slice(y0, y1), slice(x0, x1))
        self.R = gz["filled"][sl].astype(bool)
        self.comp = gz["comp"][sl].astype(np.int32)
        self.comp[~self.R] = 0
        self.pour = gz["pour"][sl].astype(bool)
        self.shape = self.R.shape
        J = warp.jacobian(np.array([self.off + (self.shape[1] / 2, self.shape[0] / 2)]))[0]
        self.scale = float(math.sqrt(abs(np.linalg.det(J))))  # mm per px

    def m2p(self, X):
        X = np.asarray(X, float)
        return fit._mm_to_px(self.warp, X.reshape(-1, 2)).reshape(X.shape) - self.off

    def p2m(self, q):
        q = np.asarray(q, float)
        return self.warp.apply(q.reshape(-1, 2) + self.off).reshape(q.shape)

    def box_mm(self):
        x0, y0, x1, y1 = 0, 0, self.shape[1], self.shape[0]
        q = self.p2m(np.array([[x0, y0], [x1, y0], [x0, y1], [x1, y1]], float))
        return [float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())]


def _fill(raster, poly_px, value):
    """Rasterise a shapely polygon (px) into raster: pixels whose centre is inside (report.fill_centres, unbiased)."""
    if poly_px.is_empty:
        return
    for p in getattr(poly_px, "geoms", [poly_px]):
        if p.geom_type != "Polygon" or p.is_empty:
            continue
        ext = np.asarray(p.exterior.coords)
        x0, y0 = np.maximum(np.floor(ext.min(axis=0)).astype(int) - 2, 0)
        x1, y1 = np.ceil(ext.max(axis=0)).astype(int) + 3
        x1, y1 = min(x1, raster.shape[1]), min(y1, raster.shape[0])
        if x1 <= x0 or y1 <= y0:
            continue
        sub = np.zeros((y1 - y0, x1 - x0), np.uint8)
        report.fill_centres(sub, ext - (x0, y0), 1)
        for h in p.interiors:
            report.fill_centres(sub, np.asarray(h.coords) - (x0, y0), 0)
        raster[y0:y1, x0:x1][sub.astype(bool)] = value


def _bbox(pts):
    pts = np.asarray(pts, float).reshape(-1, 2)
    return pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()


def _meets(bb, box):
    return box is None or not (bb[2] < box[0] or bb[0] > box[2] or bb[3] < box[1] or bb[1] > box[3])


def element_poly_px(e, reg):
    pts = reg.m2p(fit.piece_points(e, 24 if e["type"] == "arc" else 8))
    return LineString(pts).buffer(e["width_mm"] / 2 / reg.scale, quad_segs=8)


def zone_poly_px(z, reg):
    return Polygon(reg.m2p(np.asarray(z["outline"], float)),
                   [reg.m2p(np.asarray(h, float)) for h in z.get("holes", []) if len(h) >= 3]).buffer(0)


def _clearance(reg, zmask_crop, c, bbox, P):
    x0, y0, x1, y1 = bbox
    reach = int(math.ceil(P["pour_clear_reach_mm"] / reg.scale)) + 3
    X0, Y0 = max(x0 - reach, 0), max(y0 - reach, 0)
    X1, Y1 = min(x1 + reach, reg.shape[1]), min(y1 + reach, reg.shape[0])
    piece = zmask_crop[Y0:Y1, X0:X1]
    cm = reg.comp[Y0:Y1, X0:X1]
    foreign = (cm > 0) & (cm != c)
    return pours.zone_clearance(piece, foreign, reg.scale, P)


def region_copper(box=None, name="synth", graph_json=None, graph_npz=None, tracks_json=None, footprints=None,
                  params=None, log=print):
    t0 = time.time()
    graph_json = pathlib.Path(graph_json or WORK / "graph.json")
    graph_npz = pathlib.Path(graph_npz or WORK / "graph.npz")
    tracks_json = pathlib.Path(tracks_json or WORK / "tracks.json")
    footprints = pathlib.Path(footprints or WORK / "place" / "footprints.json")
    P = {**pours.PARAMS, **teardrops.PARAMS, **(params or {})}
    gdoc = json.loads(graph_json.read_text())
    tdoc = json.loads(tracks_json.read_text())
    if gdoc.get("frame") != "roland_mm" or tdoc.get("frame") != "roland_mm":
        raise ValueError("graph / tracks: frame must be roland_mm")
    gz = np.load(graph_npz)
    warp = register.Warp.load()
    reg = Region(gz, warp, box)
    rbox = reg.box_mm() if box is not None else None
    fpp = load_fp_pads(footprints)
    nodes = gdoc["nodes"]
    gpads = {p["id"]: p for p in gdoc["pads"]}

    # ---- board copper so far (N0): elements, tapers, pads, pours -- as comp ids; chain ids for the attribution
    n0 = np.zeros(reg.shape, np.int32)
    chr_ = np.zeros(reg.shape, np.int32)                   # chain id + 1 of the element pixels
    by_chain = {}
    for e in tdoc["elements"]:
        by_chain.setdefault(e["chain"], []).append(e)
    for v in by_chain.values():
        v.sort(key=lambda e: e["id"])
    chains9 = {c["chain"]: c for c in tdoc["chains"]}
    fallback = [c for c in tdoc["chains"] if any(str(f).startswith("end fallback") for f in c["flags"])]
    els = [e for e in tdoc["elements"] if _meets(_bbox([e["start"], e["mid"], e["end"]]), rbox)]
    # 9c fallback chains (one straight piece): off the scan copper -> left out, copper by the scan (fillet)
    Rd = cv2.dilate(reg.R.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    drop, fb_rows = set(), []
    for c in fallback:
        es = [e for e in by_chain.get(c["chain"], []) if _meets(_bbox([e["start"], e["mid"], e["end"]]), rbox)]
        if not es:
            continue
        m = np.zeros(reg.shape, np.uint8)
        for e in es:
            _fill(m, element_poly_px(e, reg), 1)
        m = m.astype(bool)
        off = float((m & ~Rd).sum() / max(m.sum(), 1))
        dropped = off > FALLBACK_OFF_MAX
        if dropped:
            drop |= {e["id"] for e in es}
        fb_rows.append({"chain": c["chain"], "comp": c["comp"], "elements": [e["id"] for e in es],
                        "off_scan_share": round(off, 3), "dropped": dropped})
    for e in els:
        if e["id"] in drop:
            continue
        p = element_poly_px(e, reg)
        _fill(n0, p, e["comp"] or 0)
        _fill(chr_, p, e["chain"] + 1)
    tap = [z for z in tdoc["tapers"] if _meets(_bbox(z["outline"]), rbox)]
    for z in tap:
        _fill(n0, zone_poly_px(z, reg), z["comp"] or 0)
    pads, ribbon_rows = [], []
    for gp in gdoc["pads"]:
        if not _meets(_bbox([gp["xy"]]), rbox):
            continue
        d, drill, why = pad_size(gp, fpp)
        rib = ribbon_of(gp)
        pd = {"id": gp["id"], "xy": gp["xy"], "d": d, "drill": drill, "comp": int(gp["comp"] or 0), "why": why,
              "status": gp["status"], "pins": gp.get("pins", []), "wires": gp.get("wires", []),
              "r_pad_mm": gp.get("r_pad_mm"), "pour": gp.get("pour"), "frame": "roland_mm"}
        if rib:
            pd["roland_no"] = rib.get("roland_no")
        pads.append(pd)
        cpx = reg.m2p(np.asarray(gp["xy"], float))
        _fill(n0, Point(*cpx).buffer(d / 2 / reg.scale, quad_segs=16), pd["comp"])
    pz = pours.zones_mm(reg.pour, reg.p2m, comp_lab=reg.comp, params=P, kind="pour", prefix="pz")
    pmask = np.zeros(reg.shape, np.uint8)
    for z in pz:
        zp = zone_poly_px(z, reg)
        _fill(n0, zp, z["comp"])
        _fill(pmask, zp, 1)
    for z in pz:
        z["gap_mm"], z["clearance_mm"] = _clearance(reg, reg.pour & (reg.comp == z["comp"]), z["comp"], z["bbox_px"], P)

    # ---- teardrops at track ends on pads (not in a pour), sized to the scan
    gch = {c["id"]: c for c in gdoc["chains"]}
    padd = {p["id"]: p for p in pads}
    tds, td_var = [], {}
    n0b = n0 > 0
    for ch, es in by_chain.items():
        es = [e for e in es if e["id"] not in drop]
        if not es or not any(_meets(_bbox([e["start"], e["end"]]), rbox) for e in es):
            continue
        g = gch.get(ch)
        if g is None:
            continue
        pl = fit.polyline(es, k=16)
        for end in g["ends"]:
            if end.get("kind") != "pad" or end.get("pad") not in padd:
                continue
            pd = padd[end["pad"]]
            if pd["pour"] is not None:
                continue
            c = np.asarray(pd["xy"], float)
            pts = pl if np.hypot(*(pl[0] - c)) <= np.hypot(*(pl[-1] - c)) else pl[::-1]
            w = es[0]["width_mm"] if pts is pl else es[-1]["width_mm"]
            poly, var = teardrops.fit_teardrop(c, pts, pd["d"] / 2, w, reg.R, n0b, reg.m2p, P)
            td_var[var] = td_var.get(var, 0) + 1
            if poly is None:
                continue
            z = {"id": f"td{len(tds) + 1}", "kind": "teardrop", "comp": int(chains9[ch]["comp"] or pd["comp"]),
                 "outline": np.round(poly, 6).tolist(), "holes": [], "pad": pd["id"], "chain": ch, "variant": var,
                 "frame": "roland_mm"}
            tds.append(z)
            zp = zone_poly_px(z, reg)
            _fill(n0, zp, z["comp"])
            n0b = n0 > 0

    # ---- fillets: scan copper still uncovered, thick, touching its own board copper
    flab, fpieces = pours.fillet_mask(reg.R, reg.comp, n0, P, mm_per_px=reg.scale)
    zl = pours.fillet_zone_mask(flab, n0, P)
    fz = pours.zones_mm(zl > 0, reg.p2m, comp_lab=zl, params=P, kind="fillet", prefix="fz")
    pad_pts = [(np.asarray(p["xy"]), p["d"] / 2) for p in pads]
    junc = [(np.asarray(n["xy"]), n["r_mm"]) for n in nodes if n["kind"] == "junction"]
    dev_chains = {c["chain"] for c in tdoc["chains"] if c.get("dev_axis_p95_max_mm")
                  and c["dev_axis_p95_max_mm"][1] > 0.15 and c["chain"] not in {f["chain"] for f in fallback}}
    kinds = {}
    for z in fz:
        z["gap_mm"], z["clearance_mm"] = _clearance(reg, zl == z["comp"], z["comp"], z["bbox_px"], P)
        poly = Polygon(z["outline"], z["holes"]).buffer(0)
        k = "track"
        if any(poly.distance(Point(*c)) <= r + 0.3 for c, r in pad_pts):
            k = "pad"
        elif any(poly.distance(Point(*c)) <= r + 0.5 for c, r in junc):
            k = "junction"
        z["at"] = k
        x0, y0, x1, y1 = z["bbox_px"]
        sub = (zl[y0:y1, x0:x1] == z["comp"])
        ch = np.unique(cv2.dilate(chr_[y0:y1, x0:x1].astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int64)[sub])
        z["chains"] = [int(v - 1) for v in ch if v > 0]
        z["corner_chains"] = [c for c in z["chains"] if c in dev_chains]
        kinds[k] = kinds.get(k, 0) + 1
    # ---- ribbon pads: Roland's finger vs the R15 pad
    for pd in pads:
        if pd.get("roland_no") is None:
            continue
        cpx = reg.m2p(np.asarray(pd["xy"], float))
        r = int(math.ceil(3.0 / reg.scale))
        xi, yi = int(round(cpx[0])), int(round(cpx[1]))
        y0, y1, x0, x1 = max(yi - r, 0), min(yi + r + 1, reg.shape[0]), max(xi - r, 0), min(xi + r + 1, reg.shape[1])
        cm = reg.comp[y0:y1, x0:x1]
        foreign = (cm > 0) & (cm != pd["comp"])
        gap = None
        if foreign.any():
            yy, xx = np.nonzero(foreign)
            dmin = float(np.min(np.hypot(xx + x0 - cpx[0], yy + y0 - cpx[1]))) - 0.5
            gap = round(dmin * reg.scale - pd["d"] / 2, 3)
        finger = 2 * float(pd["r_pad_mm"] or 0.6)
        ribbon_rows.append({"pad": pd["id"], "roland_no": pd["roland_no"], "xy": [round(v, 3) for v in pd["xy"]],
                            "finger_w_mm": round(finger, 2), "pad_d_mm": pd["d"], "drill_mm": pd["drill"],
                            "overhang_mm": round((pd["d"] - finger) / 2, 2), "gap_to_foreign_mm": gap,
                            "ok": gap is None or gap >= P["pour_clear_rule_mm"]})
    ribbon_rows.sort(key=lambda r: r["roland_no"])

    def inp(p):
        return {"path": _rel(p), "sha256": _sha(p)}
    zones = pz + tds + fz
    for z in pz:
        z["priority"] = 1
    for z in fz:
        z["priority"] = 3
    for z, p in zip(tds, color_priorities(tds, 30000, 1)):
        z["priority"] = p
    taper_pri = {z["id"]: p for z, p in zip(tap, color_priorities(tap, 2, 2))}
    num = {"pads": len(pads), "pours": len(pz), "pour_holes": sum(len(z["holes"]) for z in pz),
           "pour_area_mm2": round(sum(z["area_mm2"] for z in pz), 2),
           "pour_clearance_mm": _hist([z["clearance_mm"] for z in pz]),
           "teardrops": len(tds), "teardrop_variants": {str(k): v for k, v in td_var.items()},
           "fillets": len(fz), "fillet_area_mm2": round(sum(z["area_mm2"] for z in fz), 2), "fillets_at": kinds,
           "fillet_pieces": len(fpieces),
           "fillets_on_corner_chains": sum(bool(z["corner_chains"]) for z in fz),
           "corner_chains": len(dev_chains), "corner_chains_with_fillet": len({c for z in fz for c in z["corner_chains"]}),
           "fallback_chains": len(fb_rows), "fallback_dropped": sum(r["dropped"] for r in fb_rows),
           "elements": len(els) - len(drop & {e["id"] for e in els}), "tapers": len(tap),
           "ribbon_pads": len(ribbon_rows), "ribbon_pads_gap_below_rule": sum(not r["ok"] for r in ribbon_rows),
           "time_s": round(time.time() - t0, 1)}
    log and log(f"copper {name}{'' if box is None else ' box'}: {num}")
    return {"frame": "roland_mm", "task": "10", "region": name, "box_mm": box, "crop_px": list(map(int, reg.crop)),
            "origin_px": reg.off.tolist(),
            "inputs": {"graph_json": inp(graph_json), "graph_npz": inp(graph_npz), "tracks_json": inp(tracks_json),
                       "footprints": inp(footprints), "warp": inp(register.WARP_JSON),
                       "params": inp(SYNTH / "data" / "params.json"), "pours_code": inp(pathlib.Path(pours.__file__)),
                       "teardrops_code": inp(pathlib.Path(teardrops.__file__)),
                       "board_code": inp(pathlib.Path(__file__))},
            "params": {k: (list(map(list, v)) if k == "td_variants" else v) for k, v in P.items()},
            "numbers": num, "pads": pads, "zones": zones, "taper_priority": taper_pri, "drop_elements": sorted(drop),
            "fallback": fb_rows,
            "ribbon": ribbon_rows,
            "notes": {"zones": "kind pour | teardrop | fillet; comp = early net (9a copper component); clearance_mm = "
                               "measured scan gap - 0.05, >= 0.2 (rule), <= 0.5; gap_mm None: no foreign copper "
                               "within 1 mm", "fillet": "at pad | junction | track; chains = 9c chains whose "
                                                        "elements it touches; corner_chains = those with a 9c axis "
                                                        "deviation > 0.15 mm (R >= 1.5 w corners)",
                      "pads": "round by the drawing (Task 13a: Rev-A shapes, pad 1)"}}


def color_priorities(zones, base, step):
    """Greedy colouring: zones of the same net that intersect get distinct KiCad priorities base, base + step, ..."""
    from shapely.strtree import STRtree
    polys = [Polygon(z["outline"], [h for h in z.get("holes", []) if len(h) >= 3]).buffer(0) for z in zones]
    tree = STRtree(polys)
    pri = []
    for i, (z, p) in enumerate(zip(zones, polys)):
        used = {pri[j] for j in tree.query(p) if j < i and zones[j]["comp"] == z["comp"] and polys[j].intersects(p)}
        k = 0
        while base + k * step in used:
            k += 1
        pri.append(base + k * step)
    return pri


def _hist(v):
    v = [x for x in v if x is not None]
    if not v:
        return None
    a = np.asarray(v, float)
    return {"n": len(v), "at_rule": int(np.sum(a <= 0.2 + 1e-9)), "min": round(float(a.min()), 2),
            "median": round(float(np.median(a)), 2), "max": round(float(a.max()), 2)}


# ---------------------------------------------------------------- KiCad
def kicad_closed():
    from . import kicadproc
    busy = kicadproc.busy()
    if busy:
        raise RuntimeError("KiCad is running: " + "\n".join(busy))


def _as_path(doc, path):
    if isinstance(doc, (str, pathlib.Path)):
        return pathlib.Path(doc)
    path.write_text(json.dumps(doc))
    return path


def kicad_build(tracks, copper, window, out, fill=True):
    """tools/build_pcb.py window mode -> a NEW board at out.  tracks / copper: documents or paths.  fill=False: no
    zone fill at build time (sc.board.run_window fills with kicad_fill after the rules are next to the board)."""
    kicad_closed()
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tp = _as_path(tracks, out.with_name(out.stem + ".tracks-in.json"))
    cp = _as_path(copper, out.with_name(out.stem + ".copper-in.json"))
    if out.resolve().is_relative_to(WORK.resolve()):
        for f in out.parent.glob(out.stem + ".kicad_*"):        # a new generated board under work/ only
            f.unlink()
    tool = SYNTH / "tools" / "build_pcb.py"
    p = subprocess.run([KICAD_PY, str(tool), "--variant", "orig", "--tracks", str(tp), "--copper", str(cp),
                        "--window", *[repr(float(v)) for v in window], "--out", str(out)] + ([] if fill else ["--no-fill"]),
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("build_pcb.py failed: " + (p.stderr or p.stdout)[-3000:])
    return json.loads(out.with_name(out.stem + ".build.json").read_text())


def kicad_fill(board):
    """tools/fill_board.py: LoadBoard (project rules next to it) -> pcbnew zone filler -> Save (generated file).
    Keeps the own teardrop zones (kicad-cli --refill-zones would replace them)."""
    kicad_closed()
    p = subprocess.run([KICAD_PY, str(SYNTH / "tools" / "fill_board.py"), "--board", str(board)], capture_output=True,
                       text=True)
    if p.returncode != 0:
        raise RuntimeError("fill_board.py failed: " + (p.stderr or p.stdout)[-3000:])
    return json.loads(p.stdout.strip().splitlines()[-1])


def copy_rules(board, project=RULES_PROJECT):
    """The project rules (.kicad_pro board setup and net classes, .kicad_dru) next to a generated board."""
    board = pathlib.Path(board)
    for ext in (".kicad_pro", ".kicad_dru"):
        src = pathlib.Path(str(project) + ext)
        shutil.copyfile(src, board.with_suffix(ext))


def kicad_refill(board, drc_json, severity_all=True):
    """kicad-cli pcb drc --refill-zones --save-board: KiCad fills the zones and saves the board; DRC report (json)."""
    kicad_closed()
    args = [KICAD_CLI, "pcb", "drc", "--format", "json", "--refill-zones", "--save-board", "-o", str(drc_json)]
    if severity_all:
        args.insert(3, "--severity-all")
    p = subprocess.run(args + [str(board)], capture_output=True, text=True)
    doc = json.loads(pathlib.Path(drc_json).read_text()) if pathlib.Path(drc_json).exists() else None
    return {"ok": p.returncode == 0 and doc is not None, "returncode": p.returncode, "drc": doc,
            "stderr": p.stderr[-2000:]}


def kicad_copper(board, out_json):
    """tools/board_copper.py: the board's copper polygons (mm); tracks get their 9c element id back from
    <board>.build.json (matched by integer nm ends)."""
    kicad_closed()
    board = pathlib.Path(board)
    p = subprocess.run([KICAD_PY, str(SYNTH / "tools" / "board_copper.py"), "--board", str(board), "--out",
                        str(out_json)], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("board_copper.py failed: " + (p.stderr or p.stdout)[-3000:])
    doc = json.loads(pathlib.Path(out_json).read_text())
    bj = board.with_name(board.stem + ".build.json")
    if bj.exists():
        ids = {}
        for iid, s, e in json.loads(bj.read_text()).get("items", []):
            ids.setdefault((tuple(s), tuple(e)), []).append(iid)
        for it in doc["tracks"]:
            lst = ids.get((tuple(it["start_nm"]), tuple(it["end_nm"])))
            it["id"] = lst.pop(0) if lst else None
    return doc


def drc_summary(drc, inner_mm):
    """Counts by type; 'edge' = some item outside the inner window (the window cut), the rest 'inside'."""
    out = {"violations": {}, "unconnected": {}, "total_inside": 0, "total_edge": 0}
    x0, y0, x1, y1 = inner_mm

    def at_edge(v):
        for it in v.get("items", []):
            p = it.get("pos") or {}
            if not (x0 <= p.get("x", x0) <= x1 and y0 <= p.get("y", y0) <= y1):
                return True
        return False
    for key, src in (("violations", drc.get("violations", [])), ("unconnected", drc.get("unconnected_items", []))):
        for v in src:
            t = v.get("type", "?")
            where = "edge" if at_edge(v) else "inside"
            d = out[key].setdefault(t, {"inside": 0, "edge": 0})
            d[where] += 1
            out["total_" + where] += 1
    return out


# ---------------------------------------------------------------- window
def window_boxes(name, warp):
    win = geom.window(name)
    b = win["box"]
    q = warp.apply(np.array([[b[0], b[1]], [b[2], b[3]], [b[0], b[3]], [b[2], b[1]]], float))
    inner = [float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())]
    return tuple(b), inner


def chain_kinks(cp, gdoc):
    """G1 of the read-back board: tangent kinks between consecutive elements of a chain (integer nm), joins inside an
    end disc (pad r, junction r) apart, as in 9c."""
    pads = {p["id"]: p for p in gdoc["pads"]}
    nodes = gdoc["nodes"]
    ends = {}
    for c in gdoc["chains"]:
        e = []
        for x in c["ends"]:
            if x.get("kind") == "pad" and x.get("pad") in pads:
                e.append((np.asarray(pads[x["pad"]]["xy"]), float(pads[x["pad"]]["r_pad_mm"])))
            elif x.get("kind") == "junction":
                n = nodes[x["node"]]
                e.append((np.asarray(n["xy"]), float(n["r_mm"])))
        ends[c["id"]] = e
    by = {}
    for it in cp["tracks"]:
        if it.get("id"):
            ch, k = it["id"][1:].split(".")
            by.setdefault(int(ch), []).append((int(k), it))
    vis, node, shared, joins = [], [], 0, 0
    for ch, lst in by.items():
        lst.sort()
        for (k0, a), (k1, b) in zip(lst[:-1], lst[1:]):
            if k1 != k0 + 1:
                continue
            joins += 1
            shared += a["end_nm"] == b["start_nm"]
            pa = fit.nm_piece({"type": a["type"], "start": a["start_nm"], "mid": a["mid_nm"], "end": a["end_nm"]})
            pb = fit.nm_piece({"type": b["type"], "start": b["start_nm"], "mid": b["mid_nm"], "end": b["end_nm"]})
            kk = fit._ang(fit.piece_tangent(pa, "end"), fit.piece_tangent(pb, "start"))
            q = np.asarray(pa["end"])
            (node if any(np.hypot(*(q - c)) <= r + 1e-9 for c, r in ends.get(ch, [])) else vis).append(kk)
    vis = np.asarray(vis)
    return {"joins": joins, "joins_same_nm": int(shared), "kinks_over_0.1deg_visible": int(np.sum(vis > 0.1)),
            "kink_max_visible_deg": round(float(vis.max()), 4) if len(vis) else 0.0,
            "kinks_over_0.1deg_in_nodes": int(np.sum(np.asarray(node) > 0.1))}


def classify_places(rows, kind, reg_box, ctx):
    """Cause of each missing / extra place (window px rows): pad, ink, pour, fillet, manual chain, window edge, track."""
    out = []
    for r in rows:
        x, y = r["xy_px"]
        gx, gy = x + reg_box[0], y + reg_box[1]
        mm = ctx["warp"].apply(np.array([[gx, gy]]))[0]
        why = []
        if min(abs(x - 0), abs(y - 0), abs(ctx["shape"][1] - x), abs(ctx["shape"][0] - y)) < 4:
            why.append("window edge")
        dpad = min((np.hypot(*(np.asarray(p["xy"]) - mm)) - p["d"] / 2 for p in ctx["pads"]), default=9)
        if dpad <= 0.5:
            why.append("pad (±0.5 mm)")
        xi, yi = int(round(x)), int(round(y))
        if ctx["ink"][max(yi - 2, 0):yi + 3, max(xi - 2, 0):xi + 3].any():
            why.append("ink / restored under ink")
        if ctx["pour"][max(yi - 2, 0):yi + 3, max(xi - 2, 0):xi + 3].any():
            why.append("pour edge")
        ch = ctx["chain_at"](mm)
        if ch is not None and ch in ctx["manual"]:
            why.append(f"manual chain {ch}")
        elif ch is not None:
            why.append(f"chain {ch}")
        if kind == "missing" and ctx["clear_knock"][max(yi - 1, 0):yi + 2, max(xi - 1, 0):xi + 2].any():
            why.append("zone clearance knock-out")
        out.append(dict(r, xy_mm=[round(float(v), 3) for v in mm], area_mm2=round(r["area_px"] * ctx["s2"], 3),
                        why=why or ["track edge / width"]))
    return out


def kicad_drc(board, drc_json):
    """kicad-cli pcb drc --severity-all on the board as it is (no refill: the pcbnew fill and the own teardrops stay)."""
    kicad_closed()
    p = subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "-o", str(drc_json), str(board)],
                       capture_output=True, text=True)
    doc = json.loads(pathlib.Path(drc_json).read_text()) if pathlib.Path(drc_json).exists() else None
    return {"ok": p.returncode == 0 and doc is not None, "returncode": p.returncode, "drc": doc,
            "stderr": p.stderr[-2000:]}


def kind_rasters(cp, m2p, shape):
    """Copper of a read-back board split by kind: tracks, pads, pour, taper, fillet, teardrop."""
    out = {"tracks": report.board_raster(cp, m2p, shape, kinds=("tracks",)),
           "pads": report.board_raster(cp, m2p, shape, kinds=("pads",))}
    for k in ("pour", "taper", "fillet", "teardrop"):
        def sel(z):
            n = z.get("name") or ""
            return z["teardrop"] if k == "teardrop" else (not z["teardrop"] and (
                n.startswith("pz") if k == "pour" else n.startswith("fz") if k == "fillet" else n.startswith("z")))
        out[k] = report.board_raster({"zones": [z for z in cp["zones"] if sel(z)]}, m2p, shape, kinds=("zones",))
    return out


def measure(cp, O, m2p, ctx, gdoc, cdoc, s):
    """Coverage / extra (strict, 1 px), with pads +-1 mm left out, per kind, tiles, kinks, places."""
    N = report.board_raster(cp, m2p, O.shape)
    cov, cov1 = report.coverage(O, N), report.coverage(O, N, 1)
    Nf = report.board_raster(cp, m2p, O.shape, method="fillpoly")
    fp = {**report.coverage(O, Nf), **{k + "_tol1": v for k, v in report.coverage(O, Nf, 1).items()}}
    excl = np.zeros(O.shape, np.uint8)
    for p in cdoc["pads"]:
        c = m2p(np.asarray(p["xy"], float))
        _fill(excl, Point(*c).buffer((p["d"] / 2 + 1.0) / s, quad_segs=16), 1)
    keep = ~excl.astype(bool)
    ce, ce1 = report.coverage(O & keep, N & keep), report.coverage(O & keep, N & keep, 1)
    kr = kind_rasters(cp, m2p, O.shape)
    ex = N & ~O
    by_kind = {k: {"px": int(v.sum()), "extra_px": int((v & ex).sum()),
                   "extra_share_of_own": round(float((v & ex).sum() / max(v.sum(), 1)), 4)} for k, v in kr.items()}
    zsent = np.zeros(O.shape, np.uint8)
    for z in cdoc["zones"]:
        if z["kind"] != "teardrop":
            for p in report.polys_px([z], m2p):
                _fill(zsent, p, 1)
    clear_knock = zsent.astype(bool) & ~N
    ctx = dict(ctx, clear_knock=clear_knock)
    tl = report.tiles(O, N, int(round(10.0 / s)))
    pl = report.places(O, N, 1, n=20)
    x0, y0 = ctx["box_px"][:2]
    places = {k: {"pieces": v["pieces"], "px": v["px"], "area_mm2": round(v["px"] * s * s, 2),
                  "top": classify_places(v["top"], k, (x0, y0), ctx)} for k, v in pl.items()}
    return N, {**cov, "orig_covered_tol1": cov1["orig_covered"], "extra_tol1": cov1["extra"],
               "without_pads_1mm": {**ce, "orig_covered_tol1": ce1["orig_covered"], "extra_tol1": ce1["extra"],
                                    "excluded_share": round(float(excl.sum() / excl.size), 4)},
               "raster_fillpoly": fp, "by_kind": by_kind, "tracks_only": report.coverage(O, kr["tracks"]),
               "tiles_10mm": {k: v for k, v in tl.items() if k != "rows"}, "tile_rows": tl["rows"],
               "kinks": chain_kinks(cp, gdoc),
               "board_items": {"tracks": len(cp["tracks"]), "pads": len(cp["pads"]), "zones": len(cp["zones"]),
                               "zones_filled": sum(bool(z["filled"]) for z in cp["zones"]),
                               "teardrop_zones": sum(z["teardrop"] for z in cp["zones"]),
                               "teardrop_zones_filled": sum(z["teardrop"] and bool(z["filled"]) for z in cp["zones"]),
                               "pads_teardrops_enabled": sum(p["teardrops_enabled"] for p in cp["pads"])},
               "clearance_knockout_mm2": round(float(clear_knock.sum()) * s * s, 3), "places": places}


def run_window(name="vco", out_dir=None, log=print, images=True, copper=None, params=None):
    """Window board through KiCad and its metrics.  Primary: the pcbnew zone filler (tools/fill_board.py, board loaded
    with the project rules) keeps the own curved teardrop zones, kicad-cli DRC without refill.  Check: a copy refilled by kicad-cli --refill-zones,
    which in KiCad 10.0.7 replaces every teardrop-marked zone by KiCad's own teardrops (pad settings)."""
    t0 = time.time()
    out = pathlib.Path(out_dir or WORK / f"win-{name}")
    out.mkdir(parents=True, exist_ok=True)
    warp = register.Warp.load()
    gdoc = json.loads((WORK / "graph.json").read_text())
    box_px, inner = window_boxes(name, warp)
    edge = [inner[0] - EDGE_MARGIN_MM, inner[1] - EDGE_MARGIN_MM, inner[2] + EDGE_MARGIN_MM, inner[3] + EDGE_MARGIN_MM]
    cdoc = copper or region_copper(box=edge, name=f"{name}-window", params=params, log=log)
    (out / "copper.json").write_text(json.dumps(cdoc))
    board = out / f"{name}.kicad_pcb"
    b = kicad_build(WORK / "tracks.json", out / "copper.json", edge, board, fill=False)
    copy_rules(board)
    fl = kicad_fill(board)
    dr = kicad_drc(board, out / "drc.json")
    if dr["drc"] is None:
        raise RuntimeError("kicad-cli drc failed: " + dr["stderr"])
    cp = kicad_copper(board, out / f"{name}.copper.json")
    board2 = out / f"{name}-refill.kicad_pcb"
    for f in out.glob(f"{name}-refill.kicad_*"):
        f.unlink()
    shutil.copyfile(board, board2)
    shutil.copyfile(out / f"{name}.build.json", out / f"{name}-refill.build.json")
    copy_rules(board2)
    rf = kicad_refill(board2, out / "drc-refill.json")
    if rf["drc"] is None:
        raise RuntimeError("kicad-cli refill failed: " + rf["stderr"])
    cp2 = kicad_copper(board2, out / f"{name}-refill.copper.json")
    gz = np.load(WORK / "graph.npz")
    origin = np.asarray(gz["origin"], int)
    x0, y0, x1, y1 = box_px
    sl = (slice(y0 - origin[1], y1 - origin[1]), slice(x0 - origin[0], x1 - origin[0]))
    O = gz["filled"][sl].astype(bool)
    jz = np.load(WORK / "joins.npz")
    mz = np.load(WORK / "mask.npz")
    O_joined = jz["joined"][sl].astype(bool)
    ink = (mz["ink"][sl] | mz["restored"][sl]).astype(bool)

    def m2p(X):
        X = np.asarray(X, float)
        return fit._mm_to_px(warp, X.reshape(-1, 2)).reshape(X.shape) - (x0, y0)
    s = float(math.sqrt(abs(np.linalg.det(warp.jacobian(np.array([[(x0 + x1) / 2, (y0 + y1) / 2]]))[0]))))
    tj = json.loads((WORK / "tracks.json").read_text())
    manual = {m_["chain"] for m_ in tj["manual"]}
    els = [e for e in tj["elements"] if _meets(_bbox([e["start"], e["mid"], e["end"]]), edge)]
    lines = [(e["chain"], LineString(fit.piece_points(e, 12)), e["width_mm"]) for e in els]

    def chain_at(mm):
        pt = Point(*mm)
        best = min(((ln.distance(pt) - w / 2, c) for c, ln, w in lines), default=(9, None))
        return best[1] if best[0] <= 0.4 else None
    ctx = {"warp": warp, "shape": O.shape, "pads": cdoc["pads"], "ink": ink, "box_px": box_px,
           "pour": gz["pour"][sl].astype(bool), "chain_at": chain_at, "manual": manual, "s2": s * s}
    N, m1 = measure(cp, O, m2p, ctx, gdoc, cdoc, s)
    N2, m2 = measure(cp2, O, m2p, ctx, gdoc, cdoc, s)
    tile_rows = m1.pop("tile_rows")
    m2.pop("tile_rows")
    met = {
        "window": name, "box_px": list(box_px), "inner_mm": [round(v, 3) for v in inner],
        "edge_mm": [round(v, 3) for v in edge], "mm_per_px": round(s, 6),
        "O": "9a hole-filled scan copper (graph.npz filled = Task 8 joined + drill dots / pad holes filled)",
        "N": "filled KiCad board (pcbnew zone filler; tracks, pads, zone fills, own teardrops), pixel centres",
        **m1,
        "O_joined": {**report.coverage(O_joined, N), **{k + "_tol1": v for k, v in
                                                          report.coverage(O_joined, N, 1).items()}},
        "targets": {"extra<=0.10": m1["extra"] <= 0.10, "extra_tol1<=0.05": m1["extra_tol1"] <= 0.05,
                    "covered>=0.92": m1["orig_covered"] >= 0.92,
                    "kinks_visible_0": m1["kinks"]["kinks_over_0.1deg_visible"] == 0},
        "build": {k: v for k, v in b.items() if k != "items"}, "fill": fl,
        "copper": cdoc["numbers"], "drc": drc_summary(dr["drc"], inner), "drc_returncode": dr["returncode"],
        "kicad_refill": {"note": "copy refilled by kicad-cli --refill-zones --save-board: KiCad 10.0.7 deletes the "
                                 "teardrop-marked zones and makes its own teardrops from the pad settings",
                         **{k: m2[k] for k in ("orig_covered", "extra", "orig_covered_tol1", "extra_tol1",
                                               "without_pads_1mm", "raster_fillpoly", "board_items", "kinks",
                                               "tiles_10mm")},
                         "drc": drc_summary(rf["drc"], inner)},
        "time_s": round(time.time() - t0, 1)}
    met["targets"]["all"] = all(met["targets"].values())
    (out / "metrics.json").write_text(json.dumps(met, indent=1, ensure_ascii=False))
    (out / "tiles.json").write_text(json.dumps(tile_rows))
    if images:
        met["images"] = {k: str(v) for k, v in window_images(O, N, box_px, out, met["places"], cdoc, m2p).items()}
        (out / "metrics.json").write_text(json.dumps(met, indent=1, ensure_ascii=False))
    log and log(json.dumps({k: met[k] for k in ("orig_covered", "extra", "orig_covered_tol1", "extra_tol1")}))
    return met


def window_images(O, N, box_px, out, places, cdoc, m2p, S=3):
    x0, y0, x1, y1 = box_px
    g = cv2.medianBlur(geom.load_scan(), 3)[y0:y1, x0:x1]
    big = cv2.resize(g, None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC)
    paths = {}
    cv2.imwrite(str(out / "scan.png"), big)
    paths["scan"] = out / "scan.png"
    NS = cv2.resize(N.astype(np.uint8), None, fx=S, fy=S, interpolation=cv2.INTER_NEAREST).astype(bool)
    cop = np.full(big.shape + (3,), 255, np.uint8)
    cop[NS] = (70, 125, 200)
    # zone kinds tinted on the copper picture
    for z in cdoc["zones"]:
        col = {"pour": (40, 90, 170), "fillet": (0, 150, 230), "teardrop": (40, 170, 40)}.get(z["kind"])
        if col is None:
            continue
        for p in report.polys_px([z], lambda X: m2p(X) * S):
            m = np.zeros(big.shape, np.uint8)
            _fill(m, p, 1)
            cop[m.astype(bool) & NS] = col
    for p in cdoc["pads"]:
        c = m2p(np.asarray(p["xy"], float)) * S
        cv2.circle(cop, (int(round(c[0])), int(round(c[1]))), int(round(p["drill"] / 2 / 0.12144 * S)),
                   (255, 255, 255), -1)
    cv2.imwrite(str(out / "new.png"), cop)
    paths["new"] = out / "new.png"
    vis = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR).astype(float)
    vis[NS] = 0.5 * vis[NS] + 0.5 * np.array([230, 120, 30])
    edge = cv2.morphologyEx(NS.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype(bool)
    vis[edge] = (180, 60, 0)
    cv2.imwrite(str(out / "overlay.png"), vis.astype(np.uint8))
    paths["overlay"] = out / "overlay.png"
    d = np.full(O.shape + (3,), 255, np.uint8)
    d[O & N] = (200, 200, 200)
    d[O & ~N] = (0, 0, 255)
    d[N & ~O] = (0, 170, 0)
    d = cv2.resize(d, None, fx=S, fy=S, interpolation=cv2.INTER_NEAREST)
    for kind, col in (("missing", (0, 0, 160)), ("extra", (0, 110, 0))):
        for i, r in enumerate(places[kind]["top"][:10]):
            bx = np.asarray(r["bbox_px"]) * S
            cv2.rectangle(d, (int(bx[0]) - 4, int(bx[1]) - 4), (int(bx[2]) + 4, int(bx[3]) + 4), col, 2)
            cv2.putText(d, f"{kind[0].upper()}{i + 1}", (int(bx[0]), int(bx[1]) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                        col, 2)
    cv2.imwrite(str(out / "diff.png"), d)
    paths["diff"] = out / "diff.png"
    trip = np.hstack([cv2.cvtColor(big, cv2.COLOR_GRAY2BGR), np.full((big.shape[0], 8, 3), 255, np.uint8), cop,
                      np.full((big.shape[0], 8, 3), 255, np.uint8), vis.astype(np.uint8)])
    small = cv2.resize(trip, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out / "scan-new-overlay.png"), small)
    paths["triptych"] = out / "scan-new-overlay.png"
    return paths


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["copper", "window"])
    ap.add_argument("name", nargs="?", default="vco")
    ap.add_argument("--box", nargs=4, type=float)
    ap.add_argument("--out")
    ap.add_argument("--no-images", action="store_true")
    # Task C4-a: another region (control) -- all optional, the defaults are the synth files as before
    ap.add_argument("--name", dest="region", help="copper: region name in the document (default synth, or box with "
                                                  "--box); not the window name")
    for k in ("graph-json", "graph-npz", "tracks-json", "footprints"):
        ap.add_argument(f"--{k}")
    a = ap.parse_args(argv)
    if a.cmd == "copper":
        doc = region_copper(box=a.box, name=a.region or ("synth" if a.box is None else "box"),
                            graph_json=a.graph_json, graph_npz=a.graph_npz, tracks_json=a.tracks_json,
                            footprints=a.footprints)
        p = pathlib.Path(a.out or WORK / ("copper.json" if a.region in (None, "synth") else f"copper-{a.region}.json"))
        p.write_text(json.dumps(doc))
        print(json.dumps(doc["numbers"]))
    else:
        met = run_window(a.name, a.out, images=not a.no_images)
        print(json.dumps({k: met[k] for k in ("orig_covered", "extra", "orig_covered_tol1", "extra_tol1", "targets")}))


if __name__ == "__main__":
    main()
