"""KiCad Python (Task 5b): Q38, Q40, Q41 -> sh-101:TO-92_Inline_Wide on the original holes.

usage: apply_q_wide.py <pcb> <sch> [report.json]     (edits IN PLACE; run on candidate copies only)
PCB: the wide footprint replaces the footprint block of each ref (new footprint built on a scratch
board, spliced into the original text, old uuid / path / fields / units kept, nets by pad number).
Rotation is kept (the pad order E-C-B along the line stays as today); the fit is best_fit of the
wide footprint's local pad coordinates onto holes-curated.json parts[Qn].
SCH (text level): the Footprint property of the three symbols.
"""
import json
import math
import pathlib
import re
import shutil
import sys
import tempfile

import pcbnew

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
from splice import block_uuid, blocks_by_ref, insert_after_last, remove_blocks  # noqa: E402
from apply_footprints import copy_props, copy_units, sym_blocks  # noqa: E402
from rc.deviation import best_fit  # noqa: E402

REFS = ("Q38", "Q40", "Q41")
NAME = "TO-92_Inline_Wide"
LIB = "sh-101"


def mm(v):
    return pcbnew.ToMM(v)


def main():
    pcb, sch = map(pathlib.Path, sys.argv[1:3])
    rep_path = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else None
    if pcb.resolve().parent.name == "sh101-control" and "candidate" not in str(pcb.resolve()):
        raise SystemExit("refusing to edit the working project in place")
    cur = json.loads((ROOT / "holes-curated.json").read_text())
    lib = str((ROOT.parents[1] / "lib" / "footprints" / f"{LIB}.pretty").resolve())
    text = pcb.read_text()
    old_blocks = blocks_by_ref(text, set(REFS))
    board = pcbnew.LoadBoard(str(pcb))
    olds, loaded, placed = {}, {}, {}
    for ref in REFS:
        o = board.FindFootprintByReference(ref)
        if o.GetFPIDAsString() == f"{LIB}:{NAME}":
            raise SystemExit(f"{ref}: already wide")
        pads = {}
        for p in o.Pads():
            pads.setdefault(p.GetNumber(), (p.GetNetname(), p.GetPinFunction(), p.GetPinType()))
        olds[ref] = dict(value=o.GetValue(), path=o.GetPath().AsString(), sheetname=o.GetSheetname(),
                         sheetfile=o.GetSheetfile(), locked=o.IsLocked(), pads=pads,
                         rot=o.GetOrientationDegrees() % 360,
                         pad_pos={p.GetNumber(): (mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in o.Pads()})
        new = pcbnew.FootprintLoad(lib, NAME)
        if new is None:
            raise SystemExit("cannot load wide footprint")
        loaded[ref] = new
        lp = [(p.GetNumber(), mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in new.Pads()]
        tg = [tuple(t) for t in cur["parts"][ref]]
        rot = (-olds[ref]["rot"]) % 360          # best_fit rot is the inverse of kicad_rot
        fit = best_fit([(x, y) for _, x, y in lp], tg, rotations=(rot,))
        # pad order must follow the old footprint's: pad 1 on the same end as before
        placed[ref] = dict(kicad_rot=fit.kicad_rot, dx=fit.dx, dy=fit.dy, max_dev=fit.max_dev,
                           pairs=[[lp[i][0], j] for i, j in fit.pairs], local_pads=lp, old_rot=olds[ref]["rot"],
                           old_pad_pos=olds[ref]["pad_pos"], targets=tg)
    nb = pcbnew.BOARD()
    nets = {}
    for ref in REFS:
        for num, (net, _, _) in olds[ref]["pads"].items():
            if net and net not in nets:
                nets[net] = pcbnew.NETINFO_ITEM(nb, net)
                nb.Add(nets[net])
    for ref in REFS:
        new, od, pl = loaded[ref], olds[ref], placed[ref]
        new.SetFPIDAsString(f"{LIB}:{NAME}")
        new.SetReference(ref)
        new.SetValue(od["value"])
        new.SetPath(pcbnew.KIID_PATH(od["path"]))
        new.SetSheetname(od["sheetname"])
        new.SetSheetfile(od["sheetfile"])
        new.SetLocked(od["locked"])
        new.SetOrientationDegrees(pl["kicad_rot"])
        new.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(pl["dx"]), pcbnew.FromMM(pl["dy"])))
        for p in new.Pads():
            net, func, ptype = od["pads"][p.GetNumber()]
            if net:
                p.SetNet(nets[net])
            p.SetPinFunction(func)
            p.SetPinType(ptype)
        nb.Add(new)
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix="qwide_"))
    scratch = tmpd / "s.kicad_pcb"
    nb.Save(str(scratch))
    new_blocks = blocks_by_ref(scratch.read_text(), set(REFS))
    out = []
    for ref in REFS:
        n, o = new_blocks[ref], old_blocks[ref]
        n = n.replace(f'(uuid "{block_uuid(n)}")', f'(uuid "{block_uuid(o)}")', 1)
        n = copy_props(o, n, placed[ref]["kicad_rot"])
        n = copy_units(o, n, ())
        out.append(n)
    t2 = remove_blocks(text, {block_uuid(b) for b in old_blocks.values()})
    t2 = insert_after_last(t2, "footprint", out)
    pcb.write_text(t2)
    shutil.rmtree(tmpd, ignore_errors=True)
    # measure
    b2 = pcbnew.LoadBoard(str(pcb))
    report = {}
    for ref in REFS:
        fp = b2.FindFootprintByReference(ref)
        pl = placed[ref]
        bypad = {p.GetNumber(): p for p in fp.Pads()}
        d = [math.hypot(mm(bypad[n].GetPosition().x) - pl["targets"][j][0],
                        mm(bypad[n].GetPosition().y) - pl["targets"][j][1]) for n, j in pl["pairs"]]
        report[ref] = dict(fit=dict(kicad_rot=pl["kicad_rot"], dx=pl["dx"], dy=pl["dy"], max_dev=pl["max_dev"]),
                           measured_max=max(d), pairs=pl["pairs"], old_rot=pl["old_rot"],
                           old_pads=pl["old_pad_pos"],
                           new_pads={n: [mm(p.GetPosition().x), mm(p.GetPosition().y)] for n, p in bypad.items()},
                           nets={n: p.GetNetname() for n, p in bypad.items()})
        print(ref, "rot", pl["kicad_rot"], "pos", round(pl["dx"], 3), round(pl["dy"], 3), "fit", round(pl["max_dev"], 3),
              "measured", round(max(d), 3), "pairs", pl["pairs"])
    # schematic
    s = sch.read_text()
    for i, j, r in sorted(sym_blocks(s), reverse=True):
        if r in REFS:
            blk = s[i:j]
            nb2 = re.sub(r'(\n\t\t\(property "Footprint" )"[^"]*"', r'\1"' + f"{LIB}:{NAME}" + '"', blk, 1)
            if nb2 == blk:
                raise SystemExit(f"{r}: nothing changed")
            s = s[:i] + nb2 + s[j:]
    sch.write_text(s)
    if rep_path:
        rep_path.write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
