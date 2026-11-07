"""Panel stack heights (board -> panel) and M3 standoff positions on the control board.

compute(controls, cap) -> Stack
    standoff_h: M3 female-female standoff length = board top to panel underside, picked from STANDOFF_SERIES so that
    (1) no body that cannot pass its own panel hole reaches the panel underside (parts.json body_top; the KC34 face
    plate sets it on this board) and (2) the slider caps sit GAP = 0.5-1.5 mm above the panel face:
        gap = lever_top - cap insert_depth - (standoff_h + PANEL_T).
    (1) is hard; when no length meets (2) as well, the length with the smallest gap violation is taken and every
    slider out of range becomes a "cap_gap" decision.  protrusion[ref] = top of the control - panel face (mm);
    protrusion < 0 -> "below_panel" decision, with the fixes.json candidate re-evaluated at the same height.
    cap: {"insert_depth": mm} for every slider, or the Task 3 knobs.json layout ({"slider_cap": {...},
    "slider_cap_ptl": {...} | None, "knob_rotary"/"knob_tune": {...}}), optional "knob_depth" (shaft needed by a
    rotary knob, advisory "knob_short" decision).
    LEDs with a light pipe (Control.pipe, panels/bom_plan.json): protrusion = the pipe dome above the face; the pipe's
    lower end must stay above the LED (top_max) -> else a "pipe_hits_led" decision.
    knobs.json "knob_rotary" (rotary) / "knob_tune" (pot_rotary): knob_seat[ref] = height of the knob underside above the
    face, within the range where the knob clears the nut / bushing (counterbore), the shaft tip stays inside the bore,
    the set screw lands on the shaft flat and >= KNOB_ENGAGE of shaft is held; an empty range -> "knob_fit" decision.

place_standoffs(...) -> [{"id", "x", "y", "d": 3.2, "why", ...}]: 6-8 places, see RULES below.

usage: python panels/tools/stack.py   (writes panels/stack.json and panels/standoffs.json)
"""
from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import controls as ctl_mod  # noqa: E402

ROOT = HERE.parents[1]
PANELS = HERE.parent
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
SYNTH = ROOT / "sh-101.kicad_pcb"
COPPER = ROOT / "mechanical" / "roland-copper" / "work" / "copper.json"

PANEL_T = 1.6                       # aluminium panel, JLCPCB 1.6 mm (USER decision 2026-11-07; panels/fab.md)
GAP = (0.5, 1.5)                    # cap underside above the panel face (spec "Высота")
# Wurth WA-SSTII hex standoff, steel, M3 x 0.5 female-female, 5.5 mm AF: 9701{LL}0321, LL = length (mm).
# Product pages checked on DigiKey 2026-11-07 (all Active, in stock): 10 25 860, 11 23 444, 12 1 119, 13 9 621,
# 14 1 293, 15 8 607, 16 6 592, 17 2 314, 18 1 710.
STANDOFF_SERIES = (10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0)
STANDOFF_STOCK = {10: 25860, 11: 23444, 12: 1119, 13: 9621, 14: 1293, 15: 8607, 16: 6592, 17: 2314, 18: 1710}


def standoff_mpn(h):
    """Wurth WA-SSTII M3 female-female steel standoff: 970 + length (2 digits) + 0321, e.g. 970100321 = 10 mm."""
    return f"970{int(round(h)):02d}0321"


KNOB_GAP = 0.5          # knob underside above the panel face / above the nut
KNOB_ENGAGE = 5.0       # shaft length held in the knob bore above its counterbore
TOP_KEY = {"slider": "lever_top", "slide_switch": "act_top", "pot_rotary": "shaft_top", "rotary": "shaft_top",
           "led": "top"}
EPS = 1e-9


@dataclass
class Stack:
    standoff_h: float
    face: float
    protrusion: dict
    cap_gap: dict
    floor: float
    floor_ref: str | None
    decisions: list
    ok: bool
    cap: dict = field(default_factory=dict)
    bushing_above_face: dict = field(default_factory=dict)
    insert_window: dict = field(default_factory=dict)
    knob_seat: dict = field(default_factory=dict)
    pipe: dict = field(default_factory=dict)


