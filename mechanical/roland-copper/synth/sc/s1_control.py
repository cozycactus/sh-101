"""Task C-3b: S1 POWER of control orig = C&K L202011MS02Q (DPDT, R18 / R19) on its Roland place (frame roland_mm), and the
plan for redrawing the Roland copper of S1 (input of C-4; nothing is redrawn here).

Facts used (report task-C3b.md):
  * Roland S1 on page 8 (lower direct copy): a row of 8 pin holes along y (sc.place_control.find_s1) at the right edge of a
    drawn body outline about 9.3 x 16.4 mm, long side along y; the POWER LED D37 stands above it on the same vertical axis.
    The panel slot follows the actuator, and a slide switch's actuator travels along its long side: the L202 travels along
    y, as the Roland switch.  The L202 actuator is at the centre of its body and of its 2 x 3 terminals (data sheet), so
    the footprint origin goes on the centre of the drawn Roland outline (rule R17 of the other slide switches: actuator on
    the Roland body centre), kicad_rot 0 (orientation of the other L-series parts of the board).
  * Roland copper (joins.npz `joined` of control, else mask.npz copper | restored): h1 -> P2, h2 -> P1, h3 / h4 single
    pads (OFF throws, no track), h5 + h8 -> P5 (commons of sheet poles 2 and 3, a loop on the west side), h6 + h7 -> P6 (ON
    throws of poles 2 and 3, one merged pad).  P5 / P6 reach the S1 copper across the printed ribbon outline (an ink line),
    so that link is found by the nearest distance between the pieces.
  * Pin -> net (make_control_orig_sch.py): 2 -> P1, 3 -> P2, 5 -> P5, 6 -> P6, 1 / 4 open.  ON throws 3 / 6 are at -y, the
    side of the ON throw of Roland pole 1 (h1 above its common h2).
"""
import json
import math
import pathlib
import re

import numpy as np

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"
FP_FILE = SYNTH / "lib" / "sh101-rb.pretty" / "SW_CK_L202.kicad_mod"
JOINS_NPZ = WORK / "control-joins" / "joins.npz"
MASK_NPZ = WORK / "control" / "mask.npz"
FPID = "sh101-rb:SW_CK_L202"
PART = "C&K L202011MS02Q (DPDT ON-ON, 4 A @ 28 V DC; R19)"
PIN_NET = {"1": None, "2": "P1", "3": "P2", "4": None, "5": "P5", "6": "P6"}
PIN_ROLE = {"1": "pole 1 OFF", "2": "pole 1 common", "3": "pole 1 ON", "4": "pole 2 OFF", "5": "pole 2 common",
            "6": "pole 2 ON"}
NETS = ("P1", "P2", "P5", "P6")
CLEARANCE = 0.2            # mm, board rule (sh101-synth-rb-orig.kicad_dru "RB min clearance")
TRACK = 0.8                # mm, nominal width of a redrawn S1 track (Roland S1 tracks are 0.8-1.0 mm on the scan)
LINK_MAX = 0.6             # mm, gap across an ink line that still joins two copper pieces (P5 / P6 ribbon outline)
FAINT_MM2 = 2.0            # mm^2, a piece this small without a hole near the S1 tracks is a faint speck, not copper
LONE_PAD_MM2 = 6.0         # mm^2, a copper piece this small is a lone pad (Roland S1 h3 / h4: ~3.2 mm^2), not a track
L202_BODY = (10.8, 19.1)   # mm across x along (data sheet .425 x .752)
L202_HEIGHTS = {"standoff": 1.78, "housing": 7.32, "actuator_01": 5.08, "travel": 3.81, "actuator_len": 5.08,
                "actuator_wid": 3.18, "pin_below_housing": 5.74, "board": 1.6}


def fp_pads(path=FP_FILE):
    """{pad: {"xy": (x, y), "size": d, "drill": d}} of the footprint file (local frame, mm, y down)."""
    t = pathlib.Path(path).read_text()
    out = {}
    for m in re.finditer(r'\(pad "(\d+)" thru_hole \w+\s+\(at ([-\d.]+) ([-\d.]+)\)\s+\(size ([\d.]+) [\d.]+\)\s+'
                         r'\(drill ([\d.]+)\)', t):
        out[m[1]] = {"xy": (float(m[2]), float(m[3])), "size": float(m[4]), "drill": float(m[5])}
    return out


def rot_cw(pts, deg):
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    p = np.asarray(pts, float).reshape(-1, 2)
    return np.c_[p[:, 0] * c - p[:, 1] * s, p[:, 0] * s + p[:, 1] * c]


