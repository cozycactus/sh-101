"""KiCad Python: Task 5g - S2 / S3 E-Switch KC34 -> Grayhill 56DP30-01-2-AJN (panel face 12 mm, user decision).

usage: apply_5g.py <pcb> <sch> [report.json] [--rot DEG] [--plan]
       (edits <pcb> and <sch> IN PLACE: candidate copies only; --plan only prints the rotation search)

PCB: each S2 / S3 block is rebuilt IN PLACE from lib footprint sh-101:SW_Rotary_Grayhill_56DP30_DP6T_SR1712F-pinmap
(tools/make_footprints.grayhill56: shaft-end = top view, pad numbers = symbol pins, position 1 fully CCW) on an
empty scratch board: shaft centre where the KC34 had it (the original ring centre, Task 5), same uuid, path, sheet,
units, field properties, pad nets / pin functions / pin types by pad number; never Board.Save() on the original.
Rotation: the rule of tools/apply_s23.py (R53 / R55) - searched over 0..360 deg in 0.5 deg steps, score = the
largest distance from a function pin to its ORIGINAL hole (apply_footprints.ORIG_HOLE_S23), ties by the sum.  No
mirror is possible (the footprint is the top view of a top-side part), so the knob direction is kept at any rotation.
Schematic: the S2 / S3 Footprint field at text level; tools/bom_fields.py sets MPN / Description / Datasheet in both
files.  Everything outside the two blocks / symbols stays byte-identical.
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
import bom_fields  # noqa: E402
from apply_footprints import ORIG_HOLE_S23, copy_props, copy_units  # noqa: E402
from apply_s23 import best_rotation, local_pads, score  # noqa: E402
from apply_sliders30 import head_field, old_pads  # noqa: E402
from splice import block_uuid, blocks_by_ref  # noqa: E402

LIB = "sh-101"
NAME = "SW_Rotary_Grayhill_56DP30_DP6T_SR1712F-pinmap"
OLD = "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap"
REFS = ("S2", "S3")
CURATED = ROOT / "holes-curated.json"
_AT = re.compile(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)")


def mm(v):
    return pcbnew.ToMM(v)


def main():
    args = sys.argv[1:]
    rot = None
    if "--rot" in args:
        k = args.index("--rot")
        rot = float(args[k + 1])
        del args[k:k + 2]
    plan_only = "--plan" in args
    args = [a for a in args if a != "--plan"]
    if len(args) not in (2, 3):
        raise SystemExit(__doc__)
    pcb, sch = pathlib.Path(args[0]), pathlib.Path(args[1])
    rep_path = pathlib.Path(args[2]) if len(args) == 3 else None
    work = (ROOT.parents[1] / "sh101-control").resolve()
    for f in (pcb, sch):
        if f.resolve().parent == work and not plan_only:
            raise SystemExit(f"refusing to edit the working project in place: {f}")
    lib = (pcb.resolve().parent / ".." / "lib" / "footprints" / f"{LIB}.pretty").resolve()
    cur = json.loads(CURATED.read_text())
    text = pcb.read_text()
    old = blocks_by_ref(text, set(REFS))
    fps = {ref: pcbnew.FootprintLoad(str(lib), NAME) for ref in REFS}    # load before any board edit
    if any(fp is None for fp in fps.values()):
        raise SystemExit(f"cannot load {lib}/{NAME}")
    report = {"footprint": f"{LIB}:{NAME}", "rotation_search_step_deg": 0.5, "rule": "apply_s23.score", "parts": {}}
    for ref in REFS:
        ob = old[ref]
        if not ob.startswith(f'\n\t(footprint "{LIB}:{OLD}"'):
            raise SystemExit(f"{ref}: not a {OLD} block (run on a fresh candidate copy)")
        m = _AT.search(ob)
        centre = (float(m.group(1)), float(m.group(2)))
        loc = local_pads(fps[ref])
        holes = cur["parts"][ref]
        deg, mx, sm, d = best_rotation(loc, centre, holes)
        use = deg if rot is None else rot
        umx, usm, ud = score(loc, centre, holes, use)
        report["parts"][ref] = {"centre": list(centre), "old_rot": float(m.group(3) or 0), "best_rot": deg,
                                "best_max": mx, "rot": use, "max": umx, "sum": usm, "pin_to_function_hole": ud}
        print(f"{ref}: centre {centre}; best rot {deg} max {mx:.3f} sum {sm:.2f}; using {use}: max {umx:.3f}")
    if plan_only:
        print(json.dumps(report, indent=1))
        return
    nb = pcbnew.BOARD()
    nets = {}
    for ref in REFS:
        for net, _, _ in old_pads(old[ref]).values():
            if net and net not in nets:
                nets[net] = pcbnew.NETINFO_ITEM(nb, net)
                nb.Add(nets[net])
    for ref in REFS:
        ob, fp, pl = old[ref], fps[ref], report["parts"][ref]
        op = old_pads(ob)
        fp.SetFPIDAsString(f"{LIB}:{NAME}")
        fp.SetReference(ref)
        fp.SetValue(re.search(r'\n\t\t\(property "Value" "([^"]*)"', ob).group(1))
        fp.SetPath(pcbnew.KIID_PATH(head_field(ob, "path")))
        fp.SetSheetname(head_field(ob, "sheetname"))
        fp.SetSheetfile(head_field(ob, "sheetfile"))
        fp.SetLocked("\n\t\t(locked yes)" in ob)
        fp.SetOrientationDegrees(pl["rot"])
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(pl["centre"][0]), pcbnew.FromMM(pl["centre"][1])))
        new_nums = {p.GetNumber() for p in fp.Pads() if p.GetNumber()}
        if new_nums != set(op):
            raise SystemExit(f"{ref}: pad numbers differ: new {sorted(new_nums)} old {sorted(op)}")
        for p in fp.Pads():
            num = p.GetNumber()
            if not num:
                continue
            net, func, ptype = op[num]
            if net:
                p.SetNet(nets[net])
            p.SetPinFunction(func)
            p.SetPinType(ptype)
        nb.Add(fp)
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix="apply_5g_"))
    scratch = tmpd / "scratch.kicad_pcb"
    nb.Save(str(scratch))
    new = blocks_by_ref(scratch.read_text(), set(REFS))
    shutil.rmtree(tmpd, ignore_errors=True)
    for ref in REFS:
        ob, nbk = old[ref], new[ref]
        nbk = nbk.replace(f'(uuid "{block_uuid(nbk)}")', f'(uuid "{block_uuid(ob)}")', 1)
        nbk = copy_props(ob, nbk, report["parts"][ref]["rot"])
        nbk = copy_units(ob, nbk, ())
        if text.count(ob) != 1:
            raise SystemExit(f"{ref}: old block not unique")
        text = text.replace(ob, nbk)
    s_text = sch.read_text()
    spans = bom_fields.sym_block_spans(s_text)
    for ref in sorted(REFS, key=lambda r: -spans[r][0]):
        i, j = spans[ref]
        blk = s_text[i:j]
        blk2, k = re.subn(r'(\n\t\t\(property "Footprint" )"[^"]*"', r'\1"' + f"{LIB}:{NAME}" + '"', blk, 1)
        if k != 1 or blk2 == blk:
            raise SystemExit(f"{ref}: Footprint field not changed")
        s_text = s_text[:i] + blk2 + s_text[j:]
    s_text, text, log = bom_fields.apply(s_text, text)
    log = [ln for ln in log if not ln.endswith(": ")]
    if any(ln.split()[1].rstrip(":") not in REFS for ln in log):
        raise SystemExit(f"bom_fields changed parts other than S2/S3: {log}")
    pcb.write_text(text)
    sch.write_text(s_text)
    board = pcbnew.LoadBoard(str(pcb))                     # read only: measure what was written
    for ref in REFS:
        fp = board.FindFootprintByReference(ref)
        holes = cur["parts"][ref]
        pads = {p.GetNumber(): (mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in fp.Pads() if p.GetNumber()}
        d = {pin: math.dist(pads[pin], holes[min(hs)]) for pin, hs in ORIG_HOLE_S23.items()}
        report["parts"][ref]["measured"] = {
            "pos": [mm(fp.GetPosition().x), mm(fp.GetPosition().y)], "rot": fp.GetOrientationDegrees(),
            "pin_to_function_hole": d, "max": max(d.values()),
            "nets": {p.GetNumber() or f"np{i}": p.GetNetname() for i, p in enumerate(fp.Pads())}}
    report["fields"] = log + [f"sch {r}: Footprint -> {LIB}:{NAME}" for r in REFS]
    if rep_path:
        rep_path.write_text(json.dumps(report, indent=1))
    for ref in REFS:
        ms = report["parts"][ref]["measured"]
        print(ref, "rot", ms["rot"], "max", round(ms["max"], 3),
              {k: round(v, 2) for k, v in sorted(ms["pin_to_function_hole"].items(), key=lambda kv: int(kv[0]))})
    print("\n".join(report["fields"]))


if __name__ == "__main__":
    main()
