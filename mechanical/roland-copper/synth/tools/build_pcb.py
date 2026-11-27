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
import collections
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


# Task 12c: KiCad 10 caps an arc's radius at 2**30 nm (1073.74 mm): an arc of a larger radius comes out as another
# arc, and its collision test then reports shorts / hole clearances with copper 1 mm away (window vco: the 1.2 m
# strip t0004.037 "shorted" the ribbon tracks of P65-P67).  An arc with r >= ARC_R_MAX_MM (or a degenerate one) is
# written as a segment start -> end; the copper moves by its sagitta (<= 0.02 mm on the synth board), shared ends
# stay equal.  Every other arc stays an arc.
ARC_R_MAX_MM = 1000.0


def arc_is_kicad_safe(start, mid, end):
    """True: write as PCB_ARC; False: write the arc as a straight segment (see ARC_R_MAX_MM)."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    chord = ((cx - ax) ** 2 + (cy - ay) ** 2) ** 0.5
    if abs(d) < 1e-12 or chord < 1e-9:
        return False
    ux = ((ax ** 2 + ay ** 2) * (by - cy) + (bx ** 2 + by ** 2) * (cy - ay) + (cx ** 2 + cy ** 2) * (ay - by)) / d
    uy = ((ax ** 2 + ay ** 2) * (cx - bx) + (bx ** 2 + by ** 2) * (ax - cx) + (cx ** 2 + cy ** 2) * (bx - ax)) / d
    r = ((ax - ux) ** 2 + (ay - uy) ** 2) ** 0.5
    return r < ARC_R_MAX_MM


def bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def inside(bb, win):
    return not (bb[2] < win[0] or bb[0] > win[2] or bb[3] < win[1] or bb[1] > win[3])


def zone(board, net, pts, holes=(), priority=1, clearance=CLEAR, min_th=0.1, name=None, layer="B.Cu", drop_islands=False):
    z = pcbnew.ZONE(board)
    z.SetLayer(pcbnew.F_Cu if layer == "F.Cu" else pcbnew.B_Cu)          # Task 6b2-route: F.Cu zones of the power block
    z.SetNet(net)
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetMinThickness(mm(min_th))
    z.SetLocalClearance(mm(clearance))
    z.SetAssignedPriority(priority)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS if drop_islands else pcbnew.ISLAND_REMOVAL_MODE_NEVER)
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
            if p["type"] == "arc" and arc_is_kicad_safe(p["start"], p["mid"], p["end"]):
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
        if e["type"] == "arc" and arc_is_kicad_safe(e["start"], e["mid"], e["end"]):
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


def build_doc(doc, out):
    """Task 12 board document (sc.winboard.window_doc, Roland mm) -> a NEW board file.

    doc: {"edge": [x0, y0, x1, y1], "nets": [names],
          "footprints": [{"ref", "value", "fpid", "path" (symbol KIID path, "" for board-only), "board_only", "xy",
                          "pads": [{"num", "xy", "d", "drill" (0: SMD), "net", "layer" ("B.Cu" for SMD ports)}]}],
          "tracks": [{"id", "type" seg|arc, "start", "mid", "end", "width_mm", "net", "layer"}],
          "vias": [{"xy", "d", "drill", "net"}],
          "zones": [{"id", "kind", "net", "outline", "holes", "priority", "clearance_mm", "min_th"}]}
    Footprints carry the schematic reference, value, FPID and symbol path (schematic parity); pads sit where the
    drawing has them (Task 13a: library shapes).  Teardrops are ordinary zones of their net (no teardrop attribute,
    pad teardrops off): kicad-cli --refill-zones keeps them.  Integer nm for every track end."""
    board = pcbnew.NewBoard(str(out))
    nets = {}

    def net(name):
        if not name:
            return None
        if name not in nets:
            ni = pcbnew.NETINFO_ITEM(board, name)
            board.Add(ni)
            nets[name] = ni
        return nets[name]
    for name in doc.get("nets", []):
        net(name)
    n = {"footprints": 0, "board_only": 0, "pads": 0, "arcs": 0, "segments": 0, "vias": 0, "zones": 0}
    items = []
    for f in doc["footprints"]:
        fp = pcbnew.FOOTPRINT(board)
        fp.SetReference(f["ref"])
        fp.SetValue(f.get("value") or f["ref"])
        for k, v in (f.get("fields") or {}).items():          # symbol fields (schematic parity)
            if k == "Datasheet" and v == "~":                 # the netlist reads the schematic "~" as ""
                v = ""
            fp.SetField(k, v)
            fld = fp.GetField(k) if fp.HasField(k) else None
            if fld is not None:
                fld.SetVisible(False)                         # no field text on the silkscreen
        if f.get("fpid"):
            lid = pcbnew.LIB_ID()
            lid.Parse(pcbnew.UTF8(f["fpid"]))
            fp.SetFPID(lid)
        if f.get("path"):
            fp.SetPath(pcbnew.KIID_PATH(f["path"]))
            fp.SetSheetname("/")
            fp.SetSheetfile(doc.get("sheetfile", ""))
        fp.SetPosition(VN(f["xy"]))
        if f.get("board_only"):
            fp.SetBoardOnly(True)
            fp.SetExcludedFromBOM(True)
            fp.SetExcludedFromPosFiles(True)
            n["board_only"] += 1
        for pd in f["pads"]:
            pad = pcbnew.PAD(fp)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            if pd.get("drill"):
                pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
                pad.SetLayerSet(pcbnew.PAD.PTHMask())
                pad.SetDrillSize(pcbnew.VECTOR2I(nm(pd["drill"]), nm(pd["drill"])))
            else:
                pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
                ls = pcbnew.LSET()
                ls.AddLayer(pcbnew.B_Cu if pd.get("layer", "B.Cu") == "B.Cu" else pcbnew.F_Cu)
                pad.SetLayerSet(ls)
            pad.SetSize(pcbnew.VECTOR2I(nm(pd["d"]), nm(pd["d"])))
            pad.SetNumber(str(pd["num"]))
            pad.SetPosition(VN(pd["xy"]))
            ni = net(pd.get("net"))
            if ni is not None:
                pad.SetNet(ni)
            pad.SetTeardropsEnabled(False)
            fp.Add(pad)
            n["pads"] += 1
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        board.Add(fp)
        n["footprints"] += 1
    for e in doc.get("tracks", []):
        if e["type"] == "arc" and arc_is_kicad_safe(e["start"], e["mid"], e["end"]):
            a = pcbnew.PCB_ARC(board)
            a.SetStart(VN(e["start"])); a.SetMid(VN(e["mid"])); a.SetEnd(VN(e["end"]))
            n["arcs"] += 1
        else:
            a = pcbnew.PCB_TRACK(board)
            a.SetStart(VN(e["start"])); a.SetEnd(VN(e["end"]))
            n["segments"] += 1
        a.SetWidth(nm(e["width_mm"]))
        a.SetLayer(pcbnew.F_Cu if e.get("layer") == "F.Cu" else pcbnew.B_Cu)
        ni = net(e.get("net"))
        if ni is not None:
            a.SetNet(ni)
        board.Add(a)
        items.append([e["id"], [nm(e["start"][0]), nm(e["start"][1])], [nm(e["end"][0]), nm(e["end"][1])]])
    for v in doc.get("vias", []):
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(VN(v["xy"]))
        via.SetWidth(nm(v["d"]))
        via.SetDrill(nm(v["drill"]))
        ni = net(v.get("net"))
        if ni is not None:
            via.SetNet(ni)
        board.Add(via)
        n["vias"] += 1
    for zd in doc.get("zones", []):
        if len(zd["outline"]) < 3:
            continue
        ni = net(zd.get("net"))
        if ni is None:
            continue
        zone(board, ni, zd["outline"], [h for h in zd.get("holes", []) if len(h) >= 3], priority=int(zd["priority"]),
             clearance=zd.get("clearance_mm", CLEAR), min_th=zd.get("min_th", 0.1), name=zd.get("id"))
        n["zones"] += 1
    rect = pcbnew.PCB_SHAPE(board)
    rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetStart(V(doc["edge"][:2])); rect.SetEnd(V(doc["edge"][2:]))
    rect.SetLayer(pcbnew.Edge_Cuts); rect.SetWidth(mm(0.1))
    board.Add(rect)
    touches = copper_touches(board, items)    # before Save(): it merges the nets of touching copper
    board.Save(str(out))                      # a new generated file, never a working board
    n["nets"] = len(nets)
    n["net_touches"] = touches
    return n, items


# ---------------------------------------------------------------- Task 13a: the whole board with library footprints
def lib_path(fpid, libs):
    """(library directory, footprint name) of "nick:name"; libs: {nick: directory} (doc "libs"), else KiCad's own."""
    nick, name = fpid.split(":", 1)
    d = libs.get(nick) or str(pathlib.Path(KICAD_FP_DIR) / f"{nick}.pretty")
    return d, name