# ------------------------------------------------------------------------------------------------ Roland outline

def _profile(gray, mm_to_px, a, b, n=60):
    """Mean grey along the segment a -> b (mm)."""
    p = mm_to_px(np.linspace(a, b, n))
    xi, yi = np.round(p[:, 0]).astype(int), np.round(p[:, 1]).astype(int)
    return float(gray[yi, xi].mean())


def _edge(gray, mm_to_px, axis, lo, hi, span, step=0.02):
    """Darkest line position in [lo, hi] along `axis` ('x': a vertical line, sampled over y-range `span`;
    'y': a horizontal line, sampled over x-range `span`). Returns (position, mean grey)."""
    best = None
    for v in np.arange(lo, hi + 1e-9, step):
        a, b = ((v, span[0]), (v, span[1])) if axis == "x" else ((span[0], v), (span[1], v))
        g = _profile(gray, mm_to_px, a, b)
        if best is None or g < best[1]:
            best = (float(v), g)
    return best


def roland_outline(gray, mm_to_px, row):
    """The drawn body outline of the Roland S1 around the hole row (page 8): a rectangle whose right side lies ~2 mm right
    of the row, the left side ~7 mm left of it.  Each side is the darkest line in a 1.6 mm window, sampled at two places
    (the drawing is not exactly square to the frame); the result is the mean of the two."""
    cx, cy = row["centre"]
    ys0, ys1 = row["holes"][0]["xy_mm"][1], row["holes"][-1]["xy_mm"][1]
    out = {}
    for name, axis, lo, hi, spans in (
            ("left", "x", cx - 8.0, cx - 6.4, ((ys0 + 1.0, ys0 + 3.0), (ys1 - 1.0, ys1 + 1.0))),
            ("right", "x", cx + 1.2, cx + 2.8, ((ys0 + 1.0, ys0 + 3.0), (ys1 - 1.0, ys1 + 1.0))),
            ("top", "y", ys0 - 1.6, ys0 + 0.0, ((cx - 6.0, cx - 3.0),)),
            ("bottom", "y", ys1 + 0.8, ys1 + 2.4, ((cx - 6.0, cx - 3.0), (cx + 1.4, cx + 1.8)))):
        got = [_edge(gray, mm_to_px, axis, lo, hi, sp) for sp in spans]
        out[name] = {"mm": round(float(np.mean([g[0] for g in got])), 3), "samples": [round(g[0], 3) for g in got],
                     "grey": [round(g[1], 1) for g in got]}
    l, r, t, b = (out[k]["mm"] for k in ("left", "right", "top", "bottom"))
    return {"edges": out, "centre": [round((l + r) / 2, 3), round((t + b) / 2, 3)],
            "size_mm": [round(r - l, 3), round(b - t, 3)],
            "method": "darkest line (mean grey of a 60-sample segment) in a window per side, step 0.02 mm, scan px -> "
                      "roland_mm by the Task 4 similarity (as sc.place_control)"}


# ------------------------------------------------------------------------------------------------ copper

