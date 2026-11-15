"""KiCad Python: read a (filled) board and write its B.Cu copper as polygons in mm (Task 10: metrics on the filled board).

Usage (KiCad's python3):
  board_copper.py --board work/win-vco/vco.kicad_pcb --out work/win-vco/vco.copper.json

Only READS the board (LoadBoard, never Save).  Output ("frame": "roland_mm", the board is built in Roland mm):
  tracks  [{"type": "arc"|"seg", "start_nm", "mid_nm", "end_nm", "width_nm", "net", "poly": [{outline, holes}]}]
  pads    [{"ref", "xy", "size", "drill", "net", "teardrops_enabled", "teardrop_curved", "poly": [...]}]
  zones   [{"name", "net", "teardrop" (IsTeardropArea), "priority", "local_clearance_mm", "min_thickness_mm",
            "outline": [[x, y]...], "filled": [{outline, holes}] (unfractured), "filled_area_mm2"}]
Polygons: KiCad's own shapes (TransformShapeToPolygon, max error 0.002 mm, error inside), so the metrics see exactly
the copper KiCad has after the zone fill.
"""
import argparse
import json

import pcbnew

MAX_ERR_NM = 2000


def mm(v):
    return v / 1e6


def polyset(ps):
    """SHAPE_POLY_SET -> [{"outline": [[x, y]...], "holes": [[[x, y]...]...]}] in mm (unfractured)."""
    ps = ps.CloneDropTriangulation() if hasattr(ps, "CloneDropTriangulation") else ps
    try:
        ps.Unfracture()
    except Exception:                                          # noqa: BLE001
        pass
    out = []
    for i in range(ps.OutlineCount()):
        ol = ps.Outline(i)
        outline = [[mm(ol.CPoint(j).x), mm(ol.CPoint(j).y)] for j in range(ol.PointCount())]
        holes = []
        for h in range(ps.HoleCount(i)):
            hl = ps.Hole(i, h)
            holes.append([[mm(hl.CPoint(j).x), mm(hl.CPoint(j).y)] for j in range(hl.PointCount())])
        out.append({"outline": outline, "holes": holes})
    return out


def shape_poly(item, layer):
    ps = pcbnew.SHAPE_POLY_SET()
    item.TransformShapeToPolygon(ps, layer, 0, MAX_ERR_NM, pcbnew.ERROR_INSIDE)
    ps.Simplify()
    return polyset(ps)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    b = pcbnew.LoadBoard(a.board)
    L = pcbnew.B_Cu
    tracks, pads, zones = [], [], []
    for it in b.GetTracks():
        if it.GetLayer() != L:
            continue
        s, e = it.GetStart(), it.GetEnd()
        is_arc = it.GetClass() == "PCB_ARC"
        if is_arc:
            m = it.GetMid()
            mid = [m.x, m.y]
        else:
            mid = [(s.x + e.x) // 2, (s.y + e.y) // 2]
        tracks.append({"type": "arc" if is_arc else "seg", "start_nm": [s.x, s.y], "mid_nm": mid, "end_nm": [e.x, e.y],
                       "width_nm": it.GetWidth(), "net": it.GetNetname(), "poly": shape_poly(it, L)})
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if not p.IsOnLayer(L):
                continue
            try:
                sz = p.GetSize(L)
            except TypeError:
                sz = p.GetSize()
            c, dr = p.GetPosition(), p.GetDrillSize()
            pads.append({"ref": fp.GetReference(), "xy": [mm(c.x), mm(c.y)], "size": [mm(sz.x), mm(sz.y)],
                         "drill": mm(dr.x), "net": p.GetNetname(), "teardrops_enabled": bool(p.GetTeardropsEnabled()),
                         "teardrop_curved": bool(p.GetTeardropCurved()), "poly": shape_poly(p, L)})
    for z in b.Zones():
        if not z.IsOnLayer(L):
            continue
        filled = polyset(z.GetFilledPolysList(L)) if z.HasFilledPolysForLayer(L) else []
        ol = z.Outline()
        outline = [[mm(ol.CVertex(j).x), mm(ol.CVertex(j).y)] for j in range(ol.Outline(0).PointCount())] \
            if ol.OutlineCount() else []
        try:
            lc = z.GetLocalClearance()
            lc = mm(lc if isinstance(lc, int) else (lc.value() if hasattr(lc, "value") else 0))
        except Exception:                                      # noqa: BLE001
            lc = None
        area = z.GetFilledPolysList(L).Area() / 1e12 if filled else 0.0
        zones.append({"name": z.GetZoneName(), "net": z.GetNetname(), "teardrop": bool(z.IsTeardropArea()),
                      "priority": z.GetAssignedPriority(), "local_clearance_mm": lc,
                      "min_thickness_mm": mm(z.GetMinThickness()), "outline": outline, "filled": filled,
                      "filled_area_mm2": area})
    json.dump({"frame": "roland_mm", "board": a.board, "tracks": tracks, "pads": pads, "zones": zones},
              open(a.out, "w"))
    print(json.dumps({"tracks": len(tracks), "pads": len(pads), "zones": len(zones),
                      "filled_zones": sum(bool(z["filled"]) for z in zones)}))


if __name__ == "__main__":
    main()
