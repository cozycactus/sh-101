"""Task 12a (.venv): real (uncapped) DRC counts of the frozen Task 11 board, then triage by window and cause.

usage: drc_triage.py measure [base.kicad_pcb]   scratch copies, full DRC, strip DRC -> work/t12/real.json
       drc_triage.py classify                   real.json + transfer data -> work/t12/triage.json, triage.md, crops
       drc_triage.py crop x0 y0 x1 y1 out.png [res]   drawing | board copper of any window (after measure)
       drc_triage.py report <report.md>         regenerate the <!-- drc_triage:BEGIN name --> blocks from triage.json

Why strips: kicad-cli stops each violation type at a fixed count (clearance 499, the others 199; --all-track-errors
does not lift it), so the full-board report is a floor.  Every strip copy keeps all footprints and only the copper
whose bounding box reaches the strip +- MARGIN, so each run stays under the caps; a violation is counted in the
strip whose core [x0, x1) holds its location, so every one is counted once.

Making a strip copy see what the full board sees (both validated in measure, numbers in real.json):
  * nets: KiCad re-nets copper on load (net propagation).  The strips are cut from one scratch copy that pcbnew
    loaded (propagation done) and filled (tools/board_geom.py fill, plugin save), so every item carries the net
    DRC sees on the full board; a cut copy reloaded would propagate again only inside clusters whose pads have
    two nets (KiCad skips those), and such clusters are kept whole (COMPLETE_CONFLICTING);
  * zone fills: the same scratch carries the full-board fills and DRC runs without --refill-zones, so a strip's
    fills equal the full board's (DRC of the filled scratch == DRC of the base with refill: checked).
Never touches candidate/ or the working project; all copies live in work/t12/scratch/.
"""
import collections
import hashlib
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
from adapt import COPPER_KINDS, top_blocks  # noqa: E402

REPO = ROOT.parents[1]
WORK = ROOT / "work"
T12 = WORK / "t12"
SCRATCH = T12 / "scratch"
PROJ = ROOT / "candidate" / "sh101-control"
NAME = "sh-101_control_board"
KPY = "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"

BOARD_X = (39.4, 562.4)          # board outline in x (brief: windows over x 39.4-562.4)
WIN = 50.0
MARGIN = 5.0
CAPS = {"clearance": 499}
CAP = 199
COMPLETE_CONFLICTING = True
_NET = re.compile(r"\[(.*?)\]")


# --- windows -------------------------------------------------------------------------------------------------

def windows(x0=BOARD_X[0], x1=BOARD_X[1], w=WIN, offset=0.0):
    """[(a, b)] covering [x0, x1] with edges at x0 + offset + k * w (offset 0: x0, x0 + w, ...); the last
    window ends at x1 and may be narrower."""
    edges, e = [x0], x0 + (offset if offset > 0 else w)
    while e < x1 - 1e-9:
        edges.append(round(e, 6))
        e += w
    edges.append(x1)
    return list(zip(edges, edges[1:]))


def window_name(a, b):
    return f"x{a:.1f}-{b:.1f}"


def window_index(x, wins):
    """Index of the window [a, b) holding x (the last window includes its right edge); None outside."""
    for k, (a, b) in enumerate(wins):
        if a <= x < b or (k == len(wins) - 1 and x == b):
            return k
    return None


# --- strip copies --------------------------------------------------------------------------------------------

def strip_text(text, keep, blocks=None):
    """The text with every top-level copper block whose uuid is not in keep removed; all other bytes kept."""
    blocks = blocks if blocks is not None else top_blocks(text)
    out, pos = [], 0
    for b in blocks:
        if b.kind in COPPER_KINDS and b.uuid not in keep:
            out.append(text[pos:b.start])
            pos = b.end
    out.append(text[pos:])
    return "".join(out)


def bbox(item):
    """x-range of a dumped copper item (board_geom.py)."""
    if "outline" in item:
        xs = [p[0] for poly in item["outline"] for ring in poly for p in ring]
        return min(xs), max(xs)
    if item["type"] == "via":
        r = item["size"] / 2
        return item["at"][0] - r, item["at"][0] + r
    r = item["width"] / 2
    xs = [item["start"][0], item["end"][0]] + ([item["mid"][0]] if "mid" in item else [])
    return min(xs) - r, max(xs) + r


def keep_set(geom, a, b, margin=MARGIN, complete=COMPLETE_CONFLICTING):
    """uuids of the copper items for the strip [a, b): bbox within the margin, plus whole conflicting clusters."""
    keep = set()
    for it in geom["tracks"] + geom["zones"]:
        lo, hi = bbox(it)
        if hi >= a - margin and lo <= b + margin:
            keep.add(it["uuid"])
    if complete:
        copper = {it["uuid"] for it in geom["tracks"] + geom["zones"]}
        for c in geom["clusters"]:
            if c["conflicting"] and keep.intersection(c["items"]):
                keep.update(u for u in c["items"] if u in copper)
    return keep


def setup_project(dst, pcb_text=None, pcb_src=None):
    dst.mkdir(parents=True, exist_ok=True)
    for ext in (".kicad_pro", ".kicad_dru"):
        shutil.copy(PROJ / (NAME + ext), dst / (NAME + ext))
    for f in ("fp-lib-table", "sym-lib-table"):
        shutil.copy(PROJ / f, dst / f)
    lib = dst.parent / "lib"
    if not lib.exists():
        lib.symlink_to(REPO / "lib")
    pcb = dst / (NAME + ".kicad_pcb")
    if pcb_src is not None:
        shutil.copy(pcb_src, pcb)
    else:
        pcb.write_text(pcb_text)
    return pcb


def run_drc(pcb, refill=False):
    out = pcb.with_name("drc.json")
    cmd = [CLI, "pcb", "drc", "--all-track-errors", "--severity-all", "--format", "json", "-o", str(out), str(pcb)]
    if refill:
        cmd.insert(3, "--refill-zones")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise SystemExit(f"kicad-cli drc failed on {pcb}: {r.stderr[-500:]}")
    return json.loads(out.read_text())


