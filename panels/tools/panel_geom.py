"""Geometry of the 3U 104HP front panel in the control board's coordinate frame (Task 4).

outline(board_pcb) -> (x0, y0, x1, y1): 528.0 x 128.5 rectangle centred on the control board's Edge.Cuts.
rail_holes(outline, openings=(), log=None) -> [(x, y)]: Eurorack rail holes (Doepfer): d 3.2, 3.0 from the top and
    bottom edges, x = x0 + 7.5 + n * 5.08; pairs at n = 0 and n = HP - 3 (both ends) and every 20HP between them.
    A hole closer than OPEN_CLEAR to an opening moves along the 5.08 grid (nearest free n, at most MAX_SHIFT_HP) or
    is dropped; `log` gets one entry per hole {"n", "row", "action": kept|moved|dropped, "to_n"}.
openings(controls, parts) -> [Opening]: one per control, centred on Control.mid:
    slider        slot travel + lever_w + 1.0 along the travel axis, lever_t + 0.6 across (Ruling P2);
    slide_switch  slot travel + act_w + SWITCH_ALONG along, act_t + 0.6 across (see SWITCH_ALONG);
    rotary        round hole bushing_d + 0.4 (plan table "втулка ... + 0.4");
    pot_rotary    round hole shaft_d + 0.4 (bushingless PTV09: the shaft is what passes the panel);
    led + pipe    round hole = the light pipe's panel_hole_d (press fit, datasheet hole);
    led alone     window d + 0.3 by w + 0.3 along the LED's long side.
    Slot corners are rounded with the router radius ROUTER_R (panels/fab.md).
standoff_holes(standoffs) -> [(x, y, d)] from panels/standoffs.json.
opening_geometry(o) -> shapely polygon of an opening (rounded-rectangle slot or circle).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from shapely.geometry import Point, box
from shapely import affinity

PANELS = Path(__file__).resolve().parents[1]

# ----------------------------------------------------------------------------------------------- Eurorack (Doepfer)
HP = 104
HP_MM = 5.08
PANEL_W = 528.0          # 104 x 5.08 - 0.3 = 528.02, the spec's 528.0 (Doepfer widths are rounded down)
PANEL_H = 128.5          # 3U
RAIL_EDGE = 3.0          # hole centre from the top / bottom edge
RAIL_X0 = 7.5            # first hole centre from the left edge
RAIL_D = 3.2
RAIL_EVERY_HP = 20       # intermediate pairs (long panel)
RAIL_END_N = HP - 3      # right-end pair: (HP - 3) x 5.08 from the left one (7.42 from the right edge)
MAX_SHIFT_HP = 3         # a rail hole that lands on an opening moves at most this many HP, else it is dropped
RAIL_ZONE = 10.0         # rail strip at the top / bottom panel edge; the board and openings stay out of it

# ----------------------------------------------------------------------------------------------- openings
OPEN_CLEAR = 1.5         # opening edge to rail / standoff hole edges and the panel edge (plan Global Constraints)
ROUTER_R = 0.5           # internal corner radius of milled openings (panels/fab.md: PCBWay, 0.5 assumed)
MAX_DRILL = 6.0          # PCBWay drills holes up to 6.0 mm; larger ones are CNC-milled -> Edge.Cuts circles
SLIDER_ALONG = 1.0       # Ruling P2: travel + lever extent along the travel + 1.0
SLIDER_ACROSS = 0.6      # lever extent across the travel + 0.6
# Slide switches: the plan's table gives travel + act_w + 0.5 along the travel, i.e. 0.25 per end, which cannot keep
# the plan's own "clearance >= 0.3 over the whole travel"; with the 0.5 router-radius corners and 0.3 across, the
# actuator corner keeps 0.3 only when the along-travel margin is >= the corner radius (0.5 per end).  So switches
# get the slider rule: + 1.0 along (0.5 per end), + 0.6 across.
SWITCH_ALONG = 1.0
SWITCH_ACROSS = 0.6
ROUND_PLUS = 0.4         # rotary bushing / pot shaft: d + 0.4 (0.2 radial)
LED_PLUS = 0.3           # bare LED window: lens + 0.3


@dataclass(frozen=True)
class Opening:
    ref: str
    shape: str                   # "slot" | "circle"
    cx: float
    cy: float
    length: float = 0.0          # slot: along `angle`
    width: float = 0.0           # slot: across
    d: float = 0.0               # circle diameter
    angle: float = 0.0           # slot long axis, degrees in board coordinates (atan2(dy, dx), y down), in [0, 180)
    r: float = 0.0               # slot corner radius
    kind: str = ""               # control kind (parts.json)
    note: str = ""

    @property
    def cut(self):
        """'npth' (drilled, NPTH pad) or 'edge' (milled, Edge.Cuts)."""
        return "npth" if self.shape == "circle" and self.d <= MAX_DRILL + 1e-9 else "edge"


# ----------------------------------------------------------------------------------------------- board outline
_TOP = re.compile(r"\n\t\((gr_line|gr_arc|gr_circle|gr_rect|gr_poly)\n(.*?)\n\t\)(?=\n)", re.S)
_XY = r"\(%s ([-\d.e]+) ([-\d.e]+)\)"


def _pt(body, key):
    m = re.search(_XY % key, body)
    return (float(m.group(1)), float(m.group(2))) if m else None


def edge_items(text):
    """Top-level Edge.Cuts graphics of a .kicad_pcb text: [(kind, {start, end, mid, center, pts})]."""
    out = []
    for m in _TOP.finditer(text):
        body = m.group(2)
        lm = re.search(r'\(layer "([^"]*)"\)', body)
        if not lm or lm.group(1) != "Edge.Cuts":
            continue
        g = {k: _pt(body, k) for k in ("start", "end", "mid", "center") if _pt(body, k)}
        if m.group(1) == "gr_poly":
            g["pts"] = [(float(a), float(b)) for a, b in re.findall(_XY % "xy", body)]
        out.append((m.group(1), g))
    return out


def board_bbox(text):
    """Bounding box of the Edge.Cuts outline (x0, y0, x1, y1)."""
    pts = []
    for kind, g in edge_items(text):
        if kind == "gr_circle":
            r = math.dist(g["center"], g["end"])
            pts += [(g["center"][0] - r, g["center"][1] - r), (g["center"][0] + r, g["center"][1] + r)]
        else:
            pts += [g[k] for k in ("start", "end", "mid") if k in g] + g.get("pts", [])
    if not pts:
        raise ValueError("no Edge.Cuts outline")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def outline(board_pcb):
    """Panel rectangle (x0, y0, x1, y1), PANEL_W x PANEL_H, centred on the board's Edge.Cuts outline centre."""
    x0, y0, x1, y1 = board_bbox(Path(board_pcb).read_text())
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return tuple(round(v, 6) for v in (cx - PANEL_W / 2, cy - PANEL_H / 2, cx + PANEL_W / 2, cy + PANEL_H / 2))


