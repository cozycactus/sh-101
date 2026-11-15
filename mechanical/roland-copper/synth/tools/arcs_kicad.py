"""KiCad Python: tracks (Roland mm, Task 9c pieces) -> a NEW KiCad board in synth/work/ -> read back in integer nm.

Usage (KiCad's python3):
  arcs_kicad.py --tracks in.json --out work/<name>.kicad_pcb --readback out.json

in.json   {"frame": "roland_mm", "tracks": [{"id", "width_mm", "pieces": [{"id", "type": "arc"|"seg", "start", "mid",
          "end"}]}]}  (sc.fit.kicad_payload makes it from tracks.json).
out.json  {"frame": "kicad_nm", "board", "items": [{"id", "type", "start", "mid", "end"} in nm, in the order of in.json,
          "kicad_type": "PCB_ARC"|"PCB_TRACK"}], "missing": [ids not found after reading back]}

The board is written with pcbnew (one B.Cu PCB_ARC / PCB_TRACK per piece, the piece id stored as a net name is not
needed: items are matched back by their integer end points), saved, then LOADED AGAIN from the file, so the numbers are
what KiCad keeps in the file.  Only ever writes a new file under synth/work/ (never a working board).
"""
import argparse
import json
import pathlib
import sys

import pcbnew

WORK = pathlib.Path(__file__).resolve().parents[1] / "work"


def nm(v):
    return int(pcbnew.FromMM(float(v)))


def V(xy):
    return pcbnew.VECTOR2I(nm(xy[0]), nm(xy[1]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracks", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--readback", required=True)
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out).resolve()
    if not str(out).startswith(str(WORK.resolve())):
        sys.exit(f"{out}: only files under {WORK} are written")
    doc = json.load(open(a.tracks))
    if doc.get("frame") != "roland_mm":
        sys.exit("frame must be roland_mm")
    board = pcbnew.NewBoard(str(out))
    want = []
    for t in doc["tracks"]:
        for p in t["pieces"]:
            if p["type"] == "arc":
                it = pcbnew.PCB_ARC(board)
                it.SetStart(V(p["start"]))
                it.SetMid(V(p["mid"]))
                it.SetEnd(V(p["end"]))
            else:
                it = pcbnew.PCB_TRACK(board)
                it.SetStart(V(p["start"]))
                it.SetEnd(V(p["end"]))
            it.SetWidth(nm(t["width_mm"] if p.get("width_mm") is None else p["width_mm"]))
            it.SetLayer(pcbnew.B_Cu)
            board.Add(it)
            want.append((p["id"], p["type"], (nm(p["start"][0]), nm(p["start"][1])),
                         (nm(p["end"][0]), nm(p["end"][1]))))
    board.Save(str(out))                       # a new generated file under work/
    b2 = pcbnew.LoadBoard(str(out))
    got = {}
    for it in b2.GetTracks():
        s, e = it.GetStart(), it.GetEnd()
        rec = {"start": [s.x, s.y], "end": [e.x, e.y], "kicad_type": it.GetClass()}
        if isinstance(it, pcbnew.PCB_ARC) or it.GetClass() == "PCB_ARC":
            arc = pcbnew.Cast_to_PCB_ARC(it) if hasattr(pcbnew, "Cast_to_PCB_ARC") else it
            m = arc.GetMid()
            rec["mid"] = [m.x, m.y]
            rec["type"] = "arc"
        else:
            rec["mid"] = [(s.x + e.x) / 2, (s.y + e.y) / 2]
            rec["type"] = "seg"
        got.setdefault((tuple(rec["start"]), tuple(rec["end"])), []).append(rec)
    items, missing = [], []
    for pid, typ, s, e in want:
        lst = got.get((s, e))
        if not lst:
            missing.append(pid)
            continue
        rec = lst.pop(0)
        rec["id"] = pid
        rec["type_written"] = typ
        items.append(rec)
    json.dump({"frame": "kicad_nm", "board": str(out), "items": items, "missing": missing,
               "n_written": len(want)}, open(a.readback, "w"))
    print(json.dumps({"written": len(want), "read": len(items), "missing": len(missing)}))


if __name__ == "__main__":
    main()
