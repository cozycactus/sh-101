"""KiCad Python: copper islands of a built, filled board (Task 14a / C-5: connectivity read back from the KiCad file).

Usage (KiCad's python3, under tools/klock.sh):
  board_islands.py --board BOARD.kicad_pcb --out islands.json

Only READS the board (LoadBoard, never Save).  For every pad the cluster of physically connected copper (pcbnew
connectivity, the same data the DRC 'unconnected' uses).  Output:
  {"board": path, "unconnected": N,
   "islands": [{"id", "net", "nets": [every net name seen on the island; more than one = a short],
                "pads": [[ref, pad number, x_mm, y_mm], ...], "tracks": n, "zones": n}]}
The same document as work/task-13b/ctrl/islands_dump.py wrote (13b), which the acceptance table and the pair graph read.
"""
import argparse
import collections
import json

import pcbnew


def islands(board_path):
    b = pcbnew.LoadBoard(str(board_path))
    conn = b.GetConnectivity()
    mm = pcbnew.ToMM
    pads = [(fp.GetReference(), p) for fp in b.GetFootprints() for p in fp.Pads()]

    def key(ref, p):
        return (ref, p.GetNumber(), round(mm(p.GetPosition().x), 3), round(mm(p.GetPosition().y), 3))

    seen, out = {}, []
    for ref, p in pads:
        k = key(ref, p)
        if k in seen:
            continue
        members, ntr, nz = [k], 0, 0
        for it in conn.GetConnectedItems(p, 0):
            cls = it.GetClass()
            if cls == "PAD":
                q = it.Cast() if hasattr(it, "Cast") else it
                members.append(key(q.GetParentFootprint().GetReference(), q))
            elif cls in ("PCB_TRACK", "PCB_ARC", "PCB_VIA"):
                ntr += 1
            elif cls == "ZONE":
                nz += 1
        members = sorted(set(members))
        for m in members:
            seen[m] = len(out)
        out.append({"id": len(out), "net": p.GetNetname(), "pads": [list(m) for m in members], "tracks": ntr, "zones": nz})
    nets_of = collections.defaultdict(set)
    for ref, p in pads:
        nets_of[seen[key(ref, p)]].add(p.GetNetname())
    for isl in out:
        isl["nets"] = sorted(nets_of[isl["id"]])
    return {"board": str(board_path), "unconnected": conn.GetUnconnectedCount(False), "islands": out}, len(pads)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    doc, n = islands(a.board)
    with open(a.out, "w") as f:
        json.dump(doc, f)
    print(json.dumps({"pads": n, "islands": len(doc["islands"]), "unconnected": doc["unconnected"]}))


if __name__ == "__main__":
    main()
