"""KiCad Python: dump a board to JSON for the pure-Python rc package.

usage: export_board.py <board.kicad_pcb> <out.json>   (read-only; never saves the board)
"""
import json
import sys

import pcbnew

SHAPES = {}
for _n in ("CIRCLE", "RECT", "OVAL", "TRAPEZOID", "ROUNDRECT", "CHAMFERED_RECT", "CUSTOM"):
    _v = getattr(pcbnew, "PAD_SHAPE_" + _n, None)
    if _v is not None:
        SHAPES[_v] = _n.lower()


def mm(v):
    return round(pcbnew.ToMM(v), 4)


def layer_set(board, pad):
    return [board.GetLayerName(lid) for lid in pad.GetLayerSet().Seq()]


def export(path):
    board = pcbnew.LoadBoard(path)
    pads, fps = [], []
    for f in board.GetFootprints():
        ref = f.GetReference()
        cy = f.GetCourtyard(pcbnew.F_CrtYd)
        if cy.OutlineCount() > 0:
            bb = cy.BBox()
            crtyd = [mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())]
        else:
            crtyd = None
        fps.append({
            "ref": ref,
            "x": mm(f.GetPosition().x), "y": mm(f.GetPosition().y),
            "rot": round(f.GetOrientationDegrees(), 4),
            "layer": f.GetLayerName(),
            "fpid": f.GetFPIDAsString(),
            "pads": [p.GetNumber() for p in f.Pads()],
            "crtyd": crtyd,
        })
        for p in f.Pads():
            size = p.GetSize(pcbnew.F_Cu)
            dr = p.GetDrillSize()
            pads.append({
                "ref": ref, "num": p.GetNumber(),
                "x": mm(p.GetPosition().x), "y": mm(p.GetPosition().y),
                "net": p.GetNetname(),
                "drill": [mm(dr.x), mm(dr.y)] if dr.x > 0 else None,
                "w": mm(size.x), "h": mm(size.y),
                "shape": SHAPES.get(p.GetShape(), str(p.GetShape())),
                "layer_set": layer_set(board, p),
            })
    outline = []

    def add(pt):
        xy = [mm(pt.x), mm(pt.y)]
        if not outline or outline[-1] != xy:
            outline.append(xy)

    for d in board.GetDrawings():
        if d.GetLayer() != pcbnew.Edge_Cuts:
            continue
        sh = d.GetShape()
        if sh == pcbnew.SHAPE_T_RECT:
            s0, s1 = d.GetStart(), d.GetEnd()
            for pt in (s0, pcbnew.VECTOR2I(s1.x, s0.y), s1, pcbnew.VECTOR2I(s0.x, s1.y)):
                add(pt)
        elif sh == pcbnew.SHAPE_T_POLY:
            ps = d.GetPolyShape()
            for i in range(ps.OutlineCount()):
                ol = ps.Outline(i)
                for j in range(ol.PointCount()):
                    add(ol.CPoint(j))
        else:
            add(d.GetStart())
            add(d.GetEnd())
    return {"pads": pads, "footprints": fps, "outline": outline}


if __name__ == "__main__":
    data = export(sys.argv[1])
    with open(sys.argv[2], "w") as fh:
        json.dump(data, fh, indent=1)
    print(f"{len(data['footprints'])} footprints, {len(data['pads'])} pads, {len(data['outline'])} outline points")
