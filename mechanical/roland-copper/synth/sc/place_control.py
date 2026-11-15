"""Task C-2: control board footprints (sh101-control) on their Roland places of page 8 (frame roland_mm, the lower direct
copy of 052H398-1) and the composition of control-orig.

Inputs: work/place/control_footprints.json (tools/place_control.py, pcbnew on a temp copy of the control board),
data/control/{holes_mm,holes,outline_mm,pair_mm,wire_pads,ref1_link}.json (Task C-0 / C-1), data/roland_warp.json,
roland-copper/holes-curated.json and roland-copper/work/holes.json (old ref1 tables in rc_mm; C-0: "union of page-8
holes and the curated table"), the page-8 scan.

Two kinds of parts:
  * panel parts (RV9-RV25, S2, S3, S6, S7, SW4, SW5): their modern parts have other pins than the Roland originals
    (PTA3043 / PTL30 sliders, PTV09, Grayhill 56DP30, C&K L102 / L203), so they are placed by their actuator, as on the
    current control board (rc.axes, rulings R17 / R48): slider mid-travel point on the Roland body centre (lug line +
    drawn outline, holes-curated "bodies"), rotary shaft on the circle of the 12 Roland ring pins, slide switch actuator
    on the centroid of the 4 Roland lugs, RV9 on the Roland body circle.  The orientation of the current board is kept.
    Their pins are reported against the Roland pin holes ("other pins").
  * every other part (R, C, D, Q, U): the 5b engine (sc.place): prediction from the current board through C-0's
    board_mm -> roland_mm affine plus a local kernel correction, hypotheses "pin on hole", rounds with a shrinking
    radius, one hole serves one part, faint drill dots on the scan, other pitch, final pose by rc.deviation.best_fit.

Conventions: rot_cw is rc.deviation's clockwise angle; kicad_rot = (-rot_cw) % 360 goes to SetOrientationDegrees;
x, y is the footprint origin (KiCad position) in roland_mm.

    ../.venv/bin/python -m sc.place_control      (also called by tools/place_control.py)
"""
import hashlib
import json
import math
import pathlib
import re
from collections import Counter

import numpy as np
from scipy.optimize import linear_sum_assignment

from . import place as pl

SYNTH = pathlib.Path(__file__).resolve().parents[1]
RC_ROOT = SYNTH.parent
REPO = SYNTH.parents[2]
DATA, WORK = SYNTH / "data", SYNTH / "work"
CDATA = DATA / "control"
FOOTPRINTS_JSON = WORK / "place" / "control_footprints.json"
HOLES_MM_JSON = CDATA / "holes_mm.json"
HOLES_PX_JSON = CDATA / "holes.json"
OUTLINE_JSON = CDATA / "outline_mm.json"
PAIR_MM_JSON = CDATA / "pair_mm.json"
WIRE_PADS_JSON = CDATA / "wire_pads.json"
REF1_LINK_JSON = CDATA / "ref1_link.json"
WARP_JSON = DATA / "roland_warp.json"
CURATED_JSON = RC_ROOT / "holes-curated.json"
AUTO_JSON = RC_ROOT / "work" / "holes.json"
PLACEMENT_JSON = CDATA / "placement.json"
VARIANTS_JSON = CDATA / "variants.json"
OVERLAY_PNG = WORK / "control-placement-overlay.png"

PIN_TOL, CENTRE_TOL, ROT_TOL = pl.PIN_TOL, pl.CENTRE_TOL, pl.ROT_TOL
WIRE_PAD_EXCL = 0.6        # mm, a hole this close to a ribbon pad (ctrl_pad_mm) belongs to the pad
MOUNT_EXCL = 1.0           # mm, ... to a CMH ring
DUP = 0.25                 # mm, the same hole in two sources
CLAIM_TOL = 0.3            # mm, pre-claim of a pool hole for a panel target / jumper end
KIND_RANK = {"hole": 0, "curated": 1, "grid": 1, "unclear": 2, "auto": 3, "scan_peak": 4}
TAB_BOX = (50.0, 257.0, 90.0, 300.0)   # roland_mm: the S1 / D37 tab of the control board (C-0)
# Parts whose place on the current board is NOT their Roland place: prediction from the Roland place instead (rc_mm).
# C64: mechanical/service-manual-check/README.md "C63 и C64 добавлены": on 052H398-1 between MOD and KYBD at
# (415.5, 177.9); on the Eurorack board moved 15 mm right because the PTA3043 bodies leave a 3.6 mm gap there.
# C-2b (R16, user decision): C64 is NOT put on the Roland place; it moves "as on the current control board": the
# current-board place shifted by the offset that RV21 has between the current board and Roland (C64_ANCHOR).  It is
# placed explicitly (kind "moved"), not by the hole search: the new place has no Roland holes.
C64_ANCHOR = "RV21"
PRED_RC_OVERRIDE = {}
MOVED = ("C64",)
MASK_NPZ = WORK / "control" / "mask.npz"

SLIDERS = [f"RV{i}" for i in range(10, 26)]
PANEL = set(SLIDERS) | {"RV9", "S2", "S3", "S6", "S7", "SW4", "SW5"}
# local actuator point of each panel footprint (roland-copper tools/apply_sliders30.py CENTRE: mid-travel F.Fab tick;
# tools/apply_footprints.py: PTV09 shaft, Grayhill shaft, C&K actuator at the origin)
CENTRE_LOCAL = {"Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5": (21.75, 1.75),
                "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5_Lug2.2": (21.75, 1.75),
                "Potentiometer_Bourns_PTL30_Single_Slide_LED": (20.0, 1.25)}
LEVER_LOCAL = (1.0, 0.0)
PANEL_WHY = {
    "slider": ("движок Bourns {mpn}: корпус 45 × 9 мм против ALPS 38 × 7 мм у Roland, выводы и лапки в других местах; "
               "середина хода и ось рычага — на корпусе Roland (правило R48: линия лапок + нарисованный контур)"),
    "RV9": ("Bourns PTV09A вместо поворотного потенциометра Roland (пазы, не круглые отверстия); вал — на центре "
            "окружности корпуса Roland (правило R17)"),
    "rotary": ("Grayhill 56DP30 вместо галетного переключателя Roland (кольцо из 12 выводов + 3 внутренних); вал — "
               "на центре окружности 12 выводов Roland (правило R17)"),
    "slide": ("C&K {mpn} вместо движкового переключателя Roland (у Roland ряды 4.0 мм и 4 лапки); рычаг — на "
              "центре 4 лапок Roland (правило R17)"),
}
PANEL_MPN = {"SW4": "L203", "SW5": "L203", "S7": "L203", "S6": "L102"}


# ------------------------------------------------------------------------------------------------ helpers

def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def rel(p):
    p = pathlib.Path(p).resolve()
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def load_json(p):
    return json.loads(pathlib.Path(p).read_text())


def affine_apply(M, pts):
    M = np.asarray(M, float)
    pts = np.asarray(pts, float).reshape(-1, 2)
    return pts @ M[:, :2].T + M[:, 2]


def affine_direction(M, deg):
    """Direction (deg, atan2(dy, dx), y down) of a vector after the linear part of M."""
    v = np.array([math.cos(math.radians(deg)), math.sin(math.radians(deg))])
    w = np.asarray(M, float)[:, :2] @ v
    return math.degrees(math.atan2(w[1], w[0]))


def wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


def fp_name(fpid):
    return fpid.split(":", 1)[-1]


def pin_pads(fp):
    """Pads that are pins or plated lugs (NPTH dropped), in the order of the footprint."""
    return [q for q in fp["pads"] if not q.get("npth")]


def group_of(ref):
    m = re.match(r"[A-Z]+", ref)
    g = m[0] if m else ref
    return "S/SW" if g in ("S", "SW") else g


# ------------------------------------------------------------------------------------------------ pool

