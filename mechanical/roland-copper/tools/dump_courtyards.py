"""KiCad Python: dump every footprint's front courtyard (polygon outlines, mm) and position to JSON.

usage: dump_courtyards.py <board.kicad_pcb> <out.json>     (read-only)
"""
import json
import sys

import pcbnew


def mm(v):
    return round(pcbnew.ToMM(v), 6)


def main(src, dst):
    board = pcbnew.LoadBoard(src)
    out = {}
    for f in board.GetFootprints():
        polys = []
        cy = f.GetCourtyard(pcbnew.F_CrtYd)
        for i in range(cy.OutlineCount()):
            ch = cy.Outline(i)
            polys.append([[mm(ch.CPoint(j).x), mm(ch.CPoint(j).y)] for j in range(ch.PointCount())])
        out[f.GetReference()] = {"pos": [mm(f.GetPosition().x), mm(f.GetPosition().y)],
                                 "rot": f.GetOrientationDegrees(), "courtyard": polys,
                                 "pads": [[p.GetNumber(), mm(p.GetPosition().x), mm(p.GetPosition().y)]
                                          for p in f.Pads()]}
    json.dump(out, open(dst, "w"), indent=0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