def kicad_py(*args):
    r = subprocess.run([KPY, str(ROOT / "tools" / "board_geom.py"), *map(str, args)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"board_geom.py {args[0]} failed: {r.stderr[-800:]}")


# --- violations ----------------------------------------------------------------------------------------------

def vkey(v):
    """Identity of one reported violation: type, description and its items (order-free)."""
    return (v["type"], v["description"], tuple(sorted((i.get("uuid", ""), i["description"]) for i in v["items"])))


def cap_of(t):
    return CAPS.get(t, CAP)


def item_net(desc):
    m = _NET.search(desc)
    if not m:
        return None
    n = m.group(1)
    return "" if n == "<no net>" else n


class Shapes:
    """Shapely shapes of the dumped board, per uuid and layer, for locations and free track ends."""

    def __init__(self, geom):
        from shapely.geometry import LineString, Point, Polygon
        self.geom = geom
        self.by = {}
        self.kind = {}
        for t in geom["tracks"]:
            if t["type"] == "via":
                s = Point(t["at"]).buffer(t["size"] / 2, 16)
            else:
                s = LineString([t["start"], t["end"]]).buffer(t["width"] / 2, 16)
            self.by[t["uuid"]] = {ly: s for ly in t["layers"]}
            self.kind[t["uuid"]] = t["type"]
        for z in geom["zones"]:
            d = {}
            for ly in z["layers"]:
                polys = z["fill"].get(ly) or z["outline"]
                d[ly] = _multi([Polygon(p[0], p[1:]) for p in polys])
            self.by[z["uuid"]] = d
            self.kind[z["uuid"]] = "zone"
        for p in geom["pads"]:
            d = {ly: _multi([Polygon(r) for r in rings]) for ly, rings in p["poly"].items() if rings}
            if not d:
                d = {"F.Cu": Point(p["at"]).buffer(max(p["drill"]) / 2 or 0.5, 16)}
            self.by[p["uuid"]] = d
            self.kind[p["uuid"]] = "pad"
        for f in geom["footprints"]:
            cy = [Polygon(r) for r in f["courtyard"] if len(r) >= 3]
            self.by[f["uuid"]] = {"F.Cu": _multi(cy) if cy else Point(f["at"])}
            self.kind[f["uuid"]] = "footprint"

    def shape(self, uuid, layers=None):
        from shapely.ops import unary_union
        d = self.by.get(uuid)
        if not d:
            return None
        parts = [s for ly, s in d.items() if layers is None or ly in layers]
        return unary_union(parts or list(d.values()))


def _multi(polys):
    from shapely.geometry import MultiPolygon
    from shapely.ops import unary_union
    polys = [p if p.is_valid else p.buffer(0) for p in polys]
    u = unary_union(polys)
    return u if u.geom_type in ("Polygon", "MultiPolygon") else MultiPolygon([g for g in u.geoms if g.area > 0])


def _layers_of(desc):
    if "F.Cu - B.Cu" in desc or desc.startswith("PTH pad") or desc.startswith("NPTH"):
        return None
    for ly in ("F.Cu", "B.Cu"):
        if f"on {ly}" in desc:
            return {ly}
    return None


def locate(v, shapes, free_end=None):
    """Board location (x, y) of a violation: the midpoint of the closest points of its two items' copper;
    for a dangling track its free end (free_end(uuid) -> point or None); else the first item's position."""
    from shapely.ops import nearest_points
    items = v["items"]
    if v["type"] == "track_dangling" and free_end is not None:
        p = free_end(items[0]["uuid"])
        if p is not None:
            return p
    if len(items) >= 2 and v["type"] not in ("courtyards_overlap", "silk_overlap", "silk_over_copper",
                                             "lib_footprint_mismatch"):
        a = shapes.shape(items[0].get("uuid"), _layers_of(items[0]["description"]))
        b = shapes.shape(items[1].get("uuid"), _layers_of(items[1]["description"]))
        if a is not None and b is not None:
            pa, pb = nearest_points(a, b)
            return ((pa.x + pb.x) / 2, (pa.y + pb.y) / 2)
    p = items[0]["pos"]
    return (p["x"], p["y"])


def free_end_fn(shapes, kept, core=None):
    """-> f(uuid): an end of a track not covered by any other kept copper item or pad on its layer, or None.
    With core = (x0, x1) an uncovered end inside [x0, x1) wins (a track cut at the strip edge also looks free
    at its far end; KiCad reports a dangling track once)."""
    from shapely import STRtree
    from shapely.geometry import Point
    trees = {}
    for ly in ("F.Cu", "B.Cu"):
        us = [u for u in kept if ly in shapes.by.get(u, {})] + \
             [p["uuid"] for p in shapes.geom["pads"] if ly in shapes.by[p["uuid"]]]
        geoms = [shapes.by[u][ly] for u in us]
        trees[ly] = (STRtree(geoms), us, geoms)
    tracks = {t["uuid"]: t for t in shapes.geom["tracks"]}

    def f(uuid):
        t = tracks.get(uuid)
        if t is None or t["type"] == "via":
            return None
        ly = t["layers"][0]
        tree, us, geoms = trees[ly]
        free = []
        for end in (t["start"], t["end"]):
            p = Point(end)
            if not [us[k] for k in tree.query(p) if us[k] != uuid and geoms[k].distance(p) < 1e-4]:
                free.append(tuple(end))
        inside = [e for e in free if core is not None and core[0] <= e[0] < core[1]]
        return (inside or free or [None])[0]
    return f


# --- measure -------------------------------------------------------------------------------------------------

def measure(base):
    base = pathlib.Path(base).resolve()
    T12.mkdir(parents=True, exist_ok=True)
    full_dir, filled_dir = SCRATCH / "full", SCRATCH / "filled"
    log = {"base": str(base.relative_to(ROOT)), "base_sha256": hashlib.sha256(base.read_bytes()).hexdigest()}
    pcb_full = setup_project(full_dir, pcb_src=base)
    full = run_drc(pcb_full, refill=True)
    pcb_filled = setup_project(filled_dir, pcb_text="")
    kicad_py("fill", pcb_full, pcb_filled)
    filled = run_drc(pcb_filled, refill=False)
    geom_path = SCRATCH / "geom_filled.json"
    kicad_py("dump", pcb_filled, geom_path)
    geom = json.loads(geom_path.read_text())
    shapes = Shapes(geom)
    netof = {x["uuid"]: x["net"] for x in geom["tracks"] + geom["zones"] + geom["pads"]}

    def counts(d):
        return dict(sorted(collections.Counter(v["type"] for v in d["violations"]).items()))
    log["full"] = {"types": counts(full), "unconnected": len(full["unconnected_items"])}
    log["filled_no_refill"] = {"types": counts(filled), "unconnected": len(filled["unconnected_items"])}
    kf = collections.Counter(vkey(v) for v in full["violations"])
    kl = collections.Counter(vkey(v) for v in filled["violations"])
    uncapped = {t for t, n in log["full"]["types"].items() if n < cap_of(t)}
    log["filled_equals_full_on_uncapped_types"] = all(
        collections.Counter(k for k in kf.elements() if k[0] == t) == collections.Counter(k for k in kl.elements() if k[0] == t)
        for t in uncapped)

    ftext = pcb_filled.read_text()
    fblocks = top_blocks(ftext)
    strips = []
    for k, (a, b) in enumerate(windows()):
        strips.extend(_measure_strip(ftext, fblocks, geom, shapes, netof, a, b, f"w{k:02d}"))
    log["strips"] = [{kk: vv for kk, vv in s.items() if kk != "accepted"} for s in strips]
    accepted = [v for s in strips for v in s["accepted"]]
    real = collections.Counter(v["type"] for v in accepted)
    log["real_types"] = dict(sorted(real.items()))

    # validation 1: the strip union holds every violation of the (capped) full report, with multiplicity
    got = collections.Counter(v["key"] for v in accepted)
    missing = kf - got
    # once shorting_items hits its cap KiCad reports further overlaps as "clearance ... actual 0.0000 mm"; in the
    # strips (no cap) the same pairs are shorting_items
    shorts = {tuple(sorted(u for u, _ in k[2])) for k in got if k[0] == "shorting_items"}
    as_short = sum(n for k, n in missing.items() if k[0] == "clearance" and "actual 0.0000 mm" in k[1]
                   and tuple(sorted(u for u, _ in k[2])) in shorts)
    log["full_subset_of_strips"] = {"missing": sum(missing.values()),
                                    "missing_by_type": dict(collections.Counter(k[0] for k in missing.elements())),
                                    "missing_found_as_shorting_items": as_short,
                                    "missing_examples": [list(k[:2]) for k in list(missing)[:5]]}
    # validation 2: uncapped types reproduce the full-board counts exactly (by key)
    log["uncapped_reproduced"] = {t: {"full": log["full"]["types"][t], "strips": real.get(t, 0),
                                      "same_keys": collections.Counter(k for k in kf.elements() if k[0] == t)
                                      == collections.Counter(k for k in got.elements() if k[0] == t)}
                                  for t in sorted(uncapped)}
    # validation 3: another partition (windows shifted by WIN / 2) gives the same totals
    alt = []
    for k, (a, b) in enumerate(windows(offset=WIN / 2)):
        alt.extend(_measure_strip(ftext, fblocks, geom, shapes, netof, a, b, f"s{k:02d}"))
    alt_acc = [v for s in alt for v in s["accepted"]]
    log["shifted_partition"] = {"types": dict(sorted(collections.Counter(v["type"] for v in alt_acc).items())),
                                "same_keys": collections.Counter(v["key"] for v in alt_acc) == got}
    log["net_mismatch_in_accepted"] = sum(s["net_mismatch_core"] for s in strips)
    log["net_mismatch_in_all_strip_items"] = sum(s["net_mismatch_all"] for s in strips)
    log["note"] = ("types below their cap in the full run (isolated_copper, via_dangling, silk_*, courtyards_overlap, "
                   "lib_footprint_mismatch) are taken from the full run in classify; isolated_copper differs in the strips "
                   "(+1: a GNDPWR pour island whose connection lies outside the strip margin)")

    for v in accepted:
        v["key"] = [v["key"][0], v["key"][1], [list(x) for x in v["key"][2]]]
    unconnected = []
    for v in full["unconnected_items"]:
        x, y = locate(v, shapes)
        unconnected.append({"type": "unconnected_items", "items": v["items"], "loc": [round(x, 3), round(y, 3)],
                            "description": v["description"]})
    real_json = {"log": log, "violations": accepted, "unconnected": unconnected}
    (T12 / "real.json").write_text(json.dumps(real_json, indent=1))
    print(json.dumps({k: log[k] for k in ("full", "real_types", "full_subset_of_strips", "uncapped_reproduced",
                                          "shifted_partition", "net_mismatch_in_accepted",
                                          "net_mismatch_in_all_strip_items",
                                          "filled_equals_full_on_uncapped_types")}, indent=1))


def _measure_strip(ftext, fblocks, geom, shapes, netof, a, b, tag, depth=0):
    keep = keep_set(geom, a, b)
    pcb = setup_project(SCRATCH / "strips" / f"{tag}_{a:.1f}_{b:.1f}", pcb_text=strip_text(ftext, keep, fblocks))
    d = run_drc(pcb)
    raw = collections.Counter(v["type"] for v in d["violations"])
    capped = sorted(t for t, n in raw.items() if n >= cap_of(t))
    if capped:
        if depth > 4:
            raise SystemExit(f"strip {a}-{b} still capped for {capped}")
        mid = round((a + b) / 2, 3)
        return (_measure_strip(ftext, fblocks, geom, shapes, netof, a, mid, tag + "a", depth + 1)
                + _measure_strip(ftext, fblocks, geom, shapes, netof, mid, b, tag + "b", depth + 1))
    last = b >= BOARD_X[1]
    fe = free_end_fn(shapes, keep, core=(a, b))
    acc, mism_core, mism_all = [], 0, 0
    for v in d["violations"]:
        x, y = locate(v, shapes, fe)
        inside = a <= x < b or (last and x >= b) or (a == BOARD_X[0] and x < a)
        bad = sum(1 for i in v["items"] if i.get("uuid") in netof and item_net(i["description"]) is not None
                  and item_net(i["description"]) != netof[i["uuid"]])
        mism_all += bad
        if inside:
            mism_core += bad
            acc.append({"type": v["type"], "severity": v["severity"], "description": v["description"],
                        "items": v["items"], "loc": [round(x, 3), round(y, 3)], "strip": tag, "key": vkey(v)})
    print(f"{tag} {a:.1f}-{b:.1f}: kept {len(keep)} copper, raw {sum(raw.values())}, accepted {len(acc)}, "
          f"net mismatch core/all {mism_core}/{mism_all}", file=sys.stderr)
    return [{"tag": tag, "x": [a, b], "kept_copper": len(keep), "raw": dict(sorted(raw.items())),
             "accepted": acc, "net_mismatch_core": mism_core, "net_mismatch_all": mism_all}]


# --- classify ------------------------------------------------------------------------------------------------

REPLACED = {f"RV{i}" for i in range(9, 26)} | {"S2", "S3", "SW4", "SW5", "S6", "S7"}       # R33: other pinout
MOVED = {"D37"}                                                                          # Amendment 1, item 2
CONNECTORS = {"J1", "J2", "J4", "J5", "J6", "J11"}                                       # Task 5h: J7 / J8 / J20 gone
UNANCHORED = [(251.6, 300.6), (447.8, 546.0)]                                            # CLAUDE.md, R27
PILOT = (200.0, 300.0, 150.0, 222.0)                                                     # Task 12b window
CLEARANCE = 0.4
PRECEDENCE = ("non_copper", "jumper_via", "part_pinout", "connector_shift", "net_propagation", "netless_multinet",
              "pad_larger", "original_geometry", "unanchored_strip", "transfer_geometry")
LABEL = {
    "part_pinout": "деталь с другой раскладкой (RV, S, SW; D37)",
    "pad_larger": "площадка оставленной детали больше (иначе) оригинальной",
    "netless_multinet": "кусок меди без цепи или с несколькими цепями",
    "jumper_via": "перемычка или переходное",
    "connector_shift": "сдвинутый разъём (J*, H*)",
    "unanchored_strip": "непривязанная полоса рисунка",
    "non_copper": "не медь (маска, шелкография, контуры деталей)",
    "net_propagation": "перенос цепей KiCad при загрузке",
    "original_geometry": "геометрия оригинала (зазор на рисунке < 0.4 мм)",
    "transfer_geometry": "геометрия переноса (на рисунке зазор >= 0.4 мм)",
}
NON_COPPER_TYPES = ("silk_overlap", "silk_over_copper", "courtyards_overlap", "lib_footprint_mismatch")
PAIR_TYPES = ("clearance", "shorting_items", "hole_clearance", "solder_mask_bridge")
_NETF = re.compile(r'\(net "((?:[^"\\]|\\.)*)"\)')
_ACT = re.compile(r"actual ([\d.]+) mm")


def in_unanchored(x):
    return any(a <= x <= b for a, b in UNANCHORED)


def in_pilot(p):
    return PILOT[0] <= p[0] < PILOT[1] and PILOT[2] <= p[1] < PILOT[3]


def pad_category(ref):
    if ref in REPLACED or ref in MOVED:
        return "replaced"
    if ref in CONNECTORS:
        return "connector"
    if re.fullmatch(r"H\d+", ref):
        return "mount"
    return "kept"


class Drawing:
    """The drawing's copper / silk masks (Task 6b) in board mm through the affine registration (Task 7)."""

    def __init__(self):
        import numpy as np
        from rc.register import Warp
        m = np.load(WORK / "masks" / "masks.npz")
        self.cu, self.silk = m["copper"], m["silk"]
        M = Warp.load(WORK / "registration.json").affine           # [px py 1] @ M = [x y]
        self.A, self.t = M[:2], M[2]
        self.Ainv = np.linalg.inv(self.A)
        self.s = math.sqrt(abs(np.linalg.det(self.A)))              # mm per px
        self.H, self.W = self.cu.shape

    def to_px(self, p):
        import numpy as np
        return (np.asarray(p, float) - self.t) @ self.Ainv

    def _crop(self, c, half_mm):
        import numpy as np
        from scipy import ndimage
        h = int(math.ceil(half_mm / self.s))
        x0, y0 = int(round(c[0])) - h, int(round(c[1])) - h
        if x0 < 0 or y0 < 0 or x0 + 2 * h + 1 > self.W or y0 + 2 * h + 1 > self.H:
            return None
        sub = self.cu[y0:y0 + 2 * h + 1, x0:x0 + 2 * h + 1]
        lab, _ = ndimage.label(sub, structure=np.ones((3, 3), bool))
        return x0, y0, sub, lab

    def gap(self, pa, pb, half_mm=2.0, snap_mm=0.35):
        """Drawing copper between two board points: {"kind": joined | gap | silk | nocopper | outside,
        "gap_mm"}: joined = one copper piece; silk = the gap is a silk line over copper (a cut, not a gap).
        snap_mm: how far from each point the nearest drawing copper may lie (one value or one per point; a pad
        centre needs ~1 mm because the drilled hole is white on the drawing)."""
        snaps = tuple(snap_mm) if isinstance(snap_mm, (tuple, list)) else (snap_mm, snap_mm)
        import numpy as np
        from scipy import ndimage
        a, b = self.to_px(pa), self.to_px(pb)
        cr = self._crop((a + b) / 2, half_mm + math.dist(pa, pb) / 2)
        if cr is None:
            return {"kind": "outside"}
        x0, y0, sub, lab = cr
        dist, idx = ndimage.distance_transform_edt(~sub, return_indices=True)
        comps = []
        for p, snap in zip((a, b), snaps):
            ix, iy = int(round(p[0])) - x0, int(round(p[1])) - y0
            if not (0 <= iy < sub.shape[0] and 0 <= ix < sub.shape[1]) or dist[iy, ix] * self.s > snap:
                comps.append(None)
                continue
            comps.append(int(lab[idx[0][iy, ix], idx[1][iy, ix]]))
        if None in comps:
            return {"kind": "nocopper", "missing": [k for k, c in zip("ab", comps) if c is None]}
        if comps[0] == comps[1]:
            return {"kind": "joined", "gap_mm": 0.0}
        ma, mb = lab == comps[0], lab == comps[1]
        da, ia = ndimage.distance_transform_edt(~ma, return_indices=True)
        dm = np.where(mb, da, np.inf)
        by, bx = np.unravel_index(int(np.argmin(dm)), dm.shape)
        ay, ax = ia[0][by, bx], ia[1][by, bx]
        g = max(0.0, (float(dm[by, bx]) - 1.0) * self.s)
        n = max(2, int(math.ceil(math.hypot(bx - ax, by - ay))) * 2)
        line = [(int(round(ay + (by - ay) * k / n)), int(round(ax + (bx - ax) * k / n))) for k in range(1, n)]
        line = [q for q in line if not sub[q]]
        silk = self.silk[y0:y0 + sub.shape[0], x0:x0 + sub.shape[1]]
        frac = sum(1 for q in line if silk[q]) / len(line) if line else 0.0
        return {"kind": "silk" if frac >= 0.5 and g <= 0.45 else "gap", "gap_mm": round(g, 3),
                "silk_frac": round(frac, 2)}

    def land_extent(self, centre, toward, max_mm=3.0):
        """Distance from a pad centre to the edge of its drawing land along the direction to `toward`."""
        import numpy as np
        from scipy import ndimage
        c = self.to_px(centre)
        cr = self._crop(c, max_mm + 0.5)
        if cr is None:
            return None
        x0, y0, sub, lab = cr
        dist, idx = ndimage.distance_transform_edt(~sub, return_indices=True)
        ix, iy = int(round(c[0])) - x0, int(round(c[1])) - y0
        if dist[iy, ix] * self.s > 1.0:
            return None
        comp = lab[idx[0][iy, ix], idx[1][iy, ix]]
        u = self.to_px(toward) - c
        if np.linalg.norm(u) == 0:
            return None
        u = u / np.linalg.norm(u)
        last = None
        for k in range(int(max_mm / self.s * 4)):
            q = c + u * (k / 4)
            jx, jy = int(round(q[0])) - x0, int(round(q[1])) - y0
            if not (0 <= jy < sub.shape[0] and 0 <= jx < sub.shape[1]):
                break
            if lab[jy, jx] == comp:
                last = k / 4
            elif last is not None and k / 4 - last > 0.6 / self.s:
                break
        return None if last is None else last * self.s


class Board:
    """Items of the frozen base as DRC sees them (loaded nets, fills) plus where their copper came from."""

    def __init__(self, base_text, geom, copper, nets):
        self.geom, self.shapes = geom, Shapes(geom)
        self.fnet = {}
        for b in top_blocks(base_text):
            if b.kind in COPPER_KINDS:
                m = _NETF.search(base_text, b.start, b.end)
                self.fnet[b.uuid] = m.group(1) if m else ""
        ukind = {u["id"]: u["kind"] for u in nets["unions"]}

        def k(p):
            return (round(p[0], 4), round(p[1], 4))
        seg, via, zone = {}, {}, {}
        for t in copper["tracks"]:
            for a, b in zip(t["pts"], t["pts"][1:]):
                seg[frozenset((k(a), k(b)))] = t["union"]
        for j in copper["jumpers"]:
            seg[frozenset((k(j["a"]), k(j["b"])))] = j["union"]
        for v in copper["vias"]:
            via[k(v["at"])] = v["union"]
        for z in copper["zones"]:
            zone[k(z["polygon"][0])] = z["union"]
        self.info = {}
        for t in geom["tracks"]:
            if t["type"] == "via":
                un, cls = via.get(k(t["at"])), "via"
            else:
                un = seg.get(frozenset((k(t["start"]), k(t["end"]))))
                cls = "jumper" if t["layers"] == ["F.Cu"] else "track"
            self.info[t["uuid"]] = {"cls": cls, "net": t["net"], "fnet": self.fnet.get(t["uuid"], ""),
                                    "union": un, "ukind": ukind.get(un)}
        for z in geom["zones"]:
            un = zone.get(k(z["outline"][0][0][0]))
            self.info[z["uuid"]] = {"cls": "zone", "net": z["net"], "fnet": self.fnet.get(z["uuid"], ""),
                                    "union": un, "ukind": ukind.get(un)}
        for p in geom["pads"]:
            self.info[p["uuid"]] = {"cls": "pad", "net": p["net"], "fnet": p["net"], "ref": p["ref"], "num": p["num"],
                                    "pcat": pad_category(p["ref"]), "at": p["at"]}
        for f in geom["footprints"]:
            self.info[f["uuid"]] = {"cls": "footprint", "ref": f["ref"], "net": None, "fnet": None}
        self.unmatched = sum(1 for i in self.info.values() if i["cls"] in ("track", "jumper", "via", "zone")
                             and i["union"] is None)
        self.pads = {p["uuid"]: p for p in geom["pads"]}
        from shapely import STRtree
        cop = [u for u, i in self.info.items() if i["cls"] in ("track", "jumper", "via", "zone")]
        self.cop_uuids = cop
        self.cop_tree = STRtree([self.shapes.shape(u) for u in cop])
        self.pad_list = list(geom["pads"])
        from shapely.geometry import Point
        self.pad_tree = STRtree([Point(p["at"]) for p in self.pad_list])

    def near_copper(self, pt, r, pred):
        from shapely.geometry import Point
        p = Point(pt)
        out = []
        for k in self.cop_tree.query(p.buffer(r)):
            u = self.cop_uuids[k]
            if pred(self.info[u]) and self.shapes.shape(u).distance(p) <= r:
                out.append(u)
        return out

    def near_pads(self, pt, r):
        from shapely.geometry import Point
        p = Point(pt)
        return [self.pad_list[k] for k in self.pad_tree.query(p.buffer(r))
                if math.dist(self.pad_list[k]["at"], pt) <= r]


def _local_points(sa, sb, m, r=1.0):
    """A point of each item near m that lies outside the other item (overlaps: the two sides of the overlap)."""
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    disk = Point(m).buffer(r)
    out = []
    for s, o in ((sa, sb), (sb, sa)):
        loc = s.intersection(disk)
        rest = loc.difference(o.buffer(0.05)) if not loc.is_empty else loc
        g = rest if not rest.is_empty else loc
        if g.is_empty:
            g = s
        out.append(nearest_points(g, Point(m))[0].coords[0])
    return out


def drawing_backed(i):
    """True for an item the drawing shows: transferred copper (a copper.json union) or a kept part's pad.
    New parts' pads, connector pads, jumpers and vias have no counterpart there."""
    return (i["cls"] in ("track", "zone") and i.get("union") is not None) or \
        (i["cls"] == "pad" and i.get("pcat") == "kept")


def pad_vs_land(board, drawing, u, i, other, m):
    """(pad extent, land extent) in mm from a kept pad's centre toward the other item, or None."""
    from shapely.geometry import LineString, Point
    from shapely.ops import nearest_points
    ctr = Point(i["at"])
    tp = tuple(m) if other.contains(ctr) else nearest_points(other, ctr)[0].coords[0]
    land = drawing.land_extent(i["at"], tp)
    dx, dy = tp[0] - ctr.x, tp[1] - ctr.y
    n = math.hypot(dx, dy)
    if land is None or n == 0:
        return None
    ray = LineString([i["at"], (ctr.x + dx / n * 5, ctr.y + dy / n * 5)])
    ext = max((math.dist(i["at"], q) for q in _coords(board.shapes.shape(u).intersection(ray))), default=0.0)
    return ext, land


def geometry_cause(g, kept_pads, x, netless):
    """Cause from what the drawing shows between two drawing-backed items.
    g = Drawing.gap(); kept_pads = [(pad extent, land extent)] of the kept pads involved; x = location."""
    if g["kind"] in ("joined", "silk"):
        return "netless_multinet"            # one copper piece on the drawing, two nets (or none) on the board
    if g["kind"] == "gap" and g["gap_mm"] < CLEARANCE:
        return "original_geometry"
    if any(ext > land + 0.1 for ext, land in kept_pads):
        return "pad_larger"
    if in_unanchored(x):
        return "unanchored_strip"
    if g["kind"] in ("nocopper", "outside") and netless:
        return "netless_multinet"
    return "transfer_geometry"


def classify_pair(v, board, drawing):
    """Primary cause and evidence of a two-item copper violation (clearance, short, hole, mask bridge).
    The drawing is asked only when both items are drawing-backed; a new pad, connector pad, jumper or via
    already names the cause."""
    us = [i.get("uuid") for i in v["items"][:2]]
    inf = [board.info.get(u, {"cls": "other", "net": None, "fnet": None}) for u in us]
    flags, ev = [], {"items": [_brief(i) for i in inf]}
    if any(i["cls"] in ("jumper", "via") for i in inf):
        flags.append("jumper_via")
    cats = {i.get("pcat") for i in inf if i["cls"] == "pad"}
    if "replaced" in cats:
        flags.append("part_pinout")
    if cats & {"connector", "mount"}:
        flags.append("connector_shift")
    (fa, fb), (la, lb) = [i["fnet"] for i in inf], [i["net"] for i in inf]
    same_union = inf[0].get("union") is not None and inf[0].get("union") == inf[1].get("union")
    if la != lb and (fa == fb or same_union) and None not in (fa, fb):
        flags.append("net_propagation")
    am = _ACT.search(v["description"])
    ev["board_gap"] = float(am.group(1)) if am else 0.0
    if all(drawing_backed(i) for i in inf):
        sa, sb = board.shapes.shape(us[0]), board.shapes.shape(us[1])
        m = v["loc"]
        pa, pb = _local_points(sa, sb, m)
        pts = [tuple(i["at"]) if i["cls"] == "pad" else p for p, i in zip((pa, pb), inf)]
        snaps = [1.0 if i["cls"] == "pad" else 0.35 for i in inf]
        g = drawing.gap(pts[0], pts[1], snap_mm=snaps)
        ev["drawing"] = g
        kept = []
        for u, i, other in ((us[0], inf[0], sb), (us[1], inf[1], sa)):
            if i["cls"] == "pad":
                r = pad_vs_land(board, drawing, u, i, other, m)
                if r is not None:
                    kept.append(r)
                    ev.setdefault("pad_vs_land", []).append({"ref": f"{i['ref']}.{i['num']}", "pad_mm": round(r[0], 3),
                                                             "land_mm": round(r[1], 3)})
        flags.append(geometry_cause(g, kept, m[0], any(i.get("ukind") not in (None, "assigned") for i in inf)))
    else:
        ev["drawing"] = {"kind": "not_applicable"}
    if not flags:
        flags.append("transfer_geometry")
    return _primary(flags), flags, ev


def _coords(g):
    if g.is_empty:
        return []
    if hasattr(g, "geoms"):
        return [c for x in g.geoms for c in x.coords]
    return list(g.coords)


def _brief(i):
    keys = ("cls", "net", "fnet", "ukind", "union", "ref", "num", "pcat")
    return {k: i[k] for k in keys if k in i and i[k] is not None}


def _primary(flags):
    return next(c for c in PRECEDENCE if c in flags)


class PinIndex:
    """Original pin positions of the replaced parts (pots.json, nets.json connection points), the original
    connector contacts (holes-curated.json) and the jumper ends (copper.json)."""

    def __init__(self, nets, copper):
        pots = json.loads((WORK / "nets" / "pots.json").read_text())
        self.pins = [(p["ref"], (p["x"], p["y"])) for p in pots]
        self.pins += [(c["ref"], (c["x"], c["y"])) for u in nets["unions"] for c in u["connection_points"]
                      if c["ref"] in REPLACED]
        cur = json.loads((ROOT / "holes-curated.json").read_text())
        self.contacts = [(k, tuple(v)) for k, v in cur["contacts"].items()]
        self.jends = [tuple(v["at"]) for v in copper["vias"]] + [tuple(p) for j in copper["jumpers"]
                                                                  for p in (j["a"], j["b"])]

    @staticmethod
    def _near(lst, p, r):
        return [x for x in lst if math.dist(x[1] if isinstance(x[0], str) else x, p) <= r]

    def near_pin(self, p, r=1.5):
        return self._near(self.pins, p, r)

    def near_contact(self, p, r=1.5):
        return self._near(self.contacts, p, r)

    def near_jend(self, p, r=1.0):
        return self._near(self.jends, p, r)


def classify_single(v, board, pins):
    u = v["items"][0].get("uuid")
    i = board.info.get(u, {"cls": "other"})
    ev = {"items": [_brief(i)]}
    t, m = v["type"], v["loc"]
    if t in NON_COPPER_TYPES:
        return "non_copper", ["non_copper"], ev
    if t == "via_dangling" or i["cls"] in ("jumper", "via"):
        return "jumper_via", ["jumper_via"], ev
    if t == "isolated_copper":
        if i.get("ukind") != "assigned":
            return "netless_multinet", ["netless_multinet"], ev
        z = board.shapes.shape(u)
        cats = {pad_category(p["ref"]) for p in board.geom["pads"] if p["net"] != i["net"]
                and z.distance(board.shapes.shape(p["uuid"])) < 1.0}
        f = ["part_pinout"] if "replaced" in cats else ["connector_shift"] if cats & {"connector", "mount"} else \
            ["transfer_geometry"]
        return f[0], f, ev
    # track_dangling: what is at the free end
    flags = []
    near = [p for p in board.near_pads(m, 1.5)]
    ev["near_pads"] = [f"{p['ref']}.{p['num']}" for p in near]
    if pins.near_pin(m) or any(pad_category(p["ref"]) == "replaced" for p in near):
        flags.append("part_pinout")
    if pins.near_contact(m) or any(pad_category(p["ref"]) in ("connector", "mount") for p in near):
        flags.append("connector_shift")
    if pins.near_jend(m):
        flags.append("jumper_via")
    # (no net_propagation flag here: KiCad's dangling test ignores nets, so re-netting cannot make an end dangle)
    if i.get("ukind") not in (None, "assigned") or board.near_copper(
            m, 0.6, lambda j: j.get("ukind") not in (None, "assigned") and j.get("union") != i.get("union")):
        flags.append("netless_multinet")
    if any(pad_category(p["ref"]) == "kept" and math.dist(p["at"], m) <= 1.2 for p in near):
        flags.append("pad_larger")
    if not flags:
        flags.append("unanchored_strip" if in_unanchored(m[0]) else "transfer_geometry")
    return _primary(flags), flags, ev


def classify_unconnected(v, board, pins):
    from shapely.geometry import LineString
    from shapely.ops import nearest_points
    us = [i.get("uuid") for i in v["items"][:2]]
    inf = [board.info.get(u, {"cls": "other"}) for u in us]
    flags, ev = [], {"items": [_brief(i) for i in inf]}
    if any(i["cls"] in ("jumper", "via") for i in inf):
        flags.append("jumper_via")
    cats = {i.get("pcat") for i in inf if i["cls"] == "pad"}
    if "replaced" in cats:
        flags.append("part_pinout")
    if cats & {"connector", "mount"}:
        flags.append("connector_shift")
    if any(i["cls"] != "pad" and i.get("fnet") != i.get("net") for i in inf):
        flags.append("net_propagation")
    # a zone split into islands: the ratsnest runs between the pad / track and an island it does not touch
    parts = []
    for u in us:
        sh = board.shapes.shape(u)
        parts.append(list(sh.geoms) if board.info.get(u, {}).get("cls") == "zone" and hasattr(sh, "geoms") else [sh])
    pairs = [(ga.distance(gb), ga, gb) for ga in parts[0] for gb in parts[1]]
    apart = [p for p in pairs if p[0] > 0]
    _, sa, sb = min(apart or pairs, key=lambda p: p[0])
    pa, pb = nearest_points(sa, sb)
    v["loc"] = [round((pa.x + pb.x) / 2, 3), round((pa.y + pb.y) / 2, 3)]
    ev["ratsnest_mm"] = round(pa.distance(pb), 3)
    line = LineString([pa, pb]) if pa.distance(pb) > 0 else pa
    mid = ((pa.x + pb.x) / 2, (pa.y + pb.y) / 2)
    netless = board.near_copper(mid, max(0.6, pa.distance(pb) / 2),
                                lambda j: j.get("ukind") not in (None, "assigned"))
    netless = [u for u in netless if board.shapes.shape(u).distance(line) <= 0.6]
    if netless:
        flags.append("netless_multinet")
        ev["netless_between"] = len(netless)
    if any(i["cls"] == "pad" and i.get("pcat") == "kept" for i in inf) and pa.distance(pb) <= 0.6:
        flags.append("pad_larger")
    if pins.near_pin(mid, 2.0):
        flags.append("part_pinout")
    if not flags:
        flags.append("unanchored_strip" if in_unanchored(mid[0]) else "transfer_geometry")
    return _primary(flags), flags, ev


SITE_LINK_MM = 1.0
SITE_CAP_MM = 5.0


def sites(records, link_items, link_mm=SITE_LINK_MM, cap_mm=SITE_CAP_MM):
    """Fix sites = candidate adaptations.  Two records may share a site when their locations lie within link_mm
    or they share an item of link_items (tracks, jumpers, vias -- never pads or zones, which reach across many
    unrelated spots); links are taken shortest first and a link is skipped when the merged site would be wider
    or taller than cap_mm.  -> list of lists of record indices (deterministic)."""
    from shapely import STRtree
    from shapely.geometry import Point
    n = len(records)
    if not n:
        return []
    pts = [Point(r["loc"]) for r in records]
    cand = set()
    tree = STRtree(pts)
    for k, p in enumerate(pts):
        for j in tree.query(p.buffer(link_mm)):
            j = int(j)
            if j > k and pts[j].distance(p) <= link_mm:
                cand.add((k, j))
    owners = collections.defaultdict(list)
    for k, r in enumerate(records):
        for u in r["uuids"]:
            if u in link_items:
                owners[u].append(k)
    for ks in owners.values():
        for a in range(len(ks)):
            for b in range(a + 1, len(ks)):
                if ks[a] != ks[b]:
                    cand.add((min(ks[a], ks[b]), max(ks[a], ks[b])))
    parent = list(range(n))
    box = [(p.x, p.y, p.x, p.y) for p in pts]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for d, a, b in sorted((pts[a].distance(pts[b]), a, b) for a, b in cand):
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        x0, y0 = min(box[ra][0], box[rb][0]), min(box[ra][1], box[rb][1])
        x1, y1 = max(box[ra][2], box[rb][2]), max(box[ra][3], box[rb][3])
        if x1 - x0 > cap_mm or y1 - y0 > cap_mm:
            continue
        parent[rb] = ra
        box[ra] = (x0, y0, x1, y1)
    groups = collections.defaultdict(list)
    for k in range(n):
        groups[find(k)].append(k)
    return sorted(groups.values())


def site_stats(records, groups):
    """Size distribution of the sites: records per site and extent (larger bbox side, mm)."""
    sizes = [len(g) for g in groups]
    ext = []
    for g in groups:
        xs = [records[k]["loc"][0] for k in g]
        ys = [records[k]["loc"][1] for k in g]
        ext.append(max(max(xs) - min(xs), max(ys) - min(ys)))
    bins = ((1, 1), (2, 2), (3, 5), (6, 10), (11, 20), (21, 10 ** 9))
    rec = {f"{a}" if a == b else (f"{a}-{b}" if b < 10 ** 9 else f">={a}"): sum(1 for s in sizes if a <= s <= b)
           for a, b in bins}
    eb = ((0, 0.5), (0.5, 1), (1, 2), (2, 3), (3, 5.0001))
    exts = {f"{a}-{b:g}": sum(1 for e in ext if a <= e < b) for a, b in eb}
    top = sorted(range(len(groups)), key=lambda k: -sizes[k])[:5]
    nrec = sum(sizes)
    return {"sites": len(groups), "records": nrec, "records_per_site": rec, "extent_mm": exts,
            "largest": [{"records": sizes[k], "extent_mm": round(ext[k], 2),
                         "at": [round(records[groups[k][0]]["loc"][0], 2), round(records[groups[k][0]]["loc"][1], 2)]}
                        for k in top],
            "share_of_records_in_10_largest": round(sum(sorted(sizes)[-10:]) / max(1, nrec), 3)}


# --- fix round 1: re-net list, worklist (data for the Task 12b rules) ----------------------------------------

CONTACT_ROWS = {"P1": ("J1", 1, 12, 1), "P42": ("J11", 42, 48, 1),
                "P57": ("J2", 57, 61, 1), "P62": ("J4", 62, 69, 1), "P74": ("J5", 74, 82, 1),
                "P83": ("J6", 83, 92, 1)}       # = tools/assign_nets.CONTACT_NET (test_drc_triage checks the copy)
PTA = [f"RV{i}" for i in list(range(10, 22)) + [24]]                                     # 13 PTA3043 (Task 5d)


def renet_list(cop, board, replaced, drawing=None):
    """Every NON-assigned union (floating, multi_net, contact_unconnected) that any copper record touches, with the
    nets it could carry and where each comes from:
      * the replaced-part gate (work/replaced_nets.json): a pin-level terminal whose land this union covers ->
        the pin's schematic net (R49: the schematic decides at replaced parts);
      * the drawing: a two-item record whose drawing shows ONE copper piece (joined / silk cut) between this union
        and an item with a net -> that net; for a union with no candidate yet, each free track end is tested
        against assigned copper within 1 mm the same way.
    decision: one candidate net -> "renet"; two nets whose evidence lies > 1 mm apart -> "two_nets" (neck cut
    between them, multi_net rule); two nets from the same spot -> "ambiguous" (look at the crop before acting);
    none -> "no_source" (stays net-less; 12b deletes it if it dead-ends after the local re-routes)."""
    cand = collections.defaultdict(lambda: collections.defaultdict(list))
    touched = collections.defaultdict(collections.Counter)
    pilot = set()
    for r in cop:
        for u in r["uuids"]:
            i = board.info.get(u, {})
            if i.get("union") is not None and i.get("ukind") not in (None, "assigned"):
                touched[i["union"]][r["cause"]] += 1
                if r.get("pilot"):
                    pilot.add(i["union"])
        d = r["evidence"].get("drawing", {})
        if d.get("kind") in ("joined", "silk") and len(r["uuids"]) >= 2:
            a, b = (board.info.get(u, {}) for u in r["uuids"][:2])
            for x, y in ((a, b), (b, a)):
                if x.get("ukind") not in (None, "assigned") and x.get("union") is not None and y.get("net") \
                        and (y.get("ukind") == "assigned" or y.get("cls") == "pad"):
                    cand[x["union"]][y["net"]].append(f"drawing {d['kind']} at ({r['loc'][0]:.2f}, {r['loc'][1]:.2f})")
    for t in replaced.get("terminals", []):
        if t.get("level") == "pin" and t.get("schematic_net") and not t["schematic_net"].startswith("unconnected-"):
            for h in t.get("hits", []):
                if h.get("kind") != "assigned" and h.get("union") is not None:
                    cand[h["union"]][t["schematic_net"]].append(f"gate {t['key']}")
    if drawing is not None:                      # free ends of the union against assigned copper nearby
        seg = {t["uuid"]: t for t in board.geom["tracks"]}
        members = collections.defaultdict(list)
        for u, i in board.info.items():
            if i.get("union") in touched and i["cls"] == "track":
                members[i["union"]].append(u)
        for un, us in members.items():
            if cand[un]:
                continue
            own = set(us)
            for u in us:
                for end in (seg[u]["start"], seg[u]["end"]):
                    if [x for x in board.near_copper(end, 0.05, lambda j: True) if x not in own and x != u]:
                        continue                                  # not a free end
                    for x in board.near_copper(end, 1.0, lambda j: j.get("ukind") == "assigned" and j.get("net")):
                        from shapely.geometry import Point
                        from shapely.ops import nearest_points
                        q = nearest_points(board.shapes.shape(x), Point(end))[0].coords[0]
                        g = drawing.gap(end, q)
                        if g["kind"] in ("joined", "silk"):
                            cand[un][board.info[x]["net"]].append(
                                f"drawing {g['kind']} free end ({end[0]:.2f}, {end[1]:.2f})")
    kind = {}
    for i in board.info.values():
        if i.get("union") is not None:
            kind[i["union"]] = i.get("ukind")
    out = []
    for u in sorted(touched):
        nets = {n: sorted(set(v))[:4] for n, v in cand[u].items()}
        where = {n: {tuple(round(float(c), 1) for c in re.findall(r"\((-?[\d.]+), (-?[\d.]+)\)", e)[0])
                     for e in v if "(" in e} for n, v in cand[u].items()}
        apart = len(nets) > 1 and all(min(math.dist(a, b) for a in where[n1] for b in where[n2]) > 1.0
                                      for n1 in where for n2 in where if n1 < n2 and where[n1] and where[n2])
        dec = "renet" if len(nets) == 1 else ("two_nets" if apart else "ambiguous") if nets else "no_source"
        out.append({"union": u, "kind": kind.get(u), "records": sum(touched[u].values()), "pilot": u in pilot,
                    "causes": dict(touched[u]), "candidates": nets, "decision": dec,
                    "net": next(iter(nets)) if dec == "renet" else None})
    return out


def _segment_graph(board, uuids):
    """Adjacency of the given copper items (two items touch -> edge)."""
    from shapely import STRtree
    us = list(uuids)
    geoms = [board.shapes.shape(u) for u in us]
    tree = STRtree(geoms)
    adj = collections.defaultdict(set)
    for k, g in enumerate(geoms):
        for j in tree.query(g):
            j = int(j)
            if j != k and geoms[j].distance(g) < 1e-4:
                adj[us[k]].add(us[j])
    return adj


def neck(board, union, a_pt, b_pt):
    """Narrowest track on the shortest path, through one union's copper, between the item nearest a_pt and the
    item nearest b_pt (the multi_net cut rule).  -> dict or None."""
    import heapq
    from shapely.geometry import Point
    items = [u for u, i in board.info.items() if i.get("union") == union and i["cls"] in ("track", "zone", "jumper")]
    if not items:
        return None
    adj = _segment_graph(board, items)
    src = min(items, key=lambda u: board.shapes.shape(u).distance(Point(a_pt)))
    dst = min(items, key=lambda u: board.shapes.shape(u).distance(Point(b_pt)))
    seg = {t["uuid"]: t for t in board.geom["tracks"]}

    def length(u):
        t = seg.get(u)
        return math.dist(t["start"], t["end"]) if t else 1.0
    dist, prev, pq = {src: 0.0}, {}, [(0.0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist.get(u, 1e18):
            continue
        for v in adj[u]:
            nd = d + length(v)
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, u
                heapq.heappush(pq, (nd, v))
    if dst not in dist:
        return {"connected": False}
    path, u = [dst], dst
    while u != src:
        u = prev[u]
        path.append(u)
    tracks = [u for u in path if u in seg]
    if not tracks:
        return {"connected": True, "path_items": len(path), "neck": None}
    w = min(seg[u]["width"] for u in tracks)
    cands = [u for u in tracks if seg[u]["width"] == w and length(u) >= CLEARANCE + w + 0.05]
    pick = max(cands or [u for u in tracks if seg[u]["width"] == w], key=length)
    t = seg[pick]
    mid = [(t["start"][0] + t["end"][0]) / 2, (t["start"][1] + t["end"][1]) / 2]
    return {"connected": True, "path_items": len(path), "path_length_mm": round(dist[dst], 2),
            "neck": {"uuid": pick, "width": w, "length": round(length(pick), 3), "start": t["start"], "end": t["end"],
                     "mid": [round(mid[0], 3), round(mid[1], 3)], "gap_needed_mm": round(CLEARANCE + w, 2)}}


def worklist(board, recs, replaced, copper):
    """Concrete data behind the Task 12 worklist rules (coordinates in board mm, uuids of the frozen base)."""
    pads = {(p["ref"], p["num"]): p for p in board.geom["pads"]}
    term = {t["key"]: t for t in replaced.get("terminals", [])}
    fps = {f["ref"]: f for f in board.geom["footprints"]}
    seg = {t["uuid"]: t for t in board.geom["tracks"]}
    out = {}

    # PTA pin-1 / wiper crossing (task-5d-report 3a): old holes -> new pads, frame, foreign copper on the new pads
    pta = {}
    for ref in PTA:
        cy = fps[ref]["courtyard"][0]
        xs, ys = [p[0] for p in cy], [p[1] for p in cy]
        e = {"frame": [round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)]}
        for pin, key in (("1", f"{ref}.1"), ("2", f"{ref}.2"), ("3", f"{ref}.3")):
            t, p = term.get(key), pads.get((ref, pin))
            e[f"pin{pin}"] = {"old_hole": t["xy_board"] if t else None, "new_pad": p["at"] if p else None,
                              "net": p["net"] if p else None, "copper_at_old_hole": (t or {}).get("copper_nets"),
                              "gate": (t or {}).get("status")}
        foreign = collections.Counter()
        for pin in ("1", "2"):
            p = pads.get((ref, pin))
            if not p:
                continue
            ko = board.shapes.shape(p["uuid"]).buffer(CLEARANCE)
            for u in board.near_copper(p["at"], 3.5, lambda i: i["cls"] in ("track", "zone")):
                i = board.info[u]
                if i["net"] != p["net"] and board.shapes.shape(u).intersects(ko):
                    foreign[i["net"] or "<no net>"] += 1
        e["foreign_nets_on_pads_1_2"] = dict(foreign)
        pta[ref] = e
    out["pta_crossing"] = pta

    # S2/S3 (task-9c-report fix round 2): every function pin <= 2.9 mm from its original hole, no crossings
    s23 = []
    for ref in ("S2", "S3"):
        for num in [str(k) for k in range(1, 11)]:
            t, p = term.get(f"{ref}.{num}"), pads.get((ref, num))
            if t and p:
                s23.append({"pin": f"{ref}.{num}", "net": p["net"], "old_hole": t["xy_board"], "new_pad": p["at"],
                            "link_mm": round(math.dist(t["xy_board"], p["at"]), 2), "gate": t["status"],
                            "copper_at_old_hole": t["copper_nets"]})
    out["s2_s3"] = s23

    # tracks through RV12 pads 1/2 (task-9c-report: joints #157 R175.1 -> P48 and #162 TUNE)
    rv12 = []
    for num in ("1", "2"):
        p = pads[("RV12", num)]
        ps = board.shapes.shape(p["uuid"])
        for u in board.near_copper(p["at"], 2.0, lambda i: i["cls"] == "track"):
            i = board.info[u]
            if i["net"] != p["net"] and board.shapes.shape(u).distance(ps) < CLEARANCE:
                t = seg[u]
                rv12.append({"pad": f"RV12.{num}", "pad_net": p["net"], "uuid": u, "net": i["net"], "union": i["union"],
                             "start": t["start"], "end": t["end"], "width": t["width"],
                             "gap_mm": round(board.shapes.shape(u).distance(ps), 3)})
    out["rv12_pad_crossings"] = rv12

    # R51: RV15.1 (copper GND through jumper 12, sheet +5V) and RV18.1 (copper +5V pour, sheet GND)
    r51 = {}
    for key in ("RV15.1", "RV18.1"):
        t = term.get(key)
        ref, num = key.split(".")
        p = pads.get((ref, num))
        near = board.near_copper(t["xy_board"], 0.8, lambda i: i["cls"] in ("track", "zone", "via", "jumper"))
        r51[key] = {"old_hole": t["xy_board"], "copper_nets": t["copper_nets"], "new_pad": p["at"], "pad_net": p["net"],
                    "copper_at_hole": sorted({(board.info[u]["cls"], board.info[u]["net"], board.info[u]["union"])
                                              for u in near})}
    j = next(j for j in copper["jumpers"] if j["id"] == 12)
    ends = (j["end_a"]["at"], j["end_b"]["at"])
    j12 = [u for u, i in board.info.items() if i["cls"] in ("jumper", "via") and any(
        math.dist(xy, e) < 0.05 for e in ends
        for xy in ([seg[u]["at"]] if seg[u]["type"] == "via" else [seg[u]["start"], seg[u]["end"]]))]
    r51["RV15.1"]["jumper12_items"] = j12
    out["r51"] = r51

    # L1: Net-(Q41-B) beside the GND pour and lanes (Task 9c fix 1)
    l1 = [r for r in recs if r["kind"] == "violation" and any(
        board.info.get(u, {}).get("net") == "Net-(Q41-B)" and board.info.get(u, {}).get("cls") != "pad"
        for u in r["uuids"])]
    gaps = sorted(r["evidence"].get("board_gap", 0.0) for r in l1 if r["type"] == "clearance")
    worst = min((r for r in l1 if r["type"] == "clearance"), key=lambda r: r["evidence"].get("board_gap", 9),
                default=None)
    wid = {t["uuid"]: t.get("width", 0.0) for t in board.geom["tracks"]}
    narrowable = sum(1 for r in l1 if r["type"] == "clearance" and sum(
        max(0.0, wid.get(u, 0.0) - 0.3) for u in r["uuids"][:2]) / 2 >= CLEARANCE - r["evidence"]["board_gap"] + 0.005)
    out["l1"] = {"records": len(l1), "by_type": dict(collections.Counter(r["type"] for r in l1)),
                 "clearance_fixable_by_narrowing_to_0.3": narrowable,
                 "by_cause": dict(collections.Counter(r["cause"] for r in l1)),
                 "clearance_gap_hist": dict(collections.Counter(f"{min(int(g / 0.1), 4) / 10:.1f}+" for g in gaps)),
                 "min_gap": {"gap_mm": worst["evidence"]["board_gap"], "loc": worst["loc"], "items": worst["items"],
                             "uuids": worst["uuids"]} if worst else None}

    # j11b (R47): the via next to J7.53 / J7.54 (none since Task 5h: J7 left the board)
    j7 = [pads[("J7", n)] for n in ("53", "54") if ("J7", n) in pads]
    vias = [u for u, i in board.info.items() if i["cls"] == "via"]
    if j7:
        v = min(vias, key=lambda u: min(math.dist(seg[u]["at"], p["at"]) for p in j7))
        vs = board.shapes.shape(v)
        out["j11b"] = {"via": v, "at": seg[v]["at"], "net": board.info[v]["net"], "union": board.info[v]["union"],
                       "gap_to": {f"J7.{p['num']}": round(vs.distance(board.shapes.shape(p["uuid"])), 3) for p in j7},
                       "jumper": [u for u, i in board.info.items() if i["cls"] == "jumper" and
                                  min(math.dist(seg[u]["start"], seg[v]["at"]),
                                      math.dist(seg[u]["end"], seg[v]["at"])) < 0.01]}
    else:
        out["j11b"] = None

    # R38: R197 <-> P85 (the one multi_net union): neck between the two sources
    mu = sorted({i["union"] for i in board.info.values() if i.get("ukind") == "multi_net"})
    cur = json.loads((ROOT / "holes-curated.json").read_text())
    r38 = []
    for u in mu:
        a = pads[("R197", "2")]["at"]
        b = cur["contacts"]["P85"]
        r38.append({"union": u, "from": "R197.2", "to": "P85 (J6.3)", "a": a, "b": b, "neck": neck(board, u, a, b)})
    out["r38"] = r38

    # connector rows: original contact P -> today's pad of the same net (virtual contacts, R33)
    rows = {}
    for name, (ref, first, last, pad1) in CONTACT_ROWS.items():
        d = []
        for n in range(first, last + 1):
            c = cur["contacts"].get(f"P{n}")
            p = pads.get((ref, str(n - first + pad1)))
            if c and p:
                d.append((n, p["num"], p["at"][0] - c[0], p["at"][1] - c[1]))
        if d:
            dx = sorted(x[2] for x in d)
            dy = sorted(x[3] for x in d)
            mdx = abs(sum(dx) / len(dx))
            rows[ref] = {"contacts": f"P{first}-P{last}", "n": len(d), "dx_mm": [round(dx[0], 2), round(dx[-1], 2)],
                         "dy_mm": [round(dy[0], 2), round(dy[-1], 2)],
                         "order_kept": all(d[k][2] - d[k + 1][2] < 2.54 for k in range(len(d) - 1)),
                         "links": "straight" if mdx <= 0.6 else "fan",
                         "fan_rise_needed_mm": round(mdx * math.tan(math.asin(1.0 / 2.54)), 2) if mdx > 0.6 else 0.0}
    out["connector_rows"] = rows

    # unanchored strips: kept pads against the drawn holes (registration residual where there are no pairs)
    out["unanchored_residuals"] = unanchored_residuals(board)
    return out


def unanchored_residuals(board):
    """pad centre minus the registered drawing hole for kept parts' pads within 1 mm of a drawn hole, per range."""
    import numpy as np
    from rc import geom as rgeom
    from rc.register import Warp
    holes = json.loads((WORK / "holes.json").read_text())
    mm = Warp.load(WORK / "registration.json").apply(np.array([rgeom.mm_to_px(h["x"], h["y"]) for h in holes]))
    res = []
    for p in board.geom["pads"]:
        if pad_category(p["ref"]) != "kept" or not p["net"]:
            continue
        d = np.hypot(mm[:, 0] - p["at"][0], mm[:, 1] - p["at"][1])
        k = int(np.argmin(d))
        if d[k] < 1.0:
            res.append((p["at"][0], p["at"][0] - mm[k, 0], p["at"][1] - mm[k, 1], f"{p['ref']}.{p['num']}"))
    out = {}
    for lo, hi in [(BOARD_X[0], UNANCHORED[0][0])] + [tuple(u) for u in UNANCHORED] + [(UNANCHORED[0][1], UNANCHORED[1][0])]:
        sel = [r for r in res if lo <= r[0] < hi]
        if sel:
            a = np.array([(r[1], r[2]) for r in sel])
            med = np.median(a, 0)
            out[f"x{lo:.1f}-{hi:.1f}"] = {"pads": len(sel), "median_mm": [round(float(med[0]), 3), round(float(med[1]), 3)],
                                         "mad_mm": [round(float(v), 3) for v in np.median(abs(a - med), 0)],
                                         "pads_list": [[r[3], round(r[1], 3), round(r[2], 3)] for r in sel][:8]}
    return out


def check_base(real, base=None):
    """The frozen base must be the one measure() ran on, and match its .sha256 file."""
    base = pathlib.Path(base or T12 / "base.kicad_pcb")
    got = hashlib.sha256(base.read_bytes()).hexdigest()
    want = real["log"]["base_sha256"]
    sha_f = base.with_name(base.name + ".sha256")
    pinned = sha_f.read_text().split()[0] if sha_f.exists() else None
    if got != want or pinned != got:
        raise SystemExit(f"base {base.name} sha256 {got}: real.json measured {want}, {sha_f.name} {pinned} -- "
                         "re-run measure on the frozen base")
    return got


def classify():
    real = json.loads((T12 / "real.json").read_text())
    check_base(real)
    base_text = (T12 / "base.kicad_pcb").read_text()
    geom = json.loads((SCRATCH / "geom_filled.json").read_text())
    copper = json.loads((WORK / "copper.json").read_text())
    nets = json.loads((WORK / "nets.json").read_text())
    board, drawing, pins = Board(base_text, geom, copper, nets), Drawing(), PinIndex(nets, copper)
    full = json.loads((SCRATCH / "full" / "drc.json").read_text())
    uncapped = {t for t, n in real["log"]["full"]["types"].items() if n < cap_of(t)}
    viol = [v for v in real["violations"] if v["type"] not in uncapped]
    shapes = board.shapes
    for v in full["violations"]:
        if v["type"] in uncapped:              # exact in the full report; isolated_copper is not exact in strips
            x, y = locate(v, shapes)
            viol.append({"type": v["type"], "severity": v["severity"], "description": v["description"],
                         "items": v["items"], "loc": [round(x, 3), round(y, 3)], "strip": "full"})
    wins = windows()
    recs = []
    for v in viol:
        if v["type"] in PAIR_TYPES:
            cause, flags, ev = classify_pair(v, board, drawing)
        else:
            cause, flags, ev = classify_single(v, board, pins)
        recs.append({"kind": "violation", "type": v["type"], "severity": v["severity"], "loc": v["loc"],
                     "description": v["description"], "cause": cause, "flags": flags, "evidence": ev,
                     "uuids": [i.get("uuid") for i in v["items"] if i.get("uuid")],
                     "items": [i["description"] for i in v["items"]]})
    for v in real["unconnected"]:
        cause, flags, ev = classify_unconnected(v, board, pins)
        recs.append({"kind": "unconnected", "type": "unconnected_items", "severity": "error", "loc": v["loc"],
                     "description": v["description"], "cause": cause, "flags": flags, "evidence": ev,
                     "uuids": [i.get("uuid") for i in v["items"] if i.get("uuid")],
                     "items": [i["description"] for i in v["items"]]})
    for r in recs:
        k = window_index(r["loc"][0], wins)
        r["window"] = window_name(*wins[k]) if k is not None else "outside"
        r["pilot"] = in_pilot(r["loc"])
    report(recs, real, board, drawing, wins)


def _table(recs, wins, key="cause"):
    names = [window_name(*w) for w in wins]
    t = {n: collections.Counter() for n in names}
    for r in recs:
        t.setdefault(r["window"], collections.Counter())[r[key]] += 1
    return t


RULES = {
    # Every rule is meant to be scripted in Task 12b as a generator of adaptations.json entries (tools/adapt.py):
    # "cut at the 0.4 mm circle" = split a segment where it enters the circle (centre, radius) and drop the inside
    # part (remove the block, add back the outside part(s) with the same width / net, new uuids); every new item
    # is checked with shapely before it is written (clearance >= 0.4 mm to other-net copper and pads, >= 0.25 mm
    # copper to holes), then DRC runs on the window strip.  Coordinates and uuids: triage.json "worklist".
    "part_pinout":
        "Replaced part P (RV9-RV25, S2, S3, SW4, SW5, S6, S7; D37 moved), pin k with schematic net N "
        "(replaced_nets.json P.k: xy_board = original hole H, new pad Q). 1) Cut: every copper block within 0.4 mm of "
        "any pad of P other than Q (lugs and MH pads included) is cut at the 0.4 mm circle round that pad; the "
        "original land at H is removed when it lies within 0.4 mm of another pad of P. 2) Net: the copper reaching H "
        "carries N (re-net a floating union, R49: the schematic decides). 3) Link: from the nearest end of N-copper "
        "within 6 mm of Q add one B.Cu segment to Q's centre (width min(0.6, arriving width), >= 0.3); if it fails "
        "the shapely check, a two-segment 45-degree dog-leg; if it must cross other-net copper -> the crossing rule "
        "(rules_worklist pta_crossing: F.Cu, vias outside the body). Lengths: PTA 5.2-6.6 mm, PTL30 3.2-4.2, S2/S3 "
        "<= 2.9. 4) Pads without a net (lugs, MH) only get step 1.",
    "connector_shift":
        "Each Rev-A row keeps the order of its original contact row but is shifted (worklist.connector_rows: J11 "
        "dx ~0, the others 3.5-12 mm sideways, 1.3-3.0 mm down). For contact Pk -> pad Jx.n (CONTACT_ROWS, the "
        "virtual-contact map): 1) cut every copper block at the 0.4 mm circle round each foreign pad of the row; "
        "2) links=straight (|dx| <= 0.6 mm): one B.Cu segment from the contact land to the pad centre, width <= 0.6; "
        "3) links=fan: all links of a row are parallel translates (same dx), so they never cross if they are "
        "straight and parallel; their perpendicular spacing is 2.54 * sin(theta), >= 1.0 mm (0.6 track + 0.4 gap) "
        "needs theta >= 23.2 degrees, i.e. each line leaves its original path at a point V_k at least "
        "fan_rise_needed_mm = |dx| * tan(23.2 deg) above the pad row; V_k on the line at that height (>= 0.7 mm "
        "from other copper, outside slider frames), a via at V_k, the straight link on F.Cu from V_k to the pad "
        "(B.Cu instead where the band is free), the B.Cu between V_k and the old contact removed; 4) a pin with no "
        "original contact copper (P26-P33 / P49-P56 SW-board rows, J20) is linked from the nearest copper of its "
        "net or left for Task 12c; 5) at H1-H7 cut copper at the 0.4 mm circle round the ring.",
    "netless_multinet":
        "Net-less unions: triage.json \"renet\" (every non-assigned union any record touches, whatever its "
        "cause). decision renet -> remove every block of the union and add it back with the candidate net, same "
        "uuid; two_nets -> the neck rule below; ambiguous (two nets seen from one spot) -> check the crop first; "
        "no_source -> leave it until the local re-routes of its window "
        "are done, then delete pieces with no pad and both ends free. A drawing joined/silk record between the "
        "union and net-N copper with board gap < 0.4 mm closes the cut: one segment between the two nearest ends, "
        "width = the smaller width. Neck rule (two sources on one piece, e.g. R197 <-> P85): item graph of the "
        "union (items touching within 1 um), shortest path by length between the item nearest source A and the "
        "item nearest source B (drc_triage.neck); cut the narrowest track on that path that is at least "
        "0.4 + w + 0.05 mm long (ties: the longest) so that its two remaining ends are >= 0.4 + w apart, and give "
        "each side its source's net. A path through a zone: a 0.7 mm slot across the zone outline at the "
        "narrowest adjacent track instead.",
    "jumper_via":
        "A via or jumper end that violates: slide it along its own copper (search radius 1.5 mm, step 0.05 mm) to "
        "the nearest point with >= 0.4 + 0.3 mm to other-net copper and pads and >= 0.25 + 0.3 mm to holes, and "
        "move the F.Cu end with it; never onto a pad of a part that is not a net source (R47). An F.Cu jumper "
        "over a foreign pad: bend it round the pad on F.Cu at 0.4 mm (one extra vertex). A dangling via: delete it "
        "when its net is connected otherwise (no unconnected item appears).",
    "net_propagation":
        "Propagation-only records (same file net or one union, different nets after KiCad's load). Real net of "
        "the piece, first that applies: 1) the replaced-part gate (replaced_nets.json pin-level schematic_net of a "
        "terminal on that union), 2) the drawing (joined to net copper), 3) the net of a kept part's pad it touches "
        "(a net source, R33). If the real net = the propagated one: re-net the union explicitly (remove + add, "
        "same uuid). If it differs, or the propagation came from a replaced part's or connector's pad (not net "
        "sources): cut the piece at the 0.4 mm circle round that pad, then re-net it with the real net.",
    "pad_larger":
        "A kept part's pad reaching > 0.1 mm beyond its drawing land toward other-net copper (record evidence "
        "pad_vs_land): the other-net track is cut at the circle r = pad extent + 0.4 + w/2 round the pad centre "
        "and the inside part replaced by a three-segment detour on the far side (45 degrees, offset r minus the "
        "present distance); if the detour fails the clearance check, narrow the track to >= 0.3 mm first. A "
        "smaller pad (a track end of its own net dangling within 1.2 mm of the pad centre): extend the end to the "
        "pad centre.",
    "original_geometry":
        "Board gap g < 0.4 mm where the drawing gap is also < 0.4: narrow, do not move. Deficit d = 0.4 - g + 0.01; "
        "narrow the wider track by 2d (or both by d when the wider would drop below 0.3), never below 0.3 mm, only "
        "over the stretch where the gap is < 0.5 mm (split the segment at both ends of the stretch). "
        "original_geometry.fixable_by_local_narrowing in triage.json counts the records this fixes.",
    "unanchored_strip":
        "x 251.6-300.6 and 447.8-546.0 have no registration pairs. Detect a shift with worklist."
        "unanchored_residuals (kept pad centre minus the registered drawn hole): a window-wide shift of the "
        "transferred blocks is applied only when >= 3 kept pads within 25 mm agree (MAD <= 0.10 mm, |median| "
        ">= 0.15 mm); otherwise, at every kept pad with |residual| >= 0.15 mm, the vertices of its own-net copper "
        "within 1.5 mm of the pad centre move by the residual (the land follows the pad). What remains is "
        "handled as transfer_geometry.",
    "transfer_geometry":
        "Drawing gap >= 0.4 mm, board < 0.4: the width rounding or the vectoriser. Narrow by 0.1 mm over the stretch "
        "(as original_geometry); if still short, move the polyline vertex nearest the spot onto the axis of the "
        "drawing track (skeleton point within 0.3 mm). A dangling stub <= 0.5 mm long with no pad: delete it.",
    "non_copper":
        "Not copper (settings proposal): silk reference fields moved or silk_over_copper ignored; courtyard "
        "overlaps are placement; lib_footprint_mismatch from the modified connector footprints; solder mask "
        "bridges are copper in pad openings and leave with the shorts.",
}

RULES_WORKLIST = {
    "pta_crossing":
        "13 PTA3043 (RV10-RV21, RV24; task-5d-report 3a): pins 1 and 2 sit 3.5 mm apart at the bottom end inside "
        "the frame (footprint courtyard, about 45 x 9.4 mm, worklist.pta_crossing.<ref>.frame); the original "
        "pin-1 copper reaches the lower-right old hole and the wiper the lower-left one, the new pad 1 is "
        "lower-left. a) When one net arrives as a through line on the side of the other's new pad (RV12: +5V lane "
        "above), trim the other net's old land and link both on B.Cu. b) Otherwise the link whose copper arrives "
        "from the side opposite its new pad goes on F.Cu: one via on its own copper outside the frame (x < x0 - "
        "0.7, x > x1 + 0.7 or y > y1 + 0.7), F.Cu 0.6 mm from the via past the frame end to y1 + 0.75, along to "
        "the pad's x and into the through-hole pad (the pad is the second layer change; a second via outside the "
        "frame when the pad end must be B.Cu). c) Every other-net B.Cu line within 0.4 mm of pads 1/2 "
        "(worklist.pta_crossing.<ref>.foreign_nets_on_pads_1_2) hops on F.Cu below the frame: vias at its first "
        "vertices outside x0 - 0.7 / x1 + 0.7, F.Cu at y >= y1 + 1.9 nested outside the wiper path (1.2 mm pitch), "
        "B.Cu between the vias removed. d) No F.Cu inside the frame except a stub into a pad (slider_report "
        "fcu_items_under_body = 0 afterwards). Worked example RV19 (work/t12/example): 3 entries, 34 blocks "
        "removed, 12 added.",
    "s2_s3":
        "S2/S3 at 338.0 / 338.5 degrees with the mirrored KC34 map (R55, task-9c-report fix round 2): every function "
        "pin 2.60-2.89 mm from its original hole, no crossings by function. Per pin (worklist.s2_s3): cut copper "
        "at the 0.4 mm circle round the other pads of the switch; one B.Cu segment, width 0.5, from the old hole "
        "(land centre) to the new pad; if it passes within 0.4 mm of a neighbour pad, go radially out to the new "
        "ring first, then along it. The floating union at the hole is re-netted to the pin's schematic net "
        "(gate status floating -> renet).",
    "rv12_pad_crossings":
        "Joints #157 (R175.1 -> P48, Net-(J11-Pin_7), y ~206.7) and #162 (TUNE, Net-(J4-Pin_1), y ~205.8) and the "
        "J11-Pin_5 lane (y ~207.9) run through RV12 pads 1/2 (worklist.rv12_pad_crossings: uuids, gaps): each hops "
        "on F.Cu below the RV12 frame end as in pta_crossing c), nested, vias outside x 205.04-214.53; then the "
        "RV12 pin links per pta_crossing a) (+5V lane at y ~202.3 is a through line).",
    "r51_rv15_rv18":
        "R51: the schematic wins. RV15.1 (sheet +5V, copper GND through jumper 12): remove jumper 12 (its F.Cu "
        "segment and two vias, worklist.r51.RV15.1.jumper12_items) and the bar from the lower-right old land to the "
        "jumper's lower via; link RV15.1 to the nearest +5V copper by the part_pinout link rule. RV18.1 (sheet GND, "
        "copper in the +5V pour): cut the pour lobe round the old lower-right land (replace the zone with an "
        "outline minus a disk of radius land + 0.4 mm) and link RV18.1 to the nearest GNDPWR copper.",
    "l1":
        "L1 = Net-(Q41-B) from R180.2 to TR41.B (Task 9c fix 1) runs at the drawing's spacing beside the GND pour "
        "and lanes: original_geometry narrowing along it (worklist.l1: gap histogram, how many clearances "
        "narrowing to 0.3 mm fixes); at the closest spot (worklist.l1.min_gap) and at the curated L1 joins by TR41 "
        "(Task 9c fix 1) a join that narrowing cannot clear is re-drawn 0.4 mm away from the GND copper.",
    "j11b":
        "R47: the j11 lower via (worklist.j11b) sits 0.09 mm from J7.54 in the SW-board row (spec section 6). "
        "Never snap to J7. Slide the via up its own land (jumper_via rule) to a point >= 0.7 mm from both J7 pads; "
        "if the land does not reach, shorten jumper j11 to end on its own copper above the J7 row and cut the "
        "land copper at the 0.4 mm circle round J7.53 / J7.54.",
    "r38_r197_p85":
        "R38: the schematic wins. Cut the multi_net union at the neck found by drc_triage.neck between R197.2 and "
        "contact P85 (worklist.r38: uuid, width, midpoint, gap needed); the R197 side gets Net-(R197-Pad2), the "
        "P85 side Net-(J6-Pin_3). Task 13 reports the difference to the user.",
}


def _mdtable(rows, head):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def render_crop(rec, board, drawing, img, path, half=3.0, res=40):
    """Drawing (left) and board copper (right) around one record, both in board mm."""
    cx, cy = rec["loc"]
    head = [f"{rec['cause']} | {rec['type']} | ({cx:.2f}, {cy:.2f}) | {rec['window']}", rec["description"][:95]]
    render_area(board, drawing, img, (cx - half, cy - half, cx + half, cy + half), path, res=res,
                highlight=rec["uuids"], marks=[(cx, cy)], head=head)


def render_area(board, drawing, img, win, path, res=40, highlight=(), marks=(), head=(), labels=(),
                courtyards=False):
    """Drawing (left, warped to board mm) and board copper (right) of the window (x0, y0, x1, y1):
    B.Cu with net green / no net red, zones light, F.Cu jumpers blue, vias cyan, pads grey (no net: tan),
    highlighted items magenta, marks orange crosses, labels [(x, y, text)]."""
    import cv2
    import numpy as np
    from shapely.geometry import box
    x0, y0, x1, y1 = win
    nx, ny = int((x1 - x0) * res), int((y1 - y0) * res)
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) / res, y0 + (np.arange(ny) + 0.5) / res)
    P = drawing.to_px(np.stack([X.ravel(), Y.ravel()], 1)).reshape(ny, nx, 2).astype(np.float32)
    left = cv2.cvtColor(cv2.remap(img, P[..., 0], P[..., 1], cv2.INTER_LINEAR, borderValue=255), cv2.COLOR_GRAY2BGR)
    right = np.full((ny, nx, 3), 255, np.uint8)
    wbox = box(x0, y0, x1, y1)

    def pix(coords):
        a = np.asarray(coords, float)
        return np.round(np.c_[(a[:, 0] - x0) * res, (a[:, 1] - y0) * res]).astype(np.int32)

    def polys(geom):
        return [p for p in (geom.geoms if hasattr(geom, "geoms") else [geom])
                if p.geom_type == "Polygon" and not p.is_empty]

    def fill(geom, color):
        for p in polys(geom):
            cv2.fillPoly(right, [pix(p.exterior.coords)], color)
            for h in p.interiors:
                cv2.fillPoly(right, [pix(h.coords)], (255, 255, 255))

    def outline(geom, color, th):
        for p in polys(geom):
            cv2.polylines(right, [pix(p.exterior.coords)], True, color, th)
    rank = {"zone": 0, "track": 1, "jumper": 2, "via": 3}
    hit = sorted(board.cop_tree.query(wbox), key=lambda k: rank[board.info[board.cop_uuids[k]]["cls"]])
    for k in hit:
        u = board.cop_uuids[k]
        i = board.info[u]
        col = {"zone": (190, 235, 190) if i["net"] else (200, 200, 245),
               "track": (60, 160, 60) if i["net"] else (60, 60, 210),
               "jumper": (220, 120, 40), "via": (40, 200, 230)}[i["cls"]]
        fill(board.shapes.shape(u).intersection(wbox.buffer(0.5)), col)
    if courtyards:
        for f in board.geom["footprints"]:
            for r in f["courtyard"]:
                if len(r) > 2:
                    cv2.polylines(right, [pix(r)], True, (120, 120, 120), 1)
    for p in board.geom["pads"]:
        s = board.shapes.shape(p["uuid"])
        if not wbox.buffer(1).intersects(s):
            continue
        fill(s, (150, 150, 150) if p["net"] else (200, 170, 120))
        outline(s, (40, 40, 40), 1)
        c = pix([p["at"]])[0]
        cv2.putText(right, f"{p['ref']}.{p['num']}", (int(c[0]) + 4, int(c[1]) - 4), cv2.FONT_HERSHEY_SIMPLEX,
                    0.35, (0, 0, 0), 1, cv2.LINE_AA)
    for u in highlight:
        s = board.shapes.shape(u)
        if s is not None:
            outline(s.intersection(wbox.buffer(0.5)), (200, 0, 200), 2)
    for x, y, text in labels:
        c = pix([(x, y)])[0]
        cv2.putText(right, text, (int(c[0]), int(c[1])), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 160), 1, cv2.LINE_AA)
    for x, y in marks:
        for im in (left, right):
            cv2.drawMarker(im, tuple(int(v) for v in pix([(x, y)])[0]), (0, 140, 255), cv2.MARKER_CROSS, 18, 2)
    top = np.full((14 + 20 * len(head), 2 * nx + 6, 3), 255, np.uint8)
    for k, h in enumerate(head):
        cv2.putText(top, h, (4, 16 + 20 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.45 if k == 0 else 0.38,
                    (0, 0, 0) if k == 0 else (60, 60, 60), 1, cv2.LINE_AA)
    body = np.concatenate([left, np.full((ny, 6, 3), 255, np.uint8), right], 1)
    cv2.imwrite(str(path), np.concatenate([top, body], 0) if head else body)


def crop_cli(args):
    from rc.geom import load_ref_gray
    x0, y0, x1, y1 = map(float, args[:4])
    res = float(args[5]) if len(args) > 5 else 25
    geom = json.loads((SCRATCH / "geom_filled.json").read_text())
    board = Board((T12 / "base.kicad_pcb").read_text(), geom, json.loads((WORK / "copper.json").read_text()),
                  json.loads((WORK / "nets.json").read_text()))
    render_area(board, Drawing(), load_ref_gray(), (x0, y0, x1, y1), args[4], res=res, courtyards=True,
                head=[f"x {x0}-{x1}, y {y0}-{y1}"])


SETTINGS_PROPOSAL = {
    "solder_mask": "Все мосты маски (solder_mask_bridge) здесь — медь чужой цепи в окне площадки: расширение маски 0 "
                   "и минимальная перемычка 0 (не задана), поэтому настройкой их не убрать; 389 совпадают с "
                   "замыканиями, 77 — медь без цепи на лапках RV/S2/S3 без цепи. Предложение: оставить "
                   "pad_to_mask_clearance 0 (фабрика сама даёт ~0.05 мм), после чистой меди задать "
                   "solder_mask_min_width 0.1 мм (типовая перемычка маски у JLCPCB / PCBWay, проверить у "
                   "выбранной фабрики): ближайшие площадки разных цепей 0.404 мм (C63, C64), новых мостов не будет.",
    "silk": "silk_overlap 22 и silk_over_copper 13 — предупреждения, не медь: позиционные обозначения сдвинуть "
            "(поле Reference, без изменения схемы) или silk_over_copper → ignore (фабрика всё равно срезает "
            "шелкографию по окнам маски). Нормы фабрики: линия ≥ 0.15 мм, высота текста ≥ 1.0 мм (0.8 минимум), "
            "шелкография–площадка ≥ 0.15 мм; сейчас min_silk_clearance 0, min_text_height 0.8.",
    "courtyards": "courtyards_overlap 9 (ошибки) — расстановка (RV16/R183 4.59 мм², RV18/R187 и др.), были до "
                  "задачи 11; не медь. Либо сдвиг деталей, либо исключение правилом .kicad_dru по паре.",
    "lib_footprint_mismatch": "7 предупреждений: посадочные места разъёмов изменены относительно библиотеки KiCad; "
                              "скопировать их в библиотеку sh-101 или поставить ignore.",
    "track_width": "min_track_width 0.0 — нижней границы нет; для правила сужения (геометрия оригинала) задать "
                   "0.3 мм (фабрике хватает 0.127–0.15), чтобы DRC ловил пересужение.",
    "clearance": "min_clearance 0.4 (спецификация); класс Default clearance 0.2 перекрыт минимумом платы. Для "
                 "сведения: при 0.3 мм ушло бы 254 из 523 нарушений clearance, при 0.25 — 325 (нормы фабрики "
                 "0.127–0.15); правило 0.4 не меняется без решения пользователя.",
    "vias": "via 0.6/0.3 (класс Default, кольцо 0.15 ≥ min_via_annular_width 0.1, min_via_diameter 0.5) — "
            "годится для подгонки; список via платы 2.0/1.0 — старые переходные перемычек.",
}


def settings_report():
    pro = json.loads((PROJ / (NAME + ".kicad_pro")).read_text())
    ds = pro["board"]["design_settings"]
    head = (PROJ / (NAME + ".kicad_pcb")).read_text()[:20000]
    setup = {k: (re.search(rf"\({k} ([^)\s]+)", head).group(1) if re.search(rf"\({k} ", head) else "not set (0)")
             for k in ("pad_to_mask_clearance", "solder_mask_min_width", "pad_to_paste_clearance",
                       "allow_soldermask_bridges_in_footprints")}
    nc = pro["net_settings"]["classes"][0]
    return {"rules": ds["rules"], "netclass_default": {k: nc[k] for k in ("clearance", "track_width", "via_diameter",
                                                                           "via_drill")},
            "track_widths": ds.get("track_widths"), "via_dimensions": ds.get("via_dimensions"), "pcb_setup": setup,
            "dru": (PROJ / (NAME + ".kicad_dru")).read_text().strip().splitlines()[-1], "proposal": SETTINGS_PROPOSAL}


def open_net_questions():
    """Original pot holes whose copper net no pin of today's part carries (Task 9b pots.json)."""
    pots = json.loads((WORK / "nets" / "pots.json").read_text())
    return [{k: p[k] for k in ("ref", "orig_index", "expected_function", "x", "y", "nets", "status")}
            for p in pots if p["status"] in ("net on no pin of today's part", "tied end+wiper")]


def worked_example():
    f = T12 / "example" / "rv19_drc.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text())
    return {"adaptations": "work/t12/example/adaptations_rv19.json", "applied_to": "work/t12/example/rv19.kicad_pcb",
            "check": "strip x 350-430 of base and of the result, DRC --refill-zones, violations with an item in "
                     "x 383-402, y 199-213 (work/t12/example/rv19_check.py)",
            "before": {"violations": d["before"]["violations"], "unconnected": d["before"]["unconnected"]},
            "after": {"violations": d["after"]["violations"], "unconnected": d["after"]["unconnected"]},
            "after_left": d["after"]["rv19_items"],
            "crops": ["work/t12/crops/example_rv19_before.png", "work/t12/crops/example_rv19_after.png"]}


def slider_report(board):
    """Per slider RV10-RV25: foreign copper inside each new pad's 0.4 mm keep-out, and F.Cu under the body
    (the courtyard, 45 x 9.4 mm for the PTA3043 frame)."""
    from shapely.geometry import Polygon
    out = {}
    fcu = [u for u, i in board.info.items() if i["cls"] in ("jumper", "via")]
    for f in board.geom["footprints"]:
        if not re.fullmatch(r"RV(1\d|2[0-5])", f["ref"]):
            continue
        body = Polygon(f["courtyard"][0]) if f["courtyard"] else None
        pads = []
        for p in board.geom["pads"]:
            if p["ref"] != f["ref"]:
                continue
            ko = board.shapes.shape(p["uuid"]).buffer(CLEARANCE)
            hit = board.near_copper(p["at"], 4.0, lambda i: i["cls"] in ("track", "zone"))
            foreign = sorted({(board.info[u]["net"] or "<no net>") for u in hit
                              if board.shapes.shape(u).intersects(ko) and (board.info[u]["net"] != p["net"] or not p["net"])})
            pads.append({"pad": p["num"] or "lug", "at": p["at"], "net": p["net"], "foreign_nets": foreign})
        under = [u for u in fcu if body is not None and board.shapes.shape(u, {"F.Cu"}).intersects(body)]
        out[f["ref"]] = {"fpid": f["fpid"].split(":")[-1], "pads": pads,
                         "pads_with_foreign_copper": sum(1 for p in pads if p["foreign_nets"]),
                         "fcu_items_under_body": under}
    return out


def drawing_gap_scan(drawing, limit=CLEARANCE):
    """Places on the drawing where two distinct copper pieces come closer than `limit` (silk-covered gaps
    excluded: those are silk lines over one copper piece).  -> {"spots": n, "by_gap": {...}, "points_mm": [...]}"""
    import numpy as np
    from scipy import ndimage
    cu = drawing.cu
    lab, _ = ndimage.label(cu, structure=np.ones((3, 3), bool))
    dist, idx = ndimage.distance_transform_edt(~cu, return_indices=True)
    near = lab[idx[0], idx[1]]
    edge = np.zeros(cu.shape, bool)
    edge[:, 1:] |= near[:, 1:] != near[:, :-1]
    edge[1:, :] |= near[1:, :] != near[:-1, :]
    width = (2 * dist - 1) * drawing.s
    cand = edge & ~cu & (width < limit) & ~drawing.silk
    spots, n = ndimage.label(ndimage.binary_dilation(cand, iterations=2), structure=np.ones((3, 3), bool))
    pts, gaps = [], []
    for k, sl in enumerate(ndimage.find_objects(spots), start=1):
        m = (spots[sl] == k) & cand[sl]
        if not m.any():
            continue
        w = np.where(m, width[sl], np.inf)
        iy, ix = np.unravel_index(int(np.argmin(w)), w.shape)
        g = float(w[iy, ix])
        px = (sl[1].start + ix, sl[0].start + iy)
        mm = np.array([px[0], px[1], 1.0]) @ np.vstack([drawing.A, drawing.t])
        pts.append([round(float(mm[0]), 2), round(float(mm[1]), 2), round(max(g, 0.0), 3)])
        gaps.append(max(g, 0.0))
    gaps = np.array(gaps)
    return {"spots": len(pts), "below_0.2": int((gaps < 0.2).sum()), "0.2_0.3": int(((gaps >= 0.2) & (gaps < 0.3)).sum()),
            "0.3_0.4": int(((gaps >= 0.3) & (gaps < 0.4)).sum()), "points_mm": pts}


def report(recs, real, board, drawing, wins):
    import numpy as np
    from rc.geom import load_ref_gray
    crops = T12 / "crops"
    crops.mkdir(exist_ok=True)
    for c in PRECEDENCE:                       # only this step's example crops; other crops in the folder stay
        for f in crops.glob(f"{c}_[0-9]_*.png"):
            f.unlink()
    names = [window_name(*w) for w in wins]
    viol = [r for r in recs if r["kind"] == "violation"]
    unc = [r for r in recs if r["kind"] == "unconnected"]
    types = collections.Counter(r["type"] for r in viol)
    uniq = collections.Counter(t for t, _ in {(r["type"], tuple(sorted(r["uuids"]))) for r in viol})
    sev = collections.Counter(r["severity"] for r in viol)
    tab_v, tab_u = _table(viol, wins), _table(unc, wins)
    by_type = collections.defaultdict(collections.Counter)
    for r in viol:
        by_type[r["type"]][r["cause"]] += 1

    # original geometry: what the drawing shows where two pieces of ORIGINAL copper (or a kept part's pad and
    # original copper) violate; new parts, connectors, jumpers and vias have no counterpart on the drawing
    width = {t["uuid"]: t.get("width", 0.0) for t in board.geom["tracks"]}
    pair = [r for r in viol if r["type"] in PAIR_TYPES]
    orig_pairs = [r for r in pair if all(i["cls"] in ("track", "zone") or (i["cls"] == "pad" and i.get("pcat") == "kept")
                                         for i in r["evidence"]["items"])]

    def dkind(r):
        d = r["evidence"]["drawing"]
        return d["kind"] if d["kind"] != "gap" else ("gap<0.4" if d["gap_mm"] < CLEARANCE else "gap>=0.4")
    clr = [r for r in orig_pairs if r["type"] == "clearance"]
    both = [(r["evidence"]["drawing"]["gap_mm"], r["evidence"]["board_gap"]) for r in clr
            if r["evidence"]["drawing"]["kind"] == "gap"]
    diff = np.array([a - b for a, b in both]) if both else np.zeros(1)
    hist = collections.Counter(min(int(g / 0.1), 6) for g, _ in both)
    bhist = collections.Counter(min(int(b / 0.1), 6) for _, b in both)
    og = [r for r in viol if r["cause"] == "original_geometry"]
    feas = collections.Counter()
    for r in og:
        ws = [width.get(u, 0.0) for u in r["uuids"][:2]]
        deficit = CLEARANCE - r["evidence"]["board_gap"] + 0.005
        for mn in (0.3, 0.25):
            if sum(max(0.0, w - mn) for w in ws) / 2 >= deficit:
                feas[f"narrow_to_{mn}"] += 1
    scan = drawing_gap_scan(drawing)
    scan_win = collections.Counter(window_name(*wins[k]) for k in
                                   (window_index(p[0], wins) for p in scan["points_mm"]) if k is not None)
    bucket = lambda k: f"{k / 10:.1f}-{(k + 1) / 10:.1f}" if k < 6 else ">=0.6"  # noqa: E731
    orig = {"pair_violations": len(pair), "original_copper_pairs": len(orig_pairs),
            "drawing_at_original_copper_pairs": dict(collections.Counter(dkind(r) for r in orig_pairs)),
            "drawing_at_all_pairs": dict(collections.Counter(dkind(r) for r in pair)),
            "original_copper_clearance": len(clr),
            "clearance_drawing_gap_hist_0.1mm": {bucket(k): v for k, v in sorted(hist.items())},
            "clearance_board_gap_hist_0.1mm": {bucket(k): v for k, v in sorted(bhist.items())},
            "drawing_minus_board_gap_mm": {"median": round(float(np.median(diff)), 3),
                                           "p10": round(float(np.percentile(diff, 10)), 3),
                                           "p90": round(float(np.percentile(diff, 90)), 3), "n": len(both)},
            "original_geometry_violations": len(og),
            "fixable_by_local_narrowing": dict(feas),
            "deficit_hist_mm": dict(collections.Counter(
                f"{min(int((CLEARANCE - r['evidence']['board_gap']) / 0.05), 5) * 0.05:.2f}+" for r in og)),
            "drawing_scan": {k: v for k, v in scan.items() if k != "points_mm"},
            "drawing_scan_by_window": dict(sorted(scan_win.items()))}

    # fix sites -> adaptation estimate (fix round 1): records linked by location (<= 1 mm) or a shared track /
    # jumper / via -- never a pad or zone -- and no site wider or taller than 5 mm (sites()).  A site's cause is
    # the first of its records' causes in PRECEDENCE; per-cause sites group each cause's records on their own.
    cop = [r for r in recs if r["cause"] != "non_copper"]
    link = {u for u, i in board.info.items() if i["cls"] in ("track", "jumper", "via")}
    groups = sites(cop, link)
    site_cause, site_pilot, contains = collections.Counter(), collections.Counter(), collections.Counter()
    site_win = collections.defaultdict(collections.Counter)
    absorbed = collections.Counter()
    pilot_groups = []
    for gidx in groups:
        rs = [cop[k] for k in gidx]
        c = min((r["cause"] for r in rs), key=PRECEDENCE.index)
        site_cause[c] += 1
        site_win[rs[0]["window"]][c] += 1
        for cc in {r["cause"] for r in rs}:
            contains[cc] += 1
        for r in rs:
            if r["cause"] != c:
                absorbed[r["cause"]] += 1
        if any(r["pilot"] for r in rs):
            site_pilot[c] += 1
            pilot_groups.append(gidx)
    per_cause, per_cause_pilot = {}, {}
    for c in PRECEDENCE:
        rc = [r for r in cop if r["cause"] == c]
        gs = sites(rc, link) if rc else []
        per_cause[c] = len(gs)
        per_cause_pilot[c] = sum(1 for g in gs if any(rc[k]["pilot"] for k in g))
    err = [r for r in cop if r["severity"] == "error"]          # errors + unconnected: what verify.sh final gates
    egroups = sites(err, link)
    err_cause, err_pilot = collections.Counter(), collections.Counter()
    for gidx in egroups:
        c = min((err[k]["cause"] for k in gidx), key=PRECEDENCE.index)
        err_cause[c] += 1
        if any(err[k]["pilot"] for k in gidx):
            err_pilot[c] += 1
    replaced = json.loads((WORK / "replaced_nets.json").read_text())
    renet = renet_list(cop, board, replaced, drawing)
    estimate = {"method": {"link_mm": SITE_LINK_MM, "cap_mm": SITE_CAP_MM, "link_items": "tracks, jumpers, vias"},
                "sites_total": len(groups), "sites_by_cause": {c: site_cause.get(c, 0) for c in PRECEDENCE[1:]},
                "error_sites_total": len(egroups), "error_sites_by_cause": {c: err_cause.get(c, 0) for c in PRECEDENCE[1:]},
                "error_sites_pilot_total": sum(err_pilot.values()),
                "error_sites_pilot_by_cause": {c: err_pilot.get(c, 0) for c in PRECEDENCE[1:]},
                "error_size_distribution": site_stats(err, egroups),
                "sites_containing_cause": {c: contains.get(c, 0) for c in PRECEDENCE[1:]},
                "records_in_sites_of_another_cause": dict(absorbed),
                "size_distribution": site_stats(cop, groups),
                "pilot_sites_total": sum(site_pilot.values()),
                "pilot_sites_by_cause": {c: site_pilot.get(c, 0) for c in PRECEDENCE[1:]},
                "pilot_size_distribution": site_stats(cop, pilot_groups),
                "per_cause_sites": per_cause, "per_cause_sites_total": sum(per_cause.values()),
                "per_cause_sites_pilot": per_cause_pilot, "per_cause_sites_pilot_total": sum(per_cause_pilot.values()),
                "renet": {"unions": len(renet), "by_decision": dict(collections.Counter(e["decision"] for e in renet)),
                          "only_under_part_or_connector": sum(1 for e in renet if set(e["causes"]) <= {
                              "part_pinout", "connector_shift"}),
                          "pilot": sum(1 for e in renet if e["pilot"]),
                          "pilot_by_decision": dict(collections.Counter(e["decision"] for e in renet if e["pilot"]))},
                "sites_by_window": {w: dict(site_win.get(w, {})) for w in names}}
    sliders = slider_report(board)
    work = worklist(board, recs, replaced, json.loads((WORK / "copper.json").read_text()))

    # examples: 2-3 per cause, pilot window first, distinct sites
    ex = {}
    gimg = load_ref_gray()
    site_of = {id(cop[k]): s for s, g in enumerate(groups) for k in g}
    for c in PRECEDENCE:
        rs = [r for r in recs if r["cause"] == c]
        rank = {"error": 0, "warning": 2}
        rs.sort(key=lambda r: (not r["pilot"], 1 if r["kind"] == "unconnected" else rank.get(r["severity"], 2),
                               r["loc"][0]))
        picked, used = [], set()
        for r in rs:                       # at most 2 from the pilot window, distinct fix sites
            s = site_of.get(id(r), id(r))
            if s in used or (r["pilot"] and sum(p["pilot"] for p in picked) >= 2):
                continue
            used.add(s)
            picked.append(r)
            if len(picked) == 3:
                break
        ex[c] = []
        for k, r in enumerate(picked):
            p = crops / f"{c}_{k + 1}_{r['loc'][0]:.1f}_{r['loc'][1]:.1f}.png"
            render_crop(r, board, drawing, gimg, p)
            ex[c].append({"type": r["type"], "loc": r["loc"], "window": r["window"], "pilot": r["pilot"],
                          "description": r["description"], "items": r["items"], "flags": r["flags"],
                          "evidence": r["evidence"], "crop": str(p.relative_to(ROOT))})

    pilot_v = collections.Counter(r["cause"] for r in viol if r["pilot"])
    pilot_u = collections.Counter(r["cause"] for r in unc if r["pilot"])
    tri = {"base_sha256": real["log"]["base_sha256"], "method": real["log"],
           "real_counts": {"by_type": dict(sorted(types.items())), "unique_pairs_by_type": dict(sorted(uniq.items())),
                           "errors": sev.get("error", 0), "warnings": sev.get("warning", 0),
                           "unconnected": len(unc),
                           "capped_full_report": real["log"]["full"]},
           "causes": {c: LABEL[c] for c in PRECEDENCE}, "precedence": list(PRECEDENCE),
           "windows": names, "window_x_cause": {w: dict(tab_v[w]) for w in names},
           "unconnected_window_x_cause": {w: dict(tab_u[w]) for w in names},
           "type_x_cause": {t: dict(c) for t, c in sorted(by_type.items())},
           "pilot": {"window": PILOT, "violations_by_cause": dict(pilot_v), "unconnected_by_cause": dict(pilot_u),
                     "violations": sum(pilot_v.values()), "unconnected": sum(pilot_u.values())},
           "original_geometry": orig, "examples": ex, "rules": RULES, "estimate": estimate, "sliders": sliders,
           "worked_example_rv19": worked_example(), "open_net_questions": open_net_questions(),
           "renet": renet, "worklist": work, "rules_worklist": RULES_WORKLIST,
           "settings": settings_report(),
           "items_unmatched_to_transfer": board.unmatched,
           "records": recs}
    (T12 / "triage.json").write_text(json.dumps(tri, indent=1))
    write_md(tri, names)
    print(json.dumps({k: tri[k] for k in ("real_counts", "pilot", "estimate", "original_geometry")}, indent=1)[:6000])


def write_md(tri, names):
    rc_ = tri["real_counts"]
    L = ["# Task 12a — разбор нарушений DRC (база задачи 12)", "",
         f"База `work/t12/base.kicad_pcb`, sha256 `{tri['base_sha256']}`.", "",
         "## Настоящие счёты (без ограничения KiCad)", ""]
    capped = rc_["capped_full_report"]["types"]
    rows = [(t, capped.get(t, 0), n, rc_["unique_pairs_by_type"].get(t, n)) for t, n in rc_["by_type"].items()]
    rows.append(("unconnected_items", rc_["capped_full_report"]["unconnected"], rc_["unconnected"], ""))
    L += [_mdtable(rows, ["тип", "полный прогон (с ограничением)", "настоящий счёт", "уникальных пар"]), "",
          f"Ошибок (severity error): **{rc_['errors']}**, предупреждений: {rc_['warnings']}, "
          f"несоединённых: **{rc_['unconnected']}**.", "",
          "## Участок × причина (нарушения)", ""]
    causes = tri["precedence"]
    rows = [[w] + [tri["window_x_cause"][w].get(c, 0) for c in causes] + [sum(tri["window_x_cause"][w].values())]
            for w in names]
    rows.append(["всего"] + [sum(tri["window_x_cause"][w].get(c, 0) for w in names) for c in causes] +
                [sum(sum(tri["window_x_cause"][w].values()) for w in names)])
    L += [_mdtable(rows, ["участок"] + causes + ["всего"]), "", "## Участок × причина (несоединённые)", ""]
    rows = [[w] + [tri["unconnected_window_x_cause"][w].get(c, 0) for c in causes] +
            [sum(tri["unconnected_window_x_cause"][w].values())] for w in names]
    rows.append(["всего"] + [sum(tri["unconnected_window_x_cause"][w].get(c, 0) for w in names) for c in causes] +
                [sum(sum(tri["unconnected_window_x_cause"][w].values()) for w in names)])
    L += [_mdtable(rows, ["участок"] + causes + ["всего"]), "", "## Тип × причина", ""]
    rows = [[t] + [tri["type_x_cause"][t].get(c, 0) for c in causes] for t in tri["type_x_cause"]]
    L += [_mdtable(rows, ["тип"] + causes), "", "## Причины", ""]
    L += [f"- **{c}** — {tri['causes'][c]}" for c in causes]
    L += ["", "## Примеры", ""]
    for c in causes:
        L.append(f"### {c}")
        for e in tri["examples"][c]:
            ev = e["evidence"].get("drawing")
            dr = f"; рисунок: {ev['kind']}" + (f" {ev.get('gap_mm')} мм" if ev and "gap_mm" in ev else "") if ev else ""
            L.append(f"- ({e['loc'][0]:.2f}, {e['loc'][1]:.2f}) {e['type']}{' [пилот]' if e['pilot'] else ''}: "
                     f"{e['description']} — {' / '.join(e['items'])}{dr}. Кроп `{e['crop']}`")
        L.append(f"- Правило: {tri['rules'][c]}")
        L.append("")
    est = tri["estimate"]
    og = tri["original_geometry"]
    L += ["## Геометрия оригинала", "",
          f"Нарушений двух медных объектов: {og['pair_violations']}; из них оба объекта — медь рисунка или "
          f"площадка оставленной детали: {og['original_copper_pairs']}. Что на рисунке в этих местах: "
          f"{og['drawing_at_original_copper_pairs']} (joined — один кусок меди, silk — разрыв только линией "
          f"шелкографии, nocopper — на рисунке нет меди у одного из объектов).", "",
          f"clearance между медью рисунка: {og['original_copper_clearance']}; зазор на рисунке (шаг 0.1 мм) "
          f"{og['clearance_drawing_gap_hist_0.1mm']}, на плате {og['clearance_board_gap_hist_0.1mm']}; рисунок минус "
          f"плата: {og['drawing_minus_board_gap_mm']} мм (маска рисунка читает зазоры уже, чем векторная медь).", "",
          f"Причина «геометрия оригинала»: {og['original_geometry_violations']} нарушений; дефицит до 0.4 мм "
          f"{og['deficit_hist_mm']}; снимается местным сужением дорожек (ширина не меньше 0.3 / 0.25 мм): "
          f"{og['fixable_by_local_narrowing']}.", "",
          f"Скан всего рисунка: мест, где две разные медные области ближе 0.4 мм (не под шелкографией): "
          f"{og['drawing_scan']}; по участкам {og['drawing_scan_by_window']}.", "",
          "## Движки RV10–RV25", ""]
    rows = []
    for ref, d in tri["sliders"].items():
        rows.append((ref, d["fpid"], d["pads_with_foreign_copper"], len(d["pads"]),
                     "; ".join(f"{p['pad']}: {', '.join(p['foreign_nets'])}" for p in d["pads"] if p["foreign_nets"]),
                     len(d["fcu_items_under_body"])))
    L += [_mdtable(rows, ["движок", "посадочное место", "площадок с чужой медью", "площадок", "чужие цепи у площадок",
                          "F.Cu под корпусом"]), "",
          "## Пример подгонки RV19 (PTA3043: вывод 1 и движок крест-накрест, шина через новые площадки)", ""]
    wx = tri.get("worked_example_rv19")
    if wx:
        L += [f"Правки `{wx['adaptations']}` (3 записи: движок по F.Cu через переходное VW (386.2, 203.2) вне рамки и "
              f"сквозную площадку 2, F.Cu ниже торца рамки; шина J5-Pin_3 по F.Cu между переходными VA (384.5, 205.67) "
              f"и VB (399.55, 208.46) вне рамки; +5V от площадки 1 по B.Cu в полигон +5V). Проверка: {wx['check']}.",
              f"До: {wx['before']}; после: {wx['after']}. Осталось (отдельные места): "
              f"{'; '.join(' / '.join(x) for x in wx['after_left'])}. Кропы `{wx['crops'][0]}`, `{wx['crops'][1]}`.",
              ""]
    L += ["## Открытые вопросы по цепям движков (pots.json задачи 9b)", ""]
    L += [f"- {q['ref']} отверстие {q['orig_index']} ({q['expected_function']}) ({q['x']}, {q['y']}): медь {q['nets']} — "
          f"{q['status']}" for q in tri["open_net_questions"]]
    st = tri["settings"]
    L += ["", "## Настройки DRC и платы", "", f"Правила: {st['rules']}", "",
          f"Класс Default: {st['netclass_default']}; ширины {st['track_widths']}; via {st['via_dimensions']}; "
          f"setup: {st['pcb_setup']}; .kicad_dru: {st['dru']}.", ""]
    L += [f"- **{k}**: {v}" for k, v in st["proposal"].items()]
    L += ["", "## Правила по списку задачи 12 (worklist)", ""]
    L += [f"- **{k}**: {v}" for k, v in tri["rules_worklist"].items()]
    L += [""] + worklist_md(tri) + [""] + estimate_md(tri)
    (T12 / "triage.md").write_text("\n".join(L))


def headline_md(tri):
    rc_ = tri["real_counts"]
    cap = rc_["capped_full_report"]
    rows = [(t, cap["types"].get(t, 0), n, rc_["unique_pairs_by_type"].get(t, n)) for t, n in rc_["by_type"].items()]
    rows.append(("unconnected_items", cap["unconnected"], rc_["unconnected"], ""))
    return [f"Base `work/t12/base.kicad_pcb` sha256 `{tri['base_sha256']}`.", "",
            f"Real DRC errors **{rc_['errors']}**, warnings {rc_['warnings']}, unconnected **{rc_['unconnected']}** "
            f"(capped full run: {sum(v for t, v in cap['types'].items() if t in ERROR_TYPES)} errors, "
            f"{cap['unconnected']} unconnected).", "",
            _mdtable(rows, ["type", "capped full run", "real", "unique pairs"])]


ERROR_TYPES = ("clearance", "shorting_items", "hole_clearance", "solder_mask_bridge", "courtyards_overlap")


def estimate_md(tri):
    est = tri["estimate"]
    causes = list(PRECEDENCE[1:])
    m = est["method"]
    sd, pd = est["size_distribution"], est["pilot_size_distribution"]
    L = ["### Adaptation estimate (fix sites)", "",
         f"A site = violations / unconnected pairs linked by location (<= {m['link_mm']} mm) or a shared "
         f"{m['link_items']} (never a pad or zone), no site wider or taller than {m['cap_mm']} mm; its cause is the "
         "first of its records' causes in the priority order.", "",
         _mdtable([["whole board", est["sites_total"]] + [est["sites_by_cause"][c] for c in causes],
                   ["pilot x 200-300, y 150-222", est["pilot_sites_total"]] +
                   [est["pilot_sites_by_cause"][c] for c in causes],
                   ["errors + unconnected only (board)", est["error_sites_total"]] +
                   [est["error_sites_by_cause"][c] for c in causes],
                   ["errors + unconnected only (pilot)", est["error_sites_pilot_total"]] +
                   [est["error_sites_pilot_by_cause"][c] for c in causes],
                   ["sites containing the cause (board)", ""] + [est["sites_containing_cause"][c] for c in causes],
                   ["per-cause grouping (board)", est["per_cause_sites_total"]] +
                   [est["per_cause_sites"][c] for c in causes],
                   ["per-cause grouping (pilot)", est["per_cause_sites_pilot_total"]] +
                   [est["per_cause_sites_pilot"][c] for c in causes]],
                  ["", "sites"] + causes), "",
         "Records per site and site extent (larger bbox side):", "",
         _mdtable([["whole board", sd["sites"], sd["records"]] + list(sd["records_per_site"].values()) +
                   list(sd["extent_mm"].values()) + [sd["share_of_records_in_10_largest"]],
                   ["errors + unconnected only", est["error_size_distribution"]["sites"],
                    est["error_size_distribution"]["records"]] +
                   list(est["error_size_distribution"]["records_per_site"].values()) +
                   list(est["error_size_distribution"]["extent_mm"].values()) +
                   [est["error_size_distribution"]["share_of_records_in_10_largest"]],
                   ["pilot", pd["sites"], pd["records"]] + list(pd["records_per_site"].values()) +
                   list(pd["extent_mm"].values()) + [pd["share_of_records_in_10_largest"]]],
                  ["", "sites", "records"] + [f"{k} rec" for k in sd["records_per_site"]] +
                  [f"{k} mm" for k in sd["extent_mm"]] + ["share in 10 largest"]), "",
         f"Largest sites (board): {sd['largest']}.", "",
         f"Records that sit in a site whose cause is another one (absorbed): "
         f"{est['records_in_sites_of_another_cause']}.", "",
         f"Re-net list (every non-assigned union any record touches): {est['renet']['unions']} unions, "
         f"{est['renet']['by_decision']}; {est['renet']['only_under_part_or_connector']} of them appear only under "
         f"part_pinout / connector_shift; pilot {est['renet']['pilot']} {est['renet']['pilot_by_decision']}.", ""]
    return L


def worklist_md(tri):
    w = tri["worklist"]
    L = ["### Worklist data (board mm, uuids of the frozen base)", ""]
    rows = []
    for ref, e in w["pta_crossing"].items():
        rows.append((ref, e["frame"], e["pin1"]["old_hole"], e["pin1"]["new_pad"], e["pin2"]["old_hole"],
                     e["pin2"]["new_pad"], e["pin1"]["gate"] + "/" + e["pin2"]["gate"] if e["pin1"]["gate"] else "",
                     ", ".join(f"{k} x{v}" for k, v in e["foreign_nets_on_pads_1_2"].items())))
    L += ["PTA crossings:", "", _mdtable(rows, ["ref", "frame (x0 y0 x1 y1)", "pin-1 old hole", "pad 1",
                                                "wiper old hole", "pad 2", "gate 1/2", "foreign copper on pads 1/2"]),
          ""]
    s23 = w["s2_s3"]
    L += [f"S2/S3: {len(s23)} function pins, link {min(x['link_mm'] for x in s23)}-"
          f"{max(x['link_mm'] for x in s23)} mm; gate {dict(collections.Counter(x['gate'] for x in s23))}.", ""]
    L += ["RV12 pad crossings: " + "; ".join(f"{x['pad']} <- {x['net']} {x['start']}->{x['end']} w{x['width']} "
                                             f"(gap {x['gap_mm']}, {x['uuid'][:8]})" for x in w["rv12_pad_crossings"]), ""]
    for k, v in w["r51"].items():
        L.append(f"R51 {k}: old hole {v['old_hole']} copper {v['copper_nets']} -> pad {v['new_pad']} ({v['pad_net']}); "
                 f"copper there {v['copper_at_hole']}" + (f"; jumper 12 items {[u[:8] for u in v['jumper12_items']]}"
                                                          if "jumper12_items" in v else ""))
    l1 = w["l1"]
    L += ["", f"L1 (Net-(Q41-B)): {l1['records']} records {l1['by_type']}, causes {l1['by_cause']}, "
              f"clearances fixable by narrowing to 0.3 mm {l1['clearance_fixable_by_narrowing_to_0.3']}, clearance gaps "
              f"{l1['clearance_gap_hist']}; smallest {l1['min_gap']['gap_mm'] if l1['min_gap'] else None} mm at "
              f"{l1['min_gap']['loc'] if l1['min_gap'] else None}.", ""]
    j = w["j11b"]
    L += [f"j11b: via {j['via'][:8]} at {j['at']} ({j['net'] or 'no net'}), gaps {j['gap_to']}." if j else
          "j11b: none (J7 left the board in Task 5h).", ""]
    for r in w["r38"]:
        nk = (r["neck"] or {}).get("neck")
        L.append(f"R38 union {r['union']} {r['from']} -> {r['to']}: neck {nk}")
    L += ["", "Connector rows (pad minus original contact, mm): " +
          "; ".join(f"{k} {v['contacts']} dx {v['dx_mm']} dy {v['dy_mm']} order kept {v['order_kept']}, "
                    f"{v['links']}" + (f" (rise {v['fan_rise_needed_mm']} mm)" if v["links"] == "fan" else "")
                    for k, v in w["connector_rows"].items()), "",
          "Unanchored strips, kept pad minus registered drawn hole: " +
          "; ".join(f"{k}: {v['pads']} pads, median {v['median_mm']}, MAD {v['mad_mm']}"
                    for k, v in w["unanchored_residuals"].items()), ""]
    return L


def rules_md(tri):
    L = ["Per cause (priority order):", ""]
    L += [f"- **{c}**: {tri['rules'][c]}" for c in PRECEDENCE]
    L += ["", "Task 12 worklist items:", ""]
    L += [f"- **{k}**: {v}" for k, v in tri["rules_worklist"].items()]
    return L


def causes_md(tri):
    names = tri["windows"]
    causes = tri["precedence"]
    v = collections.defaultdict(collections.Counter)
    for r in tri["records"]:
        if r["kind"] == "violation":
            v[r["cause"]][r["severity"]] += 1
    rows = [(c, v[c].get("error", 0), v[c].get("warning", 0), sum(v[c].values())) for c in causes]
    rows.append(("total", sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows)))
    L = ["Violations by cause:", "", _mdtable(rows, ["cause", "errors", "warnings", "total"]), "",
         "Window x cause, violations (errors and warnings):", ""]
    t = [[w] + [tri["window_x_cause"][w].get(c, 0) for c in causes] + [sum(tri["window_x_cause"][w].values())]
         for w in names]
    t.append(["total"] + [sum(tri["window_x_cause"][w].get(c, 0) for w in names) for c in causes] +
             [sum(sum(tri["window_x_cause"][w].values()) for w in names)])
    L += [_mdtable(t, ["window"] + causes + ["total"]), "", "Window x cause, unconnected items:", ""]
    t = [[w] + [tri["unconnected_window_x_cause"][w].get(c, 0) for c in causes] +
         [sum(tri["unconnected_window_x_cause"][w].values())] for w in names]
    t.append(["total"] + [sum(tri["unconnected_window_x_cause"][w].get(c, 0) for w in names) for c in causes] +
             [sum(sum(tri["unconnected_window_x_cause"][w].values()) for w in names)])
    p = tri["pilot"]
    L += [_mdtable(t, ["window"] + causes + ["total"]), "",
          f"Pilot window: {p['violations']} violations {p['violations_by_cause']}, {p['unconnected']} unconnected "
          f"{p['unconnected_by_cause']}.", "",
          f"Original geometry: {tri['original_geometry']['original_geometry_violations']} violations, fixable by "
          f"local narrowing {tri['original_geometry']['fixable_by_local_narrowing']}.", ""]
    return L