def build_pool(holes, extra, wire_xy=(), mount_xy=()):
    """holes: page-8 records {"id", "class", "why", "xy_mm"} (class 'hole' only is used); extra: [(id, kind, xy)]
    (grid / unclear / curated / auto).  Holes near a ribbon pad or a mounting ring are dropped, duplicates within
    DUP keep the stronger kind.  Returns (pl.HolePool, dropped)."""
    xy, kind, ids, dropped = [], [], [], []
    wpc = np.asarray(wire_xy, float).reshape(-1, 2)
    mh = np.asarray(mount_xy, float).reshape(-1, 2)

    def add(q, k, i, why=None):
        q = np.asarray(q, float)
        if len(wpc) and np.min(np.hypot(*(wpc - q).T)) < WIRE_PAD_EXCL:
            dropped.append({"id": i, "kind": k, "why": "wire pad"})
            return
        if why == "mounting ring" or (len(mh) and np.min(np.hypot(*(mh - q).T)) < MOUNT_EXCL):
            dropped.append({"id": i, "kind": k, "why": "mounting ring"})
            return
        xy.append(q)
        kind.append(k)
        ids.append(i)

    for h in holes:
        if h.get("class") == "hole":
            add(h["xy_mm"], "hole", h["id"], h.get("why"))
    for i, k, q in extra:
        add(q, k, i)
    keep, pts = [], []
    for j in sorted(range(len(xy)), key=lambda j: KIND_RANK[kind[j]]):
        if pts and np.min(np.hypot(*(np.array(pts) - xy[j]).T)) < DUP:
            dropped.append({"id": ids[j], "kind": kind[j], "why": "duplicate of a stronger candidate"})
            continue
        pts.append(xy[j])
        keep.append(j)
    keep.sort()
    return pl.HolePool([xy[j] for j in keep], [kind[j] for j in keep], [ids[j] for j in keep]), dropped


def claim_near(pool, pts, owner, tol=CLAIM_TOL):
    """Claim for owner the nearest free pool hole of each point (within tol).  Returns the claimed indices."""
    got = []
    for q in np.asarray(pts, float).reshape(-1, 2):
        j, d = pool.nearest(q, tol, me=owner)
        if j is not None:
            pool.claim([j], owner)
            got.append(j)
    return got


def curated_extra(cur, auto, M):
    """The old ref1 tables (rc_mm) in roland_mm: automatic holes without 'remove', 'add', parts / lugs / jumper
    ends (contacts are wire pads and are left out).  Returns [(id, kind, xy)] plus {panel ref: {pins, lugs}} and
    jumper ends."""
    removed = [(r["x"], r["y"]) for r in cur.get("remove", [])]
    out = []
    for k, h in enumerate(auto):
        if any(math.hypot(h["x"] - x, h["y"] - y) <= 0.5 for x, y in removed):
            continue
        out.append((f"auto{k}", "auto", affine_apply(M, [(h["x"], h["y"])])[0]))
    for k, a in enumerate(cur.get("add", [])):
        out.append((f"add{k}", "curated", affine_apply(M, [(a["x"], a["y"])])[0]))
    for key in ("parts", "lugs"):
        for ref, ps in cur[key].items():
            for k, q in enumerate(ps):
                out.append((f"{key[:-1]}-{ref}-{k}", "curated", affine_apply(M, [q])[0]))
    jumpers = []
    for k, j in enumerate(cur.get("jumpers", [])):
        ends = affine_apply(M, [j["a"], j["b"]])
        jumpers.append({"id": j["id"], "ends": ends})
        for e, q in zip("ab", ends):
            out.append((f"jumper{k}{e}", "curated", q))
    return out, jumpers


# ------------------------------------------------------------------------------------------------ panel parts

def panel_pose(fp, centre_roland, centre_local):
    """Footprint origin so that the local actuator point lands on centre_roland; orientation of the current board."""
    kicad_rot = fp["rot"] % 360.0
    rot = (-kicad_rot) % 360.0
    pos = np.asarray(centre_roland, float) - pl.rot_cw([centre_local], rot)[0]
    local = np.array([[q["lx"], q["ly"]] for q in pin_pads(fp)], float)
    P = pl.rot_cw(local, rot) + pos
    return {"x": float(pos[0]), "y": float(pos[1]), "kicad_rot": kicad_rot, "rot_cw": rot,
            "pins_xy": P.tolist()}


def panel_axis(ref, cur, M):
    """Roland actuator of a panel part in roland_mm: {'kind', 'centre', 'direction'?, 'source', ...}."""
    from rc import axes
    if ref in SLIDERS:
        b = cur["bodies"]["parts"][ref]
        return {"kind": "lever", "centre": affine_apply(M, [b["centre"]])[0].tolist(),
                "direction": affine_direction(M, b["direction_deg"]),
                "source": "holes-curated bodies (Task 5d, R48): lug line, body centre from the drawn outline"}
    a = axes.axis_for(ref, cur, cur["parts"])
    out = {"kind": a["kind"], "centre": affine_apply(M, [a["centre"]])[0].tolist(), "source": a["source"]}
    if "rms" in a:
        out["circle_rms_mm"] = round(a["rms"], 4)
        out["radius_mm"] = round(a["radius"], 3)
    return out


def match_targets(P, T):
    """Optimal pin -> target assignment; distances per pin (nan for pins without a target)."""
    P = np.asarray(P, float).reshape(-1, 2)
    T = np.asarray(T, float).reshape(-1, 2)
    d = np.full(len(P), np.nan)
    pair = [None] * len(P)
    if len(P) and len(T):
        D = np.linalg.norm(P[:, None] - T[None], axis=2)
        r, c = linear_sum_assignment(D)
        for i, j in zip(r, c):
            d[i], pair[i] = D[i, j], int(j)
    return d, pair


def slider_line(cur, M):
    """C-2b (R16): the common y of the 16 slider axes ("на одну линию", like the slots of the panel).
    Midrange of the drawn mid-travel y: it minimises the largest shift (median would leave 0.66 mm for RV10)."""
    ys = [panel_axis(r, cur, M)["centre"][1] for r in SLIDERS]
    return {"y": float((min(ys) + max(ys)) / 2.0), "min": float(min(ys)), "max": float(max(ys)),
            "median": float(np.median(ys)), "mean": float(np.mean(ys))}