KICAD_FP_DIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"
COURTYARD = ("F.CrtYd", "B.CrtYd", "F.Courtyard", "B.Courtyard")


def dump_libs(req, out):
    """{"libs": {nick: dir}, "fpids": [...]} -> {fpid: {"pads": [{"i", "num", "xy" (mm, footprint at 0, rot 0), "size",
    "drill", "shape", "attr" (pth|smd|npth|conn), "layers"}], "courtyard": [x0, y0, x1, y1] | None, "attr"}}."""
    res = {}
    for fpid in req["fpids"]:
        d, name = lib_path(fpid, req.get("libs", {}))
        fp = pcbnew.FootprintLoad(d, name)
        if fp is None:
            res[fpid] = None
            continue
        pads = []
        for i, p in enumerate(fp.Pads()):
            at = {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_NPTH: "npth",
                  pcbnew.PAD_ATTRIB_CONN: "conn"}.get(p.GetAttribute(), "?")
            pads.append({"i": i, "num": p.GetNumber(), "xy": [pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)],
                         "size": [pcbnew.ToMM(p.GetSize().x), pcbnew.ToMM(p.GetSize().y)],
                         "drill": pcbnew.ToMM(p.GetDrillSize().x), "shape": int(p.GetShape()), "attr": at,
                         "orient": p.GetOrientationDegrees(),
                         "layers": [pcbnew.LayerName(l) for l in p.GetLayerSet().Seq()]})
        cy = None
        for g in fp.GraphicalItems():
            if g.GetLayerName() in COURTYARD:
                bb = g.GetBoundingBox()
                q = [pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetTop()), pcbnew.ToMM(bb.GetRight()), pcbnew.ToMM(bb.GetBottom())]
                cy = q if cy is None else [min(cy[0], q[0]), min(cy[1], q[1]), max(cy[2], q[2]), max(cy[3], q[3])]
        res[fpid] = {"pads": pads, "courtyard": cy, "attr": int(fp.GetAttributes()), "dir": d, "name": name}
    pathlib.Path(out).write_text(json.dumps(res, indent=1))
    return res


