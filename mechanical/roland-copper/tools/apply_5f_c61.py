"""KiCad Python: Task 5f, ruling C2 - C61 (bi-polar Panasonic ECE-A1HN100U, 6.3 x 11.2 mm) mounted lying on its side.

usage: apply_5f_c61.py <pcb> <sch> [report.json]      (edits <pcb> and <sch> IN PLACE: candidate copies only)

The C61 block is rebuilt IN PLACE from the library footprint sh-101:C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying
(tools/make_footprints.c_radial_lying: the pads of KiCad's C_Radial_D6.3mm_H7.0mm_P2.50mm, body and courtyard of
the lying can on +y, the KiCad 6.3 x 11 model laid down) on an empty scratch board: same place, rotation, uuid, path,
sheet, field properties, pad nets / pin types by pad number; never Board.Save() on the original.  The schematic
Footprint field changes at text level, and tools/bom_fields.py sets MPN / Description / Datasheet in both files.
Everything outside the C61 block / symbol stays byte-identical.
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
import bom_fields  # noqa: E402
from apply_footprints import copy_props, copy_units  # noqa: E402
from apply_sliders30 import head_field, old_pads  # noqa: E402
from splice import block_uuid, blocks_by_ref  # noqa: E402

LIB = "sh-101"
NAME = "C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying"
OLD_FPID = "Capacitor_THT:C_Radial_D6.3mm_H7.0mm_P2.50mm"
_AT = re.compile(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)")


def mm(v):
    return pcbnew.ToMM(v)


def main():
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    pcb, sch = map(pathlib.Path, sys.argv[1:3])
    work = (ROOT.parents[1] / "sh101-control").resolve()
    for f in (pcb, sch):
        if f.resolve().parent == work:
            raise SystemExit(f"refusing to edit the working project in place: {f}")
    lib = (pcb.resolve().parent / ".." / "lib" / "footprints" / f"{LIB}.pretty").resolve()
    text = pcb.read_text()
    ob = blocks_by_ref(text, {"C61"})["C61"]
    if not ob.startswith(f'\n\t(footprint "{OLD_FPID}"'):
        raise SystemExit("C61: not the standing C_Radial_D6.3mm_H7.0mm_P2.50mm block (run on a fresh candidate copy)")
    fp = pcbnew.FootprintLoad(str(lib), NAME)
    if fp is None:
        raise SystemExit(f"cannot load {lib}/{NAME}")
    m = _AT.search(ob)
    x, y, rot = float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)
    op = old_pads(ob)
    nb = pcbnew.BOARD()
    nets = {}
    for net, _, _ in op.values():
        if net and net not in nets:
            nets[net] = pcbnew.NETINFO_ITEM(nb, net)
            nb.Add(nets[net])
    fp.SetFPIDAsString(f"{LIB}:{NAME}")
    fp.SetReference("C61")
    fp.SetValue(re.search(r'\n\t\t\(property "Value" "([^"]*)"', ob).group(1))
    fp.SetPath(pcbnew.KIID_PATH(head_field(ob, "path")))
    fp.SetSheetname(head_field(ob, "sheetname"))
    fp.SetSheetfile(head_field(ob, "sheetfile"))
    fp.SetLocked("\n\t\t(locked yes)" in ob)
    fp.SetOrientationDegrees(rot)
    fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
    for p in fp.Pads():
        num = p.GetNumber()
        if num not in op:
            raise SystemExit(f"C61: old footprint has no pad {num!r}")
        net, func, ptype = op[num]
        if net:
            p.SetNet(nets[net])
        p.SetPinFunction(func)
        p.SetPinType(ptype)
    nb.Add(fp)
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix="apply_5f_c61_"))
    scratch = tmpd / "scratch.kicad_pcb"
    nb.Save(str(scratch))
    nbk = blocks_by_ref(scratch.read_text(), {"C61"})["C61"]
    shutil.rmtree(tmpd, ignore_errors=True)
    nbk = nbk.replace(f'(uuid "{block_uuid(nbk)}")', f'(uuid "{block_uuid(ob)}")', 1)
    nbk = copy_props(ob, nbk, rot)
    nbk = copy_units(ob, nbk, ())
    if text.count(ob) != 1:
        raise SystemExit("C61: old block not unique")
    text = text.replace(ob, nbk)
    s_text = sch.read_text()
    spans = bom_fields.sym_block_spans(s_text)
    i, j = spans["C61"]
    blk = s_text[i:j]
    new, k = re.subn(r'(\n\t\t\(property "Footprint" )"[^"]*"', r'\1"' + f"{LIB}:{NAME}" + '"', blk, 1)
    if k != 1 or new == blk:
        raise SystemExit("C61: Footprint field not changed")
    s_text = s_text[:i] + new + s_text[j:]
    s_text, text, log = bom_fields.apply(s_text, text)
    log = [ln for ln in log if not ln.endswith(": ")]
    if any(ln.split()[1].rstrip(":") != "C61" for ln in log):
        raise SystemExit(f"bom_fields changed parts other than C61: {log}")
    pcb.write_text(text)
    sch.write_text(s_text)
    board = pcbnew.LoadBoard(str(pcb))                     # read only: measure what was written
    f61 = board.FindFootprintByReference("C61")
    pads = {p.GetNumber(): (round(mm(p.GetPosition().x), 4), round(mm(p.GetPosition().y), 4), p.GetNetname())
            for p in f61.Pads()}
    bb = f61.GetCourtyard(pcbnew.F_CrtYd).BBox()
    rep = {"pos": [x, y, rot], "pads": pads, "fields": log + [f"sch C61: Footprint -> {LIB}:{NAME}"],
           "courtyard_bbox": [mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())]}
    if len(sys.argv) == 4:
        pathlib.Path(sys.argv[3]).write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
