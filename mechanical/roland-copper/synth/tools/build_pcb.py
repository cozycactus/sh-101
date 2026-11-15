"""KiCad Python: geom.json (Roland mm) -> a NEW KiCad board file (Task 1: one window, variant orig only).

Usage (KiCad's python3):
  build_pcb.py --variant orig --geom work/vco/geom.json --out work/vco/vco.kicad_pcb [--window x0 y0 x1 y1]

  --variant  orig: identity frame (board mm = Roland mm).  euro (rigid shift into the Rev-A frame) is Task 13a.
  --window   Roland mm; items whose bounding box misses the window are left out and Edge.Cuts is this rectangle.
             Default: the window edge stored in geom.json.

Writes B.Cu arcs / segments, one-pad footprints at the drill holes (PTH, teardrops enabled), pours as zones with all
their holes (FULL connection, islands kept, min thickness 0.1 mm), the curved teardrop zones from geom.json, Edge.Cuts.
Nets: one per copper component of the drawing ("C<comp>"); the window has no schematic yet.
Only ever writes a new file (never a working board).  The teardrop zones are marked as KiCad teardrop areas by a text
edit after saving ((attr (teardrop (type padvia))): the TEARDROP_TYPE enum is not exposed to Python in 10.0.7).
"""
import argparse
import json
import pathlib
import re
import sys

import pcbnew

CLEAR = 0.2


def mm(v):
    return pcbnew.FromMM(float(v))


def V(xy):
    return pcbnew.VECTOR2I(mm(xy[0]), mm(xy[1]))


def bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def inside(bb, win):
    return not (bb[2] < win[0] or bb[0] > win[2] or bb[3] < win[1] or bb[1] > win[3])


def zone(board, net, pts, holes=(), priority=1, clearance=CLEAR, min_th=0.1, name=None):
    z = pcbnew.ZONE(board)
    z.SetLayer(pcbnew.B_Cu)
    z.SetNet(net)
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetMinThickness(mm(min_th))
    z.SetLocalClearance(mm(clearance))
    z.SetAssignedPriority(priority)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    if name:
        z.SetZoneName(name)
    ol = z.Outline()
    oi = ol.NewOutline()
    for x, y in pts:
        ol.Append(mm(x), mm(y))
    for h in holes:
        hi = ol.NewHole(oi)
        for x, y in h:
            ol.Append(mm(x), mm(y), oi, hi)
    board.Add(z)
    return z


def build(g, out, win):
    board = pcbnew.NewBoard(str(out))
    ds = board.GetDesignSettings()
    ds.m_MinClearance = mm(0.15)
    ds.m_TrackMinWidth = mm(0.2)
    nets = {}

    def net(comp):
        if comp not in nets:
            ni = pcbnew.NETINFO_ITEM(board, f"C{comp}")
            board.Add(ni)
            nets[comp] = ni
        return nets[comp]

    n = {"arcs": 0, "segments": 0, "pads": 0, "pours": 0, "teardrops": 0}
    for t in g["tracks"]:
        if not inside(bbox([p["start"] for p in t["pieces"]] + [p["end"] for p in t["pieces"]]), win):
            continue
        ni = net(t["comp"])
        for p in t["pieces"]:
            if p["type"] == "arc":
                a = pcbnew.PCB_ARC(board)
                a.SetStart(V(p["start"])); a.SetMid(V(p["mid"])); a.SetEnd(V(p["end"]))
                n["arcs"] += 1
            else:
                a = pcbnew.PCB_TRACK(board)
                a.SetStart(V(p["start"])); a.SetEnd(V(p["end"]))
                n["segments"] += 1
            a.SetWidth(mm(t["width_mm"])); a.SetLayer(pcbnew.B_Cu); a.SetNet(ni)
            board.Add(a)
    for pd in g["pads"]:
        if not inside(bbox([pd["xy"]]), win):
            continue
        fp = pcbnew.FOOTPRINT(board)
        fp.SetReference(pd["id"].upper())
        fp.SetPosition(V(pd["xy"]))
        pad = pcbnew.PAD(fp)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetLayerSet(pcbnew.PAD.PTHMask())
        pad.SetSize(pcbnew.VECTOR2I(mm(pd["d"]), mm(pd["d"])))
        pad.SetDrillSize(pcbnew.VECTOR2I(mm(pd["drill"]), mm(pd["drill"])))
        pad.SetNumber("1")
        pad.SetPosition(V(pd["xy"]))
        if pd["comp"]:
            pad.SetNet(net(pd["comp"]))
        pad.SetTeardropsEnabled(True)
        pad.SetTeardropCurved(True)
        fp.Add(pad)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        board.Add(fp)
        n["pads"] += 1
    for zd in g["zones"]:
        if len(zd["outline"]) < 3 or not inside(bbox(zd["outline"]), win):
            continue
        zone(board, net(zd["comp"]), zd["outline"], [h for h in zd["holes"] if len(h) >= 3])
        n["pours"] += 1
    for td in g.get("teardrops", []):
        if not inside(bbox(td["outline"]), win):
            continue
        zone(board, net(td["comp"]), td["outline"], priority=30000, clearance=0, min_th=0.0254, name="$teardrop_padvia$")
        n["teardrops"] += 1
    rect = pcbnew.PCB_SHAPE(board)
    rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetStart(V(win[:2])); rect.SetEnd(V(win[2:]))
    rect.SetLayer(pcbnew.Edge_Cuts); rect.SetWidth(mm(0.1))
    board.Add(rect)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.Save(str(out))                      # a new generated file, never a working board
    txt = out.read_text()
    txt, k = re.subn(r'\(name "\$teardrop_padvia\$"\)',
                     '(name "$teardrop_padvia$")\n\t\t(attr\n\t\t\t(teardrop\n\t\t\t\t(type padvia)\n\t\t\t)\n\t\t)', txt)
    out.write_text(txt)
    n.update(teardrops_marked=k, nets=len(nets))
    return n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["orig", "euro"], required=True)
    ap.add_argument("--geom", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"))
    a = ap.parse_args(argv)
    if a.variant != "orig":
        sys.exit("variant euro: Task 13a")
    g = json.load(open(a.geom))
    if g.get("frame") != "roland_mm":
        sys.exit(f"{a.geom}: frame {g.get('frame')!r}, expected 'roland_mm'")
    out = pathlib.Path(a.out)
    if out.exists() and not out.resolve().is_relative_to(pathlib.Path(__file__).resolve().parents[1] / "work"):
        sys.exit(f"{out}: exists outside synth/work; refusing to overwrite")
    win = a.window or g["edge"]
    n = build(g, out, win)
    (out.parent / (out.stem + ".build.json")).write_text(json.dumps({"variant": a.variant, "window_mm": win, **n}, indent=1))
    print(json.dumps(n))


if __name__ == "__main__":
    main()