# ----------------------------------------------------------------------------------------------- openings
def _angle(v):
    a = math.degrees(math.atan2(v[1], v[0])) % 180.0
    return 0.0 if abs(a - 180.0) < 1e-9 else round(a, 9)


def _slot(c, length, width, axis, note=""):
    return Opening(ref=c.ref, shape="slot", cx=c.mid[0], cy=c.mid[1], length=round(length, 6), width=round(width, 6),
                   angle=_angle(axis), r=ROUTER_R, kind=c.kind, note=note)


def _circle(c, d, note=""):
    return Opening(ref=c.ref, shape="circle", cx=c.mid[0], cy=c.mid[1], d=round(d, 6), kind=c.kind, note=note)


def opening(c, parts=None):
    """The panel opening of one control (see the module docstring)."""
    e = c.parts
    if c.kind == "slider":
        return _slot(c, e["travel"] + e["lever_w"] + SLIDER_ALONG, e["lever_t"] + SLIDER_ACROSS, c.axis_dir,
                     "Ruling P2: travel + lever_w + 1.0, lever_t + 0.6")
    if c.kind == "slide_switch":
        return _slot(c, e["travel"] + e["act_w"] + SWITCH_ALONG, e["act_t"] + SWITCH_ACROSS, c.axis_dir,
                     f"travel + act_w + {SWITCH_ALONG}, act_t + {SWITCH_ACROSS}")
    if c.kind == "rotary":
        note = f"bushing {e['bushing_d']} ({e.get('thread', '')}) + {ROUND_PLUS}"
        if e.get("antirot"):
            note += "; anti-rotation lug hole NOT cut (lug angle unknown)"
        if e.get("panel_hole_flat"):
            note += (f"; maker's D-cut ({e.get('panel_hole_d')} with a {e['panel_hole_flat']} flat) not used: "
                     "round hole, the PC-mount body is held by the board")
        return _circle(c, e["bushing_d"] + ROUND_PLUS, note)
    if c.kind == "pot_rotary":
        return _circle(c, e["shaft_d"] + ROUND_PLUS, f"shaft {e['shaft_d']} + {ROUND_PLUS} (bushingless)")
    if c.kind == "led":
        pipe = c.pipe or ((parts or {}).get(c.pipe_mpn) if c.pipe_mpn else None)
        if pipe:
            return _circle(c, pipe["panel_hole_d"], f"light pipe {c.pipe_mpn}: datasheet panel hole (press fit)")
        from controls import kicad_rotate              # long side of the lens along the footprint's local x
        return _slot(c, e["d"] + LED_PLUS, e["w"] + LED_PLUS, kicad_rotate((1.0, 0.0), c.rot), "LED lens + 0.3")
    raise KeyError(f"{c.ref}: no panel opening rule for kind {c.kind!r}")