def _lib_footprint(board, f, libs, n):
    """A library footprint of the doc (Task 13a): loaded from its library, placed (xy, rot, side), every pad set from
    the doc ("pads": by library index: drop, or xy / d / drill / shape / net / num)."""
    d, name = lib_path(f["lib"], libs)
    fp = pcbnew.FootprintLoad(d, name)
    if fp is None:
        raise RuntimeError(f"{f['ref']}: footprint {f['lib']} not found in {d}")
    fp.SetParent(board)
    if f.get("side", "F") == "B":
        fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
    fp.SetPosition(VN(f["xy"]))
    fp.SetOrientationDegrees(float(f.get("rot", 0.0)))
    pads = list(fp.Pads())
    spec = {int(q["i"]): q for q in f["pads"]}
    for i, pad in enumerate(pads):
        q = spec.get(i)
        if q is None:
            continue
        if q.get("drop"):
            fp.Remove(pad)
            n["pads_dropped"] += 1
            continue
        if q.get("npth"):                        # Task C4-w (R54 Q3-A): a library lug as a plain NPTH hole of its drill
            dr = nm(q["drill"])
            pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetDrillShape(pcbnew.PAD_DRILL_SHAPE_CIRCLE)
            pad.SetSize(pcbnew.VECTOR2I(dr, dr))
            pad.SetDrillSize(pcbnew.VECTOR2I(dr, dr))
            pad.SetLayerSet(pcbnew.PAD.UnplatedHoleMask())
            pad.SetNumber("")
            pad.SetTeardropsEnabled(False)
            n["pads_npth"] = n.get("pads_npth", 0) + 1
            continue
        if "xy" in q:
            pad.SetPosition(VN(q["xy"]))
        if q.get("shape") == "circle":
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        if "d" in q:
            pad.SetSize(pcbnew.VECTOR2I(nm(q["d"]), nm(q["d"])))
        if q.get("drill"):
            pad.SetDrillSize(pcbnew.VECTOR2I(nm(q["drill"]), nm(q["drill"])))
        ni = board_net(board, q.get("net"))
        if ni is not None:
            pad.SetNet(ni)
        pad.SetTeardropsEnabled(False)
        n["pads"] += 1
    return fp


