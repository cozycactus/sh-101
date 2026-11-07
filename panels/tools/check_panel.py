"""Alignment check of the front panel against the control board (Task 4).  run(board_pcb, panel_pcb) -> [str]; [] = ok.

Both files are read as TEXT.  The panel's Edge.Cuts are chained into closed contours (the largest is the outline, the
others are cutouts), NPTH pads and Edge.Cuts circles are round holes.  Checks:
  * Eurorack (Doepfer): outline 528.0 x 128.5 rectangle centred on the board's Edge.Cuts; thickness panel_geom.PANEL_T
    (1.6, JLCPCB aluminium); rail holes
    d 3.2, 3.0 from the top / bottom edge, x - x0 = 7.5 + n * 5.08, in top/bottom pairs, as panel_geom.rail_holes
    places them (both ends, every 20HP); the board outline and every opening outside the 10 mm rail strips;
  * standoffs: a d 3.2 hole at every panels/standoffs.json place;
  * alignment, every control of the board (planned BOM panels/bom_plan.json) has exactly one opening over its mid
    point, and
      slider        the lever (lever_w along x lever_t across) swept over the whole travel lies inside the slot with
                    >= 0.3 clearance (plan "Проверки совмещения"), the travel axis inside too;
      slide_switch  the actuator (act_w x act_t) over its travel, >= 0.3;
      rotary        the bushing circle inside its hole with >= ROUND_CLEAR (the plan's d + 0.4);
      pot_rotary    the shaft circle inside its hole with >= ROUND_CLEAR;
      led + pipe    a round hole of the pipe's datasheet diameter centred on the lens (<= PIPE_ALIGN);
      led alone     the lens inside its window with >= 0.15;
    no opening without a control under it and no unexplained hole;
  * the 1.5 mm rule: every opening >= 1.5 from rail and standoff hole edges, the panel edge and the other openings;
  * fab (panels/fab.md, JLCPCB aluminium): cutout width >= 1.6 (minimum slot), internal corners rounded with
    r >= ROUTER_R 0.8 (no sharp corners), drilled holes 1.0 .. 6.3 mm (panel_geom constants);
  * silkscreen (Task 5): every top-level F.SilkS item (gr_line, gr_poly; anything else on a silk layer is reported)
    >= SILK_CLEAR (0.3, task brief) from every cutout, hole and the panel edge, outside the 10 mm rail strips, lines
    >= the fab minimum (0.15) and filled outlines with no part narrower than it (thin_parts), and >= SILK_CLEAR clear
    of what covers the face so it stays visible: slider caps over the whole travel and knobs (panels/knobs.json),
    standoff screw heads (M3 pan head r 2.8), light-pipe domes.
"""
from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import shapely
from shapely.geometry import LineString, Point, Polygon, box

import controls as ctl_mod
import panel_geom as pg

ROOT = Path(__file__).resolve().parents[2]
PANELS = ROOT / "panels"
STANDOFFS = PANELS / "standoffs.json"
KNOBS = PANELS / "knobs.json"
SILK_CLEAR = 0.3         # task brief: silkscreen >= 0.3 from every cutout / hole (and from caps, knobs, screw heads)
SILK_MIN_LINE = 0.15     # panels/fab.md, JLCPCB minimum legend line width
SCREW_HEAD_R = 2.8       # ISO 7045 M3 pan head (dk 5.6) on the panel face at every standoff hole

TOL = 1e-3               # numeric tolerance of the clearance checks (mm)
POS_TOL = 0.01           # position / size tolerance of the Eurorack and standoff checks (mm)
TRAVEL_CLEAR = 0.3       # plan: clearance to the opening edge over the whole travel
ROUND_CLEAR = 0.2        # plan table: bushing / shaft d + 0.4 -> 0.2 radial
LED_CLEAR = 0.15         # bare LED window: lens + 0.3 -> 0.15 per side
PIPE_ALIGN = 0.05        # light-pipe hole centre to the LED lens centre
MIN_SLOT = pg.MIN_SLOT_W # JLCPCB aluminium minimum slot width (1.6)
MIN_HOLE = pg.MIN_HOLE   # JLCPCB aluminium minimum drill (1.0, order form)
ARC_SEG = 1e-4           # arc discretisation: max chord sagitta (mm), well under TOL