def place_panel(fp, cur, M, pool, roland_pins, roland_lugs, y_line=None):
    ref = fp["ref"]
    ax = panel_axis(ref, cur, M)
    align = None
    if y_line is not None and ref in SLIDERS:
        y_drawn = ax["centre"][1]
        ax["centre"] = [ax["centre"][0], y_line]
        ax["centre_drawn_y"] = round(float(y_drawn), 4)
        align = {"y_line": round(float(y_line), 4), "drawn_y": round(float(y_drawn), 4),
                 "shift_mm": round(float(y_line - y_drawn), 4)}
    name = fp_name(fp["fpid"])
    centre_local = CENTRE_LOCAL.get(name, (0.0, 0.0))
    pose = panel_pose(fp, ax["centre"], centre_local)
    pads = pin_pads(fp)
    is_pin = [str(q["num"]) not in ("",) and not str(q["num"]).startswith("MH") for q in pads]
    P = np.array(pose["pins_xy"])
    pin_idx = [i for i, f in enumerate(is_pin) if f]
    lug_idx = [i for i, f in enumerate(is_pin) if not f]
    dp, pairp = match_targets(P[pin_idx], roland_pins)
    dl, pairl = match_targets(P[lug_idx], roland_lugs) if len(roland_lugs) and lug_idx else (np.array([]), [])
    pins = []
    for k, (i, q) in enumerate(zip(range(len(pads)), pads)):
        rec = {"num": str(q["num"]), "x": round(float(P[i][0]), 4), "y": round(float(P[i][1]), 4),
               "role": "pin" if is_pin[i] else "lug", "own_hole": False}
        if is_pin[i]:
            kk = pin_idx.index(i)
            rec.update(dev=None if np.isnan(dp[kk]) else round(float(dp[kk]), 4),
                       roland_target=None if pairp[kk] is None else int(pairp[kk]))
        else:
            kk = lug_idx.index(i)
            if len(dl) and not np.isnan(dl[kk]):
                rec.update(dev=round(float(dl[kk]), 4), roland_lug=int(pairl[kk]))
            else:
                rec.update(dev=None)
        pins.append(rec)
    rot_err = None
    if ax["kind"] == "lever":
        d = pl.rot_cw([LEVER_LOCAL], pose["rot_cw"])[0]
        placed_dir = math.degrees(math.atan2(d[1], d[0]))
        rot_err = (ax["direction"] - placed_dir + 90.0) % 180.0 - 90.0
        lugs = np.asarray(roland_lugs, float)
        u = np.array([math.cos(math.radians(placed_dir)), math.sin(math.radians(placed_dir))])
        n = np.array([-u[1], u[0]])
        ax["lug_line_err_mm"] = round(float(max(abs(np.dot(l - ax["centre"], n)) for l in lugs)), 4) \
            if len(lugs) else None
    if ref in SLIDERS:
        mpn = "PTL30" if "PTL30" in name else "PTA3043"
        why = PANEL_WHY["slider"].format(mpn=mpn)
    elif ref == "RV9":
        why = PANEL_WHY["RV9"]
    elif ref in ("S2", "S3"):
        why = PANEL_WHY["rotary"]
    else:
        why = PANEL_WHY["slide"].format(mpn=PANEL_MPN[ref])
    pin_devs = [r["dev"] for r in pins if r["role"] == "pin" and r["dev"] is not None]
    lug_devs = [r["dev"] for r in pins if r["role"] == "lug" and r["dev"] is not None]
    reason = (why + f"; выводы до {max(pin_devs):.2f} мм от отверстий Roland" if pin_devs else why)
    if align:
        reason += (f"; ось на общей линии y {align['y_line']:.3f} (R16), сдвиг {align['shift_mm']:+.3f} мм "
                   "от рисунка Roland")
    if lug_devs:
        reason += f", лапки до {max(lug_devs):.2f} мм"
    used = {pairp[k] for k in range(len(pin_idx)) if pairp[k] is not None}
    missing = len(roland_pins) - len(used)
    if missing > 0:
        reason += f"; отверстий Roland без вывода: {missing}"
    claimed = claim_near(pool, list(roland_pins) + list(roland_lugs), ref)
    return {"ref": ref, "roland_ref": pl.roland_ref(ref), "value": fp["value"], "fpid": fp["fpid"], "side": fp["side"],
            "kind": "panel", "status": "other_pins", "reason": reason,
            "value_mm": round(float(max(pin_devs)), 3) if pin_devs else None,
            "x": round(pose["x"], 4), "y": round(pose["y"], 4), "kicad_rot": round(pose["kicad_rot"], 6),
            "rot_cw": round(pose["rot_cw"], 6), "board_xy": [fp["x"], fp["y"]],
            "board_kicad_rot": round(fp["rot"] % 360.0, 6), "actuator": ax, "centre_local": list(centre_local),
            "centroid": [round(float(c), 4) for c in P.mean(axis=0)],
            "n_pins": len(pin_idx), "n_found": 0, "n_roland_pins": len(roland_pins), "n_roland_lugs": len(roland_lugs),
            "centre_err_mm": 0.0, "centre_err_kind": "actuator on the Roland actuator (by construction)",
            "rot_err_deg": None if rot_err is None else round(rot_err, 3),
            "max_pin_dev_mm": round(float(max(pin_devs)), 4) if pin_devs else None,
            "max_lug_dev_mm": round(float(max(lug_devs)), 4) if lug_devs else None,
            "align": align, "pool_holes_claimed": [pool.ids[j] for j in claimed], "pins": pins}


# ------------------------------------------------------------------------------------------------ moved parts (C64)

def mask_clearance(pins_xy, mm_to_px, radius_mm=2.5):
    """Copper (work/control/mask.npz, scan_px) near the pins of a moved part: distance pin -> nearest copper pixel,
    and the copper fraction of the body circle (radial capacitor 5 mm).  None if the pin is outside the mask."""
    import cv2
    z = np.load(MASK_NPZ)
    cu, org = z["copper"], z["origin"]
    px_mm = 0.12144
    dist = cv2.distanceTransform((~cu).astype(np.uint8), cv2.DIST_L2, 5)
    px = mm_to_px(pins_xy) - org
    pin_clear = []
    for x, y in px:
        xi, yi = int(round(x)), int(round(y))
        ok = 0 <= yi < cu.shape[0] and 0 <= xi < cu.shape[1]
        pin_clear.append(round(float(dist[yi, xi]) * px_mm, 3) if ok else None)
    c = px.mean(axis=0)
    r = radius_mm / px_mm
    y0, x0 = int(round(c[1])), int(round(c[0]))
    R = int(math.ceil(r))
    sub = cu[y0 - R:y0 + R + 1, x0 - R:x0 + R + 1]
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    circ = (xx ** 2 + yy ** 2) <= r * r
    frac = float((sub & circ[:sub.shape[0], :sub.shape[1]]).sum() / circ.sum()) if sub.size else None
    return {"pin_to_copper_mm": pin_clear, "body_circle_copper_frac": None if frac is None else round(frac, 3),
            "body_diameter_mm": 2 * radius_mm}


def place_moved(fp, anchor_fp, anchor_rec, pool, mask_check=None):
    """Footprint fp at its current-board place shifted by the offset that the anchor slider has between the current
    board and Roland (the anchor's actuator point on the board vs its final Roland actuator); orientation kept."""
    name = fp_name(anchor_fp["fpid"])
    cl = CENTRE_LOCAL[name]
    rot_a = (-(anchor_fp["rot"] % 360.0)) % 360.0
    board_act = pl.rot_cw([cl], rot_a)[0] + (anchor_fp["x"], anchor_fp["y"])
    off = np.asarray(anchor_rec["actuator"]["centre"], float) - board_act
    kicad_rot = fp["rot"] % 360.0
    rot = (-kicad_rot) % 360.0
    pos = np.array([fp["x"], fp["y"]], float) + off
    pads = pin_pads(fp)
    local = np.array([[q["lx"], q["ly"]] for q in pads], float)
    P = pl.rot_cw(local, rot) + pos
    pins = [{"num": str(q["num"]), "x": round(float(p[0]), 4), "y": round(float(p[1]), 4), "hole": None,
             "kind": "moved", "dev": None, "own_hole": False} for q, p in zip(pads, P)]
    rec = {"ref": fp["ref"], "roland_ref": pl.roland_ref(fp["ref"]), "value": fp["value"], "fpid": fp["fpid"],
           "side": fp["side"], "status": "moved",
           "reason": (f"решение R16: как на нынешней control (справа от {anchor_rec['ref']} у узла KYBD), смещение "
                      f"{anchor_rec['ref']} между нынешней control и Roland: ({off[0]:+.3f}, {off[1]:+.3f}) мм; "
                      "отверстий Roland на этом месте нет — медь подгоняется (C-4)"),
           "value_mm": None, "x": round(float(pos[0]), 4), "y": round(float(pos[1]), 4),
           "kicad_rot": round(kicad_rot, 6), "rot_cw": round(rot, 6), "rot_changed": False,
           "centroid": [round(float(c), 4) for c in P.mean(axis=0)], "pred_centre": None, "pred_dist_mm": None,
           "n_pins": len(pads), "n_found": 0, "centre_err_mm": None, "rot_err_deg": None, "rot_span_mm": None,
           "rot_sigma_deg": None, "rot_within_noise": None, "max_pin_dev_mm": None, "ambiguous_mm": None,
           "best_fit_max_dev_mm": None, "pins": pins, "board_xy": [fp["x"], fp["y"]],
           "board_kicad_rot": round(kicad_rot, 6), "kind": "moved",
           "moved": {"anchor": anchor_rec["ref"], "offset_mm": [round(float(off[0]), 4), round(float(off[1]), 4)],
                     "anchor_board_actuator": [round(float(board_act[0]), 4), round(float(board_act[1]), 4)],
                     "anchor_roland_actuator": [round(float(v), 4) for v in anchor_rec["actuator"]["centre"]],
                     "old_roland_place_rc_mm": [415.5, 177.9],
                     "mask_check": mask_check([[r["x"], r["y"]] for r in pins]) if mask_check else None}}
    return rec