TOUCH_CELL = 2_000_000                     # nm, the grid of the bounding-box prefilter


def copper_touches(board, items):
    """Copper of different nets that touches on one layer, found BEFORE board.Save().

    KiCad's Save() / LoadBoard() / kicad-cli drc build the connectivity and give every touching cluster one net
    (CN_CONNECTIVITY_ALGO propagation; only pads of two nets in one cluster count as a conflict), so DRC never reports
    these touches as shorts and the saved file carries the wrong net (16.11: 67 tracks of the 13a board, GNDPWR -> +15V
    41).  Pairs: track / via against track / via / pad of another net, same copper layer, the shapes colliding at
    clearance 0; pad against pad is left out (pads keep their nets, DRC reports those as shorts).
    items: build_*()'s [id, start nm, end nm] rows, to name the tracks.  Returns rows
    {"layer", "a": [kind, name, net], "b": [kind, name, net], "at": [x, y] mm}, sorted."""
    tid = {(s[0], s[1], e[0], e[1]): i for i, s, e in items}
    objs = []
    for t in board.GetTracks():
        if not t.GetNetname():
            continue
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            objs.append(("via", "via@%.4f,%.4f" % (p.x / 1e6, p.y / 1e6), t))
        else:
            s, e = t.GetStart(), t.GetEnd()
            objs.append(("track", tid.get((s.x, s.y, e.x, e.y), "track@%.4f,%.4f" % (s.x / 1e6, s.y / 1e6)), t))
    for fp in board.GetFootprints():
        for pd in fp.Pads():
            if pd.GetNetname():
                objs.append(("pad", "%s.%s" % (fp.GetReference(), pd.GetNumber()), pd))
    out = []
    for lay, lname in ((pcbnew.F_Cu, "F.Cu"), (pcbnew.B_Cu, "B.Cu")):
        grid = collections.defaultdict(list)
        rows = []
        for kind, name, it in objs:
            if not it.IsOnLayer(lay):
                continue
            bb = it.GetBoundingBox()
            i = len(rows)
            rows.append((kind, name, it.GetNetname(), it.GetEffectiveShape(lay), bb))
            for gx in range(bb.GetLeft() // TOUCH_CELL, bb.GetRight() // TOUCH_CELL + 1):
                for gy in range(bb.GetTop() // TOUCH_CELL, bb.GetBottom() // TOUCH_CELL + 1):
                    grid[(gx, gy)].append(i)
        seen = set()
        for cell in grid.values():
            for a_ in range(len(cell)):
                for b_ in range(a_ + 1, len(cell)):
                    i, j = cell[a_], cell[b_]
                    if (i, j) in seen:
                        continue
                    seen.add((i, j))
                    A, B = rows[i], rows[j]
                    if A[2] == B[2] or (A[0] == "pad" and B[0] == "pad") or not A[4].Intersects(B[4]):
                        continue
                    loc = pcbnew.VECTOR2I(0, 0)
                    if A[3].Collide(B[3], 0, None, loc):
                        a, b = sorted([[A[0], A[1], A[2]], [B[0], B[1], B[2]]])
                        out.append({"layer": lname, "a": a, "b": b, "at": [round(loc.x / 1e6, 4), round(loc.y / 1e6, 4)]})
    return sorted(out, key=lambda r: (r["layer"], r["a"], r["b"], r["at"]))


_NETS = {}


def board_net(board, name):
    if not name:
        return None
    key = (id(board), name)
    if key not in _NETS:
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        _NETS[key] = ni
    return _NETS[key]


_UUID_RE = re.compile(r'\(uuid "([0-9a-fA-F-]{36})"\)')


def stable_uuids(txt, doc, ns):
    """Task 13a: every (uuid ...) of the saved board -> uuid5(ns, "<variant>:<item id>[/k]"): tracks by their integer nm
    ends (doc id), vias by position, zones by name, footprints by reference (their pads and graphics by order inside),
    other top-level items by their text.  Same doc -> the same file."""
    import hashlib
    import uuid as _uuid
    nsu = _uuid.UUID(ns)
    var = doc.get("variant", "orig")
    ends = {}
    for t in doc.get("tracks", []):
        ends[((nm(t["start"][0]), nm(t["start"][1])), (nm(t["end"][0]), nm(t["end"][1])))] = t["id"]
    out, last, seen = [], 0, collections.Counter()
    for m in re.finditer(r"\n\t\((\w+)(?: \"[^\"\n]*\")?\n(.*?)\n\t\)(?=\n)", txt, re.S):
        kind, blk = m.group(1), m.group(2)
        if "(uuid " not in blk:
            continue
        key = None
        if kind in ("segment", "arc"):
            s = re.search(r"\(start ([-\d.]+) ([-\d.]+)\)", blk)
            e = re.search(r"\(end ([-\d.]+) ([-\d.]+)\)", blk)
            k = ((int(round(float(s.group(1)) * 1e6)), int(round(float(s.group(2)) * 1e6))),
                 (int(round(float(e.group(1)) * 1e6)), int(round(float(e.group(2)) * 1e6))))
            key = "track:" + ends.get(k, "%d,%d,%d,%d" % (*k[0], *k[1]))
        elif kind == "via":
            a = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", blk)
            key = "via:%d,%d" % (int(round(float(a.group(1)) * 1e6)), int(round(float(a.group(2)) * 1e6)))
        elif kind == "zone":
            nmz = re.search(r'\(name "([^"]*)"\)', blk)
            key = "zone:" + (nmz.group(1) if nmz else hashlib.sha1(_UUID_RE.sub("", blk).encode()).hexdigest())
        elif kind == "footprint":
            r = re.search(r'\(property "Reference" "([^"]*)"', blk)
            key = "fp:" + (r.group(1) if r else hashlib.sha1(_UUID_RE.sub("", blk).encode()).hexdigest())
        else:
            key = kind + ":" + hashlib.sha1(_UUID_RE.sub("", blk).encode()).hexdigest()
        seen[key] += 1
        if seen[key] > 1:
            key += "#%d" % seen[key]
        k_ = [0]

        def sub(mm, key=key):
            k_[0] += 1
            return '(uuid "%s")' % _uuid.uuid5(nsu, f"{var}:{key}/{k_[0]}")
        s0, e0 = m.span(2)
        out.append(txt[last:s0])
        out.append(_UUID_RE.sub(sub, blk))
        last = e0
    out.append(txt[last:])
    return "".join(out)


BUILD_CFG = pathlib.Path(__file__).resolve().parents[1] / "data" / "build.json"


def rule_area(board, name, pts, layer="B.Cu"):
    """Task 13b-2b: a named rule area (KiCad keep-out zone with every keep-out off, no net) -- only a place for the
    project's .kicad_dru rules "RB scan gap ..." (condition A.enclosedByArea('<name>') && B.enclosedByArea(...))."""
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(False)
    z.SetDoNotAllowVias(False)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowZoneFills(False)
    z.SetDoNotAllowFootprints(False)
    z.SetLayer(pcbnew.F_Cu if layer == "F.Cu" else pcbnew.B_Cu)
    z.SetZoneName(name)
    ol = z.Outline()
    ol.NewOutline()
    for x, y in pts:
        ol.Append(mm(x), mm(y))
    board.Add(z)
    return z


def rule_areas(board, cfg_path=BUILD_CFG):
    """Task 13b-2b: the rule areas of data/build.json "rule_areas" ([{"name", "rect": [x0, y0, x1, y1] | "outline":
    [[x, y], ...], "layer"}], Roland mm = board mm for orig) -> board.  Returns how many were added."""
    p = pathlib.Path(cfg_path)
    areas = json.loads(p.read_text()).get("rule_areas", []) if p.exists() else []
    for a in areas:
        if a.get("outline"):
            pts = a["outline"]
        else:
            x0, y0, x1, y1 = a["rect"]
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        rule_area(board, a["name"], pts, a.get("layer", "B.Cu"))
    return len(areas)


def build_board(doc, out):
    """Task 13a: the whole board document (sc.origboard.board_doc, Roland mm) -> a NEW board file.

    As build_doc, plus: library footprints ("lib": "nick:name", "libs": {nick: dir}) placed and their pads set from the
    doc; Edge.Cuts a polygon ("edge_poly"); stable UUIDs uuid5(doc "uuid_ns", "<variant>:<id>") written into the saved
    file.  No zone fill (kicad-cli --refill-zones / tools/fill_board.py fill it).  KiCad's own KIID generator is
    seeded, so the save order (KiCad sorts by KIID) is the same on every build."""
    pcbnew.KIID.SeedGenerator(13)
    board = pcbnew.NewBoard(str(out))
    libs = doc.get("libs", {})
    for name in doc.get("nets", []):
        board_net(board, name)
    n = collections.Counter()
    items = []
    for f in doc["footprints"]:
        if f.get("lib"):
            fp = _lib_footprint(board, f, libs, n)
            n["lib_footprints"] += 1
        else:
            fp = pcbnew.FOOTPRINT(board)
            fp.SetPosition(VN(f["xy"]))
            for pd in f["pads"]:
                pad = pcbnew.PAD(fp)
                pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
                if pd.get("drill"):
                    pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
                    pad.SetLayerSet(pcbnew.PAD.PTHMask())
                    pad.SetDrillSize(pcbnew.VECTOR2I(nm(pd["drill"]), nm(pd["drill"])))
                else:
                    pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
                    ls = pcbnew.LSET()
                    ls.AddLayer(pcbnew.B_Cu if pd.get("layer", "B.Cu") == "B.Cu" else pcbnew.F_Cu)
                    pad.SetLayerSet(ls)
                pad.SetSize(pcbnew.VECTOR2I(nm(pd["d"]), nm(pd["d"])))
                pad.SetNumber(str(pd["num"]))
                pad.SetPosition(VN(pd["xy"]))
                ni = board_net(board, pd.get("net"))
                if ni is not None:
                    pad.SetNet(ni)
                pad.SetTeardropsEnabled(False)
                fp.Add(pad)
                n["pads"] += 1
            n["plain_footprints"] += 1
        fp.SetReference(f["ref"])
        fp.SetValue(f.get("value") or f["ref"])
        for k, v in (f.get("fields") or {}).items():
            if k == "Datasheet" and v == "~":
                v = ""
            fp.SetField(k, v)
            fld = fp.GetField(k) if fp.HasField(k) else None
            if fld is not None:
                fld.SetVisible(False)
        if f.get("fpid"):
            lid = pcbnew.LIB_ID()
            lid.Parse(pcbnew.UTF8(f["fpid"]))
            fp.SetFPID(lid)
        if f.get("path"):
            fp.SetPath(pcbnew.KIID_PATH(f["path"]))
            fp.SetSheetname("/")
            fp.SetSheetfile(doc.get("sheetfile", ""))
        if f.get("board_only"):
            fp.SetBoardOnly(True)
            fp.SetExcludedFromBOM(True)
            fp.SetExcludedFromPosFiles(True)
            n["board_only"] += 1
        if not f.get("lib") or f.get("hide_ref"):
            fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        board.Add(fp)
        n["footprints"] += 1
    for e in doc.get("tracks", []):
        if e["type"] == "arc" and arc_is_kicad_safe(e["start"], e["mid"], e["end"]):
            a = pcbnew.PCB_ARC(board)
            a.SetStart(VN(e["start"])); a.SetMid(VN(e["mid"])); a.SetEnd(VN(e["end"]))
            n["arcs"] += 1
        else:
            a = pcbnew.PCB_TRACK(board)
            a.SetStart(VN(e["start"])); a.SetEnd(VN(e["end"]))
            n["segments"] += 1
            if e["type"] == "arc":
                n["arcs_as_segments"] += 1
        a.SetWidth(nm(e["width_mm"]))
        a.SetLayer(pcbnew.F_Cu if e.get("layer") == "F.Cu" else pcbnew.B_Cu)
        ni = board_net(board, e.get("net"))
        if ni is not None:
            a.SetNet(ni)
        board.Add(a)
        items.append([e["id"], [nm(e["start"][0]), nm(e["start"][1])], [nm(e["end"][0]), nm(e["end"][1])]])
    for v in doc.get("vias", []):
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(VN(v["xy"]))
        via.SetWidth(nm(v["d"]))
        via.SetDrill(nm(v["drill"]))
        ni = board_net(board, v.get("net"))
        if ni is not None:
            via.SetNet(ni)
        board.Add(via)
        n["vias"] += 1
    for zd in doc.get("zones", []):
        if len(zd["outline"]) < 3:
            continue
        ni = board_net(board, zd.get("net"))
        if ni is None:
            n["zones_without_net"] += 1
            continue
        zone(board, ni, zd["outline"], [h for h in zd.get("holes", []) if len(h) >= 3], priority=int(zd["priority"]),
             clearance=zd.get("clearance_mm", CLEAR), min_th=zd.get("min_th", 0.1), name=zd.get("id"),
             layer=zd.get("layer", "B.Cu"), drop_islands=bool(zd.get("drop_islands")))
        n["zones"] += 1
    if doc.get("variant", "orig") == "orig":           # Task 13b-2b: rule areas of data/build.json (no copper, no net)
        n["rule_areas"] = rule_areas(board)
    elif doc.get("rule_areas_cfg"):                    # Task C4-c2: control orig -- the profile's build.json "rule_areas"
        n["rule_areas"] = rule_areas(board, doc["rule_areas_cfg"])
    poly = doc["edge_poly"]
    for a_, b_ in zip(poly, poly[1:] + poly[:1]):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(VN(a_)); s.SetEnd(VN(b_))
        s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1))
        board.Add(s)
    touches = copper_touches(board, items)    # before Save(): it merges the nets of touching copper
    board.Save(str(out))                      # a new generated file, never a working board
    if doc.get("uuid_ns"):
        out.write_text(stable_uuids(out.read_text(), doc, doc["uuid_ns"]))
    n["nets"] = len(doc.get("nets", []))
    return {**n, "net_touches": touches}, items