@dataclass
class Hole:
    cx: float
    cy: float
    r: float
    src: str                 # "npth" | "edge"
    ref: str = ""

    @property
    def geom(self):
        return Point(self.cx, self.cy).buffer(self.r, quad_segs=128)


@dataclass
class Cutout:
    poly: Polygon
    arcs: list = field(default_factory=list)          # radii of the arcs in the contour
    sharp_corners: int = 0                            # line-line joints that are not tangent


@dataclass
class Panel:
    thickness: float
    outline: Polygon | None
    outline_rect: tuple | None
    cutouts: list
    holes: list
    problems: list
    silk: list = field(default_factory=list)


@dataclass
class Silk:
    kind: str                # "line" | "poly"
    geom: object             # shapely geometry of the printed area (lines with their width, round ends)
    width: float             # line width (0 for a filled outline)
    desc: str


_SILK = re.compile(r"\n\t\((gr_\w+)\n(.*?)\n\t\)(?=\n)", re.S)


def read_silk(text):
    """(silk items, problems) of the top-level F.SilkS / B.SilkS graphics; footprint silk is reported."""
    items, problems = [], []
    for m in _SILK.finditer(text):
        kind, body = m.group(1), m.group(2)
        lm = re.search(r'\n\t\t\(layer "([^"]*)"\)', body)
        if not lm or not lm.group(1).endswith(".SilkS"):
            continue
        if lm.group(1) != "F.SilkS":
            problems.append(f"silk: {kind} on {lm.group(1)} (the panel prints the front only)")
            continue
        wm = re.search(r"\(stroke\s*\(width ([-\d.]+)\)", body)
        w = float(wm.group(1)) if wm else 0.0
        if kind == "gr_line":
            a, b = pg._pt(body, "start"), pg._pt(body, "end")
            items.append(Silk("line", LineString([a, b]).buffer(w / 2, quad_segs=8), w,
                              f"silk line {_xy(a)}-{_xy(b)}"))
        elif kind == "gr_poly" and re.search(r"\(fill (yes|solid)\)", body):
            pts = [(float(a), float(b)) for a, b in re.findall(pg._XY % "xy", body)]
            g = Polygon(pts).buffer(0)
            if w > 0:
                g = g.buffer(w / 2)
            items.append(Silk("poly", g, w, f"silk outline at {_xy(pts[0])}"))
        else:
            problems.append(f"silk: {kind} on F.SilkS is not checked by check_panel (use gr_line / filled gr_poly)")
    for fp in ctl_mod.footprints(text):
        block = fp.block[:fp.block.find("\n\t)", 1) + 3]
        for lm in re.finditer(r'\((fp_\w+)\n(?:(?!\n\t\t\)).)*?\(layer "([FB]\.SilkS)"\)', block, re.S):
            problems.append(f"silk: footprint {fp.ref} has {lm.group(1)} on {lm.group(2)} (not checked)")
    return items, problems


def thin_parts(geom, w):
    """Parts of a filled outline narrower than w: what an opening with a disc of diameter w removes, apart from the
    slivers it always takes at convex corners (a corner sliver stays within ~4 r of its corner and under ~3 r^2 even
    at 30 deg; a w x 2w strip of half the width is ~8 r^2 and ~4.5 r long)."""
    r = w / 2
    opened = geom.buffer(-r, quad_segs=16).buffer(r, quad_segs=16)
    lost = geom.difference(opened.buffer(1e-4, quad_segs=16))
    out = []
    for g in getattr(lost, "geoms", [lost]):
        if g.is_empty:
            continue
        x0, y0, x1, y1 = g.bounds
        if g.area > 3.0 * r * r or math.hypot(x1 - x0, y1 - y0) > 4.0 * r:
            out.append(g)
    return out


