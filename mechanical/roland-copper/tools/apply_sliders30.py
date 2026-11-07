"""KiCad Python: Task 5d - RV10-RV25 become the 30 mm Bourns parts of spec Amendment 2, placed with the lever
mid-travel point and travel axis on the original body's (ruling R48, holes-curated "bodies").

usage: apply_sliders30.py <pcb> <sch> [report.json] [--update REF,REF,...]
       (edits <pcb> and <sch> IN PLACE: candidate copies only)
       --update: the listed blocks already carry the 30 mm footprints and are regenerated from the library
       (Task 5d fix 1: new lug land, RV24 shift); every other block stays byte-identical.

PCB: each new footprint is loaded from lib/footprints/sh-101.pretty, rotated (0/90/180/270, lever along the
original axis, pin 3 at the original pin-3 end) and moved so that its mid-travel point (the footprint's F.Fab
tick, CENTRE below) sits on the original body centre - moved along the axis for the one R48 exception,
rc.axes.SLIDER_SHIFT (RV24, user decision 2026-11-07, clears the H6 courtyard).  The pads get the old footprint's nets / pin functions by
pad number (read from the old block text, the board is never loaded for this); the footprints are saved on an
empty scratch board and each old block is replaced IN PLACE by the new one (same uuid, path, sheet, unit pins,
field properties), so every byte outside the 16 blocks stays as it was.  Never Board.Save() on the original.
Fields (schematic symbol and PCB footprint alike): tools/bom_fields.py FIELDS (Value, Description, Datasheet,
MPN); schematic Footprint field: text level.  The report holds the placement and the measured result.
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
REPO = ROOT.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import bom_fields  # noqa: E402
from apply_footprints import copy_props, copy_units, sym_blocks  # noqa: E402
from splice import block_uuid, blocks_by_ref  # noqa: E402
from rc.axes import LEVEL_REF, axis_line_err, kicad_rotate, place_on_axis, slider_axis, slider_level  # noqa: E402

CURATED = ROOT / "holes-curated.json"
LIB = "sh-101"
PTA = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5"
PTA_LUG = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5_Lug2.2"
PTL = "Potentiometer_Bourns_PTL30_Single_Slide_LED"
# Task 5h part B (R59): at RV24's level the 2.5 mm lug land of RV10 comes 0.279 mm from R14.1 and RV18's 0.200 mm from
# R185.2 (KiCad shape collision, tools/pad_clearance.py; rule 0.4) -> those two take the 2.2 mm land (0.25 mm ring on
# the 1.7 mm hole); every other PTA3043 keeps >= 0.4 with 2.5 (tests/test_task5h.py checks both ways).
SMALL_LUG = {"RV10", "RV18"}
PART = {}
for _r in (12, 13, 14, 15, 16, 17, 18, 19, 21, 24):
    PART[f"RV{_r}"] = ("PTA3043-2015DPB104", PTA)
for _r in (10, 11, 20):
    PART[f"RV{_r}"] = ("PTA3043-2015DPA104", PTA)
for _r in (22, 23, 25):
    PART[f"RV{_r}"] = ("PTL30-15O0-105A2", PTL)
for _r in SMALL_LUG:
    PART[_r] = (PART[_r][0], PTA_LUG)
CENTRE = {PTA: (21.75, 1.75), PTA_LUG: (21.75, 1.75), PTL: (20.0, 1.25)}   # mid-travel point, local (F.Fab tick)
SLIDER_FPS = tuple(CENTRE)
LEVER = (1.0, 0.0)                                     # lever travel direction, local
HALF_TRAVEL = 15.0
# Original hole of each pin function (holes-curated parts order: 0 lower-left, 1 lower-right, 2 top).  Copper
# evidence (work/nets/pots.json: the nets reaching each original hole vs the schematic pin nets; 7 pots tie hole 1
# to pin 1, 2 tie hole 0 to the wiper, 3 tie hole 2 to pin 3): pin 1 = LOWER-RIGHT (in line with pin 3),
# wiper = LOWER-LEFT.  Used for the report (pin -> its original hole), not for the fit.
ORIG_HOLE = {"1": 1, "2": 0, "3": 2}
# Rotation constraint: pin 3 at the original pin-3 end (lever up = towards pin 3, as on the original).  The pin
# 1/2 order cannot be kept on the PTA3043: its pin 3 is in line with pin 1 on the other side of the axis (mirror
# image of the original), so pin 1 and the wiper cross over (Task 5d report, "Pin-1/wiper crossing").  The PTL30
# order matches the original.
FUNC = {PTA: {"3": {2}}, PTA_LUG: {"3": {2}}, PTL: {"3": {2}}}

_PAD = re.compile(r'\n\t\t\(pad "([^"]*)" [^\n]*\n((?:\t\t\t[^\n]*\n)*?)\t\t\)')


def old_pads(block):
    """{pad number: (net, pinfunction, pintype)} of a footprint block (first pad of each number)."""
    out = {}
    for m in _PAD.finditer(block):
        num, body = m.group(1), m.group(2)
        if not num or num in out:
            continue
        g = {k: re.search(r"\(" + k + r' "([^"]*)"\)', body) for k in ("net", "pinfunction", "pintype")}
        out[num] = tuple(g[k].group(1) if g[k] else "" for k in ("net", "pinfunction", "pintype"))
    return out


def head_field(block, key):
    m = re.search(r"\n\t\t\(" + key + r' "([^"]*)"\)', block)
    return m.group(1) if m else None


def mm(v):
    return pcbnew.ToMM(v)


def lib_dir(pcb):
    return (pathlib.Path(pcb).resolve().parent / ".." / "lib" / "footprints" / f"{LIB}.pretty").resolve()


def board_level(text, ref=LEVEL_REF):
    """Board y of `ref`'s mid-travel point as placed on the board (Task 5h part B, R59: the level is read from the
    board): the middle of the 30 mm F.Fab travel line of its block, rotated and moved by the block's (at x y r)."""
    blk = blocks_by_ref(text, {ref})[ref]
    m = re.search(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", blk)
    x, y, r = float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)
    lines = [tuple(float(v) for v in m.groups()) for m in re.finditer(
        r"\n\t\t\(fp_line\n\t\t\t\(start (-?[\d.]+) (-?[\d.]+)\)\n\t\t\t\(end (-?[\d.]+) (-?[\d.]+)\)\n"
        r"(?:\t\t\t[^\n]*\n)*?\t\t\t\(layer \"F\.Fab\"\)", blk)]
    travel = [ln for ln in lines if abs(math.dist(ln[:2], ln[2:]) - 2 * HALF_TRAVEL) < 1e-6]
    if len(travel) != 1:
        raise SystemExit(f"{ref}: no single 30 mm F.Fab travel line in the board block")
    a, b, c, d = travel[0]
    mid = kicad_rotate([((a + c) / 2, (b + d) / 2)], r)[0]
    return float(mid[1] + y)