def courtyards(board_path, out):
    """Task 13a: every footprint's courtyard polygons (front / back, mm) of a board -- KiCad's DRC stops at 199
    courtyard overlaps, the pairs are counted outside (sc.origboard.courtyard_overlaps).  Only reads the board."""
    b = pcbnew.LoadBoard(str(board_path))
    res = []
    for fp in b.GetFootprints():
        fp.BuildCourtyardCaches()
        row = {"ref": fp.GetReference(), "board_only": bool(fp.IsBoardOnly())}
        for side, layer in (("F", pcbnew.F_CrtYd), ("B", pcbnew.B_CrtYd)):
            ps = fp.GetCourtyard(layer)
            polys = []
            for i in range(ps.OutlineCount()):
                ol = ps.Outline(i)
                polys.append([[pcbnew.ToMM(ol.CPoint(j).x), pcbnew.ToMM(ol.CPoint(j).y)] for j in range(ol.PointCount())])
            row[side] = polys
        res.append(row)
    pathlib.Path(out).write_text(json.dumps(res))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--courtyards", nargs=2, metavar=("BOARD", "OUT"), help="Task 13a: courtyard polygons")
    ap.add_argument("--dump-libs", nargs=2, metavar=("REQ", "OUT"), help="Task 13a: library footprint facts")
    ap.add_argument("--board", help="Task 13a: a whole-board document (sc.origboard) -> new board (no fill)")
    ap.add_argument("--variant", choices=["orig", "euro"], default="orig")
    ap.add_argument("--board-doc", help="Task 12: a board document (sc.winboard) -> new board (no fill)")
    ap.add_argument("--geom")
    ap.add_argument("--tracks", help="window mode: tracks.json (Task 9c)")
    ap.add_argument("--copper", help="window mode: copper.json (Task 10, sc.board.region_copper)")
    ap.add_argument("--out")
    ap.add_argument("--window", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--no-fill", action="store_true")
    a = ap.parse_args(argv)
    if a.courtyards:
        courtyards(a.courtyards[0], a.courtyards[1])
        return
    if a.dump_libs:
        dump_libs(json.load(open(a.dump_libs[0])), a.dump_libs[1])
        return
    if a.variant != "orig":
        sys.exit("variant euro: removed (R11)")
    if not a.out:
        sys.exit("--out is required")
    if a.board:
        doc = json.load(open(a.board))
        if doc.get("frame") != "roland_mm":
            sys.exit(f"{a.board}: frame {doc.get('frame')!r}, expected 'roland_mm'")
        out = pathlib.Path(a.out)
        if not out.resolve().is_relative_to(pathlib.Path(__file__).resolve().parents[1] / "work"):
            sys.exit(f"{out}: outside synth/work; refusing to write")
        n, items = build_board(doc, out)
        (out.parent / (out.stem + ".build.json")).write_text(json.dumps(
            {"variant": a.variant, "mode": "board", **n, "items": items}))
        print(json.dumps(n))
        return
    if a.board_doc:
        doc = json.load(open(a.board_doc))
        if doc.get("frame") != "roland_mm":
            sys.exit(f"{a.board_doc}: frame {doc.get('frame')!r}, expected 'roland_mm'")
        out = pathlib.Path(a.out)
        if out.exists() and not out.resolve().is_relative_to(pathlib.Path(__file__).resolve().parents[1] / "work"):
            sys.exit(f"{out}: exists outside synth/work; refusing to overwrite")
        n, items = build_doc(doc, out)
        (out.parent / (out.stem + ".build.json")).write_text(json.dumps(
            {"variant": a.variant, "mode": "board-doc", "window_mm": doc["edge"], **n, "items": items}))
        print(json.dumps(n))
        return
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