def openings(controls, parts=None):
    return [opening(c, parts) for c in controls]


def opening_geometry(o, quad_segs=32):
    """Shapely polygon of an opening: rounded rectangle (corner radius o.r) or circle."""
    if o.shape == "circle":
        return Point(o.cx, o.cy).buffer(o.d / 2, quad_segs=quad_segs * 2)
    hl, hw, r = o.length / 2, o.width / 2, o.r
    g = box(-hl + r, -hw + r, hl - r, hw - r).buffer(r, quad_segs=quad_segs) if r > 0 else box(-hl, -hw, hl, hw)
    return affinity.translate(affinity.rotate(g, o.angle, origin=(0, 0)), o.cx, o.cy)


# ----------------------------------------------------------------------------------------------- holes
def rail_ns(n_end=RAIL_END_N, every=RAIL_EVERY_HP):
    """Grid indices of the rail-hole pairs: both ends and every `every` HP (none closer than every/2 to the end)."""
    return [0] + [n for n in range(every, n_end, every) if n_end - n >= every / 2] + [n_end]


def rail_holes(outline, openings=(), log=None):
    x0, y0, x1, y1 = outline
    geoms = [opening_geometry(o) for o in openings]

    def clear(x, y):
        p = Point(x, y)
        return all(g.distance(p) - RAIL_D / 2 >= OPEN_CLEAR - 1e-9 for g in geoms)

    ns = rail_ns()
    out = []
    for row, y in (("top", y0 + RAIL_EDGE), ("bottom", y1 - RAIL_EDGE)):
        used = set()
        for n in ns:
            # nearest free grid position: n, then n -+ 1, n -+ 2 ... (towards the panel centre first)
            toward = -1 if n > RAIL_END_N / 2 else 1
            cands = [n] + [n + s * k for k in range(1, MAX_SHIFT_HP + 1) for s in (toward, -toward)]
            to = next((m for m in cands if 0 <= m <= RAIL_END_N and m not in used
                       and clear(x0 + RAIL_X0 + m * HP_MM, y)), None)
            if to is None:
                action = "dropped"
            else:
                action = "kept" if to == n else "moved"
                used.add(to)
                out.append((round(x0 + RAIL_X0 + to * HP_MM, 6), round(y, 6)))
            if log is not None:
                log.append({"n": n, "row": row, "action": action, "to_n": to})
    return out


def standoff_holes(standoffs):
    """[(x, y, d)] of the panel standoff holes (panels/standoffs.json path, or its parsed list)."""
    so = json.loads(Path(standoffs).read_text()) if isinstance(standoffs, (str, Path)) else standoffs
    return [(float(s["x"]), float(s["y"]), float(s["d"])) for s in so]