# ----------------------------------------------------------------------------------------------- parsing
def min_stroke(geom, start=0.10, step=0.0025, stop=0.5):
    """Thinnest stroke of a filled outline: the smallest disc diameter (from `start`, in `step`s) for which thin_parts
    finds something, i.e. the widest disc that still passes everywhere (corner slivers excepted).  Scanned upwards
    because thin_parts' corner allowance grows with the disc and would hide a whole small glyph."""
    w = start
    while w < stop and not thin_parts(geom, w):
        w = round(w + step, 6)
    return w


def _arc_centre(a, m, b):
    ax, ay = a
    bx, by = m
    cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return (ux, uy), math.dist((ux, uy), a)


def _arc_points(a, m, b):
    """Points along the arc a -> m -> b (inclusive), chord sagitta <= ARC_SEG."""
    c, r = _arc_centre(a, m, b)
    t0, tm, t1 = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (a, m, b))

    def ccw(x, y):                                       # angle from x to y going counter-clockwise (math sense)
        return (y - x) % (2 * math.pi)

    sweep = ccw(t0, t1)
    if ccw(t0, tm) > sweep:                              # mid not on the ccw path -> go clockwise
        sweep -= 2 * math.pi
    step = 2 * math.acos(max(-1.0, 1 - ARC_SEG / r)) if r > ARC_SEG else math.pi / 8
    n = max(2, int(math.ceil(abs(sweep) / step)))
    return [(c[0] + r * math.cos(t0 + sweep * i / n), c[1] + r * math.sin(t0 + sweep * i / n)) for i in range(n + 1)], r


def _key(p):
    return (round(p[0], 4), round(p[1], 4))


def _chain(segs):
    """Chain open segments [(kind, a, b, data)] into closed loops; returns ([loops], leftover count)."""
    ends = {}
    for i, s in enumerate(segs):
        for p in (s[1], s[2]):
            ends.setdefault(_key(p), []).append(i)
    used, loops = set(), []
    for i in range(len(segs)):
        if i in used:
            continue
        loop, cur, at = [], i, segs[i][1]
        while cur is not None and cur not in used:
            used.add(cur)
            k, a, b, data = segs[cur]
            if _key(a) != _key(at):
                a, b = b, a
                if k == "arc":
                    data = dict(data, rev=True)
            loop.append((k, a, b, data))
            at = b
            nxt = [j for j in ends.get(_key(at), []) if j not in used]
            cur = nxt[0] if nxt else None
        if _key(loop[0][1]) == _key(loop[-1][2]):
            loops.append(loop)
        else:
            return loops, len(segs) - sum(len(lp) for lp in loops)
    return loops, 0


def _loop_cutout(loop):
    pts, arcs, sharp = [], [], 0
    dirs = []                                            # (incoming dir, outgoing dir) per element
    for k, a, b, data in loop:
        if k == "line":
            seg = [a, b]
            d = (b[0] - a[0], b[1] - a[1])
            dirs.append((d, d))
        else:
            m = data["mid"]
            ap, r = _arc_points(a, m, b) if not data.get("rev") else _arc_points(b, m, a)
            seg = ap if not data.get("rev") else ap[::-1]
            arcs.append(r)
            dirs.append(((seg[1][0] - seg[0][0], seg[1][1] - seg[0][1]), (seg[-1][0] - seg[-2][0], seg[-1][1] - seg[-2][1])))
        pts += seg[:-1]
    for i in range(len(loop)):                           # joint between element i and i+1
        if loop[i][0] == "line" and loop[(i + 1) % len(loop)][0] == "line":
            u, v = dirs[i][1], dirs[(i + 1) % len(loop)][0]
            cr = u[0] * v[1] - u[1] * v[0]
            if abs(cr) > 1e-9 * math.hypot(*u) * math.hypot(*v):
                sharp += 1
    return Cutout(poly=Polygon(pts).buffer(0), arcs=arcs, sharp_corners=sharp)


_PAD = re.compile(r'\n\t\t\(pad "([^"]*)" (\S+) (\S+)\n\t\t\t\(at ([-\d.]+) ([-\d.]+)(?: [-\d.]+)?\)'
                  r'\n\t\t\t\(size ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\t\)', re.S)


