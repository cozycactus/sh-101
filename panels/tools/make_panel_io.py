"""Generate the aluminium 55HP I/O panel without mutating any source boards."""
from __future__ import annotations

import json
from pathlib import Path

import graphics as gfx
import make_panel as mp
import make_panel_1u as tile
import panel_geom as pg
import panel_io_geom as geom

ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / 'sh101-io-1u/sh101-io-1u.kicad_pcb'
FRAME_TOP = 6.3
MAP = BOARD.with_name('panel_map.json')
OUT = ROOT / 'panels/sh101-panel-io/sh101-panel-io.kicad_pcb'
# POWER and PORTAMENTO have no control label: their group titles already say it (user, 9 Nov 2026).
LABELS = dict(zip(geom.REFS, ('', 'VOLUME', 'OUT', '', '', 'VCF IN', 'CV IN',
                            'GATE IN', 'EXT CLK IN', 'HOLD', 'CV OUT', 'GATE OUT')))


def load_parts():
    return json.loads((ROOT / 'panels/parts.json').read_text())


def load_map():
    return geom.load_map(MAP)


def build(board=BOARD, panel_map=MAP):
    ol = geom.outline(board)
    holes = [(x,y,3.2,f'RAIL{i+1}') for i,(x,y) in enumerate(geom.rail_holes(ol))]
    holes += [(x,y,d,'H1') for x,y,d in geom.standoff_holes(board,panel_map)]
    return ol, holes, geom.openings(board,load_parts(),panel_map)


def build_graphics(outline, holes, openings):
    ops = {o.ref:o for o in openings}
    items = []
    for ref, label in LABELS.items():
        if label:
            o = ops[ref]
            items.append(gfx.text_item('label',ref,label,gfx.LABEL_CAP,o.cx,9.2))
    # Horizontal legend: face-view order verified against board pad nets by check_panel_io.
    o = ops['S_PORT1']
    for label, offset in zip(('OFF','ON','AUTO'),(-6,0,6)):
        items.append(gfx.text_item('legend',o.ref,label,1.4,o.cx+offset,24.0))
    o = ops['S_POWER1']
    for label, y in (('ON',12.0),('OFF',26.0)):
        items.append(gfx.text_item('legend',o.ref,label,1.4,o.cx,y))
    # Same Helvetica, line weight and broken-title frames as the existing 1U panel.
    # FRAME_TOP clears the rail screw head at x 139.53 (y 3 + 2.85), which the INPUT frame now passes under.
    frames = {name:(left,FRAME_TOP,right,32.4) for name,left,right in (
        ('POWER',12,28), ('OUTPUT',39,80), ('PORTAMENTO',84,132),
        ('INPUT',133.5,228), ('CV / GATE OUT',231,274))}
    items += tile._section_items(frames,FRAME_TOP,32.4)
    lay = gfx.Layout(items=items,ticks={},detents={},frames=frames,
                     font=gfx.FONT_NAME,font_sha256=gfx.font().sha256)
    problems = tile.validate(lay,outline,holes,openings,gfx.load_fab())
    if problems:
        raise ValueError('panel graphics:\n'+'\n'.join(problems))
    return lay


def write(pcb_out=OUT, openings=None, graphics=None, board=BOARD, panel_map=MAP):
    out = Path(pcb_out)
    out.parent.mkdir(parents=True,exist_ok=True)
    ol, holes, ops = build(board,panel_map)
    ops = ops if openings is None else openings
    lay = build_graphics(ol,holes,ops) if graphics is None else None
    silk = gfx.render(lay,out.stem) if lay else graphics
    items = [mp.gr_rect(out.stem,'outline',*ol)]
    items += [mp.npth(out.stem,ref,x,y,d,f'panel M3 {ref}' + (', black ISO 7380 M3x6 at H1' if ref == 'H1' else ''))
              for x,y,d,ref in holes]
    for o in ops:
        if o.shape == 'slot':
            items += mp.slot_items(out.stem,o)
        else:
            items.append(mp.gr_circle(out.stem,f'open/{o.ref}',(o.cx,o.cy),o.d/2))
    text = ('(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n'
            '\t(generator_version "10.0")\n\t(general\n\t\t(thickness 1.6)\n'
            '\t\t(legacy_teardrops no)\n\t)\n\t(paper "A3")\n'
            '\t(title_block\n\t\t(title "SH-101 I/O front panel 1U 55HP")\n'
            '\t\t(rev "A")\n\t\t(comment 1 "Aluminium 1.6 mm; black mask; white silk; no copper")\n\t)\n'
            +mp.LAYERS+mp.SETUP+''.join(items)+''.join(silk or [])+'\t(embedded_fonts no)\n)\n')
    out.write_text(text)
    out.with_suffix('.kicad_pro').write_text(json.dumps(mp._pro(out.stem),indent=2)+'\n')
    out.with_suffix('.kicad_dru').write_text(mp.DRU)
    data = dict(generated_by='panels/tools/make_panel_io.py',
                board=str(Path(board).resolve().relative_to(ROOT)) if Path(board).resolve().is_relative_to(ROOT) else str(board),
                panel_map=geom.load_map(panel_map),outline=ol,holes=holes,
                openings=[dict(vars(o),cut=o.cut) for o in ops])
    if lay:
        data['graphics'] = dict(font=lay.font,font_sha256=lay.font_sha256,frames=lay.frames,
            items=[dict(kind=it.kind,ref=it.ref,value=it.value,cap=it.cap) for it in lay.items])
    out.with_name('panel.json').write_text(json.dumps(data,indent=2)+'\n')
    return out


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview', action='store_true', help='Render preview.png using KiCad SVG layers')
    args = parser.parse_args()
    out = write()
    if args.preview:
        import preview
        from PIL import Image
        image = preview.render(out)
        image.resize((image.width // 2, image.height // 2), Image.Resampling.LANCZOS).save(
            out.with_name('preview.png'), optimize=True)
    print(out)


if __name__ == '__main__':
    main()
