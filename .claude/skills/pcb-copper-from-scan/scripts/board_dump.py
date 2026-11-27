"""Dump a KiCad board to JSON, read-only: pads, tracks, vias and the copper island of every pad.

Run it with KiCad's own Python (pcbnew), never with Board.Save():
  macOS:  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 board_dump.py BOARD.kicad_pcb OUT.json
  Linux:  python3 board_dump.py BOARD.kicad_pcb OUT.json        (system python with pcbnew)

The board must be filled (zones) for the islands to be meaningful: islands come from pcbnew connectivity, the same
data the DRC "unconnected" count uses.  Two pads of one net on two islands = an open link in the copper; one island
whose pads carry two nets = a short.  The same dump format is used for the reference board and for the rebuilt one,
so ref_compare.py and spice_two_sources.py can read either.
"""
import collections
import json
import sys

import pcbnew

if len(sys.argv) != 3:
    sys.exit(__doc__)
b = pcbnew.LoadBoard(sys.argv[1])
mm = pcbnew.ToMM
conn = b.GetConnectivity()
out = {"board": sys.argv[1], "pads": [], "tracks": [], "vias": [], "islands": []}


def pad_key(fp, p):
    pos = p.GetPosition()
    return (fp.GetReference(), p.GetNumber(), round(mm(pos.x), 3), round(mm(pos.y), 3))


island_of, islands = {}, []
for fp in b.GetFootprints():
    for p in fp.Pads():
        k = pad_key(fp, p)
        if k in island_of:
            continue
        members = {k}
        for it in conn.GetConnectedItems(p, 0):
            if it.GetClass() == "PAD":
                q = it.Cast() if hasattr(it, "Cast") else it
                members.add(pad_key(q.GetParentFootprint(), q))
        idx = len(islands)
        for m in members:
            island_of[m] = idx
        islands.append(sorted(members))
nets_of = collections.defaultdict(set)
for fp in b.GetFootprints():
    for p in fp.Pads():
        pos, sz, k = p.GetPosition(), p.GetSize(), pad_key(fp, p)
        nets_of[island_of[k]].add(p.GetNetname())
        out["pads"].append({
            "ref": fp.GetReference(), "num": p.GetNumber(), "net": p.GetNetname(), "x": mm(pos.x), "y": mm(pos.y),
            "w": mm(sz.x), "h": mm(sz.y), "drill": mm(p.GetDrillSize().x), "val": fp.GetValue(),
            "front": bool(p.IsOnLayer(pcbnew.F_Cu)), "back": bool(p.IsOnLayer(pcbnew.B_Cu)), "island": island_of[k]})
for t in b.GetTracks():
    cls = t.GetClass()
    if cls == "PCB_VIA":
        pos = t.GetPosition()
        out["vias"].append({"net": t.GetNetname(), "x": mm(pos.x), "y": mm(pos.y)})
        continue
    s, e = t.GetStart(), t.GetEnd()
    d = {"net": t.GetNetname(), "layer": b.GetLayerName(t.GetLayer()), "w": mm(t.GetWidth()),
         "x1": mm(s.x), "y1": mm(s.y), "x2": mm(e.x), "y2": mm(e.y)}
    if cls == "PCB_ARC":
        m = t.GetMid()
        d["xm"], d["ym"] = mm(m.x), mm(m.y)
    out["tracks"].append(d)
out["islands"] = [{"id": i, "pads": ["%s.%s" % (m[0], m[1]) for m in ms], "nets": sorted(nets_of[i])} for i, ms in enumerate(islands)]
out["unconnected"] = conn.GetUnconnectedCount(False)
json.dump(out, open(sys.argv[2], "w"))
print("%d pads, %d tracks, %d vias, %d islands, unconnected %d" % (
    len(out["pads"]), len(out["tracks"]), len(out["vias"]), len(islands), out["unconnected"]))