def read_panel(panel_pcb):
    text = Path(panel_pcb).read_text()
    problems = []
    m = re.search(r"\n\t\(general\n\t\t\(thickness ([-\d.]+)\)", text)
    thickness = float(m.group(1)) if m else float("nan")
    contours, holes, segs = [], [], []
    for kind, g in pg.edge_items(text):
        if kind == "gr_rect":
            (ax, ay), (bx, by) = g["start"], g["end"]
            x0, x1, y0, y1 = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
            contours.append((Cutout(poly=box(x0, y0, x1, y1), sharp_corners=4), (x0, y0, x1, y1)))
        elif kind == "gr_circle":
            holes.append(Hole(g["center"][0], g["center"][1], math.dist(g["center"], g["end"]), "edge"))
        elif kind == "gr_poly":
            contours.append((Cutout(poly=Polygon(g["pts"]).buffer(0), sharp_corners=len(g["pts"])), None))
        elif kind == "gr_line":
            segs.append(("line", g["start"], g["end"], {}))
        else:
            segs.append(("arc", g["start"], g["end"], {"mid": g["mid"]}))
    loops, left = _chain(segs)
    if left:
        problems.append(f"Edge.Cuts: {left} segments do not form closed contours")
    contours += [(_loop_cutout(lp), None) for lp in loops]
    for fp in ctl_mod.footprints(text):
        block = fp.block[:fp.block.find("\n\t)", 1) + 3]          # the footprint itself, not what follows it
        if re.search(r'\(layer "Edge.Cuts"\)', block):
            problems.append(f"footprint {fp.ref}: Edge.Cuts graphics inside a footprint (not supported)")
        for pm in _PAD.finditer(block):
            if pm.group(2) != "np_thru_hole":
                problems.append(f"footprint {fp.ref}: {pm.group(2)} pad on the panel (copper)")
                continue
            dm = re.search(r"\(drill ([-\d.]+)\)", pm.group(8))
            x, y = fp.to_board((float(pm.group(4)), float(pm.group(5))))
            holes.append(Hole(x, y, float(dm.group(1)) / 2, "npth", fp.ref))
    silk, sp = read_silk(text)
    problems += sp
    if not contours:
        return Panel(thickness, None, None, [], holes, problems + ["Edge.Cuts: no outline"], silk)
    contours.sort(key=lambda c: -c[0].poly.area)
    outer, rect = contours[0]
    cutouts = [c for c, _ in contours[1:]]
    for c in cutouts:
        if not outer.poly.contains(c.poly):
            problems.append(f"Edge.Cuts: cutout at {_xy(c.poly.centroid)} not inside the outline")
    for h in holes:
        if not outer.poly.contains(Point(h.cx, h.cy)):
            problems.append(f"hole {h.ref or ''} at {_xy((h.cx, h.cy))} outside the outline")
    return Panel(thickness, outer.poly, rect, cutouts, holes, problems, silk)


def _xy(p):
    x, y = (p.x, p.y) if hasattr(p, "x") else p
    return f"({x:.3f}, {y:.3f})"