# ------------------------------------------------------------------------------------------------ S1 / D37 tab

def find_s1(holes, box=TAB_BOX, line_tol=0.3, gap_max=3.0, min_n=5):
    """The longest straight row of holes (spacing <= gap_max) inside box: the pin row of the Roland S1 POWER.
    Returns {"holes", "n_holes", "pitch_mm", "row_angle_deg" (direction of increasing y), "centre", "others"}."""
    x0, y0, x1, y1 = box
    cand = [h for h in holes if h.get("class") == "hole" and h.get("why") != "mounting ring"
            and x0 <= h["xy_mm"][0] <= x1 and y0 <= h["xy_mm"][1] <= y1]
    P = np.array([h["xy_mm"] for h in cand], float).reshape(-1, 2)
    best = None
    for a in range(len(P)):
        for b in range(a + 1, len(P)):
            u = P[b] - P[a]
            if np.linalg.norm(u) < 1e-6:
                continue
            u = u / np.linalg.norm(u)
            n = np.array([-u[1], u[0]])
            on = [k for k in range(len(P)) if abs(np.dot(P[k] - P[a], n)) <= line_tol]
            t = sorted(on, key=lambda k: np.dot(P[k] - P[a], u))
            # longest chain with gaps <= gap_max
            chains, cur = [], [t[0]]
            for k in t[1:]:
                if np.dot(P[k] - P[cur[-1]], u) <= gap_max:
                    cur.append(k)
                else:
                    chains.append(cur)
                    cur = [k]
            chains.append(cur)
            ch = max(chains, key=len)
            if best is None or len(ch) > len(best):
                best = ch
    if best is None or len(best) < min_n:
        return None
    Q = P[best]
    c = Q.mean(axis=0)
    _, _, vt = np.linalg.svd(Q - c)
    u = vt[0] if vt[0][1] >= 0 else -vt[0]
    order = sorted(best, key=lambda k: np.dot(P[k] - c, u))
    Q = P[order]
    t = (Q - c) @ u
    pitch = float((t[-1] - t[0]) / (len(t) - 1))
    resid = (Q - c) @ np.array([-u[1], u[0]])
    return {"holes": [{"id": cand[k]["id"], "xy_mm": [round(float(v), 4) for v in P[k]]} for k in order],
            "n_holes": len(order), "pitch_mm": round(pitch, 4),
            "gaps_mm": [round(float(g), 3) for g in np.diff(t)],
            "row_angle_deg": round(math.degrees(math.atan2(u[1], u[0])), 3),
            "line_rms_mm": round(float(np.sqrt(np.mean(resid ** 2))), 4),
            "centre": [round(float(v), 4) for v in c],
            "others": [{"id": cand[k]["id"], "xy_mm": cand[k]["xy_mm"]} for k in range(len(cand)) if k not in best]}


# ------------------------------------------------------------------------------------------------ wire pads

def wire_pads_orig(contacts, wire_pads):
    """51 ribbon pads of control-orig at the measured Roland positions (pair_mm.json ctrl_pad_mm; R13: no common
    grid, no group shift).  Pad size and drill: C-1 estimates."""
    wp = {p["roland_no"]: p for p in wire_pads}
    out = []
    for c in contacts:
        n = c["roland_no"]
        w = wp.get(n, {})
        out.append({"ref": f"P{n}", "id": w.get("id", f"control-wpad-{n}"), "roland_no": n, "group": c["group"],
                    "xy_roland": c["ctrl_pad_mm"], "coordinate_status": c.get("ctrl_pad_status"),
                    "c1_coordinate_status": w.get("coordinate_status"),
                    "d_mm": w.get("d_mm"), "drill_mm": w.get("drill_mm"), "shape": "round (кольцо с отверстием)",
                    "shape_status": "оценка (C-1)", "replaces": w.get("control_pin")})
    return out


# ------------------------------------------------------------------------------------------------ run

def s1_inputs():
    """Input files of the S1 placement (Task C-3b): the module, the footprint, the copper pieces."""
    from . import s1_control
    return tuple(p for p in (pathlib.Path(s1_control.__file__), s1_control.FP_FILE, s1_control.JOINS_NPZ) if p.exists())


