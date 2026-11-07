"""Task 12a helper (KiCad Python): read a SCRATCH copy of the board with pcbnew and dump what DRC sees.

usage: board_geom.py fill <in.kicad_pcb> <out.kicad_pcb>    load (KiCad propagates nets), fill every zone,
                                                           write <out> with the plugin (scratch copies only)
       board_geom.py dump <in.kicad_pcb> <out.json>         geometry, loaded nets and copper clusters

`fill` exists so that DRC can run on strip copies WITHOUT --refill-zones: every strip then carries the zone
fills and the propagated nets of the whole board, which a cut copy would otherwise compute differently.  It
refuses to write inside candidate/, before/ or a working project: the plugin save writes the nets KiCad
propagated on load, which must never reach a real file (CLAUDE.md; work/t11/propagation.json).

dump -> {"tracks": [{uuid, type: segment|via, layers, start, end, width | at, size, drill, net}],
         "zones": [{uuid, net, layers, outline: [rings], fill: {layer: [[ring, hole, ...], ...]}}],
         "pads": [{uuid, ref, num, net, at, layers, poly: {layer: [rings]}, drill: [w, h], drill_shape,
                   attr, mask: {layer: margin}}],
         "footprints": [{uuid, ref, at, rot, layer, fpid, courtyard: [rings]}],
         "clusters": [{"items": [uuid], "pad_nets": [net], "conflicting": bool}]}   (all in mm)
Clusters: CONNECTIVITY_DATA.GetConnectedItems(item, IGNORE_NETS) = what KiCad's net propagation groups.
"""
import json
import pathlib
import sys

import pcbnew

MM = 1e-6
COPPER = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}
MASK = {"F.Cu": pcbnew.F_Mask, "B.Cu": pcbnew.B_Mask}
FORBIDDEN = ("candidate", "before", "sh101-control", "sh101-sw-1u")


def _pt(v):
    return [round(v.x * MM, 6), round(v.y * MM, 6)]


def _chain(c):
    return [_pt(c.CPoint(k)) for k in range(c.PointCount())]


def _polys(ps):
    """SHAPE_POLY_SET -> [[outline ring, hole ring, ...], ...]."""
    out = []
    for i in range(ps.OutlineCount()):
        out.append([_chain(ps.Outline(i))] + [_chain(ps.Hole(i, h)) for h in range(ps.HoleCount(i))])
    return out


def _layers(item):
    return [n for n, lid in COPPER.items() if item.IsOnLayer(lid)]


def fill(src, dst):
    dst = pathlib.Path(dst).resolve()
    if any(p in dst.parts for p in FORBIDDEN):
        raise SystemExit(f"refusing to write {dst}: plugin saves are for scratch copies only")
    board = pcbnew.LoadBoard(str(src))
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.PCB_IO_MGR.Save(pcbnew.PCB_IO_MGR.KICAD_SEXP, str(dst), board)


def dump(src, out):
    board = pcbnew.LoadBoard(str(src))
    err = pcbnew.FromMM(0.005)
    tracks = []
    for t in board.GetTracks():
        d = {"uuid": t.m_Uuid.AsString(), "net": t.GetNetname(), "layers": _layers(t)}
        if t.GetClass() == "PCB_VIA":
            d.update(type="via", at=_pt(t.GetPosition()), size=round(t.GetWidth(pcbnew.F_Cu) * MM, 6),
                     drill=round(t.GetDrill() * MM, 6))
        elif t.GetClass() == "PCB_ARC":
            d.update(type="arc", start=_pt(t.GetStart()), end=_pt(t.GetEnd()), mid=_pt(t.GetMid()),
                     width=round(t.GetWidth() * MM, 6))
        else:
            d.update(type="segment", start=_pt(t.GetStart()), end=_pt(t.GetEnd()), width=round(t.GetWidth() * MM, 6))
        tracks.append(d)
    zones = []
    for z in board.Zones():
        zl = [n for n, lid in COPPER.items() if z.IsOnLayer(lid)]
        zones.append({"uuid": z.m_Uuid.AsString(), "net": z.GetNetname(), "layers": zl,
                      "rule_area": bool(z.GetIsRuleArea()), "outline": _polys(z.Outline()),
                      "fill": {n: _polys(z.GetFilledPolysList(COPPER[n])) for n in zl if z.IsFilled()}})
    pads, fps = [], []
    for fp in board.GetFootprints():
        cy = fp.GetCourtyard(pcbnew.F_CrtYd if fp.GetLayer() == pcbnew.F_Cu else pcbnew.B_CrtYd)
        fps.append({"uuid": fp.m_Uuid.AsString(), "ref": fp.GetReference(), "at": _pt(fp.GetPosition()),
                    "rot": fp.GetOrientationDegrees(), "layer": "F.Cu" if fp.GetLayer() == pcbnew.F_Cu else "B.Cu",
                    "fpid": fp.GetFPIDAsString(), "courtyard": [r[0] for r in _polys(cy)]})
        for p in fp.Pads():
            poly = {}
            for n in _layers(p):
                buf = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(buf, COPPER[n], 0, err, pcbnew.ERROR_INSIDE)
                poly[n] = [r[0] for r in _polys(buf)]
            ds = p.GetDrillSize()
            pads.append({"uuid": p.m_Uuid.AsString(), "ref": fp.GetReference(), "num": p.GetNumber(),
                         "net": p.GetNetname(), "at": _pt(p.GetPosition()), "layers": _layers(p), "poly": poly,
                         "drill": [round(ds.x * MM, 6), round(ds.y * MM, 6)], "drill_shape": int(p.GetDrillShape()),
                         "attr": int(p.GetAttribute()),
                         "mask": {n: round(p.GetSolderMaskExpansion(MASK[n]) * MM, 6) for n in _layers(p)}})
    conn = board.GetConnectivity()
    seen, clusters = set(), []
    items = list(board.GetTracks()) + [p for fp in board.GetFootprints() for p in fp.Pads()] + list(board.Zones())
    for it in items:
        u = it.m_Uuid.AsString()
        if u in seen:
            continue
        members = list(conn.GetConnectedItems(it, pcbnew.IGNORE_NETS)) + [it]
        us = sorted({m.m_Uuid.AsString() for m in members})
        seen.update(us)
        pad_nets = sorted({m.GetNetname() for m in members if m.GetClass() == "PAD" and m.GetNetCode() > 0})
        clusters.append({"items": us, "pad_nets": pad_nets, "conflicting": len(pad_nets) > 1})
    pathlib.Path(out).write_text(json.dumps({"source": str(src), "tracks": tracks, "zones": zones, "pads": pads,
                                             "footprints": fps, "clusters": clusters}))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fill":
        fill(sys.argv[2], sys.argv[3])
    elif cmd == "dump":
        dump(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit(__doc__)
