"""KiCad Python (Task 5c): rotate C63 by 180 deg about the middle of its two holes.

usage: apply_c63_rotation.py <pcb> [report.json]     (edits IN PLACE; candidate copies only)
Pad 1 (+5V) goes to the lower hole, pad 2 (GNDPWR) to the upper hole; nets are untouched.
The footprint is rotated in pcbnew on a scratch copy, saved there, and only the C63 footprint
block is edited in the original text: only its (at ...) lines (footprint, field texts, pads) change.
"""
import json
import pathlib
import re
import shutil
import sys
import tempfile

import pcbnew

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from splice import block_end, blocks_by_ref  # noqa: E402

REF = "C63"


def pads(fp):
    return {p.GetNumber(): (round(pcbnew.ToMM(p.GetPosition().x), 4), round(pcbnew.ToMM(p.GetPosition().y), 4),
                            p.GetNetname()) for p in fp.Pads()}


def minimal_block(old, new):
    """pcbnew re-orders the silk lines of the block; keep the old block and take over only the "(at ...)"
    lines (footprint, field texts, pads) that pcbnew changed.  Both blocks hold them in the same order."""
    at = re.compile(r"^(\t+)\(at [^)]*\)\s*$")
    ol, nl = old.split("\n"), new.split("\n")
    oi = [i for i, l in enumerate(ol) if at.match(l)]
    ni = [i for i, l in enumerate(nl) if at.match(l)]
    if len(oi) != len(ni):
        raise SystemExit("(at) line count differs between old and new block")
    for i, j in zip(oi, ni):
        ol[i] = nl[j]
    return "\n".join(ol)


def main():
    pcb = pathlib.Path(sys.argv[1]).resolve()
    rep = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else None
    if pcb.parent.name == "sh101-control" and "candidate" not in str(pcb):
        raise SystemExit("refusing to edit the working project in place")
    text = pcb.read_text()
    old = blocks_by_ref(text, {REF})[REF]
    with tempfile.TemporaryDirectory() as td:
        scratch = pathlib.Path(td) / pcb.name
        shutil.copy(pcb, scratch)
        board = pcbnew.LoadBoard(str(scratch))
        fp = board.FindFootprintByReference(REF)
        before = dict(at=(pcbnew.ToMM(fp.GetPosition().x), pcbnew.ToMM(fp.GetPosition().y),
                          fp.GetOrientationDegrees()), pads=pads(fp))
        fp.Rotate(fp.GetPosition(), pcbnew.EDA_ANGLE(180, pcbnew.DEGREES_T))
        # Rotation about the footprint origin; now put pad 1 on the old pad 2 hole and vice versa.
        p1 = fp.FindPadByNumber("1").GetPosition()
        want = pcbnew.VECTOR2I(pcbnew.FromMM(before["pads"]["2"][0]), pcbnew.FromMM(before["pads"]["2"][1]))
        fp.Move(pcbnew.VECTOR2I(want.x - p1.x, want.y - p1.y))
        after = dict(at=(pcbnew.ToMM(fp.GetPosition().x), pcbnew.ToMM(fp.GetPosition().y),
                         fp.GetOrientationDegrees()), pads=pads(fp))
        board.Save(str(scratch))
        new = blocks_by_ref(scratch.read_text(), {REF})[REF]
    if text.count(old) != 1:
        raise SystemExit("old block not unique")
    new = minimal_block(old, new)
    pcb.write_text(text.replace(old, new))
    r = dict(before=before, after=after)
    print(json.dumps(r))
    if rep:
        rep.write_text(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