def _cap_entry(c, cap):
    if "slider_cap" in cap:                                     # Task 3 knobs.json layout
        if c.mpn.startswith("PTL") and cap.get("slider_cap_ptl"):
            return cap["slider_cap_ptl"]
        return cap["slider_cap"]
    return cap


def insert_depth(c, cap):
    return float(_cap_entry(c, cap)["insert_depth"])


def top(c):
    return float(c.parts[TOP_KEY[c.kind]])


def body_top(c):
    if "body_top" not in c.parts:
        raise KeyError(f"{c.ref}: {c.mpn} has no body_top in parts.json")
    return c.parts["body_top"]


def _gaps(sliders, cap, face):
    return {c.ref: top(c) - insert_depth(c, cap) - face for c in sliders}


def _violation(gaps):
    return max([max(GAP[0] - g, g - GAP[1], 0.0) for g in gaps.values()] or [0.0])


def compute(controls, cap, series=STANDOFF_SERIES, fixes=None):
    fixes = fixes or {}
    bodies = [(body_top(c), c.ref) for c in controls if body_top(c) is not None]
    floor, floor_ref = max(bodies) if bodies else (0.0, None)
    sliders = [c for c in controls if c.kind == "slider"]
    mid = sum(GAP) / 2
    cands = [s for s in sorted(series) if s + EPS >= floor]
    if not cands:
        raise ValueError(f"no standoff in {series} clears {floor_ref} (body top {floor})")
    feasible = [s for s in cands if _violation(_gaps(sliders, cap, s + PANEL_T)) <= EPS]
    if feasible:
        h = min(feasible, key=lambda s: (max([abs(g - mid) for g in _gaps(sliders, cap, s + PANEL_T).values()]
                                             or [0.0]), s))
    else:
        h = min(cands, key=lambda s: (_violation(_gaps(sliders, cap, s + PANEL_T)), s))
    face = h + PANEL_T
    gaps = {r: round(g, 3) for r, g in _gaps(sliders, cap, face).items()}
    prot = {c.ref: round((c.pipe["above_face"] if c.pipe else top(c) - face), 3) for c in controls}
    pipes = {}
    for c in controls:
        if c.pipe:
            low = face - c.pipe["length_below_face"]
            pipes[c.ref] = {"mpn": c.pipe_mpn, "dome_above_face": c.pipe["above_face"], "lower_end_above_pcb": round(low, 3),
                            "led_top_max": c.parts.get("top_max", top(c)),
                            "clear_of_led": round(low - c.parts.get("top_max", top(c)), 3)}
    bush = {c.ref: round(c.parts["bushing_top"] - face, 3) for c in controls
            if c.kind == "rotary" and c.parts.get("bushing_top")}
    window = {c.ref: [round(top(c) - face - GAP[1], 3), round(top(c) - face - GAP[0], 3)] for c in sliders}
    decisions = []
    seats = {}
    for c in controls:
        fix = fixes.get(c.mpn)
        if prot[c.ref] < 0:
            decisions.append(_decision(c, "below_panel", prot[c.ref], fix, face))
        if c.ref in pipes and pipes[c.ref]["clear_of_led"] < 0:
            d = _decision(c, "pipe_hits_led", prot[c.ref], None, face)
            d.update(pipes[c.ref])
            decisions.append(d)
        knob_e = _knob_entry(c, cap)
        if knob_e:
            s = knob_seat(c, knob_e, face)
            seats[c.ref] = s
            if s["range"][0] > s["range"][1] + EPS:
                d = _decision(c, "knob_fit", prot[c.ref], None, face)
                d["knob"] = s
                decisions.append(d)
        if c.ref in gaps and not (GAP[0] - EPS <= gaps[c.ref] <= GAP[1] + EPS):
            d = _decision(c, "cap_gap", prot[c.ref], None, face)
            d.update(gap=gaps[c.ref], insert_depth=insert_depth(c, cap), insert_window=window[c.ref])
            decisions.append(d)
        knob = cap.get("knob_depth")
        if c.kind in ("rotary", "pot_rotary") and knob and 0 <= prot[c.ref] < knob:
            d = _decision(c, "knob_short", prot[c.ref], fix, face)
            d["knob_depth"] = knob
            decisions.append(d)
    ok = bool(feasible) and not any(d["issue"] in ("below_panel", "pipe_hits_led", "knob_fit") for d in decisions)
    return Stack(standoff_h=h, face=face, protrusion=prot, cap_gap=gaps, floor=floor, floor_ref=floor_ref,
                 decisions=decisions, ok=ok, cap=dict(cap), bushing_above_face=bush, insert_window=window,
                 knob_seat=seats, pipe=pipes)