def plan(cur, loaded, level=None):
    """Rotation and position of every new footprint: mid-travel on the original lever axis at board y = level
    (Amendment 3; default rc.axes.slider_level), LEVEL_REF on its centre + SLIDER_SHIFT."""
    out = {}
    for ref, (mpn, name) in sorted(PART.items()):
        fp = loaded[ref]
        pads = [(p.GetNumber(), mm(p.GetFPRelativePosition().x), mm(p.GetFPRelativePosition().y))
                for p in fp.Pads() if p.GetNumber()]
        axis = slider_axis(ref, cur, level)
        func = {i: FUNC[name][n] for i, (n, _, _) in enumerate(pads) if n in FUNC[name]}
        fit = place_on_axis([(x, y) for _, x, y in pads], cur["parts"][ref], CENTRE[name],
                            dict(axis, centre=axis["target"]), lever_local=LEVER, func=func)
        out[ref] = dict(mpn=mpn, footprint=f"{LIB}:{name}", kicad_rot=fit.kicad_rot, pos=[fit.dx, fit.dy],
                        centre_local=list(CENTRE[name]), axis_centre=list(axis["centre"]),
                        axis_shift=axis["shift"], axis_target=list(axis["target"]),
                        axis_direction=axis["direction"], lug_line_err=fit.axis_err,
                        pairs=[[n, ORIG_HOLE[n]] for n in ("1", "2", "3")])
    return out


