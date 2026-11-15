"""KiCad Python: geom.json (Roland mm) -> a NEW KiCad board file (Task 1: one window, variant orig only).

Usage (KiCad's python3):
  build_pcb.py --variant orig --geom work/vco/geom.json --out work/vco/vco.kicad_pcb [--window x0 y0 x1 y1]
  build_pcb.py --variant orig --tracks work/tracks.json --copper work/copper.json --window x0 y0 x1 y1 \
               --out work/win-vco/vco.kicad_pcb                                              (Task 10 window mode)

Window mode (Task 10): the arcs and segments of tracks.json (Task 9c elements, written in integer nm: the shared ends
of neighbouring elements are the same nm, G1 kept) and its width-step tapers, plus the pours, fillets, teardrops and
pads of copper.json (sc.board.region_copper).  Items whose bounding box meets the window are written; Edge.Cuts is the
window rectangle.  Zones: FULL connection, islands kept, min thickness 0.1 mm, the zone clearance given per zone
(measured, sc.pours.zone_clearance); priorities pour 1, taper 2 / 4 / 6 ..., fillet 3, teardrop 30000 + k (copper.json:
intersecting zones of one net get distinct priorities, as KiCad requires).  <out>.build.json lists
every written element (id, start / end nm) so the read-back board can be matched to tracks.json.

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


def nm(v):
    return int(round(float(v) * 1e6))


def V(xy):
    return pcbnew.VECTOR2I(mm(xy[0]), mm(xy[1]))


def VN(xy):
    """Integer nm, rounded the same way for every element: shared ends stay equal."""
    return pcbnew.VECTOR2I(nm(xy[0]), nm(xy[1]))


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


PRIORITY = {"pour": 1, "taper": 2, "fillet": 3, "teardrop": 30000}
TD_NAME = "$teardrop_padvia$"


def mark_teardrops(out):
    txt = out.read_text()
    txt, k = re.subn(r'\(name "\$teardrop_padvia\$"\)',
                     '(name "$teardrop_padvia$")\n\t\t(attr\n\t\t\t(teardrop\n\t\t\t\t(type padvia)\n\t\t\t)\n\t\t)', txt)
    out.write_text(txt)
    return k


def build_window(td, cd, out, win, fill=True):
    """tracks.json (td) + copper.json (cd) -> a NEW board file at out (window rectangle win, Roland mm)."""
    board = pcbnew.NewBoard(str(out))
    nets = {}

    def net(comp):
        if not comp:
            return None
        if comp not in nets:
            ni = pcbnew.NETINFO_ITEM(board, f"C{comp}")
            board.Add(ni)
            nets[comp] = ni
        return nets[comp]

    n = {"arcs": 0, "segments": 0, "pads": 0, "tapers": 0, "pours": 0, "fillets": 0, "teardrops": 0}
    items = []
    drop = set(cd.get("drop_elements", []))
    for e in td.get("elements", []):
        pts = [e["start"], e["mid"], e["end"]]
        if e["id"] in drop or not inside(bbox(pts), win):
            continue
        if e["type"] == "arc":
            a = pcbnew.PCB_ARC(board)
            a.SetStart(VN(e["start"])); a.SetMid(VN(e["mid"])); a.SetEnd(VN(e["end"]))
            n["arcs"] += 1
        else:
            a = pcbnew.PCB_TRACK(board)
            a.SetStart(VN(e["start"])); a.SetEnd(VN(e["end"]))
            n["segments"] += 1
        a.SetWidth(nm(e["width_mm"])); a.SetLayer(pcbnew.B_Cu)
        ni = net(e.get("comp"))
        if ni is not None:
            a.SetNet(ni)
        board.Add(a)
        items.append([e["id"], [nm(e["start"][0]), nm(e["start"][1])], [nm(e["end"][0]), nm(e["end"][1])]])
    for pd in cd.get("pads", []):
        if not inside(bbox([pd["xy"]]), win):
            continue
        fp = pcbnew.FOOTPRINT(board)
        fp.SetReference(pd["id"].upper())
        fp.SetPosition(VN(pd["xy"]))
        pad = pcbnew.PAD(fp)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetLayerSet(pcbnew.PAD.PTHMask())
        pad.SetSize(pcbnew.VECTOR2I(nm(pd["d"]), nm(pd["d"])))
        pad.SetDrillSize(pcbnew.VECTOR2I(nm(pd["drill"]), nm(pd["drill"])))
        pad.SetNumber("1")
        pad.SetPosition(VN(pd["xy"]))
        ni = net(pd.get("comp"))
        if ni is not None:
            pad.SetNet(ni)
        pad.SetTeardropsEnabled(True)
        pad.SetTeardropCurved(True)
        fp.Add(pad)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        board.Add(fp)
        n["pads"] += 1
    zones = [dict(z, kind="taper") for z in td.get("tapers", [])] + list(cd.get("zones", []))
    for zd in zones:
        if len(zd["outline"]) < 3 or not inside(bbox(zd["outline"]), win):
            continue
        k = zd.get("kind", "pour")
        ni = net(zd.get("comp"))
        if ni is None:
            continue
        holes = [h for h in zd.get("holes", []) if len(h) >= 3]
        pri = cd.get("taper_priority", {}).get(zd.get("id")) if k == "taper" else zd.get("priority")
        pri = PRIORITY.get(k, 1) if pri is None else int(pri)
        if k == "teardrop":
            zone(board, ni, zd["outline"], priority=pri, clearance=0, min_th=0.0254, name=TD_NAME)
        else:
            zone(board, ni, zd["outline"], holes, priority=pri, clearance=zd.get("clearance_mm", CLEAR), min_th=0.1,
                 name=zd.get("id"))
        n[{"pour": "pours", "taper": "tapers", "fillet": "fillets", "teardrop": "teardrops"}.get(k, "pours")] += 1
    rect = pcbnew.PCB_SHAPE(board)
    rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetStart(V(win[:2])); rect.SetEnd(V(win[2:]))
    rect.SetLayer(pcbnew.Edge_Cuts); rect.SetWidth(mm(0.1))
    board.Add(rect)
    if fill:
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.Save(str(out))                      # a new generated file, never a working board
    k = mark_teardrops(out)
    n.update(teardrops_marked=k, nets=len(nets))
    return n, items


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["orig", "euro"], required=True)
    ap.add_argument("--geom")
    ap.add_argument("--tracks", help="window mode: tracks.json (Task 9c)")
    ap.add_argument("--copper", help="window mode: copper.json (Task 10, sc.board.region_copper)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--no-fill", action="store_true")
    a = ap.parse_args(argv)
    if a.variant != "orig":
        sys.exit("variant euro: Task 13a")
    if a.tracks or a.copper:
        if not (a.tracks and a.copper and a.window):
            sys.exit("window mode needs --tracks, --copper and --window")
        td, cd = json.load(open(a.tracks)), json.load(open(a.copper))
        for nm_, d in (("tracks", td), ("copper", cd)):
            if d.get("frame") != "roland_mm":
                sys.exit(f"{nm_}: frame {d.get('frame')!r}, expected 'roland_mm'")
        out = pathlib.Path(a.out)
        if out.exists() and not out.resolve().is_relative_to(pathlib.Path(__file__).resolve().parents[1] / "work"):
            sys.exit(f"{out}: exists outside synth/work; refusing to overwrite")
        n, items = build_window(td, cd, out, a.window, fill=not a.no_fill)
        (out.parent / (out.stem + ".build.json")).write_text(json.dumps(
            {"variant": a.variant, "mode": "window", "window_mm": a.window, **n, "items": items}))
        print(json.dumps(n))
        return
    if not a.geom:
        sys.exit("--geom or --tracks/--copper")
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
