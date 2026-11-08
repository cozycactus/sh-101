"""Alignment check of the 1U 28HP button-tile front panel against the tile board (Task 3).

run(tile_pcb, panel_pcb, geometry_json) -> [str]; [] = ok.  Both PCB files are read as TEXT (check_panel's parser).
Checks:
  * outline 141.90 x 39.65 at panel_1u_geom.outline(tile), panel thickness 1.6 mm (JLCPCB aluminium);
  * rail holes d 3.2 at x 7.5 / 134.5, y 3.0 / 36.65; standoff holes H1..H4 d 3.2; no other holes;
  * every button SW8..SW14 and LED D40..D46 has its milled window at the expected place and size (12.6 x 12.6,
    5.6 x 2.6, r 0.8); a 0.5 mm shift is reported with the reference;
  * the B32-1310 cap (12.0 x 12.0, r 0.5) lies inside its window with at least 0.2 mm, and the whole WP113IDT lens
    rectangle (5.0 x 2.0), sharp corners included, lies inside the rounded LED window (the r 0.8 corner arcs, not
    the window's nominal rectangle); an intruding lens corner is reported;
  * windows >= 1.5 mm from the panel edge and the rail / standoff hole edges; the LED-to-button web is >= 1.2 mm;
  * ISO 7380 M3 button heads (dk 5.7) at every standoff are >= 0.3 mm from every window;
  * silkscreen, when present (Task 4), >= 0.3 mm from windows, holes, screw heads and the panel edge, and at the
    JLCPCB minimum line width;
  * case (mechanical/case/out/geometry.json): the tile board, the hex standoffs (6.35 across corners) and the
    straight connectors J1/J2 keep >= 0.2 mm from the bars; s = panel_1u[1] - (y - panel top), depth from the panel
    rear is the second axis.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from shapely import affinity
from shapely.geometry import Point, box
from shapely.ops import unary_union

import check_panel
import controls as ctl_mod
import panel_1u_geom as g1
import panel_geom as pg

ROOT = Path(__file__).resolve().parents[2]
TILE = ROOT / "sh101-sw-1u" / "sh101-sw-1u.kicad_pcb"
PANEL = ROOT / "panels" / "sh101-panel-1u" / "sh101-panel-1u.kicad_pcb"
PARTS = ROOT / "panels" / "parts_1u.json"

POS_TOL = 0.01            # position / size / shape tolerance (mm)
TOL = 1e-3
OPEN_CLEAR = 1.5          # window to panel edge and rail / standoff hole edge (spec)
WEB_MIN = 1.2             # LED-to-button web, lower limit (spec: 1.2 is the minimum)
HEAD_R = 5.7 / 2          # ISO 7380 M3 button head dk 5.7
HEAD_CLEAR = 0.3
BAR_CLEAR = 0.2
BOARD_D = (7.0, 8.6)      # board front / back depth from the panel rear (spec)
HEX_R = 6.35 / 2          # standoff hex across corners
SILK_CLEAR = 0.3          # silk to windows / holes / heads / edge (spec)
SILK_MIN_LINE = 0.15      # JLCPCB minimum legend line width
CAP_SIZE, CAP_R = 12.0, 0.5
LED_SIZE = (5.0, 2.0)
LED_CORNER_CLEAR = 0.0    # sharp lens corner must stay inside the r 0.8 window corner (5.6 x 2.6 leaves ~0.09 mm)


def _round_rect(cx, cy, w, h, r):
    g = box(-w / 2 + r, -h / 2 + r, w / 2 - r, h / 2 - r).buffer(r, quad_segs=32)
    return affinity.translate(g, cx, cy)


def _rect(mid, angle, along, across):
    u = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    n = (-u[1], u[0])
    return pg.box(mid[0] - along / 2 * u[0] - across / 2 * n[0], mid[1] - along / 2 * u[1] - across / 2 * n[1],
                  mid[0] + along / 2 * u[0] + across / 2 * n[0], mid[1] + along / 2 * u[1] + across / 2 * n[1])


def _hole_at(pnl, x, y):
    return [h for h in pnl.holes if math.dist((h.cx, h.cy), (x, y)) <= POS_TOL]


def _check_outline(pnl, ol, msgs):
    x0, y0, x1, y1 = ol
    if pnl.outline_rect is None:
        msgs.append("outline is not a rectangle (gr_rect)")
        return ol
    px0, py0, px1, py1 = pnl.outline_rect
    if abs((px1 - px0) - g1.PANEL_W) > POS_TOL or abs((py1 - py0) - g1.PANEL_H) > POS_TOL:
        msgs.append(f"outline {px1 - px0:.3f} x {py1 - py0:.3f}, 1U 28HP is {g1.PANEL_W:.2f} x {g1.PANEL_H:.2f}")
    if max(abs(px0 - x0), abs(py0 - y0), abs(px1 - x1), abs(py1 - y1)) > POS_TOL:
        msgs.append(f"outline ({px0:.3f}, {py0:.3f})-({px1:.3f}, {py1:.3f}) != expected "
                    f"({x0:.3f}, {y0:.3f})-({x1:.3f}, {y1:.3f})")
    if abs(pnl.thickness - pg.PANEL_T) > 1e-6:
        msgs.append(f"board thickness {pnl.thickness}, panel is {pg.PANEL_T} mm")
    return (px0, py0, px1, py1)


def _check_holes(pnl, ol, tile_pcb, msgs):
    known = set()
    for x, y in g1.rail_holes(ol):
        hit = _hole_at(pnl, x, y)
        if not hit:
            msgs.append(f"rail hole missing at ({x:.3f}, {y:.3f})")
            continue
        h = hit[0]
        known.add(id(h))
        if abs(2 * h.r - g1.RAIL_D) > POS_TOL:
            msgs.append(f"rail hole at ({x:.3f}, {y:.3f}) d {2 * h.r:.3f}, expected {g1.RAIL_D}")
    for x, y, d in g1.standoff_holes(tile_pcb):
        hit = _hole_at(pnl, x, y)
        if not hit:
            msgs.append(f"standoff hole missing at ({x:.3f}, {y:.3f})")
            continue
        h = hit[0]
        known.add(id(h))
        if abs(2 * h.r - d) > POS_TOL:
            msgs.append(f"standoff hole at ({x:.3f}, {y:.3f}) d {2 * h.r:.3f}, expected {d}")
    for h in pnl.holes:
        if id(h) not in known:
            msgs.append(f"hole {h.ref or ''} at ({h.cx:.3f}, {h.cy:.3f}) d {2 * h.r:.3f}: no rail or standoff")


def _check_openings(pnl, ol, tile_pcb, parts, msgs):
    expected = g1.openings(tile_pcb, parts)
    owner, used = {}, set()
    for o in expected:
        exp = pg.opening_geometry(o)
        hit = [(i, c) for i, c in enumerate(pnl.cutouts) if c.poly.buffer(1e-6).contains(Point(o.cx, o.cy))]
        if not hit:
            msgs.append(f"{o.ref}: no opening over its centre ({o.cx:.3f}, {o.cy:.3f})")
            continue
        if len(hit) > 1:
            msgs.append(f"{o.ref}: {len(hit)} openings over its centre")
        i, c = hit[0]
        if i in owner:
            msgs.append(f"{o.ref}: shares its opening with {owner[i]}")
        owner[i] = o.ref
        used.add(i)
        d = c.poly.boundary.hausdorff_distance(exp.boundary)   # both outlines: overlap alone proves nothing
        if d > POS_TOL:
            msgs.append(f"{o.ref}: opening is {d:.3f} mm off the {o.length:g} x {o.width:g} window at "
                        f"({o.cx:.3f}, {o.cy:.3f}) (centre {c.poly.centroid.x - o.cx:+.3f}, "
                        f"{c.poly.centroid.y - o.cy:+.3f})")
        if o.kind == "button":
            part = _round_rect(o.cx, o.cy, CAP_SIZE, CAP_SIZE, CAP_R)
            clear = check_panel._clearance(part, c.poly)
            if clear < 0.2 - TOL:
                msgs.append(f"{o.ref}: {CAP_SIZE} mm cap has {clear:.3f} mm to its window edge (< 0.2)")
        else:
            # The lens is a plain rectangle.  Check the whole rectangle against the actual rounded window, so a
            # sharp lens corner cutting into the r 0.8 corner arc is caught (the nominal 5.6 x 2.6 rectangle would
            # hide it; the window is lens + 0.6 so the corner keeps ~0.09 mm).
            part = _rect((o.cx, o.cy), o.angle, LED_SIZE[0], LED_SIZE[1])
            clear = check_panel._clearance(part, c.poly)
            if clear < LED_CORNER_CLEAR - TOL:
                msgs.append(f"{o.ref}: LED lens {LED_SIZE[0]} x {LED_SIZE[1]} corner intrudes {-clear:.3f} mm "
                            f"into the r {o.r:g} window corner")
    for i, c in enumerate(pnl.cutouts):
        if i not in owner:
            msgs.append(f"cutout at ({c.poly.centroid.x:.3f}, {c.poly.centroid.y:.3f}): no button or LED over it")
    for i, c in enumerate(pnl.cutouts):
        ref = owner.get(i, f"cutout at {c.poly.centroid.x:.3f}, {c.poly.centroid.y:.3f}")
        d = pnl.outline.exterior.distance(c.poly) if pnl.outline is not None else 0.0
        if d < OPEN_CLEAR - TOL:
            msgs.append(f"{ref}: opening {d:.3f} mm from the panel edge (< {OPEN_CLEAR})")
        for h in pnl.holes:
            dd = c.poly.distance(Point(h.cx, h.cy)) - h.r
            if dd < OPEN_CLEAR - TOL:
                msgs.append(f"{ref}: opening {dd:.3f} mm from the hole at ({h.cx:.3f}, {h.cy:.3f}) (< {OPEN_CLEAR})")
    return expected


def _check_web(expected, msgs):
    leds = {o.cx: o for o in expected if o.kind == "led"}
    for b in (o for o in expected if o.kind == "button"):
        led = min(leds.values(), key=lambda o: abs(o.cx - b.cx))
        if abs(led.cx - b.cx) > POS_TOL:
            msgs.append(f"{b.ref}: no LED window over it")
            continue
        web = (b.cy - b.width / 2) - (led.cy + led.width / 2)
        if web < WEB_MIN - TOL:
            msgs.append(f"{b.ref} / {led.ref}: LED-to-button web {web:.3f} mm (< {WEB_MIN})")


def _check_heads(expected, tile_pcb, msgs):
    for x, y, d in g1.standoff_holes(tile_pcb):
        head = Point(x, y).buffer(HEAD_R, quad_segs=64)
        for o in expected:
            clear = head.distance(pg.opening_geometry(o))
            if clear < HEAD_CLEAR - TOL:
                msgs.append(f"{o.ref}: standoff head at ({x:.3f}, {y:.3f}) is {clear:.3f} mm from the window "
                            f"(< {HEAD_CLEAR})")


def _check_silk(pnl, tile_pcb, msgs):
    if not pnl.silk:
        return
    cuts = unary_union([c.poly for c in pnl.cutouts] + [h.geom for h in pnl.holes])
    heads = unary_union([Point(x, y).buffer(HEAD_R, quad_segs=32) for x, y, d in g1.standoff_holes(tile_pcb)])
    for s in pnl.silk:
        d = s.geom.distance(cuts)
        if d < SILK_CLEAR - TOL:
            msgs.append(f"{s.desc}: {d:.3f} mm from a cutout / hole (< {SILK_CLEAR})")
        if pnl.outline is None or not pnl.outline.contains(s.geom) \
                or pnl.outline.exterior.distance(s.geom) < SILK_CLEAR - TOL:
            msgs.append(f"{s.desc}: outside / too close to the panel edge (< {SILK_CLEAR})")
        d = s.geom.distance(heads)
        if d < SILK_CLEAR - TOL:
            msgs.append(f"{s.desc}: {d:.3f} mm from a standoff screw head (< {SILK_CLEAR})")
        if s.kind == "line" and s.width < SILK_MIN_LINE - 1e-9:
            msgs.append(f"{s.desc}: silk line {s.width} < {SILK_MIN_LINE} (JLCPCB)")
        if s.kind == "poly" and check_panel.thin_parts(s.geom, SILK_MIN_LINE):
            msgs.append(f"{s.desc}: silk outline has parts narrower than {SILK_MIN_LINE} (JLCPCB)")


def _conn_s_range(fp, y0, s1):
    rects = [g for k, g in fp.graphics("B.CrtYd") if k == "fp_rect"] \
        or [g for k, g in fp.graphics("F.CrtYd") if k == "fp_rect"]
    if rects:
        g = max(rects, key=lambda r: max(abs(r["end"][0] - r["start"][0]), abs(r["end"][1] - r["start"][1])))
        pts = [fp.to_board((x, y)) for x in (g["start"][0], g["end"][0]) for y in (g["start"][1], g["end"][1])]
    else:
        pts = [fp.to_board((x, y)) for n, x, y in fp.pads()]
    s = [s1 - (p[1] - y0) for p in pts]
    return min(s), max(s)


def _check_bars(tile_pcb, ol, geometry_json, msgs, parts):
    geom = json.loads(Path(geometry_json).read_text())
    panel_s = geom["params"]["panel_1u"]
    s1 = panel_s[1]
    y0 = ol[1]

    def s(y):
        return s1 - (y - y0)

    bx0, by0, bx1, by1 = pg.board_bbox(Path(tile_pcb).read_text())
    board = box(min(s(by0), s(by1)), BOARD_D[0], max(s(by0), s(by1)), BOARD_D[1])
    bars = [(b, box(b["s0"], b["d0"], b["s1"], b["d1"])) for b in geom["bars"]]
    for b, g in bars:
        d = board.distance(g)
        if d < BAR_CLEAR - TOL:
            msgs.append(f"board: {d:.3f} mm from bar {b['name']} (< {BAR_CLEAR})")
    for x, y, dh in g1.standoff_holes(tile_pcb):
        sb = box(s(y) - HEX_R, 0.0, s(y) + HEX_R, 7.0)          # 6.35 across corners, 7 mm long
        for b, g in bars:
            d = sb.distance(g)
            if d < BAR_CLEAR - TOL:
                msgs.append(f"standoff at ({x:.3f}, {y:.3f}): {d:.3f} mm from bar {b['name']} (< {BAR_CLEAR})")
    fps = {fp.ref: fp for fp in ctl_mod.footprints(Path(tile_pcb).read_text())}
    body_h = (parts.get("61300811121") or {}).get("body_h", 2.54)
    for ref in ("J1", "J2"):
        if ref not in fps:
            msgs.append(f"{ref}: no connector on the tile board")
            continue
        c0, c1 = _conn_s_range(fps[ref], y0, s1)
        conn = box(c0, BOARD_D[1], c1, BOARD_D[1] + body_h)     # on the board back, pins go further back
        for b, g in bars:
            d = conn.distance(g)
            if d < BAR_CLEAR - TOL:
                msgs.append(f"{ref}: connector is {d:.3f} mm from bar {b['name']} (< {BAR_CLEAR})")


def run(tile_pcb, panel_pcb, geometry_json):
    """Messages of the 1U panel alignment check; [] = ok.  geometry_json = mechanical/case/out/geometry.json."""
    msgs = []
    parts = json.loads(PARTS.read_text())
    pnl = check_panel.read_panel(panel_pcb)
    msgs += pnl.problems
    ol = g1.outline(tile_pcb)
    if pnl.outline is None:
        return msgs
    rect = _check_outline(pnl, ol, msgs)
    _check_holes(pnl, rect, tile_pcb, msgs)
    expected = _check_openings(pnl, rect, tile_pcb, parts, msgs)
    _check_web(expected, msgs)
    _check_heads(expected, tile_pcb, msgs)
    _check_silk(pnl, tile_pcb, msgs)
    _check_bars(tile_pcb, rect, geometry_json, msgs, parts)
    return msgs


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    tile = Path(argv[0]) if argv else TILE
    panel = Path(argv[1]) if len(argv) > 1 else PANEL
    geometry = Path(argv[2]) if len(argv) > 2 else ROOT / "mechanical" / "case" / "out" / "geometry.json"
    msgs = run(tile, panel, geometry)
    for m in msgs:
        print(m)
    print("check_panel_1u:", "ok" if not msgs else f"{len(msgs)} problems")
    return 1 if msgs else 0


if __name__ == "__main__":
    sys.exit(main())