def build_blocks(pcb, text, placed, refs=None, update=False):
    """New footprint blocks (scratch board text) for refs (default all), before the old-block properties are
    copied.  update: the old blocks must already use the new footprint (regenerate); else they must not."""
    refs = sorted(refs or PART)
    lib = str(lib_dir(pcb))
    old = blocks_by_ref(text, set(PART))
    loaded = {}
    for ref, (_, name) in sorted(PART.items()):           # load all before any board edit (KiCad 10 SWIG quirk)
        fp = pcbnew.FootprintLoad(lib, name)
        if fp is None:
            raise SystemExit(f"cannot load {lib}/{name}")
        loaded[ref] = fp
    if placed is None:
        return old, loaded, None
    nb = pcbnew.BOARD()
    nets = {}
    for ref in refs:
        for num, (net, _, _) in old_pads(old[ref]).items():
            if net and net not in nets:
                nets[net] = pcbnew.NETINFO_ITEM(nb, net)
                nb.Add(nets[net])
    for ref in refs:
        name = PART[ref][1]
        fp, ob, pl = loaded[ref], old[ref], placed[ref]
        uses = any(ob.startswith(f'\n\t(footprint "{LIB}:{n}"') for n in SLIDER_FPS)
        if uses != update:
            raise SystemExit(f"{ref}: {'does not use' if update else 'already uses'} a 30 mm slider footprint "
                             f"({'--update needs the Task 5d board' if update else 'run on fresh copies'})")
        op = old_pads(ob)
        fp.SetFPIDAsString(f"{LIB}:{name}")
        fp.SetReference(ref)
        fp.SetValue(re.search(r'\n\t\t\(property "Value" "([^"]*)"', ob).group(1))
        fp.SetPath(pcbnew.KIID_PATH(head_field(ob, "path")))
        fp.SetSheetname(head_field(ob, "sheetname"))
        fp.SetSheetfile(head_field(ob, "sheetfile"))
        fp.SetLocked("\n\t\t(locked yes)" in ob)
        fp.SetOrientationDegrees(pl["kicad_rot"])
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(pl["pos"][0]), pcbnew.FromMM(pl["pos"][1])))
        for p in fp.Pads():
            num = p.GetNumber()
            if not num:
                continue
            if num not in op:
                raise SystemExit(f"{ref}: old footprint has no pad {num}")
            net, func, ptype = op[num]
            if net:
                p.SetNet(nets[net])
            p.SetPinFunction(func)
            p.SetPinType(ptype)
        nb.Add(fp)
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix="apply_s30_"))
    scratch = tmpd / "scratch.kicad_pcb"
    nb.Save(str(scratch))
    new = blocks_by_ref(scratch.read_text(), set(PART))
    shutil.rmtree(tmpd, ignore_errors=True)
    return old, loaded, new


LEVEL_TOL = 1e-3      # the board's LEVEL_REF mid-travel y vs rc.axes.slider_level (placed there by Task 5d fix 1)


