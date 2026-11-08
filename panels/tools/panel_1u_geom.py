"""Geometry of the 1U 28HP button-tile front panel (Task 3), in the tile board's coordinate frame.

outline(tile_pcb) -> (x0, y0, x1, y1): 141.90 x 39.65 panel rectangle.  The panel is 28HP (141.90 mm) and is not
    centred on the tile board: board centre is 1.0 mm above the panel centre.  The left-top corner is
    (99.05, 91.975) for the current tile (sh101-sw-1u.kicad_pcb, Edge.Cuts 140.0 x 21.6).
rail_holes(outline) -> [(x, y)]: the four Intellijel 1U rail holes, d 3.2, x = 7.5 / 134.5 from the left edge,
    y = 3.0 / 36.65 from the top edge (intellijel.com/support/1u-technical-specifications, spec table).
standoff_holes(tile_pcb) -> [(x, y, d)]: H1..H4 from the tile board (pads, not footprint origins), d 3.2.
openings(tile_pcb, parts) -> [Opening]: one milled slot per button SW8..SW14 and one per LED D40..D46:
    button 12.6 x 12.6 (B32-1310 cap 12.0 + 0.6: JLC outline tolerance +-0.2 and router radius 0.8), LED
    5.6 x 2.6 (WP113IDT lens 5.0 x 2.0 + 0.6: the sharp lens corner stays inside the r 0.8 window corner), both
    with r 0.8 (panel_geom.ROUTER_R).  Positions are the middle
    of the footprint's numbered pads (B3F origin is pad 1, the button centre is origin + (6.25, 2.5); the LED centre
    is the pad row), so they stay right if the footprint origins change.  A missing part raises KeyError naming it.

Coordinates are tile coordinates (absolute), as in panel_geom for the 3U panel; the panel-local values in the spec are
obtained by subtracting outline()'s x0 / y0.
"""
from __future__ import annotations

import re
from pathlib import Path

import controls as ctl_mod
import panel_geom as pg

PANEL_W = 141.90         # 28HP Intellijel 1U (spec)
PANEL_H = 39.65
BOARD_OFFSET = 1.0       # board centre is 1.0 mm above the panel centre (spec "Положение в корпусе")
RAIL_X = (7.5, 134.5)    # rail hole centres from the panel's left edge
RAIL_EDGE = 3.0          # from the top / bottom edge
RAIL_D = 3.2
STANDOFF_D = 3.2
CAP_MPN = "B32-1310"     # Omron cap on every B3F-4050 button (spec)
BUTTON_PLUS = 0.6        # 12.0 cap + 0.6 (JLC +-0.2, r 0.8); spec window 12.6
LED_PLUS = 0.6           # WP113IDT lens + 0.6 -> 5.6 x 2.6; the sharp lens corner clears the r 0.8 window corner
ROUTER_R = pg.ROUTER_R   # 0.8


def _text(tile_pcb):
    return Path(tile_pcb).read_text()


def outline(tile_pcb):
    """Panel rectangle (x0, y0, x1, y1) from the tile board's Edge.Cuts, 1.0 mm below the board centre."""
    bx0, by0, bx1, by1 = pg.board_bbox(_text(tile_pcb))
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2 + BOARD_OFFSET
    return tuple(round(v, 6) for v in (cx - PANEL_W / 2, cy - PANEL_H / 2,
                                      cx + PANEL_W / 2, cy + PANEL_H / 2))


def rail_holes(outline):
    """[(x, y)] of the four 1U rail holes, in tile coordinates (top-left, top-right, bottom-left, bottom-right)."""
    x0, y0, x1, y1 = outline
    return [(round(x0 + dx, 6), round(y, 6)) for y in (y0 + RAIL_EDGE, y1 - RAIL_EDGE) for dx in RAIL_X]


def _footprints(tile_pcb):
    return ctl_mod.footprints(_text(tile_pcb))


def _centre(fp, numbered=True):
    """Middle of the footprint pads (numbered only for controls; all pads for mounting holes), board coordinates."""
    pads = [(x, y) for n, x, y in fp.pads() if n or not numbered]
    if not pads:
        raise KeyError(f"{fp.ref}: footprint {fp.fpid} has no pad to locate it by")
    return fp.to_board((sum(p[0] for p in pads) / len(pads), sum(p[1] for p in pads) / len(pads)))


def _drill(fp):
    m = re.search(r"\(drill ([-\d.]+)\)", fp.block)
    return float(m.group(1)) if m else None


def standoff_holes(tile_pcb):
    """[(x, y, d)] of the panel standoff holes H1..H4, from their pads (not the footprint origin)."""
    fps = {fp.ref: fp for fp in _footprints(tile_pcb)}
    out = []
    for ref in ("H1", "H2", "H3", "H4"):
        if ref not in fps:
            raise KeyError(f"{ref}: no mounting hole on the tile board")
        fp = fps[ref]
        x, y = _centre(fp, numbered=False)
        out.append((round(x, 6), round(y, 6), round(_drill(fp) if _drill(fp) is not None else STANDOFF_D, 6)))
    return out


def _led_mpn(fp):
    return fp.props.get("MPN") or ctl_mod.FOOTPRINT_MPN.get(fp.fpid)


def openings(tile_pcb, parts):
    """[Opening] of SW8..SW14 (button slots) and D40..D46 (LED slots), sorted by x then y."""
    out = []
    for fp in _footprints(tile_pcb):
        if re.fullmatch(r"SW\d+", fp.ref):
            mpn = fp.props.get("MPN")
            if not mpn:
                raise KeyError(f"{fp.ref}: control footprint {fp.fpid} has no MPN")
            if mpn not in parts:
                raise KeyError(f"{mpn}: no entry in panels/parts_1u.json ({fp.ref})")
            if CAP_MPN not in parts:
                raise KeyError(f"{CAP_MPN}: no entry in panels/parts_1u.json (cap of {fp.ref})")
            w = parts[CAP_MPN]["w"] + BUTTON_PLUS
            x, y = _centre(fp)
            out.append(pg.Opening(ref=fp.ref, shape="slot", cx=round(x, 6), cy=round(y, 6),
                                  length=round(w, 6), width=round(w, 6), angle=0.0, r=ROUTER_R, kind="button",
                                  note=f"{mpn} + {CAP_MPN} cap {parts[CAP_MPN]['w']} + {BUTTON_PLUS}"))
        elif ctl_mod.is_led(fp):
            mpn = _led_mpn(fp)
            if not mpn:
                raise KeyError(f"{fp.ref}: LED footprint {fp.fpid} has no MPN")
            if mpn not in parts:
                raise KeyError(f"{mpn}: no entry in panels/parts_1u.json ({fp.ref})")
            e = parts[mpn]
            pads = [(x, y) for n, x, y in fp.pads() if n]
            if len(pads) < 2:
                raise KeyError(f"{fp.ref}: LED footprint {fp.fpid} has fewer than two numbered pads")
            p1 = fp.to_board(pads[0])
            p2 = fp.to_board(pads[-1])
            x, y = _centre(fp)
            angle = pg._angle((p2[0] - p1[0], p2[1] - p1[1]))
            out.append(pg.Opening(ref=fp.ref, shape="slot", cx=round(x, 6), cy=round(y, 6),
                                  length=round(e["d"] + LED_PLUS, 6), width=round(e["w"] + LED_PLUS, 6),
                                  angle=angle, r=ROUTER_R, kind="led",
                                  note=f"{mpn} lens {e['d']} x {e['w']} + {LED_PLUS}"))
    out.sort(key=lambda o: (o.cx, o.cy))
    return out