def run(log=print, write=True, images=True):
    from . import geom
    from .euro import similarity_matrix
    from .register import load_warp

    fps = load_json(FOOTPRINTS_JSON)
    hm = load_json(HOLES_MM_JSON)
    hp = load_json(HOLES_PX_JSON)
    outline = load_json(OUTLINE_JSON)
    pair = load_json(PAIR_MM_JSON)
    wire = load_json(WIRE_PADS_JSON)
    link = load_json(REF1_LINK_JSON)
    cur = load_json(CURATED_JSON)
    auto = load_json(AUTO_JSON)
    warp = load_warp(WARP_JSON)
    A, t = similarity_matrix(warp)
    Ai = np.linalg.inv(A)
    px_mm = float(math.sqrt(abs(np.linalg.det(A))))

    def mm_to_px(q):
        return (np.asarray(q, float).reshape(-1, 2) - t) @ Ai.T

    def px_to_mm(q):
        return np.asarray(q, float).reshape(-1, 2) @ A.T + t

    M_rc = np.array(link["rc_mm_to_roland_mm"], float)
    M_board = np.array(link["board_mm_to_roland_mm"], float)

    # ---- pool
    wire_xy = [c["ctrl_pad_mm"] for c in pair["contacts"]]
    mount_xy = [m["xy_mm"] for m in outline["mounting_holes"]]
    extra = [(g["id"], "grid", g["xy_mm"]) for g in hm["grid_candidates"]]
    unc = [c for c in hp["candidates"] if c.get("class") == "unclear"]
    if unc:
        q = warp.apply(np.array([[c["x"], c["y"]] for c in unc], float))
        extra += [(c["id"], "unclear", m) for c, m in zip(unc, q)]
    cextra, jumpers = curated_extra(cur, auto, M_rc)
    pool, dropped = build_pool(hm["holes"], extra + cextra, wire_xy, mount_xy)
    log(f"place_control: pool {len(pool.xy)} " + str(dict(Counter(pool.kind))) + f", dropped {len(dropped)}")

    # ---- S1 row and the D37 pair in the tab (claimed first)
    s1 = find_s1(hm["holes"])
    if s1:
        claim_near(pool, [h["xy_mm"] for h in s1["holes"]], "S1", tol=0.05)
    for j in jumpers:
        claim_near(pool, j["ends"], "JUMPER")

    allfp = {f["ref"]: f for f in fps["footprints"]}
    parts_out = []

    # ---- panel parts first (they claim the Roland pin and lug holes)
    line = slider_line(cur, M_rc)
    log(f"place_control: slider line y {line['y']:.3f} (drawn {line['min']:.3f}..{line['max']:.3f})")
    for ref in sorted(PANEL, key=lambda r: (group_of(r), int(re.sub(r"\D", "", r)))):
        fp = allfp[ref]
        rp = affine_apply(M_rc, cur["parts"].get(ref, [])) if cur["parts"].get(ref) else np.zeros((0, 2))
        rl = affine_apply(M_rc, cur["lugs"].get(ref, [])) if cur["lugs"].get(ref) else np.zeros((0, 2))
        parts_out.append(place_panel(fp, cur, M_rc, pool, rp, rl, line["y"]))

    # ---- generic parts: the 5b engine
    generic_fps = [f for f in fps["footprints"] if f["side"] == "F" and re.match(r"^(R|C|D|Q|U)\d+$", f["ref"]) and f["ref"] not in MOVED]
    twins = []
    for f in generic_fps:
        g = dict(f, pads=pin_pads(f))
        twins.append(pl.Part(g))
    # the board place of D37 is a placeholder (rc holes-curated notes: not on ref1); predict it on the tab pair
    override = {}
    if s1 and len(s1["others"]) >= 2:
        o = np.array([h["xy_mm"] for h in s1["others"]], float)
        if len(o) == 2 and 2.2 <= np.hypot(*(o[1] - o[0])) <= 2.9:
            override["D37"] = o.mean(axis=0)
    for ref, q in PRED_RC_OVERRIDE.items():
        override[ref] = affine_apply(M_rc, [q])[0]
    G0 = M_board
    pred = pl.Predictor(G0)

    class _P:                                    # adapter: place_round calls pred(p.reva_centre)
        def __init__(self, inner):
            self.inner = inner
            self.by_centre = {}

        def __call__(self, q, skip=None):
            key = tuple(np.round(np.asarray(q, float), 6))
            if key in self.by_centre:
                return self.by_centre[key]
            return self.inner(q, skip)

    def wrap(inner):
        w = _P(inner)
        for p in twins:
            if p.ref in override:
                w.by_centre[tuple(np.round(p.reva_centre, 6))] = override[p.ref]
        return w

    rounds = []
    radius = 3.0
    P = wrap(pred)
    for rnd in range(1, 6):
        pl.place_round(twins, pool, P, radius=radius)
        anchors = [p for p in twins if pl.confident(p) and p.ref not in override]
        a = np.array([p.reva_centre for p in anchors])
        b = np.array([(pl.rot_cw(p.local, p.best["rot"]) + p.best["s"]).mean(axis=0) for p in anchors])
        pred = pl.Predictor(G0, a, b)
        P = wrap(pred)
        loo = pred.loo()
        p90 = float(np.percentile(loo, 90)) if len(loo) else radius
        rounds.append({"round": rnd, "radius": radius, "anchors": len(anchors),
                       "loo_median": round(float(np.median(loo)), 3), "loo_p90": round(p90, 3),
                       "loo_max": round(float(loo.max()), 3)})
        log(f"place_control: round {rnd} radius {radius:.2f} anchors {len(anchors)}/{len(twins)} "
            f"LOO median {np.median(loo):.2f} p90 {p90:.2f} max {loo.max():.2f}")
        new_r = float(np.clip(2.5 * p90, 1.5, radius))
        if abs(new_r - radius) < 0.05 and rnd >= 2:
            break
        radius = new_r
    final_radius = radius

    # ---- faint drill dots on the scan at pins without a hole
    gray = geom.load_scan()
    add_xy, add_ids, peaks = [], [], {}
    for p in twins:
        b = p.best
        if b is None:
            continue
        Pp = pl.rot_cw(p.local, b["rot"]) + b["s"]
        for g, idx in enumerate(p.groups):
            if g in b["m"]:
                continue
            for i in idx:
                sp = pl.scan_peak_search(gray, mm_to_px, px_mm, Pp[i])
                if sp is None or not sp["ok"]:
                    continue
                q = px_to_mm(sp["px"])[0]
                if np.min(np.hypot(*(pool.xy - q).T)) < DUP or \
                        (add_xy and np.min(np.hypot(*(np.array(add_xy) - q).T)) < DUP):
                    continue
                hid = f"sp-{p.ref}-{p.nums[g]}-{i}"
                sp["xy_mm"] = [round(float(q[0]), 4), round(float(q[1]), 4)]
                peaks[hid] = sp
                add_xy.append(q)
                add_ids.append(hid)
    pool.add(add_xy, ["scan_peak"] * len(add_xy), add_ids)
    pl.place_round(twins, pool, P, radius=final_radius)
    rounds.append({"round": "scan_peak", "radius": final_radius, "peaks_added": len(add_xy),
                   "anchors": len([p for p in twins if pl.confident(p)])})
    log(f"place_control: scan peaks added {len(add_xy)}")

    # ---- wider search for incomplete parts with >= 3 pins
    widened = []
    for p in sorted(twins, key=lambda q: -q.ng):
        b = p.best
        if (b is not None and b["n"] == p.ng) or p.ng < 3:
            continue
        pool.release(p.ref)
        c = pl.search(p.local, p.groups, P(p.reva_centre), pool, pl.WIDE_RADIUS, pl.MATCH_TOL, p.ref, p.prior,
                      symmetric=p.symmetric)
        if c and c[0]["n"] == p.ng and c[0]["maxd"] <= 0.3 and pl.ambiguity(c, p.ng) is None and \
                (b is None or c[0]["n"] > b["n"]):
            p.best, p.amb = c[0], None
            widened.append(p.ref)
        if p.best is not None:
            pool.claim([v[1] for v in p.best["m"].values()], p.ref)
    rounds.append({"round": "wide", "radius": pl.WIDE_RADIUS, "completed": widened})

    # ---- finish
    other = [{"ref": r["ref"], "value": r["value"], "fpid": r["fpid"], "reason": r["reason"],
              "value_mm": r["value_mm"]} for r in parts_out]
    for p in twins:
        rec = pl.finish_part(p, pool, P(p.reva_centre), max(final_radius, 2.0) + 1.0, (0.0, 0.0))
        for k in ("euro",):
            rec.pop(k, None)
        if rec["reason"]:
            rec["reason"] = rec["reason"].replace("Rev-A", "sh101-control")
        rec["board_xy"] = rec.pop("reva_xy")
        rec["board_kicad_rot"] = rec.pop("reva_kicad_rot")
        rec["kind"] = "generic"
        if p.ref == "D37":
            rec["prediction"] = "tab pair (the board place of D37 is a placeholder)"
        elif p.ref in PRED_RC_OVERRIDE:
            rec["prediction"] = ("Roland place from service-manual-check/README.md (rc_mm "
                                 f"{PRED_RC_OVERRIDE[p.ref]}); the current board place is a Eurorack move")
        parts_out.append(rec)
        if rec["status"] == "other_pins":
            other.append({"ref": rec["ref"], "value": rec["value"], "fpid": rec["fpid"], "reason": rec["reason"],
                          "value_mm": rec["value_mm"]})
    # ---- parts moved by decision R16 (C64): current-board place + the offset of the anchor slider
    anchor_rec = next(r for r in parts_out if r["ref"] == C64_ANCHOR)
    for ref in MOVED:
        parts_out.append(place_moved(allfp[ref], allfp[C64_ANCHOR], anchor_rec, pool, mask_check=MASK_NPZ.exists() and
                                     (lambda xy: mask_clearance(xy, mm_to_px))))
    # own_hole per pin
    owned = {}
    for j, o in enumerate(pool.owner):
        if o is not None:
            owned.setdefault(o, set()).add(pool.ids[j])
    for rec in parts_out:
        if rec["kind"] != "generic":
            continue
        for r in rec["pins"]:
            r["own_hole"] = bool(r.get("hole") and r["hole"] in owned.get(rec["ref"], ()) and "hole_owner" not in r)
    parts_out.sort(key=lambda r: (group_of(r["ref"]), int(re.sub(r"\D", "", r["ref"]) or 0)))

    no_twin = {"connectors": [], "holes": [], "standoffs": []}
    placed = {r["ref"] for r in parts_out}
    for f in fps["footprints"]:
        if f["ref"] in placed:
            continue
        base = {"ref": f["ref"], "value": f["value"], "fpid": f["fpid"], "board_xy": [f["x"], f["y"]],
                "side": f["side"], "status": "no_twin"}
        if f["ref"].startswith("SO"):
            base["reason"] = "стойка Eurorack-версии (control ↔ панель); у Roland её нет, крепёж — CMH1–CMH18"
            no_twin["standoffs"].append(base)
        elif f["ref"].startswith("H"):
            base["reason"] = "крепёж стыковки с synth Rev-A (Eurorack); у Roland — CMH1–CMH18 в других местах"
            no_twin["holes"].append(base)
        elif f["ref"].startswith("J"):
            base["reason"] = "межплатное гнездо Eurorack-версии; у Roland — площадки проводов шлейфа (P#)"
            no_twin["connectors"].append(base)
        else:
            raise SystemExit(f"{f['ref']}: no rule")
    for v in no_twin.values():
        v.sort(key=lambda r: (re.sub(r"\d", "", r["ref"]), int(re.sub(r"\D", "", r["ref"]))))

    restored = {}
    if s1:
        # Task C-3b (R18 / R19): S1 = C&K L202011MS02Q on the centre of the drawn Roland outline + copper redraw plan
        from shapely.geometry import Polygon
        from . import s1_control
        row = {k: s1[k] for k in ("holes", "n_holes", "pitch_mm", "gaps_mm", "row_angle_deg", "line_rms_mm", "centre")}
        d37 = next((r for r in parts_out if r["ref"] == "D37"), None)
        cmh1 = next((m for m in outline["mounting_holes"] if m["id"] == "CMH1"), None)
        extra = {"d37": [[r["x"], r["y"]] for r in d37["pins"]] if d37 else None,
                 "cmh1": (cmh1["xy_mm"], cmh1["d_mm"]) if cmh1 else None,
                 "edge": Polygon(outline["edge"]["polygon_mm"]),
                 "part_pins": {r["ref"]: [[q["x"], q["y"]] for q in r["pins"]] for r in parts_out}}
        wire_xy = {f"P{c['roland_no']}": c["ctrl_pad_mm"] for c in pair["contacts"]}
        s1_outline, s1_pose, s1_plan = s1_control.build(row, gray, mm_to_px, px_to_mm, wire_xy, extra)
        restored["S1"] = {
            "ref": "S1", "roland_ref": "S1", "status": "placed", "kind": "restored",
            "what": ("S1 POWER на языке control (нижняя копия стр. 8): C&K L202011MS02Q (DPDT, R18/R19) на центре "
                     "нарисованного контура Roland S1 (ось рычага; D37 на той же вертикали), ход вдоль y как у Roland; "
                     "медь S1 перерисовывается (C-4) по copper_plan"),
            "part": s1_control.PART, "fpid": s1_control.FPID, "value": "L202011MS02Q",
            "x": s1_pose["x"], "y": s1_pose["y"], "kicad_rot": s1_pose["kicad_rot"], "rot_cw": s1_pose["rot_cw"],
            "pins": s1_pose["pins"], "body_mm": s1_pose["body_mm"], "actuator": s1_pose["actuator"],
            "vs_roland": s1_pose["vs_roland"], "outline_roland": s1_outline,
            "row": row,
            "nets_via": "P1/P2 (полюс 1: общий 2, ON 3), P5/P6 (полюс 2 = полюса 2+3 листа: общий 5, ON 6); 1 и 4 свободны",
            "claimed_holes": [h["id"] for h in s1["holes"]],
            "copper_plan": s1_plan}

    unused = [{"id": pool.ids[j], "kind": pool.kind[j], "xy_mm": [round(float(v), 3) for v in pool.xy[j]]}
              for j in range(len(pool.xy)) if pool.owner[j] is None]
    claimed_other = {o: sum(1 for x in pool.owner if x == o) for o in ("S1", "JUMPER")}

    out = {
        "frame": "roland_mm", "task": "C-2",
        "note": ("Детали sh101-control на местах Roland страницы 8 (нижняя прямая копия 052H398-1, рамка roland_mm Task 4 "
                 "Warp). x, y — положение посадочного места (KiCad position) в мм Roland; kicad_rot — угол для "
                 "FOOTPRINT.SetOrientationDegrees; rot_cw — угол rc.deviation (по часовой). kind 'panel' — по оси "
                 "органа управления (R17 / R48), выводы другие; kind 'generic' — подгонка по отверстиям (движок 5b). "
                 "centre_err_mm — RMS отклонений выводов от их отверстий (только когда все выводы нашли отверстие); "
                 "rot_err_deg — остаточный поворот по выводам (Кабш, по часовой) или отклонение оси рычага."),
        "params": {"PIN_TOL": PIN_TOL, "CENTRE_TOL": CENTRE_TOL, "ROT_TOL": ROT_TOL, "MATCH_TOL": pl.MATCH_TOL,
                   "LOOSE_TOL": pl.LOOSE_TOL, "WIRE_PAD_EXCL": WIRE_PAD_EXCL, "MOUNT_EXCL": MOUNT_EXCL, "DUP": DUP,
                   "CLAIM_TOL": CLAIM_TOL, "final_radius": round(final_radius, 3), "prediction":
                   "ref1_link.json board_mm_to_roland_mm + kernel correction (sigma 5 mm) by placed anchors"},
        "rounds": rounds,
        "pool": {"n": len(pool.xy), "by_kind": dict(Counter(pool.kind)), "scan_peaks": peaks, "dropped": dropped,
                 "claimed_non_parts": claimed_other},
        "inputs": {rel(pth): sha256(pth) for pth in (FOOTPRINTS_JSON, HOLES_MM_JSON, HOLES_PX_JSON, OUTLINE_JSON,
                                                      PAIR_MM_JSON, WIRE_PADS_JSON, REF1_LINK_JSON, WARP_JSON,
                                                      CURATED_JSON, AUTO_JSON, geom.SCAN, pathlib.Path(__file__)) + ((MASK_NPZ,) if MASK_NPZ.exists() else ())
                   + s1_inputs()},
        "board_source": fps["source"],
        "parts": parts_out, "other_pins": other, "no_twin": no_twin, "restored": restored,
        "unused_holes": unused,
    }
    out["summary"] = summarize(out)
    if write:
        PLACEMENT_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    variants = build_variants(out, pair, wire, outline)      # its inputs hold the SHA of the placement just written
    if write:
        VARIANTS_JSON.write_text(json.dumps(variants, indent=1, ensure_ascii=False) + "\n")
        log(f"place_control: -> {PLACEMENT_JSON}, {VARIANTS_JSON}")
    if images:
        overlay(out, variants, gray, mm_to_px)
    return out, variants