def apply_pcb(pcb, report, refs=None, update=False):
    cur = json.loads(CURATED.read_text())
    text = pathlib.Path(pcb).read_text()
    level = board_level(text)
    if abs(level - slider_level(cur)) > LEVEL_TOL:
        raise SystemExit(f"{LEVEL_REF} mid-travel on the board y={level:.4f} != its target {slider_level(cur):.4f}")
    report["level"] = {"ref": LEVEL_REF, "board_y": level, "target_y": slider_level(cur)}
    _, loaded, _ = build_blocks(pcb, text, None)
    placed = plan(cur, loaded, level)
    old, _, new = build_blocks(pcb, text, placed, refs, update)
    for ref in sorted(refs or PART):
        ob, nb = old[ref], new[ref]
        nb = nb.replace(f'(uuid "{block_uuid(nb)}")', f'(uuid "{block_uuid(ob)}")', 1)
        nb = copy_props(ob, nb, placed[ref]["kicad_rot"])
        nb = copy_units(ob, nb, ())
        if text.count(ob) != 1:
            raise SystemExit(f"{ref}: old block not unique")
        text = text.replace(ob, nb)                     # in place: nothing outside the block moves
    pathlib.Path(pcb).write_text(text)
    report["placement"] = placed
    report["replaced"] = sorted(refs or PART)


def apply_fields(pcb, sch, report, update=False):
    """bom_fields FIELDS on both files, then the schematic Footprint field of RV10-RV25 (text level).
    update: everything is expected to be set already (no change allowed), except the Footprint field of a slider
    that moves between the two PTA3043 lug lands (Task 5h: SMALL_LUG)."""
    s, p, log = bom_fields.apply(pathlib.Path(sch).read_text(), pathlib.Path(pcb).read_text())
    log = [ln for ln in log if not ln.endswith(": ")]
    spans = {r: (i, j) for i, j, r in sym_blocks(s) if r in PART}
    for ref in sorted(spans, key=lambda r: -spans[r][0]):
        i, j = spans[ref]
        blk = s[i:j]
        new, k = re.subn(r'(\n\t\t\(property "Footprint" )"[^"]*"', r'\1"' + f"{LIB}:{PART[ref][1]}" + '"', blk, 1)
        lug_swap = update and {re.search(r'\n\t\t\(property "Footprint" "[^":]*:([^"]*)"', b).group(1)
                                for b in (blk, new)} == {PTA, PTA_LUG}
        if k != 1 or ((new == blk) != update and not lug_swap):
            raise SystemExit(f"{ref}: Footprint field {'changed' if update else 'not changed'}")
        s = s[:i] + new + s[j:]
        if not update or lug_swap:
            log.append(f"sch {ref}: Footprint -> {LIB}:{PART[ref][1]}")
    if update and [ln for ln in log if not (ln.startswith("sch ") and ln.endswith(f"{LIB}:{PTA_LUG}"))
                   and not (ln.startswith("sch ") and ln.endswith(f"{LIB}:{PTA}"))]:
        raise SystemExit(f"--update: fields would change: {log}")
    pathlib.Path(sch).write_text(s)
    pathlib.Path(pcb).write_text(p)
    report["fields"] = log


