"""Read-only check of the actual panel PCB against the board and panel-map contract."""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

from shapely.geometry import Point, box
from shapely.ops import unary_union

import check_panel as cp
import controls
import graphics as gfx
import make_panel_io as make
import panel_geom as pg
import panel_io_geom as geom

TOL = 0.01


def check_legend_nets(board, pnl, panel_map=make.MAP):
    """Check saved white polygons against switch contacts, without build_graphics."""
    fps = {f.ref: f for f in controls.footprints(Path(board).read_text())}
    bx, by, _, _ = pg.board_bbox(Path(board).read_text())
    dx, dy = geom.load_map(panel_map)['panel_offset']
    silk = unary_union([s.geom for s in pnl.silk])
    msgs = []
    for ref, contacts in (
        ('S_PORT1', (('1', '/S3_OFF', 'OFF', 0, -6),
                     ('4', '/AUTO_NODE', 'AUTO', 0, 6))),
        ('S_POWER1', (('1', '/POWER_B', 'ON', 1, -6.85),)),
    ):
        fp = fps[ref]
        cx, cy = fp.x-bx+dx, fp.y-by+dy
        for number, net, label, axis, offset in contacts:
            blocks = re.findall(r'\n\t\t\(pad "' + number + r'" .*?\n\t\t\)', fp.block, re.S)
            if len(blocks) != 1 or not re.search(r'\(net (?:\d+ )?"' + re.escape(net) + r'"\)', blocks[0]):
                msgs.append(f'{ref}: legend {label} requires pad {number} net {net}')
                continue
            pad = next(p for p in fp.pads() if p[0] == number)
            pos = fp.to_board(pad[1:])
            centre = (fp.x, fp.y)[axis]
            if (pos[axis]-centre)*offset <= 0:
                msgs.append(f'{ref}: legend {label} is on the wrong side of pad {number} {net}')
        # Independent glyph templates at the contact-verified face-view positions.
        labels = [('OFF', cx-6, 24), ('ON', cx, 24), ('AUTO', cx+6, 24)] if ref == 'S_PORT1' else [('ON', cx, 12), ('OFF', cx, 26)]
        for label, x, y in labels:
            expected = gfx.text_item('legend', ref, label, 1.4, x, y).geom
            actual = silk.intersection(box(*expected.bounds).buffer(0.05))
            if actual.is_empty or expected.hausdorff_distance(actual) > TOL:
                msgs.append(f'{ref}: silk legend {label} disagrees with board contact orientation')
    return msgs


