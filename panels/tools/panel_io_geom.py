"""55HP I/O panel in front-view panel-local coordinates (mm).

Footprint axes are absolute KiCad coordinates. panel_map.panel_offset is relative
only to the board outline's top-left, not the KiCad origin. Never mirror F-side axes.
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import controls
import panel_geom as pg

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / 'sh101-io-1u/panel_map.json'
PANEL_W, PANEL_H = 279.06, 39.65
RAIL_D = 3.2
REFS = ('S_POWER1', 'RV_VOL1', 'J_OUT1', 'RV_PORT1', 'S_PORT1', 'J_VCFIN1', 'J_CVIN1',
        'J_GATEIN1', 'J_CLKIN1', 'J_HOLD1', 'J_CVOUT1', 'J_GATEOUT1')


def load_map(panel_map=MAP):
    return panel_map if isinstance(panel_map, dict) else json.loads(Path(panel_map).read_text())


def outline(pcb):
    # Validate the source outline even though the panel has its own fixed frame.
    pg.board_bbox(Path(pcb).read_text())
    return (0.0, 0.0, PANEL_W, PANEL_H)


def rail_holes(outline):
    x0, y0, _, _ = outline
    return [(round(x0+x, 6), round(y0+y, 6)) for y in (3.0, 36.65) for x in (10.06, 139.53, 269.0)]


def standoff_holes(pcb, panel_map=MAP):
    m = load_map(panel_map)
    x0, y0, _, _ = pg.board_bbox(Path(pcb).read_text())
    dx, dy = m['panel_offset']
    fps = {f.ref: f for f in controls.footprints(Path(pcb).read_text())}
    fp = fps['H1']
    pads = fp.pads()
    x, y = fp.to_board((pads[0][1], pads[0][2]))
    return [(round(x-x0+dx, 6), round(y-y0+dy, 6), 3.2)]


def openings(pcb, parts, panel_map):
    m = load_map(panel_map)
    text = Path(pcb).read_text()
    bx, by, _, _ = pg.board_bbox(text)
    dx, dy = m['panel_offset']
    fps = {f.ref: f for f in controls.footprints(text)}
    out = []
    for ref in REFS:
        fp = fps[ref]
        x, y = round(fp.x-bx+dx, 6), round(fp.y-by+dy, 6)
        if ref.startswith('J_'):
            if fp.props.get('MPN') != 'FC681375V':
                raise ValueError(f'{ref}: expected CLIFF FC681375V')
            o = pg.Opening(ref, 'circle', x, y, d=8.4, kind='jack',
                           note='M8 x 0.75 thread; ISO 273 close clearance 8.4 mm (not a CLIFF drawing dimension)')
        else:
            # The 25/30 mm PTV09A variants share the 3U shaft diameter; shaft length
            # affects assembly depth, never the hole diameter. Keep parts.json intact.
            mpn = fp.props['MPN']
            source = dict(parts)
            if mpn.startswith(('PTV09A-4030F-', 'PTV09A-4025F-')):
                source[mpn] = dict(parts['PTV09A-4020F-B104'], shaft_top=25.0 if '-4025F-' in mpn else 30.0)
            c = controls.make_control(fp, source)
            o = replace(pg.opening(c, source), cx=x, cy=y)
        out.append(o)
    return sorted(out, key=lambda o: (o.cx, o.cy))