def measure(pcb, report):
    """Reload the written PCB: mid-travel point and lever line from the F.Fab travel line, pads, body."""
    cur = json.loads(CURATED.read_text())
    board = pcbnew.LoadBoard(str(pcb))
    out = {}
    for ref, d in sorted(report["placement"].items()):
        fp = board.FindFootprintByReference(ref)
        fab = [s for s in fp.GraphicalItems() if isinstance(s, pcbnew.PCB_SHAPE) and s.GetLayer() == pcbnew.F_Fab]
        lines = [s for s in fab if s.GetShape() == pcbnew.SHAPE_T_SEGMENT
                 and abs(mm(s.GetLength()) - 2 * HALF_TRAVEL) < 1e-4]
        rects = [s for s in fab if s.GetShape() == pcbnew.SHAPE_T_RECT]
        if len(lines) != 1 or len(rects) != 1:
            raise SystemExit(f"{ref}: travel line / body rect not found on F.Fab")
        a = (mm(lines[0].GetStart().x), mm(lines[0].GetStart().y))
        b = (mm(lines[0].GetEnd().x), mm(lines[0].GetEnd().y))
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        body = [(mm(c.x), mm(c.y)) for c in rects[0].GetRectCorners()]
        c = d["axis_target"]          # original centre, moved by SLIDER_SHIFT (RV24 only)
        err = axis_line_err(d["axis_centre"], d["axis_direction"], mid, (b[0] - a[0], b[1] - a[1]), HALF_TRAVEL)
        pads = [[p.GetNumber(), mm(p.GetPosition().x), mm(p.GetPosition().y)] for p in fp.Pads()]
        orig = cur["parts"][ref]
        pin_dev = {n: math.dist((x, y), orig[j]) for n, j in d["pairs"]
                   for (pn, x, y) in pads if pn == n}
        # expected mid from the plan (position + rotated local centre) agrees with the drawn travel line
        exp = [d["pos"][k] + v for k, v in enumerate(kicad_rotate([d["centre_local"]], d["kicad_rot"])[0])]
        if math.dist(exp, mid) > 1e-3:
            raise SystemExit(f"{ref}: F.Fab mid-travel {mid} != planned {exp}")
        out[ref] = dict(pos=[mm(fp.GetPosition().x), mm(fp.GetPosition().y)], rot=fp.GetOrientationDegrees(),
                        mid=list(mid), travel=[list(a), list(b)], mid_offset=[mid[0] - c[0], mid[1] - c[1]],
                        mid_dist=math.dist(mid, c), mid_from_original=math.dist(mid, d["axis_centre"]), axis_err=err, body=body, pads=pads, pin_dev=pin_dev,
                        nets={p.GetNumber(): p.GetNetname() for p in fp.Pads() if p.GetNumber()},
                        unnumbered_nets=sorted({p.GetNetname() for p in fp.Pads() if not p.GetNumber()}))
        if any(out[ref]["unnumbered_nets"]):
            raise SystemExit(f"{ref}: an unnumbered pad carries a net")
    report["measured"] = out


def main():
    args = sys.argv[1:]
    refs, update = None, False
    if "--update" in args:
        k = args.index("--update")
        refs, update = args[k + 1].split(","), True
        if not set(refs) <= set(PART):
            raise SystemExit(f"unknown refs: {sorted(set(refs) - set(PART))}")
        del args[k:k + 2]
    if len(args) < 2:
        raise SystemExit(__doc__)
    pcb, sch = map(pathlib.Path, args[:2])
    rep_path = pathlib.Path(args[2]) if len(args) > 2 else None
    work = (REPO / "sh101-control").resolve()
    for f in (pcb, sch):
        if f.resolve().parent == work:
            raise SystemExit(f"refusing to edit the working project in place: {f}")
    report = {}
    apply_pcb(pcb, report, refs, update)
    apply_fields(pcb, sch, report, update)
    measure(pcb, report)
    if rep_path:
        rep_path.write_text(json.dumps(report, indent=1))
    for ref in sorted(PART, key=lambda r: int(r[2:])):
        d, m = report["placement"][ref], report["measured"][ref]
        print(f"{ref:5s} {d['footprint'].split(':')[1]:52s} rot={d['kicad_rot']:3d} pos=({m['pos'][0]:.3f},"
              f"{m['pos'][1]:.3f}) mid=({m['mid'][0]:.3f},{m['mid'][1]:.3f}) off=({m['mid_offset'][0]:+.4f},"
              f"{m['mid_offset'][1]:+.4f}) from_orig={m['mid_from_original']:.3f} axis_err={m['axis_err']:.4f} pins="
              + " ".join(f"{n}:{v:.2f}" for n, v in sorted(m["pin_dev"].items())))
    print("\n".join(report["fields"]))


if __name__ == "__main__":
    main()