def _knob_entry(c, cap):
    if c.kind == "rotary":
        return cap.get("knob_rotary")
    if c.kind == "pot_rotary":
        return cap.get("knob_tune")
    return None


def knob_seat(c, k, face):
    """Height range (above the face) of a set-screw knob's underside on a rotary control, and the chosen seat."""
    e = c.parts
    shaft = e["shaft_top"] - face                                   # shaft tip above the face
    flat_lo = shaft - e.get("flat_len", shaft)                      # flat runs from the tip down
    r = k["setscrew_d"] / 2
    lo = [KNOB_GAP, shaft - k["bore_depth"], flat_lo + r - k["setscrew_h"]]
    why = ["panel gap", "shaft tip inside the bore", "set screw on the flat (lower end)"]
    if e.get("bushing_top"):
        bush = e["bushing_top"] - face
        lo.append(e.get("nut_t", 0.0) + KNOB_GAP)
        why.append("above the nut")
        if e["bushing_d"] <= k["cb_d"] - 0.5:
            lo.append(bush - k["cb_depth"] + 0.0)
            why.append("bushing end inside the counterbore")
        else:
            lo.append(bush + KNOB_GAP)
            why.append("above the bushing end")
    hi = [shaft - r - k["setscrew_h"], shaft - k["cb_depth"] - KNOB_ENGAGE]
    lo_v, hi_v = max(lo), min(hi)
    seat = k.get("seat_h")
    seat = seat if seat is not None and lo_v - EPS <= seat <= hi_v + EPS else lo_v
    return {"h": round(seat, 3), "range": [round(lo_v, 3), round(hi_v, 3)], "limit": why[lo.index(lo_v)],
            "knob_top": round(seat + k["h"], 3), "setscrew_at": round(seat + k["setscrew_h"], 3),
            "shaft_above_face": round(shaft, 3), "flat": [round(max(flat_lo, 0.0), 3), round(shaft, 3)],
            "engaged": round(shaft - seat - k["cb_depth"], 3)}


def _decision(c, issue, prot, fix, face):
    d = {"ref": c.ref, "mpn": c.mpn, "kind": c.kind, "issue": issue, "protrusion": prot}
    if fix:
        f = [dict(x) for x in (fix if isinstance(fix, list) else [fix])]
        for x in f:
            if x.get("top") is not None:
                x["protrusion_after"] = round(x["top"] - face, 3)
            elif x.get("above_face") is not None:                   # front-mount light pipe: fixed to the panel
                x["protrusion_after"] = x["above_face"]
            if x.get("length_below_face") is not None:              # its lower end must clear the part below
                x["bottom_above_pcb"] = round(face - x["length_below_face"], 3)
                x["clear_of_part"] = bool(x["bottom_above_pcb"] >= c.parts.get("top_max", top(c)))
        d["fix"] = f
    else:
        d["fix"] = None
    return d