def run(board=make.BOARD, panel=make.OUT, panel_map=make.MAP):
    pnl = cp.read_panel(panel)
    msgs = list(pnl.problems)
    ol = geom.outline(board)
    if pnl.outline_rect is None or any(abs(a-b)>TOL for a,b in zip(pnl.outline_rect,ol)):
        msgs.append('outline: expected 279.06 x 39.65 at panel origin (0,0)')
    if abs(pnl.thickness-1.6)>1e-6:
        msgs.append('thickness: expected aluminium 1.6 mm')
    m = geom.load_map(panel_map)
    ops = geom.openings(board,make.load_parts(),m)
    holes = [(x,y,3.2,f'RAIL{i+1}') for i,(x,y) in enumerate(geom.rail_holes(ol))]
    holes += [(x,y,d,'H1') for x,y,d in geom.standoff_holes(board,m)]
    if tuple(m['panel_size']) != (279.06,39.65):
        msgs.append('panel_map: unexpected panel_size')
    # Independent coordinates are contractual; do not silently accept a moved source.
    for o,x in zip(ops,(20,46,68,98,122,140,152,174,196,218,240,262)):
        if math.dist((o.cx,o.cy),(x,18.85))>TOL:
            msgs.append(f'{o.ref}: source axis no longer matches specified ({x},18.85)')
        entry = m['controls'][o.ref]
        if math.dist((o.cx,o.cy),(entry['x'],entry['y']))>TOL:
            msgs.append(f'{o.ref}: source axis differs from panel_map')
    if math.dist(holes[-1][:2],(35,18.85))>TOL:
        msgs.append('H1: source standoff differs from (35,18.85)')
    actual = [(h.geom,h.src,h.ref) for h in pnl.holes] + [(c.poly,'slot','') for c in pnl.cutouts]
    expected = [(Point(x,y).buffer(d/2,quad_segs=64),'npth',ref) for x,y,d,ref in holes]
    expected += [(pg.opening_geometry(o),o.cut if o.shape=='circle' else 'slot',o.ref) for o in ops]
    used = set()
    for g,kind,ref in expected:
        hits = [(i,a,k,r) for i,(a,k,r) in enumerate(actual) if a.covers(g.centroid)]
        if len(hits)!=1:
            msgs.append(f'{ref}: expected one opening / hole, found {len(hits)}')
            continue
        i,a,k,r = hits[0]
        used.add(i)
        error = g.boundary.hausdorff_distance(a.boundary)
        if error>TOL or k!=kind:
            msgs.append(f'{ref}: opening off the expected geometry by {error:.3f} mm (type {k}, expected {kind})')
    if len(used)!=len(actual):
        msgs.append('unexpected or shared holes / cutouts')
    for o in ops:
        # Check actual geometry, including errors which leave the control centre inside.
        hit = [a for a,_,_ in actual if a.covers(Point(o.cx,o.cy))]
        if not hit:
            continue
        g = hit[0]
        if not box(*ol).contains(g) or box(*ol).exterior.distance(g)<1.5-1e-3:
            msgs.append(f'{o.ref}: less than 1.5 mm from panel edge')
        if g.bounds[1]<m['window_y'][0]-TOL or g.bounds[3]>m['window_y'][1]+TOL:
            msgs.append(f'{o.ref}: outside the clear window between rails')
        for x,y,d,ref in holes:
            if g.distance(Point(x,y))-d/2<1.5-1e-3:
                msgs.append(f'{o.ref}: less than 1.5 mm from {ref}')
        if g.distance(Point(35,18.85))-2.85<0.3-1e-3:
            msgs.append(f'{o.ref}: less than 0.3 mm from ISO 7380 head')
    cuts = unary_union([a for a,_,_ in actual])
    head = Point(35,18.85).buffer(2.85,quad_segs=64)
    for s in pnl.silk:
        if s.geom.distance(cuts)<0.3-1e-3:
            msgs.append(f'{s.desc}: silk less than 0.3 mm from a hole / opening')
        if not box(*ol).contains(s.geom) or box(*ol).exterior.distance(s.geom)<0.3-1e-3:
            msgs.append(f'{s.desc}: silk at panel edge')
        if s.geom.distance(head)<0.3-1e-3:
            msgs.append(f'{s.desc}: silk covered by standoff head')
        if s.kind=='line' and s.width<0.15-1e-9:
            msgs.append(f'{s.desc}: silk line below 0.15 mm')
        if s.kind=='poly' and cp.thin_parts(s.geom,0.15):
            msgs.append(f'{s.desc}: silk stroke below 0.15 mm')
    if not pnl.silk:
        msgs.append('silk missing')
    else:
        msgs.extend(check_legend_nets(board, pnl, panel_map))
        # Compare actual white polygons/lines, so missing or mirrored legends cannot pass.
        lay = make.build_graphics(ol,holes,ops)
        exp_silk = unary_union([it.geom for it in lay.items])
        silk = unary_union([s.geom for s in pnl.silk])
        if exp_silk.hausdorff_distance(silk)>TOL:
            msgs.append('silk differs from required labels, frames or OFF / ON / AUTO order')
    return msgs


def main():
    args = sys.argv[1:]
    msgs = run(*args)
    for m in msgs:
        print(m)
    print('check_panel_io:',f'{len(msgs)} problems' if msgs else 'ok (no problems)')
    return bool(msgs)


if __name__=='__main__':
    sys.exit(main())