def _stats(v):
    v = np.asarray([x for x in v if x is not None], float)
    if not len(v):
        return None
    return {"n": int(len(v)), "median": round(float(np.median(v)), 4), "p95": round(float(np.percentile(v, 95)), 4),
            "max": round(float(v.max()), 4)}


def summarize(out):
    parts = out["parts"]
    gen = [p for p in parts if p["kind"] == "generic"]
    other_refs = {p["ref"] for p in out["other_pins"]}

    def in_tol(p):
        return p["centre_err_mm"] is not None and p["centre_err_mm"] <= CENTRE_TOL and \
            (p["rot_err_deg"] is None or abs(p["rot_err_deg"]) <= ROT_TOL)

    visible = [p for p in gen if p["n_found"] == p["n_pins"] and p["ref"] not in other_refs]
    vis_ok = [p for p in visible if in_tol(p)]
    pins_total = pins_ok = 0
    for p in gen:
        for r in p["pins"]:
            pins_total += 1
            pins_ok += r["dev"] <= PIN_TOL
    groups = {}
    for p in parts:
        g = groups.setdefault(group_of(p["ref"]), [])
        g.append(p)
    table = {}
    for g, ps in sorted(groups.items()):
        table[g] = {"n": len(ps), "status": dict(Counter(p["status"] for p in ps)),
                    "centre_mm": _stats([p["centre_err_mm"] for p in ps if p["kind"] == "generic"]),
                    "rot_abs_deg": _stats([abs(p["rot_err_deg"]) for p in ps if p["rot_err_deg"] is not None]),
                    "in_tol": sum(1 for p in ps if p["kind"] == "generic" and in_tol(p)),
                    "panel_max_pin_dev_mm": _stats([p["max_pin_dev_mm"] for p in ps if p["kind"] == "panel"])}
    return {"parts_total": len(parts) + sum(len(v) for v in out["no_twin"].values()),
            "placed": len(parts), "panel": sum(1 for p in parts if p["kind"] == "panel"), "generic": len(gen),
            "moved": [p["ref"] for p in parts if p["kind"] == "moved"],
            "no_twin": {k: len(v) for k, v in out["no_twin"].items()},
            "restored": sorted(out["restored"]),
            "status": dict(Counter(p["status"] for p in parts)),
            "acceptance_E7": {"parts_with_visible_pins": len(visible), "in_tol": len(vis_ok),
                              "frac": round(len(vis_ok) / len(visible), 4) if visible else None,
                              "need": 0.95,
                              "pass": bool(visible) and len(vis_ok) / len(visible) >= 0.95,
                              "out_of_tol": [p["ref"] for p in visible if not in_tol(p)]},
            "generic_in_tol_of_all_generic": f"{sum(1 for p in gen if in_tol(p))}/{len(gen)}",
            "pins_generic": {"total": pins_total, "le_tol": pins_ok},
            "pins_le_tol_by_kind": dict(Counter(r["kind"] for p in gen for r in p["pins"] if r["dev"] <= PIN_TOL)),
            "groups": table, "unused_holes": len(out["unused_holes"])}


