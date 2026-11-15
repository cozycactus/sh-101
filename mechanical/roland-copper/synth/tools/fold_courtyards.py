"""Task S-2b helper: courtyard boxes of every footprint used by the synth and control `orig` placements.

Runs in KiCad's Python (pcbnew); writes work/fold/courtyards.json, read by sc.fold (parts under the standoffs, parts
under the ribbon legs).  Box = F.CrtYd (or F.Fab / F.SilkS when a footprint has no courtyard) plus all pads, in the
footprint's own frame (unrotated, mm, y down, origin = KiCad footprint position).

  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 tools/fold_courtyards.py
"""
import json
import os

import pcbnew

SYN = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.abspath(os.path.join(SYN, "..", "..", ".."))
STD = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"
LIBS = {"sh-101": os.path.join(ROOT, "lib", "footprints", "sh-101.pretty"),
        "sh101-rb": os.path.join(SYN, "lib", "sh101-rb.pretty")}


def main():
    fpids = set()
    for f in ("data/placement.json", "data/control/placement.json"):
        for p in json.load(open(os.path.join(SYN, f)))["parts"]:
            fpids.add(p["fpid"])
    out = {}
    for fid in sorted(fpids):
        lib, name = fid.split(":", 1)
        path = LIBS.get(lib, os.path.join(STD, lib + ".pretty"))
        fp = pcbnew.FootprintLoad(path, name)
        if fp is None:
            out[fid] = None
            continue
        pts, src = [], "F.CrtYd"
        for it in fp.GraphicalItems():
            if it.GetLayer() == pcbnew.F_CrtYd:
                bb = it.GetBoundingBox()
                pts += [(bb.GetLeft(), bb.GetTop()), (bb.GetRight(), bb.GetBottom())]
        if not pts:
            src = "F.Fab/F.SilkS"
            for it in fp.GraphicalItems():
                if it.GetLayer() in (pcbnew.F_SilkS, pcbnew.F_Fab):
                    bb = it.GetBoundingBox()
                    pts += [(bb.GetLeft(), bb.GetTop()), (bb.GetRight(), bb.GetBottom())]
        for pad in fp.Pads():
            bb = pad.GetBoundingBox()
            pts += [(bb.GetLeft(), bb.GetTop()), (bb.GetRight(), bb.GetBottom())]
        xs = [p[0] / 1e6 for p in pts]
        ys = [p[1] / 1e6 for p in pts]
        out[fid] = {"bbox_local_mm": [min(xs), min(ys), max(xs), max(ys)], "source": src + " + pads",
                    "lib": os.path.relpath(path, ROOT) if path.startswith(ROOT) else path}
    os.makedirs(os.path.join(SYN, "work", "fold"), exist_ok=True)
    json.dump(out, open(os.path.join(SYN, "work", "fold", "courtyards.json"), "w"), indent=1)
    print(len(out), "footprints")


if __name__ == "__main__":
    main()