# ----------------------------------------------------------------------------------------------- standoff places
R_HOLE = 1.6           # 3.2 mm hole
R_HEX = 3.2            # 5.5 AF hex standoff body on the F side (corner radius 3.18)
R_HEAD = 2.8           # ISO 7045 M3 pan-head screw on the B side (dk 5.6)
CU_CLEAR = 0.4         # hole edge to Roland copper
HJ_CLEAR = 4.0         # hole edge to H1-H7 hole edges and J connector courtyards
OPEN_CLEAR = 1.5       # panel hole edge to a panel opening (plan Global Constraints)
CY_MARGIN = 0.25       # standoff body / screw head outside courtyards by this much
EDGE_MARGIN = 0.5      # standoff body inside the board outline by this much
# Slider cap sweep on the panel face, estimate until Task 3 picks the caps: a cap up to 12 wide (across) and 16 long
# (along travel); the panel-side screw head (pan head r 2.8) must stay out of it.
CAP_SWEEP = (16.0, 12.0)
COLUMNS = (0.04, 0.35, 0.65, 0.96)          # target x positions as fractions of the board width (2 rows each)


def _shapely():
    import shapely
    from shapely.geometry import LineString, Point, Polygon, box
    from shapely.ops import unary_union
    return shapely, LineString, Point, Polygon, box, unary_union


def board_outline(text):
    m = re.search(r'\n\t\(gr_rect\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n\t\t\(end ([-\d.]+) ([-\d.]+)\)'
                  r'(?:(?!\n\t\)).)*?\(layer "Edge.Cuts"\)', text, re.S)
    if not m:
        raise ValueError("board outline: no Edge.Cuts gr_rect")
    x0, y0, x1, y1 = map(float, m.groups())
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def courtyard(fp, layer):
    """Courtyard of a footprint on `layer` in board coordinates (shapely), or None."""
    shapely, LineString, Point, Polygon, box, unary_union = _shapely()
    pts, parts = [], []
    for kind, g in fp.graphics(layer):
        if kind == "fp_rect":
            (a, b), (c, d) = g["start"], g["end"]
            parts.append(Polygon([fp.to_board(p) for p in ((a, b), (c, b), (c, d), (a, d))]))
        elif kind == "fp_circle":
            r = math.dist(g["center"], g["end"])
            parts.append(Point(fp.to_board(g["center"])).buffer(r, 32))
        elif kind == "fp_poly":
            parts.append(Polygon([fp.to_board(p) for p in g["pts"]]))
        elif kind in ("fp_line", "fp_arc"):
            pts += [fp.to_board(g[k]) for k in ("start", "mid", "end") if k in g]
    if pts:
        parts.append(shapely.MultiPoint(pts).convex_hull)
    return unary_union(parts) if parts else None


_PADS = re.compile(r'\n\t\t\(pad "([^"]*)" (\S+) (\S+)\n\t\t\t\(at ([-\d.]+) ([-\d.]+)(?: [-\d.]+)?\)'
                   r'\n\t\t\t\(size ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\t\)', re.S)


def pad_copper(fp):
    """[(layer side 'F'/'B'/'FB', point, radius)] of the copper pads (circle of the pad's half diagonal)."""
    out = []
    for m in _PADS.finditer(fp.block):
        if m.group(2) == "np_thru_hole":
            continue
        w, h = float(m.group(6)), float(m.group(7))
        layers = re.search(r"\(layers ([^)]*)\)", m.group(8)).group(1)
        side = ("F" if ("F.Cu" in layers or "*.Cu" in layers) else "") + \
               ("B" if ("B.Cu" in layers or "*.Cu" in layers) else "")   # flipped pads carry their own layer
        out.append((side, fp.to_board((float(m.group(4)), float(m.group(5)))), math.hypot(w, h) / 2))
    return out