# ------------------------------------------------------------------------------------------------ variants

# R16 (user, 15 Nov 2026): panel parts are kept "as an option": needed only if the native SH-101 caps do not fit our
# sliders.  Positions are those of the current control BOM (roland-copper/bom.md; the cap rows are only in bom.md, they
# are not in bom.csv).
BOM_OPTIONS = {
    "decision": "R16: оставить как вариант",
    "condition": "нужны, если родные колпачки SH-101 не надеваются на наши движки (Bourns PTA3043 / PTL30)",
    "source": ["mechanical/roland-copper/bom.md", "mechanical/roland-copper/bom.csv"],
    "items": [
        {"group": "CAP", "refs": "RV10, RV11, RV12, RV13, RV14, RV15, RV16, RV17, RV18, RV19, RV20, RV21, RV24",
         "part": "SH101-CAP-PTA (печать JLC3DP, MJF PA11-HP, чёрный)", "qty": "13 + 1 запасной + 2 пробных",
         "bom": "bom.md: раздел «Колпачки движков RV10–RV25», строка группы CAP", "applies": "direct"},
        {"group": "CAP", "refs": "RV22, RV23, RV25", "part": "SH101-CAP-PTL30 (печать JLC3DP, MJF PA11-HP, чёрный)",
         "qty": "3 + 1 запасной + 2 пробных", "bom": "bom.md: раздел «Колпачки движков RV10–RV25»",
         "applies": "direct"},
        {"group": "CAP fallback", "refs": "RV10–RV21, RV24", "part": "Davies Molding 1300-F (DigiKey)", "qty": "13",
         "bom": "bom.md: строка fallback", "applies": "direct"},
        {"group": "CAP fallback", "refs": "RV22, RV23, RV25", "part": "Davies Molding 1300-A (DigiKey)", "qty": "3",
         "bom": "bom.md: строка fallback", "applies": "direct"},
        {"group": "LP", "refs": "LP1, LP2", "part": "Bivar PLP2-125 (световоды над D36, D37)", "qty": "2",
         "bom": "bom.csv: группа LP", "applies": "panel, not caps: нужны, если панель вставляет световоды "
                                                  "(зависит от панели, не от колпачков)"},
        {"group": "SO", "refs": "SO1–SO8", "part": "Würth 970100321 (стойки панели M3 × 10) + винты RM3X6MM 2701 "
                                                   "(плата) + чёрные ISO 7380 M3 × 6 (лицо панели)",
         "qty": "8 + 8 + 8", "bom": "bom.csv: группа SO; bom.md: «Стойки панели», «Винты»",
         "applies": "panel, not caps: у control orig нет SO (крепёж — CMH1–CMH18), решение при выпуске панели"},
    ],
}


def build_variants(out, pair, wire, outline):
    parts = sorted([p["ref"] for p in out["parts"]] + sorted(out["restored"]),
                   key=lambda r: (re.sub(r"\d", "", r), int(re.sub(r"\D", "", r))))
    pads = wire_pads_orig(pair["contacts"], wire["pads"])
    mounting = [{"id": m["id"], "xy_roland": m["xy_mm"], "d_mm": m["d_mm"], "d_status": m["d_status"],
                 "center_status": m.get("center_status")} for m in outline["mounting_holes"]]
    excl = out["no_twin"]
    co = {
        "frame": "roland_mm (рамка страницы 8, нижняя прямая копия control)",
        "parts": parts, "n_parts": len(parts),
        "placement": "data/control/placement.json",
        "excluded": {"connectors_J": [r["ref"] for r in excl["connectors"]],
                     "holes_H": [r["ref"] for r in excl["holes"]],
                     "standoffs_SO": [r["ref"] for r in excl["standoffs"]],
                     "why": "межплатные гнёзда J1/J2/J4/J5/J6/J11 заменены площадками проводов P#; H1–H7 и SO1–SO8 — "
                            "крепёж Eurorack-версии; у Roland крепёж CMH1–CMH18"},
        "restored": {k: {**{kk: v[kk] for kk in ("status", "what", "part", "fpid", "value", "x", "y", "kicad_rot",
                                                 "pins", "actuator", "row", "nets_via") if kk in v},
                         "copper_plan": "data/control/placement.json → restored.S1.copper_plan (план перерисовки для C-4)"}
                     for k, v in out["restored"].items()},
        "wire_pads": {"footprint": "sh101-rb:P_wire", "symbol": "sh101-rb:P_wire", "lib": "synth/lib/sh101-rb.*",
                      "n": len(pads),
                      "source": "data/control/pair_mm.json contacts[].ctrl_pad_mm (C-0: точка сверла control, скан 51/51) "
                                "— решение R13: точно по рисунку Roland, шаг 2.50, без общей сетки и сдвига групп; "
                                "data/pair.json не используется",
                      "pads": pads},
        "mounting": mounting,
        "outline": "data/control/outline_mm.json → edge (статус «оценка», R12)",
        "off_board": {
            "sw_board": ("SW-плата OPH177-3 / плитка 1U (SW8–SW14, D40–D46) — не на этой плате: её провода P26–P33 и "
                         "P49–P56 идут на synth (C-1); у control площадок для них нет"),
            "power_tab": "S1 POWER и D37 — на языке самой control (восстановлены, см. restored и parts)"},
        "counts": {"parts": len(parts), "connectors_J": 0, "holes_H": 0, "standoffs_SO": 0, "wire_pads": len(pads),
                   "mounting_CMH": len(mounting)},
    }
    s1 = out["restored"].get("S1", {}).get("row", {})
    sliders = [p for p in out["parts"] if p["ref"] in SLIDERS]
    ys = [p["align"]["drawn_y"] for p in sliders]
    shifts = [p["align"]["shift_mm"] for p in sliders]
    slider_y = sliders[0]["align"]["y_line"]
    questions = [
        {"id": "Q1", "topic": "S1 POWER: выбор детали",
         "status": ("решено (R18, R19, пользователь): движковый DPDT C&K L202011MS02Q; полюса 2+3 листа — полюс 2; "
                    "посадка sh101-rb:SW_CK_L202, расстановка — restored.S1 (Task C-3b)"),
         "facts": (f"на языке control {s1.get('n_holes')} отверстий в один ряд, шаг ≈ {s1.get('pitch_mm')} мм "
                   f"(промежутки {s1.get('gaps_mm')}), прямоугольник корпуса ≈ 9 × 16 мм; цепи — P1/P2/P5/P6 (C-3)"),
         "options": ["(a) подобрать движковый выключатель с выводами в один ряд под отверстия Roland (поиск Mouser/DigiKey/LCSC; "
                     "рекомендую — плата остаётся «как Roland»)",
                     "(b) C&K L202 / L203 (как SW4/SW5/S7) на месте S1 — выводы другие, медь языка подгоняется",
                     "(c) S1 вне платы на проводах, как в нынешней control (язык без выключателя)"]},
        {"id": "Q2", "topic": "Движки RV10–RV25: высота середины хода",
         "status": "решено (R16, пользователь): на одну линию",
         "facts": (f"середина хода каждого движка — на общей линии y {slider_y:.3f} мм Roland; по рисунку y "
                   f"{min(ys):.2f}…{max(ys):.2f} мм (разброс {max(ys) - min(ys):.2f} мм), наибольший сдвиг "
                   f"{max(abs(a) for a in shifts):.3f} мм вдоль оси движка; медь под выводы адаптируется в C-4")},
        {"id": "Q3", "topic": "Детали панели с другими выводами",
         "facts": "16 движков, RV9, S2, S3, S6, S7, SW4, SW5 — модели BOM control (bom.md); выводы до нескольких мм от "
                  "отверстий Roland; медь у выводов подгоняется (C-4, adaptations.md)",
         "options": ["(a) оставить детали BOM (рекомендую: они утверждены и есть на складе)",
                     "(b) искать детали с раскладкой Roland (ALPS 38 × 7 мм и др.) — вне Mouser/DigiKey/LCSC скорее нет"]},
    ]
    return {"frame": "roland_mm", "task": "C-2b",
            "note": ("Состав control orig. Вариант control-euro не записывается (Дополнение 3, п. 8: нынешняя control — "
                     "не вариант нового проекта)."),
            "variants": {"control-orig": co}, "questions": questions, "bom_options": BOM_OPTIONS,
            "inputs": {rel(pth): sha256(pth) for pth in (PLACEMENT_JSON, PAIR_MM_JSON, WIRE_PADS_JSON, OUTLINE_JSON)
                       if pth.exists()}}