# ----------------------------------------------------------------------------------------------- checks
def _rect(mid, axis, along, across):
    u = axis
    n = (-u[1], u[0])
    return Polygon([(mid[0] + sa * u[0] * along / 2 + sb * n[0] * across / 2,
                     mid[1] + sa * u[1] * along / 2 + sb * n[1] * across / 2)
                    for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def _clearance(inner, outer_geom):
    """Distance from `inner` to the boundary of `outer_geom` if inner lies inside it, else minus the overlap depth."""
    if outer_geom.contains(inner):
        return outer_geom.boundary.distance(inner)
    out = inner.difference(outer_geom)
    return -max((outer_geom.distance(Point(p)) for g in getattr(out, "geoms", [out])
                 for p in getattr(g, "exterior", g).coords), default=0.0)


def _check_control(c, item, parts):
    """Messages for control c in its opening (`item` = Cutout or Hole)."""
    e, msgs = c.parts, []
    geom = item.poly if isinstance(item, Cutout) else item.geom
    if c.kind in ("slider", "slide_switch"):
        along_part = e["lever_w"] if c.kind == "slider" else e["act_w"]
        across_part = e["lever_t"] if c.kind == "slider" else e["act_t"]
        what = "lever" if c.kind == "slider" else "actuator"
        u = c.axis_dir
        swept = _rect(c.mid, u, e["travel"] + along_part, across_part)
        cl = _clearance(swept, geom)
        if cl < TRAVEL_CLEAR - TOL:
            off = geom.centroid
            msgs.append(f"{c.ref}: {what} over the {e['travel']} mm travel has {cl:.3f} mm to the opening edge "
                        f"(< {TRAVEL_CLEAR}); opening centre {off.x - c.mid[0]:+.3f}, {off.y - c.mid[1]:+.3f} mm "
                        f"from the mid-travel point")
        axis = LineString([(c.mid[0] - u[0] * e["travel"] / 2, c.mid[1] - u[1] * e["travel"] / 2),
                           (c.mid[0] + u[0] * e["travel"] / 2, c.mid[1] + u[1] * e["travel"] / 2)])
        if not geom.contains(axis):
            msgs.append(f"{c.ref}: travel axis leaves the opening")
    elif c.kind in ("rotary", "pot_rotary"):
        d = e["bushing_d"] if c.kind == "rotary" else e["shaft_d"]
        what = "bushing" if c.kind == "rotary" else "shaft"
        if isinstance(item, Hole):
            cl = item.r - d / 2 - math.dist((item.cx, item.cy), c.mid)
        else:
            cl = _clearance(Point(c.mid).buffer(d / 2, quad_segs=128), geom)
        if cl < ROUND_CLEAR - TOL:
            msgs.append(f"{c.ref}: {what} d {d} has {cl:.3f} mm to its hole edge (< {ROUND_CLEAR})")
    elif c.kind == "led":
        pipe = c.pipe or ((parts or {}).get(c.pipe_mpn) if c.pipe_mpn else None)
        if pipe:
            if not isinstance(item, Hole):
                msgs.append(f"{c.ref}: light pipe {c.pipe_mpn} needs a round hole")
            else:
                off = math.dist((item.cx, item.cy), c.mid)
                if abs(2 * item.r - pipe["panel_hole_d"]) > POS_TOL:
                    msgs.append(f"{c.ref}: pipe hole d {2 * item.r:.3f} != {c.pipe_mpn} panel hole "
                                f"{pipe['panel_hole_d']}")
                if off > PIPE_ALIGN:
                    msgs.append(f"{c.ref}: pipe hole {off:.3f} mm off the LED lens centre (> {PIPE_ALIGN})")
        else:
            from controls import kicad_rotate
            lens = _rect(c.mid, kicad_rotate((1.0, 0.0), c.rot), e["d"], e["w"])
            cl = _clearance(lens, geom)
            if cl < LED_CLEAR - TOL:
                msgs.append(f"{c.ref}: LED lens has {cl:.3f} mm to its window edge (< {LED_CLEAR})")
    else:
        msgs.append(f"{c.ref}: no alignment rule for kind {c.kind!r}")
    return msgs


def run(board_pcb, panel_pcb, standoffs=STANDOFFS, parts=None, plan=None, knobs=KNOBS):
    msgs = []
    parts = ctl_mod.load_parts() if parts is None else parts
    plan = (ctl_mod.load_plan() if ctl_mod.PLAN.exists() else None) if plan is None else plan
    board_text = Path(board_pcb).read_text()
    pnl = read_panel(panel_pcb)
    msgs += pnl.problems
    if pnl.outline is None:
        return msgs

    # ------------------------------------------------------------------ Eurorack outline
    want = pg.outline(board_pcb)
    x0, y0, x1, y1 = want
    if pnl.outline_rect is None:
        msgs.append("outline is not a rectangle (gr_rect)")
    else:
        px0, py0, px1, py1 = pnl.outline_rect
        if abs((px1 - px0) - pg.PANEL_W) > POS_TOL or abs((py1 - py0) - pg.PANEL_H) > POS_TOL:
            msgs.append(f"outline {px1 - px0:.3f} x {py1 - py0:.3f}, Eurorack 3U 104HP is "
                        f"{pg.PANEL_W} x {pg.PANEL_H}")
        if math.dist(((px0 + px1) / 2, (py0 + py1) / 2), ((x0 + x1) / 2, (y0 + y1) / 2)) > POS_TOL:
            msgs.append(f"outline centre {_xy(((px0 + px1) / 2, (py0 + py1) / 2))} != control board centre "
                        f"{_xy(((x0 + x1) / 2, (y0 + y1) / 2))}")
        x0, y0, x1, y1 = px0, py0, px1, py1
    if abs(pnl.thickness - pg.PANEL_T) > 1e-6:
        msgs.append(f"board thickness {pnl.thickness}, panel is {pg.PANEL_T} mm")
    bx0, by0, bx1, by1 = pg.board_bbox(board_text)
    if by0 - y0 < pg.RAIL_ZONE - TOL or y1 - by1 < pg.RAIL_ZONE - TOL:
        msgs.append(f"control board {by0 - y0:.2f} / {y1 - by1:.2f} mm from the top / bottom panel edge "
                    f"(rail zone {pg.RAIL_ZONE})")
    if bx0 < x0 or bx1 > x1:
        msgs.append("control board wider than the panel")

    # ------------------------------------------------------------------ controls and their openings
    cs = ctl_mod.read_controls(board_pcb, parts, plan)
    items = [("cut", i, c) for i, c in enumerate(pnl.cutouts)] + [("hole", i, h) for i, h in enumerate(pnl.holes)]
    owner = {}
    for c in cs:
        p = Point(c.mid)
        hit = [(k, i, it) for k, i, it in items
               if (it.poly if k == "cut" else it.geom).buffer(1e-6).contains(p)]
        if not hit:
            msgs.append(f"{c.ref}: no panel opening over its mid point {_xy(c.mid)}")
            continue
        if len(hit) > 1:
            msgs.append(f"{c.ref}: {len(hit)} openings over its mid point")
        k, i, it = hit[0]
        if (k, i) in owner:
            msgs.append(f"{c.ref}: shares its opening with {owner[(k, i)]}")
        owner[(k, i)] = c.ref
        msgs += _check_control(c, it, parts)

    # ------------------------------------------------------------------ rail and standoff holes
    rail_y = (y0 + pg.RAIL_EDGE, y1 - pg.RAIL_EDGE)
    rail = [h for i, h in enumerate(pnl.holes) if ("hole", i) not in owner
            and min(abs(h.cy - y) for y in rail_y) <= POS_TOL]
    for h in rail:
        n = (h.cx - x0 - pg.RAIL_X0) / pg.HP_MM
        if abs(n - round(n)) * pg.HP_MM > POS_TOL:
            msgs.append(f"rail hole at {_xy((h.cx, h.cy))} off the 5.08 grid (n = {n:.3f})")
        if abs(2 * h.r - pg.RAIL_D) > POS_TOL:
            msgs.append(f"rail hole at {_xy((h.cx, h.cy))} d {2 * h.r:.3f}, Eurorack {pg.RAIL_D}")
    tops = sorted(round(h.cx, 3) for h in rail if abs(h.cy - rail_y[0]) <= POS_TOL)
    bots = sorted(round(h.cx, 3) for h in rail if abs(h.cy - rail_y[1]) <= POS_TOL)
    if tops != bots:
        msgs.append(f"rail holes not in top/bottom pairs: top {tops}, bottom {bots}")
    ops_board = pg.openings(cs, parts)
    expect = sorted((round(x, 3), round(y, 3)) for x, y in pg.rail_holes((x0, y0, x1, y1), ops_board))
    have = sorted((round(h.cx, 3), round(h.cy, 3)) for h in rail)
    if [p for p in expect if not any(math.dist(p, q) <= POS_TOL for q in have)]:
        msgs.append(f"rail holes missing at {[p for p in expect if not any(math.dist(p, q) <= POS_TOL for q in have)]}")
    ends = [x0 + pg.RAIL_X0, x0 + pg.RAIL_X0 + pg.RAIL_END_N * pg.HP_MM]
    for xe in ends:
        if not any(abs(x - xe) <= POS_TOL for x in tops) or not any(abs(x - xe) <= POS_TOL for x in bots):
            msgs.append(f"no rail-hole pair at the panel end x = {xe:.2f}")
    if any(b - a > (pg.RAIL_EVERY_HP + pg.MAX_SHIFT_HP + 1) * pg.HP_MM + POS_TOL for a, b in zip(tops, tops[1:])):
        msgs.append(f"rail-hole pairs further apart than ~{pg.RAIL_EVERY_HP}HP: {tops}")
    so = json.loads(Path(standoffs).read_text()) if standoffs else []
    so_holes = []
    for s in so:
        hit = [h for h in pnl.holes if math.dist((h.cx, h.cy), (s["x"], s["y"])) <= POS_TOL]
        if not hit:
            msgs.append(f"standoff {s['id']}: no hole at {_xy((s['x'], s['y']))}")
            continue
        if abs(2 * hit[0].r - s["d"]) > POS_TOL:
            msgs.append(f"standoff {s['id']}: hole d {2 * hit[0].r:.3f} != {s['d']}")
        so_holes.append(hit[0])
    known = {id(h) for h in rail + so_holes} | {id(pnl.holes[i]) for k, i in owner if k == "hole"}
    for h in pnl.holes:
        if id(h) not in known:
            msgs.append(f"hole {h.ref} at {_xy((h.cx, h.cy))} d {2 * h.r:.3f}: no control, rail or standoff")
    for i, c in enumerate(pnl.cutouts):
        if ("cut", i) not in owner:
            msgs.append(f"cutout at {_xy(c.poly.centroid)}: no control under it")

    # ------------------------------------------------------------------ 1.5 mm rule, rail strips, fab
    opened = [(owner[(k, i)], (it.poly if k == "cut" else it.geom)) for k, i, it in items if (k, i) in owner]
    edge = pnl.outline.exterior
    for ref, g in opened:
        d = edge.distance(g)
        if d < pg.OPEN_CLEAR - TOL:
            msgs.append(f"{ref}: opening {d:.3f} mm from the panel edge (< {pg.OPEN_CLEAR})")
        gy0, gy1 = g.bounds[1], g.bounds[3]
        if gy0 - y0 < pg.RAIL_ZONE - TOL or y1 - gy1 < pg.RAIL_ZONE - TOL:
            msgs.append(f"{ref}: opening inside the {pg.RAIL_ZONE} mm rail strip")
        for h in rail + so_holes:
            d = g.distance(Point(h.cx, h.cy)) - h.r
            if d < pg.OPEN_CLEAR - TOL:
                what = f"standoff {h.ref}" if h in so_holes else "rail hole"
                msgs.append(f"{ref}: opening {d:.3f} mm from the {what} at {_xy((h.cx, h.cy))} (< {pg.OPEN_CLEAR})")
    for a in range(len(opened)):
        for b in range(a + 1, len(opened)):
            d = opened[a][1].distance(opened[b][1])
            if d < pg.OPEN_CLEAR - TOL:
                msgs.append(f"{opened[a][0]} / {opened[b][0]}: openings {d:.3f} mm apart (< {pg.OPEN_CLEAR})")
    for c in pnl.cutouts:
        ref = next((owner[(k, i)] for k, i, it in items if it is c and (k, i) in owner), _xy(c.poly.centroid))
        mrr = shapely.minimum_rotated_rectangle(c.poly)
        xy = list(mrr.exterior.coords)
        w = min(math.dist(xy[0], xy[1]), math.dist(xy[1], xy[2]))
        if w < MIN_SLOT - TOL:
            msgs.append(f"{ref}: cutout {w:.3f} mm wide (< {MIN_SLOT}, JLCPCB aluminium minimum slot)")
        if c.sharp_corners:
            msgs.append(f"{ref}: cutout has {c.sharp_corners} sharp corners (router radius {pg.ROUTER_R})")
        if any(r < pg.ROUTER_R - 1e-4 for r in c.arcs):
            msgs.append(f"{ref}: cutout corner radius {min(c.arcs):.3f} < router radius {pg.ROUTER_R}")
    for h in pnl.holes:
        if h.src == "npth" and not (MIN_HOLE - 1e-6 <= 2 * h.r <= pg.MAX_DRILL + 1e-6):
            msgs.append(f"drilled hole {h.ref} d {2 * h.r:.3f} outside {MIN_HOLE}..{pg.MAX_DRILL} (JLCPCB)")

    # ------------------------------------------------------------------ silkscreen (Task 5)
    if pnl.silk:
        k = json.loads(Path(knobs).read_text()) if knobs else None
        msgs += _check_silk(pnl, cs, (x0, y0, x1, y1), so_holes, k)
    return msgs


def _face_covers(cs, so_holes, knobs):
    """{name: geometry} of what covers the panel face: slider caps over the whole travel (knobs.json body_l along the
    travel, body_w across), knobs, standoff screw heads, light-pipe domes."""
    out = {}
    for c in cs:
        if c.kind == "slider" and knobs:
            k = knobs["slider_cap_ptl"] if c.mpn.startswith("PTL") and knobs.get("slider_cap_ptl") \
                else knobs["slider_cap"]
            out[c.ref] = _rect(c.mid, c.axis_dir, c.parts["travel"] + k["body_l"], k["body_w"])
        elif c.kind == "rotary" and knobs:
            out[c.ref] = Point(c.mid).buffer(knobs["knob_rotary"]["d"] / 2, quad_segs=32)
        elif c.kind == "pot_rotary" and knobs:
            out[c.ref] = Point(c.mid).buffer(knobs["knob_tune"]["d"] / 2, quad_segs=32)
        elif c.kind == "led" and c.pipe:
            out[c.ref] = Point(c.mid).buffer(c.pipe["dome_d"] / 2, quad_segs=16)
    for h in so_holes:
        out[h.ref or _xy((h.cx, h.cy))] = Point(h.cx, h.cy).buffer(SCREW_HEAD_R, quad_segs=16)
    return out


def _check_silk(pnl, cs, rect, so_holes, knobs):
    from shapely.ops import unary_union
    x0, y0, x1, y1 = rect
    msgs = []
    cuts = unary_union([c.poly for c in pnl.cutouts] + [h.geom for h in pnl.holes])
    cov = _face_covers(cs, so_holes, knobs)
    allcov = unary_union(list(cov.values()))
    edge = pnl.outline.exterior
    for s in pnl.silk:
        g = s.geom
        d = g.distance(cuts)
        if d < SILK_CLEAR - TOL:
            msgs.append(f"{s.desc}: {d:.3f} mm from a cutout / hole (< {SILK_CLEAR})")
        if not pnl.outline.contains(g) or edge.distance(g) < SILK_CLEAR - TOL:
            msgs.append(f"{s.desc}: {edge.distance(g):.3f} mm from the panel edge (< {SILK_CLEAR})")
        b = g.bounds
        if b[1] < y0 + pg.RAIL_ZONE - TOL or b[3] > y1 - pg.RAIL_ZONE + TOL:
            msgs.append(f"{s.desc}: in the {pg.RAIL_ZONE} mm rail strip")
        if g.distance(allcov) < SILK_CLEAR - TOL:
            hit = [r for r, c in cov.items() if g.distance(c) < SILK_CLEAR - TOL]
            msgs.append(f"{s.desc}: hidden under / within {SILK_CLEAR} of {hit}")
        if s.kind == "line" and s.width < SILK_MIN_LINE - 1e-9:
            msgs.append(f"{s.desc}: silk line {s.width} < {SILK_MIN_LINE} (JLCPCB)")
        if s.kind == "poly" and thin_parts(g, SILK_MIN_LINE):
            msgs.append(f"{s.desc}: silk outline has parts narrower than {SILK_MIN_LINE} (JLCPCB)")
    return msgs


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    board = Path(argv[0]) if argv else ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
    panel = Path(argv[1]) if len(argv) > 1 else PANELS / "sh101-panel-3u" / "sh101-panel-3u.kicad_pcb"
    msgs = run(board, panel)
    for m in msgs:
        print(m)
    print("check_panel:", "ok" if not msgs else f"{len(msgs)} problems")
    return 1 if msgs else 0


if __name__ == "__main__":
    sys.exit(main())
