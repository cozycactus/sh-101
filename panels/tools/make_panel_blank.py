"""Generate the aluminium 21HP blank panel that closes the right end of the 1U row.

No board, no openings, no legend: a black plate with four rail holes. The plate is symmetric both ways,
so it fits with either long edge up. usage: make_panel_blank.py
"""
from __future__ import annotations

import json
from pathlib import Path

import make_panel as mp

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'panels/sh101-panel-blank/sh101-panel-blank.kicad_pcb'
HP = 21
# Same width rule as the I/O panel (55HP = 279.06) and the tile (28HP = 141.90): HP x 5.08 - 0.34.
PANEL_W, PANEL_H = round(HP * 5.08 - 0.34, 2), 39.65
RAIL_D = 3.2
# 10.06 and not the usual 7.5: at 7.5 the right column would break into the M4 bore in the bar end
# (mechanical/case/tools/case_geom.py, wall -1.10 mm; here 1.40 mm, at least 1.0 required).
HOLE_X, HOLE_Y = 10.06, 3.0


def build():
    ol = (0.0, 0.0, PANEL_W, PANEL_H)
    xy = [(x, y) for y in (HOLE_Y, round(PANEL_H - HOLE_Y, 2)) for x in (HOLE_X, round(PANEL_W - HOLE_X, 2))]
    return ol, [(x, y, RAIL_D, f'RAIL{i+1}') for i, (x, y) in enumerate(xy)]


def write(pcb_out=OUT):
    out = Path(pcb_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ol, holes = build()
    items = [mp.gr_rect(out.stem, 'outline', *ol)]
    items += [mp.npth(out.stem, ref, x, y, d, f'panel M3 {ref}') for x, y, d, ref in holes]
    out.write_text('(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n'
                   '\t(generator_version "10.0")\n\t(general\n\t\t(thickness 1.6)\n'
                   '\t\t(legacy_teardrops no)\n\t)\n\t(paper "A4")\n'
                   f'\t(title_block\n\t\t(title "SH-101 blank front panel 1U {HP}HP")\n'
                   '\t\t(rev "A")\n\t\t(comment 1 "Aluminium 1.6 mm; black mask; no silk; no copper")\n\t)\n'
                   + mp.LAYERS + mp.SETUP + ''.join(items) + '\t(embedded_fonts no)\n)\n')
    out.with_suffix('.kicad_pro').write_text(json.dumps(mp._pro(out.stem), indent=2) + '\n')
    out.with_suffix('.kicad_dru').write_text(mp.DRU)
    out.with_name('panel.json').write_text(json.dumps(
        dict(generated_by='panels/tools/make_panel_blank.py', board=None, outline=ol, holes=holes, openings=[]),
        indent=2) + '\n')
    return out


if __name__ == '__main__':
    print(write())
