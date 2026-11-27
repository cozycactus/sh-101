"""What loses its connection if this conductor is taken away?  The board file you name is never written: the edit is made on a temporary copy.

Before you give a jumper, a strip or a bridge another net (or shorten it, or remove it), drop it here and read which
pads fall off their island.  Those pads were connected *through* it and need another source, which must be named and
shown on the scan.  Use the board's own connectivity for this question: a hand-made union of outlines misses vias and
zone fills (in a test run it declared "nothing splits" for a jumper that was the only ground link of nine pads).

Run with KiCad's Python (pcbnew):
  what_if.py BOARD.kicad_pcb --drop X1 Y1 X2 Y2 [--layer F.Cu] [--drop ...] [--drop-via X Y] [--tol 0.05]

  --drop X1 Y1 X2 Y2   remove every track or arc on --layer whose two ends are these points (either order), mm
  --drop-via X Y       remove the via at this point
  --layer NAME         layer for the --drop options that follow (default F.Cu, the usual jumper layer)

Prints, for every island that splits, the groups of pads it falls into.  Exit code 1 if anything splits.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pcbnew


def islands_here(path):
    """pad -> island index of one board; run in a process of its own (see islands())"""
    board = pcbnew.LoadBoard(path)
    conn = board.GetConnectivity()
    key = lambda fp, p: "%s.%s@%d,%d" % (fp.GetReference(), p.GetNumber(), p.GetPosition().x, p.GetPosition().y)
    seen, n = {}, 0
    for fp in board.GetFootprints():
        for p in fp.Pads():
            k = key(fp, p)
            if k in seen:
                continue
            members = {k}
            for it in conn.GetConnectedItems(p, 0):
                if it.GetClass() == "PAD":
                    q = it.Cast() if hasattr(it, "Cast") else it
                    members.add(key(q.GetParentFootprint(), q))
            for m in members:
                seen[m] = n
            n += 1
    return seen


def islands(path):
    """Each board is read in a fresh interpreter: after Remove() this pcbnew build hands back untyped objects
    from LoadBoard and GetConnectivity in the same process."""
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--islands", path], capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if l.startswith("{")]
    if not line:
        sys.exit("could not read the islands of %s:\n%s" % (path, (r.stdout + r.stderr)[-800:]))
    of = json.loads(line[-1])
    groups = {}
    for k, i in of.items():
        groups.setdefault(i, set()).add(k)
    return of, list(groups.values())


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "--islands":
        print(json.dumps(islands_here(a[1])))
        return
    if len(a) < 2:
        sys.exit(__doc__)
    src = a[0]
    mm, layer, tol, drops, vias = pcbnew.ToMM, "F.Cu", 0.05, [], []
    i = 1
    while i < len(a):
        if a[i] == "--layer":
            layer = a[i + 1]; i += 2
        elif a[i] == "--tol":
            tol = float(a[i + 1]); i += 2
        elif a[i] == "--drop":
            drops.append((layer,) + tuple(float(v) for v in a[i + 1:i + 5])); i += 5
        elif a[i] == "--drop-via":
            vias.append(tuple(float(v) for v in a[i + 1:i + 3])); i += 3
        else:
            sys.exit("unknown argument %s\n%s" % (a[i], __doc__))
    before_of, before = islands(src)
    board = pcbnew.LoadBoard(src)
    near = lambda p, x, y: abs(mm(p.x) - x) <= tol and abs(mm(p.y) - y) <= tol
    gone = []
    for t in list(board.GetTracks()):
        if t.GetClass() == "PCB_VIA":
            if any(near(t.GetPosition(), x, y) for x, y in vias):
                gone.append("via %s at (%.2f, %.2f)" % (t.GetNetname(), mm(t.GetPosition().x), mm(t.GetPosition().y)))
                board.Remove(t)
            continue
        for lay, x1, y1, x2, y2 in drops:
            if board.GetLayerName(t.GetLayer()) != lay:
                continue
            s, e = t.GetStart(), t.GetEnd()
            if (near(s, x1, y1) and near(e, x2, y2)) or (near(s, x2, y2) and near(e, x1, y1)):
                gone.append("%s %s on %s (%.2f, %.2f) - (%.2f, %.2f)" % (t.GetClass(), t.GetNetname(), lay, mm(s.x), mm(s.y), mm(e.x), mm(e.y)))
                board.Remove(t)
                break
    if not gone:
        sys.exit("nothing matched the --drop / --drop-via arguments (check the layer and the coordinates, tolerance %.2f mm)" % tol)
    print("dropped on a temporary copy (%s is not written):" % os.path.basename(src))
    for g in gone:
        print("  " + g)
    tmp = tempfile.mkdtemp(prefix="what_if_")
    try:
        copy = os.path.join(tmp, "copy.kicad_pcb")
        pcbnew.SaveBoard(copy, board)          # the temporary copy only; zone fills stay as stored
        after_of, after = islands(copy)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    split = 0
    for members in before:
        groups = {}
        for m in members:
            groups.setdefault(after_of[m], []).append(m.split("@")[0])
        if len(groups) > 1:
            split += 1
            parts = sorted(groups.values(), key=len, reverse=True)
            print("island splits into %d pieces:" % len(parts))
            for g in parts:
                g = sorted(g)
                print("  %d pads: %s%s" % (len(g), ", ".join(g[:14]), " ..." if len(g) > 14 else ""))
    if not split:
        print("no island splits: nothing else was connected through it")
    sys.exit(1 if split else 0)


if __name__ == "__main__":
    main()