def copper_geometry(copper, fps):
    """{'F': geometry, 'B': geometry} of the Roland copper (copper.json) plus the board's pads."""
    shapely, LineString, Point, Polygon, box, unary_union = _shapely()
    side = {"F": [], "B": []}
    for t in copper["tracks"]:
        g = LineString(t["pts"]).buffer(t["width"] / 2, 8) if len(t["pts"]) > 1 else Point(t["pts"][0]).buffer(
            t["width"] / 2)
        side[t["layer"][0]].append(g)
    for z in copper["zones"]:
        side[z["layer"][0]].append(Polygon(z["polygon"], z.get("holes") or []).buffer(0))
    for j in copper["jumpers"]:
        side[j["layer"][0]].append(LineString([j["a"], j["b"]]).buffer(j["width"] / 2, 8))
    for v in copper["vias"]:
        for s in "FB":
            side[s].append(Point(v["at"]).buffer(v["size"] / 2, 16))
    for fp in fps:
        for sd, p, r in pad_copper(fp):
            for s in sd:
                side[s].append(Point(p).buffer(r, 16))
    return {s: unary_union(g) for s, g in side.items()}


def openings(controls):
    """Estimated panel openings (shapely) per control: Ruling P2 slots, KC34 hole + lug circle, shaft holes, LEDs."""
    shapely, LineString, Point, Polygon, box, unary_union = _shapely()
    out = {}
    for c in controls:
        e = c.parts
        if c.kind in ("slider", "slide_switch"):
            if c.kind == "slider":
                ln, wd = e["travel"] + e["lever_w"] + 1.0, e["lever_t"] + 0.6
            else:
                ln, wd = e["travel"] + e["act_w"] + 0.5, e["act_t"] + 0.5
            ax = c.axis_dir
            n = (-ax[1], ax[0])
            p = [(c.mid[0] + sa * ax[0] * ln / 2 + sb * n[0] * wd / 2, c.mid[1] + sa * ax[1] * ln / 2 + sb * n[1] * wd / 2)
                 for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            out[c.ref] = Polygon(p)
        elif c.kind == "rotary":
            r = e["panel_hole_d"] / 2
            if e.get("antirot"):
                r = max(r, e["antirot"]["r"] + e["antirot"]["w"] / 2)        # lug angle not fixed: whole circle
            out[c.ref] = Point(c.mid).buffer(r, 64)
        elif c.kind == "pot_rotary":
            out[c.ref] = Point(c.mid).buffer((e["shaft_d"] + 0.4) / 2, 32)
        else:                                                                 # LED window / light pipe
            out[c.ref] = Point(c.mid).buffer(3.0, 32)
    return out


def cap_sweeps(controls, cap=None):
    """Panel area each slider cap covers over its travel: the chosen caps (knobs.json layout) or the CAP_SWEEP estimate."""
    shapely, LineString, Point, Polygon, box, unary_union = _shapely()
    out = {}
    for c in controls:
        if c.kind != "slider":
            continue
        if cap and "slider_cap" in cap:
            k = _cap_entry(c, cap)
            ln, wd = c.parts["travel"] + k["body_l"], k["body_w"]
        else:
            ln, wd = c.parts["travel"] + CAP_SWEEP[0], CAP_SWEEP[1]
        ax = c.axis_dir
        n = (-ax[1], ax[0])
        out[c.ref] = Polygon([(c.mid[0] + sa * ax[0] * ln / 2 + sb * n[0] * wd / 2,
                               c.mid[1] + sa * ax[1] * ln / 2 + sb * n[1] * wd / 2)
                              for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    return out


def check_standoffs(standoffs, controls, cap):
    """Existing standoff places against the current openings and cap sweeps (Task 2 rules): hole edge >= OPEN_CLEAR
    from every opening, pan-head screw (R_HEAD) + 0.5 clear of every cap sweep. [] = all fine."""
    shapely, LineString, Point, Polygon, box, unary_union = _shapely()
    opens, sweeps = openings(controls), cap_sweeps(controls, cap)
    bad = []
    for s in standoffs:
        p = Point(s["x"], s["y"])
        for r, g in opens.items():
            if p.distance(g) - R_HOLE < OPEN_CLEAR - 1e-9:
                bad.append(f"{s['id']}: hole edge {p.distance(g) - R_HOLE:.2f} mm from the {r} opening")
        for r, g in sweeps.items():
            if p.distance(g) < R_HEAD + 0.5 - 1e-9:
                bad.append(f"{s['id']}: screw head {p.distance(g) - R_HEAD:.2f} mm from the {r} cap sweep")
    return bad


def place_standoffs(pcb_text, controls, copper, synth_text=None, step=0.5, cap=None):
    """6-8 M3 standoff places. Hard rules: inside the board, standoff body (F) and screw head (B) outside every
    courtyard, hole edge >= 4 mm from H1-H7 holes and J courtyards, panel hole edge >= 1.5 mm from the panel openings
    and the screw head outside the slider cap sweeps.  Preferred: hole edge >= 0.4 mm from the Roland copper
    (else flagged 'needs copper fitting'), then nearest to the column/row target."""
    shapely, LineString, Point, Polygon, box, unary_union = _shapely()
    import numpy as np
    fps = ctl_mod.footprints(pcb_text)
    x0, y0, x1, y1 = board_outline(pcb_text)
    cyF = {fp.ref: courtyard(fp, "F.CrtYd") for fp in fps}
    cyB = {fp.ref: courtyard(fp, "B.CrtYd") for fp in fps}
    holes = {fp.ref: (fp.x, fp.y) for fp in fps if fp.ref.startswith("H") and "MountingHole" in fp.fpid}
    jcy = {r: unary_union([g for g in (cyF[r], cyB[r]) if g is not None]) for r in cyF if re.match(r"^J\d+$", r)}
    allF = unary_union([g for g in cyF.values() if g is not None])
    allB = unary_union([g for g in cyB.values() if g is not None])
    opens = openings(controls)
    open_u = unary_union(list(opens.values()))
    sweep_u = unary_union(list(cap_sweeps(controls, cap).values()))
    cu = copper_geometry(copper, fps)
    jall = unary_union(list(jcy.values()))

    xs = np.arange(x0 + R_HEX + EDGE_MARGIN, x1 - R_HEX - EDGE_MARGIN + 1e-9, step)
    ys = np.arange(y0 + R_HEX + EDGE_MARGIN, y1 - R_HEX - EDGE_MARGIN + 1e-9, step)
    gx, gy = np.meshgrid(xs, ys)
    P = shapely.points(gx.ravel(), gy.ravel())
    ok = shapely.distance(P, allF) >= R_HEX + CY_MARGIN
    ok &= shapely.distance(P, allB) >= R_HEAD + CY_MARGIN
    ok &= shapely.distance(P, jall) >= R_HOLE + HJ_CLEAR
    hx = np.array([h[0] for h in holes.values()])
    hy = np.array([h[1] for h in holes.values()])
    dh = np.sqrt((gx.ravel()[:, None] - hx[None]) ** 2 + (gy.ravel()[:, None] - hy[None]) ** 2).min(axis=1)
    ok &= dh >= 2 * R_HOLE + HJ_CLEAR
    ok &= shapely.distance(P, open_u) >= R_HOLE + OPEN_CLEAR
    ok &= shapely.distance(P, sweep_u) >= R_HEAD + 0.5
    idx = np.nonzero(ok)[0]
    Pk = P[idx]
    dcuB = shapely.distance(Pk, cu["B"])
    dcuF = shapely.distance(Pk, cu["F"])
    dcu = np.minimum(dcuB, dcuF)
    px, py = gx.ravel()[idx], gy.ravel()[idx]

    W = x1 - x0
    cy_mid = (y0 + y1) / 2
    chosen = []
    for ci, fx in enumerate(COLUMNS):
        tx = x0 + fx * W
        for row, ty in (("top", y0 + 8.0), ("bottom", y1 - 8.0)):
            in_row = (py < cy_mid) if row == "top" else (py >= cy_mid)
            win = in_row & (np.abs(px - tx) <= 45.0)
            if not win.any():
                continue
            cu_ok = dcu - R_HOLE >= CU_CLEAR
            dist = np.hypot(px - tx, py - ty)
            # copper-clear places first, then the ones that keep the screw head / standoff body off copper too
            score = np.where(win, dist + np.where(cu_ok, 0.0, 1000.0)
                             - np.where(dcu >= R_HEX + CU_CLEAR, 5.0, 0.0), np.inf)
            k = int(np.argmin(score))
            if not np.isfinite(score[k]):
                continue
            if any(math.dist((px[k], py[k]), (c["x"], c["y"])) < 40.0 for c in chosen):
                continue
            chosen.append({"col": ci, "row": row, "x": float(px[k]), "y": float(py[k]), "k": k})
    out = []
    synth = _synth_courtyards(synth_text) if synth_text else []
    for i, c in enumerate(sorted(chosen, key=lambda c: (c["x"], c["y"]))):
        p = Point(c["x"], c["y"])
        k = c["k"]
        nh = sorted(((round(math.dist((c["x"], c["y"]), h) - 2 * R_HOLE, 2), r) for r, h in holes.items()))[:2]
        nj = sorted(((round(p.distance(g) - R_HOLE, 2), r) for r, g in jcy.items()))[:2]
        ncy = sorted(((round(p.distance(g), 2), r) for r, g in list(cyF.items()) + list(cyB.items())
                      if g is not None and not r.startswith("H")))[:3]
        nopen = sorted(((round(p.distance(g) - R_HOLE, 2), r) for r, g in opens.items()))[:2]
        cu_clear = round(float(dcu[k]) - R_HOLE, 3)
        side = ("left end" if c["col"] == 0 else "right end" if c["col"] == len(COLUMNS) - 1
                else f"{int(COLUMNS[c['col']] * 100)} % of the width")
        rec = {
            "id": f"SO{i + 1}", "x": round(c["x"], 2), "y": round(c["y"], 2), "d": 3.2,
            "why": (f"{side}, {c['row']} row (panel support spread over the 523 mm board); clear of courtyards "
                    f"(nearest {ncy[0][1]} {ncy[0][0]:.2f} mm from the hole centre), H {nh[0][1]} hole-to-hole edge "
                    f"{nh[0][0]:.2f} mm, J {nj[0][1]} {nj[0][0]:.2f} mm, opening {nopen[0][1]} {nopen[0][0]:.2f} mm"),
            "copper_clearance": cu_clear,
            "copper_clearance_B": round(float(dcuB[k]) - R_HOLE, 3),
            "copper_clearance_F": round(float(dcuF[k]) - R_HOLE, 3),
            "needs_copper_fitting": bool(cu_clear < CU_CLEAR),
            "body_head_over_copper": bool(float(dcu[k]) < R_HEX),
            "nearest_courtyards": [[r, d] for d, r in ncy],
            "nearest_H_edge_to_edge": [[r, d] for d, r in nh],
            "nearest_J_courtyard": [[r, d] for d, r in nj],
            "nearest_opening": [[r, d] for d, r in nopen],
        }
        if synth_text:
            rec["synth_facing_parts_near_head"] = [r for r, g in synth if g.distance(p) < R_HEAD + 0.5]
        out.append(rec)
    return out


def _synth_courtyards(text):
    """Courtyards of the synth Rev-A parts on its B side - the side that faces the control board (its mating headers
    J15, J5, J3, J2, J1, J11 are B.Cu; 579 of 586 parts are F.Cu and face away) - in control-board coordinates
    (mechanical/roland-copper/tools/check_fit.py: x_c = x_s + 28.1, y_c = 393.6 - y_s)."""
    from shapely.affinity import affine_transform
    out = []
    for fp in ctl_mod.footprints(text):
        g = courtyard(fp, "B.CrtYd")
        if g is not None and not g.is_empty:
            out.append((fp.ref, affine_transform(g, [1, 0, 0, -1, 28.1, 393.6])))
    return out


# ----------------------------------------------------------------------------------------------- main
def _ser(c):
    d = asdict(c)
    d.pop("parts")
    d.pop("pipe", None)
    return d


def main(argv=None):
    """Writes panels/stack.json with the planned BOM (panels/bom_plan.json) and the chosen caps/knobs
    (panels/knobs.json, else cap_estimate.json). The standoff places (panels/standoffs.json, already requested from the
    control board) are only re-checked; pass --standoffs to place them again."""
    argv = sys.argv[1:] if argv is None else argv
    parts = ctl_mod.load_parts()
    cap = json.loads((PANELS / "cap_estimate.json").read_text())
    fixes = json.loads((PANELS / "fixes.json").read_text())
    knobs = PANELS / "knobs.json"
    if knobs.exists():                                      # Task 3 onwards: the chosen caps
        cap = json.loads(knobs.read_text())
    plan = ctl_mod.load_plan() if ctl_mod.PLAN.exists() else None
    text = PCB.read_text()
    controls = ctl_mod.read_controls(PCB, parts, plan)
    st = compute(controls, cap, fixes=fixes.get("fixes", fixes))
    so_path = PANELS / "standoffs.json"
    if "--standoffs" in argv or not so_path.exists():
        so = place_standoffs(text, controls, json.loads(COPPER.read_text()),
                             SYNTH.read_text() if SYNTH.exists() else None, cap=cap)
        so_path.write_text(json.dumps(so, indent=1, ensure_ascii=False) + "\n")
    so = json.loads(so_path.read_text())
    so_bad = check_standoffs(so, controls, cap)
    std_mpn = standoff_mpn(st.standoff_h)
    std_part = parts.get(std_mpn, {})
    out = {
        "generated_by": "panels/tools/stack.py",
        "pcb": str(PCB.relative_to(ROOT)),
        "bom_plan": "panels/bom_plan.json" if plan else None,
        "panel_t": PANEL_T,
        "gap_range": list(GAP),
        "standoff": {"h": st.standoff_h, "mpn": std_mpn, "maker": "Wurth Elektronik",
                     "series": "WA-SSTII M3 female-female steel hex 5.5 AF", "distributor": "DigiKey",
                     "distributor_pn": std_part.get("distributor_pn"),
                     "stock": std_part.get("stock", STANDOFF_STOCK.get(int(st.standoff_h))), "date": "2026-11-07",
                     "series_lengths": list(STANDOFF_SERIES)},
        "face": st.face,
        "underside": st.standoff_h,
        "floor": st.floor, "floor_ref": st.floor_ref,
        "floor_gap_to_panel": round(st.standoff_h - st.floor, 3),
        "cap": st.cap,
        "ok": st.ok,
        "protrusion": st.protrusion,
        "cap_gap": st.cap_gap,
        "insert_window": st.insert_window,
        "bushing_above_face": st.bushing_above_face,
        "knob_seat": st.knob_seat,
        "light_pipe": st.pipe,
        "standoff_check": so_bad,
        "decisions": st.decisions,
        "controls": [_ser(c) for c in controls],
    }
    (PANELS / "stack.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"standoff {st.standoff_h} mm ({std_mpn}), face {st.face}, floor {st.floor} ({st.floor_ref}), ok={st.ok}")
    for r, v in st.protrusion.items():
        print(f"  {r:5s} {v:+7.2f}" + (f"  cap gap {st.cap_gap[r]:+.2f}" if r in st.cap_gap else "")
              + (f"  knob seat {st.knob_seat[r]['h']:.2f} {st.knob_seat[r]['range']}" if r in st.knob_seat else ""))
    for d in st.decisions:
        print("  DECISION", d["ref"], d["issue"], d["protrusion"], (d["fix"] or [{}])[0].get("mpn"))
    print("  standoff check:", so_bad or "ok")


if __name__ == "__main__":
    main()