BLOCKS = {"headline": headline_md, "causes": causes_md, "estimate": estimate_md, "worklist": worklist_md,
          "rules": rules_md}


def report_cli(path):
    """Replace every <!-- drc_triage:BEGIN name --> ... <!-- drc_triage:END name --> block of a report with text
    generated from work/t12/triage.json, so the numbers in the report cannot drift from the artefacts."""
    tri = json.loads((T12 / "triage.json").read_text())
    p = pathlib.Path(path)
    text = p.read_text()
    n = 0
    for name, fn in BLOCKS.items():
        pat = re.compile(rf"(<!-- drc_triage:BEGIN {name} -->\n).*?(<!-- drc_triage:END {name} -->)", re.S)
        text, k = pat.subn(lambda m: m.group(1) + "\n".join(fn(tri)) + "\n" + m.group(2), text)
        n += k
    p.write_text(text)
    print(f"{p.name}: {n} block(s) regenerated from triage.json (base {tri['base_sha256'][:8]})")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("measure", "classify", "crop", "report"):
        raise SystemExit(__doc__)
    if sys.argv[1] == "measure":
        measure(sys.argv[2] if len(sys.argv) > 2 else T12 / "base.kicad_pcb")
    elif sys.argv[1] == "classify":
        classify()
    elif sys.argv[1] == "report":
        report_cli(sys.argv[2])
    else:
        crop_cli(sys.argv[2:])