# ------------------------------------------------------------------------------------------------ overlay

STATUS_BGR = {"ok": (40, 170, 40), "out": (0, 140, 255), "other_pins": (200, 0, 200), "partial": (0, 0, 230),
              "not_found": (0, 0, 140), "moved": (0, 150, 150)}


def overlay(out, variants, gray, mm_to_px, path=OVERLAY_PNG, box=(48.0, 183.0, 552.0, 296.0), up=1.5):
    import cv2
    x0, y0, x1, y1 = box
    c = mm_to_px([[x0, y0], [x1, y1]])
    X0, Y0 = np.floor(c.min(axis=0)).astype(int)
    X1, Y1 = np.ceil(c.max(axis=0)).astype(int)
    crop = gray[Y0:Y1, X0:X1]
    img = cv2.cvtColor(cv2.resize(crop, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC), cv2.COLOR_GRAY2BGR)
    img = (img.astype(np.float32) * 0.55 + 255 * 0.45).astype(np.uint8)

    def P(q):
        v = (mm_to_px([q])[0] - (X0, Y0)) * up
        return int(round(v[0])), int(round(v[1]))
    s = up / 0.12144
    for p in out["parts"]:
        col = STATUS_BGR.get(p["status"], (0, 0, 0))
        pts = np.array([[r["x"], r["y"]] for r in p["pins"]])
        for r in p["pins"]:
            ok = r.get("dev") is not None and r["dev"] <= PIN_TOL
            pcol = (40, 170, 40) if ok else ((200, 0, 200) if p["status"] == "other_pins" else (0, 0, 230))
            cv2.circle(img, P([r["x"], r["y"]]), max(3, int(0.45 * s)), pcol, 1, cv2.LINE_AA)
        if p["kind"] == "panel":
            cv2.drawMarker(img, P(p["actuator"]["centre"]), (200, 0, 200), cv2.MARKER_CROSS, int(1.5 * s), 1)
        a, b = pts.min(axis=0) - 0.8, pts.max(axis=0) + 0.8
        cv2.rectangle(img, P(a), P(b), col, 1, cv2.LINE_AA)
        cv2.putText(img, p["ref"], P([a[0], a[1] - 0.3]), cv2.FONT_HERSHEY_SIMPLEX, 0.035 * s, col, 1, cv2.LINE_AA)
    co = variants["variants"]["control-orig"]
    for w in co["wire_pads"]["pads"]:
        cv2.circle(img, P(w["xy_roland"]), int(0.85 * s), (255, 140, 0), 1, cv2.LINE_AA)
    for m in co["mounting"]:
        cv2.circle(img, P(m["xy_roland"]), int(1.6 * s), (255, 0, 0), 2, cv2.LINE_AA)
        cv2.putText(img, m["id"], P([m["xy_roland"][0] + 1.8, m["xy_roland"][1]]), cv2.FONT_HERSHEY_SIMPLEX,
                    0.035 * s, (255, 0, 0), 1, cv2.LINE_AA)
    s1 = out["restored"].get("S1")
    if s1:
        for h in s1["row"]["holes"]:
            cv2.circle(img, P(h["xy_mm"]), int(0.6 * s), (0, 200, 255), 2, cv2.LINE_AA)
        if s1.get("status") == "placed":
            b = s1["body_mm"]
            cv2.rectangle(img, P([b["x0"], b["y0"]]), P([b["x1"], b["y1"]]), (0, 120, 255), 1, cv2.LINE_AA)
            for r in s1["pins"]:
                cv2.circle(img, P([r["x"], r["y"]]), int(1.2 * s), (0, 120, 255) if r["net"] else (150, 150, 150), 1,
                           cv2.LINE_AA)
            cv2.drawMarker(img, P(s1["actuator"]["centre"]), (0, 120, 255), cv2.MARKER_CROSS, int(1.5 * s), 1)
        cv2.putText(img, "S1 L202 (placed)" if s1.get("status") == "placed" else "S1 (restored)",
                    P([s1["row"]["centre"][0] + 3.5, s1["row"]["centre"][1]]),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.04 * s, (0, 160, 255), 1, cv2.LINE_AA)
    sm = out["summary"]
    e7 = sm["acceptance_E7"]
    txt = (f"control orig (C-2b, C-3b): {sm['placed']} parts ({sm['panel']} panel by actuator, sliders on one line, "
           f"{sm['generic']} by holes, C64 moved) + S1 C&K L202 (C-3b); E7: {e7['in_tol']}/{e7['parts_with_visible_pins']} = {100 * (e7['frac'] or 0):.1f}% "
           f"centre<=0.15 & rot<=2 ({'PASS' if e7['pass'] else 'FAIL'}); status {sm['status']}; "
           f"51 wire pads (orange), CMH1-18 (blue), S1 Roland row (yellow), L202 pads/body (dark orange); "
           f"green ok, magenta other pins, red partial")
    bar = np.full((60, img.shape[1], 3), 255, np.uint8)
    cv2.putText(bar, txt, (10, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.imwrite(str(path), np.vstack([bar, img]))


if __name__ == "__main__":
    o, v = run()
    print(json.dumps(o["summary"], ensure_ascii=False, indent=1))