class Copper:
    """Connected copper pieces of the control region (8-connected), scan px -> roland_mm."""

    def __init__(self, mm_to_px, px_to_mm):
        from scipy import ndimage
        if JOINS_NPZ.exists():
            z = np.load(JOINS_NPZ)
            cu, self.source = z["joined"], "work/control-joins/joins.npz joined (copper | joints)"
        else:
            z = np.load(MASK_NPZ)
            cu, self.source = z["copper"] | z["restored"], "work/control/mask.npz copper | restored"
        self.org = np.asarray(z["origin"], float)
        self.cu = cu
        self.lab, _ = ndimage.label(cu, structure=np.ones((3, 3)))
        self.mm_to_px, self.px_to_mm = mm_to_px, px_to_mm
        self.px_mm = float(np.hypot(*(px_to_mm([[1, 0]]) - px_to_mm([[0, 0]]))[0]))

    def at(self, xy, r_mm=0.36):
        p = self.mm_to_px([xy])[0] - self.org
        r = max(1, int(round(r_mm / self.px_mm)))
        x, y = int(round(p[0])), int(round(p[1]))
        w = self.lab[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
        u = sorted(set(w[w > 0].tolist()))
        return u

    def pixels_mm(self, label):
        ys, xs = np.nonzero(self.lab == label)
        return self.px_to_mm(np.c_[xs + self.org[0], ys + self.org[1]])

    def gap(self, a, b):
        """Smallest distance (mm) between two pieces."""
        from scipy.spatial import cKDTree
        pa, pb = self.pixels_mm(a), self.pixels_mm(b)
        d, _ = cKDTree(pb).query(pa)
        return float(d.min())

    def near(self, xy, radius_mm, skip=()):
        """{piece: (nearest distance mm, penetration of the circle mm)} of the pieces within radius_mm of xy."""
        p = self.mm_to_px([xy])[0] - self.org
        R = int(math.ceil(radius_mm / self.px_mm)) + 2
        x0, y0 = int(round(p[0])), int(round(p[1]))
        sub = self.lab[max(0, y0 - R):y0 + R + 1, max(0, x0 - R):x0 + R + 1]
        yy, xx = np.mgrid[max(0, y0 - R):y0 + R + 1, max(0, x0 - R):x0 + R + 1]
        d = np.hypot(xx - p[0], yy - p[1]) * self.px_mm
        out = {}
        for u in np.unique(sub[sub > 0]):
            if int(u) in skip:
                continue
            m = float(d[sub == u].min())
            if m <= radius_mm:
                out[int(u)] = (round(m, 3), round(radius_mm - m, 3))
        return out


def place(row, outline, pads=None):
    """Pose of SW_CK_L202: origin on the centre of the Roland outline, kicad_rot 0; pins in roland_mm."""
    pads = pads or fp_pads()
    cx, cy = outline["centre"]
    kicad_rot = 0.0
    rcw = (-kicad_rot) % 360
    pins = []
    for n in sorted(pads, key=int):
        q = rot_cw([pads[n]["xy"]], rcw)[0] + (cx, cy)
        pins.append({"num": n, "x": round(float(q[0]), 4), "y": round(float(q[1]), 4), "net": PIN_NET[n],
                     "role": PIN_ROLE[n], "pad_mm": pads[n]["size"], "drill_mm": pads[n]["drill"]})
    rx = float(np.mean([h["xy_mm"][0] for h in row["holes"]]))
    right = [p for p in pins if p["num"] in ("1", "2", "3")]
    return {"x": round(cx, 4), "y": round(cy, 4), "kicad_rot": kicad_rot, "rot_cw": rcw, "pins": pins,
            "body_mm": {"x0": round(cx - L202_BODY[0] / 2, 3), "x1": round(cx + L202_BODY[0] / 2, 3),
                        "y0": round(cy - L202_BODY[1] / 2, 3), "y1": round(cy + L202_BODY[1] / 2, 3)},
            "actuator": {"centre": [round(cx, 4), round(cy, 4)], "travel_axis": "y", "on_end": "-y (pins 3, 6)",
                         "envelope_mm": [L202_HEIGHTS["actuator_wid"],
                                         L202_HEIGHTS["actuator_len"] + L202_HEIGHTS["travel"]]},
            "vs_roland": {"centre_minus_row_centre_mm": [round(cx - row["centre"][0], 3), round(cy - row["centre"][1], 3)],
                          "right_column_minus_row_x_mm": round(float(np.mean([p["x"] for p in right])) - rx, 3)}}


def copper_plan(row, pose, cop, wire_pads, extra):
    """The S1 copper redraw plan (C-4): Roland holes and their nets, new pads, shifts, conflicts, steps.
    wire_pads: {"P1": xy, ...} ribbon pads (ctrl_pad_mm); extra: {"d37": [pins xy], "cmh1": (xy, d), "edge": shapely
    polygon or None}."""
    pad_piece = {n: cop.at(wire_pads[n], 0.5) for n in NETS}
    hole_pieces = {u for h in row["holes"] for u in cop.at(h["xy_mm"])}
    holes = []
    for i, h in enumerate(row["holes"], 1):
        pieces = cop.at(h["xy_mm"])
        net, how = None, None
        for n in NETS:
            if set(pieces) & set(pad_piece[n]):
                net, how = n, "same copper piece as the ribbon pad"
        # a link across an ink line: only from a track piece (not a lone pad) to a ribbon-pad piece that holds no S1 hole
        if net is None and pieces and max((cop.lab == u).sum() for u in pieces) * cop.px_mm ** 2 > LONE_PAD_MM2:
            best = None
            for n in NETS:
                for a in pieces:
                    for b in pad_piece[n]:
                        if b in hole_pieces:
                            continue
                        g = cop.gap(a, b)
                        if best is None or g < best[0]:
                            best = (g, n)
            if best and best[0] <= LINK_MAX:
                net, how = best[1], f"across the ribbon outline ink line, gap {best[0]:.2f} mm"
        holes.append({"hole": f"h{i}", "id": h["id"], "xy_mm": h["xy_mm"], "pieces": pieces, "net": net,
                      "how": how or "single pad, no track (OFF throw)"})
    by_net = {}
    for h in holes:
        by_net.setdefault(h["net"], []).append(h)
    pins = {p["num"]: p for p in pose["pins"]}
    r_pad = max(p["pad_mm"] for p in pose["pins"]) / 2
    s1_pieces = sorted({u for h in holes for u in h["pieces"]})
    nets = []
    for n in NETS:
        pin = next(p for p in pose["pins"] if p["net"] == n)
        old = by_net.get(n, [])
        first = min(old, key=lambda h: math.hypot(h["xy_mm"][0] - pin["x"], h["xy_mm"][1] - pin["y"]))
        nets.append({"net": n, "pin": pin["num"], "role": pin["role"], "new_xy": [pin["x"], pin["y"]],
                     "roland_holes": [h["hole"] for h in old], "kept_end": first["hole"],
                     "shift_mm": round(math.hypot(first["xy_mm"][0] - pin["x"], first["xy_mm"][1] - pin["y"]), 3),
                     "dropped": [h["hole"] for h in old if h is not first]})
    conflicts = []
    for p in pose["pins"]:
        near = cop.near((p["x"], p["y"]), r_pad + CLEARANCE, skip=())
        for u, (d, pen) in sorted(near.items()):
            own = [h["hole"] for h in holes if u in h["pieces"]]
            owner = (by_hole_net(holes, own) if own else foreign_name(u, cop, extra))
            same = owner == p["net"]
            conflicts.append({"pin": p["num"], "pin_net": p["net"], "piece": u, "piece_is": owner, "distance_mm": d,
                              "needs_mm": round(pen, 3), "same_net": same,
                              "action": ("own copper, kept" if same else
                                         "Roland S1 copper of another net: redrawn by the plan" if own else
                                         "foreign copper: pull back locally by needs_mm (+ margin)")})
    cy, cx = pose["y"], pose["x"]
    pitch = abs(pins["2"]["y"] - pins["3"]["y"])
    gap_hi = round(cy - pitch / 2, 3)          # between pins 3/6 and 2/5
    gap_lo = round(cy + pitch / 2, 3)          # between pins 2/5 and 1/4
    chan_x = round(cx, 3)                      # between the two columns
    bx1 = pose["body_mm"]["x1"]
    # the four S1 tracks leave the switch to the east as horizontal tracks (P2, P1, P5, P6 from top to bottom); their
    # centre lines at x = body edge + 2.4 mm, where they are still straight
    xs = bx1 + 2.4
    ty = {n: track_y(cop, [u for h in by_net[n] for u in h["pieces"]], xs) for n in NETS}
    # bends east of the body, one per net, 1.2-1.4 mm apart (track 0.8 + clearance 0.2 + margin), so the order of the
    # nets is kept: P2 bends first (west-most), then P1, then P5; P6 ends in a via and goes on F.Cu (it must cross P5)
    bend = {"P2": round(bx1 + 1.25, 2), "P6": round(bx1 + 1.55, 2), "P1": round(bx1 + 2.65, 2), "P5": round(bx1 + 3.85, 2)}
    east = round(bx1 + 4.6, 2)
    p3, p2_, p5, p6 = ([pins[k]["x"], pins[k]["y"]] for k in ("3", "2", "5", "6"))
    steps = [
        {"net": "P2", "layer": "B.Cu", "keep_east_of_x": bend["P2"],
         "do": f"P2 (h1 track, y {ty['P2']:.2f}): bend down at x {bend['P2']} to y {p3[1]:.2f}, west into pin 3",
         "waypoints": [[east, ty["P2"]], [bend["P2"], ty["P2"]], [bend["P2"], p3[1]], p3]},
        {"net": "P1", "layer": "B.Cu", "keep_east_of_x": bend["P1"],
         "do": f"P1 (h2 track, y {ty['P1']:.2f}): bend down at x {bend['P1']} to y {p2_[1]:.2f}, west into pin 2",
         "waypoints": [[east, ty["P1"]], [bend["P1"], ty["P1"]], [bend["P1"], p2_[1]], p2_]},
        {"net": "P5", "layer": "B.Cu", "keep_east_of_x": bend["P5"],
         "do": f"P5 (h5 track, y {ty['P5']:.2f}): bend down at x {bend['P5']} to y {gap_lo} (gap between pins 2 and 1), "
               f"west through it into the channel between the columns (x {chan_x}), then into pin 5; the h5-h8 loop "
               f"and the h8 pad go",
         "waypoints": [[east, ty["P5"]], [bend["P5"], ty["P5"]], [bend["P5"], gap_lo], [chan_x, gap_lo], p5]},
        {"net": "P6", "layer": "B.Cu to the via, then F.Cu", "keep_east_of_x": bend["P6"],
         "do": f"P6 (h6/h7 track, y {ty['P6']:.2f}) has to cross P5 (pin 6 is the top-left pin). (a, recommended) the "
               f"B.Cu track ends in a via at x {bend['P6']}; F.Cu under the switch body: north to y {gap_hi} (gap "
               f"between pins 3 and 2), west to the channel, into pin 6 -- a Roland-style jumper on the component side. "
               f"(b) all B.Cu: below pins 1 / 4 (y >= {round(pins['1']['y'] + r_pad + CLEARANCE + TRACK / 2, 2)}), "
               f"west, and up the west side of the left column: the wide west track would have to give "
               f"{round(TRACK + 2 * CLEARANCE, 2)} mm more than the pad clearance",
         "waypoints": [[east, ty["P6"]], [bend["P6"], ty["P6"]]],
         "via": [bend["P6"], ty["P6"]],
         "fcu_waypoints": [[bend["P6"], ty["P6"]], [bend["P6"], gap_hi], [chan_x, gap_hi], p6]},
        {"net": None, "layer": "B.Cu",
         "do": "remove all Roland S1 copper west of the bends: pads h1-h8 (h3, h4 single OFF-throw pads; h6/h7 merged "
               "pad), the h5-h8 loop"},
    ]
    check = sketch_check(steps, pose, cop, s1_pieces)

    west = [c for c in conflicts if c["piece_is"].startswith("foreign")]
    if west:
        need = max(c["needs_mm"] for c in west)
        steps.append({"net": None, "do": f"foreign copper inside pad clearance: {sorted({c['piece_is'] for c in west})}; "
                                         f"pull its edge back by >= {need:.2f} mm along the pins it touches "
                                         f"({sorted({c['pin'] for c in west})})", "layer": "B.Cu"})
    mech = {}
    if extra.get("d37"):
        d = extra["d37"]
        mech["d37_pins_xy"] = d
        mech["body_top_y"] = pose["body_mm"]["y0"]
        mech["d37_pin_row_to_body_top_mm"] = round(pose["body_mm"]["y0"] - max(q[1] for q in d), 3)
        mech["d37_axis_x_minus_s1_x_mm"] = round(float(np.mean([q[0] for q in d])) - pose["x"], 3)
    if extra.get("cmh1"):
        (mx, my), md = extra["cmh1"]
        mech["cmh1"] = {"xy": [mx, my], "d_mm": md, "hole_centre_to_body_bottom_mm": round(my - pose["body_mm"]["y1"], 3)}
    if extra.get("edge") is not None:
        from shapely.geometry import Point, box
        e = extra["edge"]
        mech["pads_to_edge_mm"] = round(min(e.exterior.distance(Point(p["x"], p["y"])) for p in pose["pins"]) - r_pad, 3)
        b = pose["body_mm"]
        mech["body_inside_edge"] = bool(e.contains(box(b["x0"], b["y0"], b["x1"], b["y1"])))
        mech["body_to_edge_mm"] = round(e.exterior.distance(box(b["x0"], b["y0"], b["x1"], b["y1"])), 3)
    return {"copper_source": cop.source, "roland_holes": holes, "nets": nets, "pad_conflicts": conflicts,
            "steps": steps, "sketch_check": check, "s1_pieces": s1_pieces, "mechanical": mech,
            "rules": {"clearance_mm": CLEARANCE, "track_mm": TRACK, "pad_mm": 2 * r_pad}}


def track_y(cop, pieces, x, half=0.07):
    """Centre line y (mm) of the copper of `pieces` in the column x +- half (mid-range of the pixels there)."""
    q = np.vstack([cop.pixels_mm(u) for u in pieces])
    s = q[np.abs(q[:, 0] - x) <= half]
    return round(float((s[:, 1].min() + s[:, 1].max()) / 2), 3)


def sketch_check(steps, pose, cop, s1_pieces):
    """Clearances of the sketch (tracks TRACK wide, pads 2.4 mm, via 0.6 mm): between nets on each layer, to the pads
    of other nets, and on B.Cu to the Roland copper that stays (pieces other than the S1 ones, and the kept east parts
    of the S1 tracks are the tracks themselves)."""
    from shapely.geometry import LineString, Point
    r_pad = max(p["pad_mm"] for p in pose["pins"]) / 2
    shapes = {"B": [], "F": []}
    for p in pose["pins"]:
        for lay in ("B", "F"):
            shapes[lay].append((p["net"] or f"NC{p['num']}", Point(p["x"], p["y"]).buffer(r_pad)))
    for st in steps:
        if st.get("waypoints"):
            shapes["B"].append((st["net"], LineString(st["waypoints"]).buffer(TRACK / 2)))
        if st.get("via"):
            for lay in ("B", "F"):
                shapes[lay].append((st["net"], Point(*st["via"]).buffer(0.3)))
        if st.get("fcu_waypoints"):
            shapes["F"].append((st["net"], LineString(st["fcu_waypoints"]).buffer(TRACK / 2)))
    worst = {}
    for lay, sh in shapes.items():
        m = None
        for i in range(len(sh)):
            for j in range(i + 1, len(sh)):
                if sh[i][0] == sh[j][0]:
                    continue
                d = sh[i][1].distance(sh[j][1])
                if m is None or d < m[0]:
                    m = (d, sh[i][0], sh[j][0])
        worst[lay] = {"min_mm": round(m[0], 3), "between": [m[1], m[2]]}
    # B.Cu tracks of the sketch vs Roland copper that is not S1 copper (pads: see pad_conflicts)
    other = np.isin(cop.lab, list(s1_pieces), invert=True) & (cop.lab > 0)
    tracks = [(st["net"], LineString(st["waypoints"]).buffer(TRACK / 2)) for st in steps if st.get("waypoints")]
    b = np.array([g.bounds for _, g in tracks])
    lo = cop.mm_to_px([[b[:, 0].min() - 1, b[:, 1].min() - 1]])[0] - cop.org
    hi = cop.mm_to_px([[b[:, 2].max() + 1, b[:, 3].max() + 1]])[0] - cop.org
    x0, y0 = np.floor(np.minimum(lo, hi)).astype(int)
    x1, y1 = np.ceil(np.maximum(lo, hi)).astype(int)
    ys, xs = np.nonzero(other[y0:y1, x0:x1])
    pts = cop.px_to_mm(np.c_[xs + x0 + cop.org[0], ys + y0 + cop.org[1]])
    labs = cop.lab[ys + y0, xs + x0]
    near = {}
    for n, g in tracks:
        for (x, y), u in zip(pts, labs):
            d = g.exterior.distance(Point(x, y)) if not g.contains(Point(x, y)) else 0.0
            if d < 0.6 and (int(u) not in near or d < near[int(u)][0]):
                near[int(u)] = (round(d, 3), n)
    area = {u: round(float((cop.lab == u).sum()) * cop.px_mm ** 2, 2) for u in near}
    return {"layers": worst,
            "b_cu_vs_other_roland_copper": {str(k): {"min_mm": v[0], "net": v[1], "piece_mm2": area[k],
                                                     "kind": ("faint speck (back-side lettering of the sheet, Task 7c "
                                                              "'faint' islands), not copper" if area[k] < FAINT_MM2
                                                              else "copper")}
                                            for k, v in sorted(near.items())},
            "rule_mm": CLEARANCE, "note": "sketch only (straight segments); C-4 draws arcs and teardrops"}


def by_hole_net(holes, own):
    nets = sorted({h["net"] or "open" for h in holes if h["hole"] in own})
    return nets[0] if len(nets) == 1 else "/".join(nets)


def foreign_name(u, cop, extra):
    """'foreign: piece <u> (<parts whose pins sit on it>)'."""
    refs = sorted({ref for ref, pts in (extra.get("part_pins") or {}).items() for xy in pts if u in cop.at(xy, 0.3)})
    return f"foreign: piece {u}" + (f" ({', '.join(refs)})" if refs else "")


def build(row, gray, mm_to_px, px_to_mm, wire_pads, extra):
    """Everything for placement.json restored.S1 (pose, outline, copper plan)."""
    outline = roland_outline(gray, mm_to_px, row)
    pose = place(row, outline)
    cop = Copper(mm_to_px, px_to_mm)
    plan = copper_plan(row, pose, cop, wire_pads, extra)
    return outline, pose, plan
