"""KiCad Python: Task 9c fix round 2 (ruling R55) - S2/S3 get the KC34 footprint with the mirrored pad map
(lib/footprints/sh-101.pretty, tools/make_footprints.KC34_MAP) and the rotation that puts every function pin
nearest its ORIGINAL hole (apply_footprints.ORIG_HOLE_S23, the copper-corrected map; holes-curated "parts",
drawing mm, as Task 5 placed them).  The shaft centre stays where Task 5 put it (the original ring centre).

usage: apply_s23.py <pcb> <report.json> [--rot DEG] [--plan]
       (edits <pcb> IN PLACE: candidate copies only; --plan only prints the rotation table)

The rotation is searched over 0..360 deg in ROT_STEP steps; the score is the largest pin -> function-hole distance
over the 10 numbered function pins (ties: the smaller sum).  Each old footprint block is replaced IN PLACE by the
new one built on an empty scratch board (same uuid, path, sheet, units, field properties, pad nets / pin functions
by pad number), so every byte outside the two blocks stays as it was.  Never Board.Save() on the original.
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
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from apply_footprints import ORIG_HOLE_S23, copy_props, copy_units  # noqa: E402
from apply_sliders30 import head_field, old_pads  # noqa: E402
from splice import block_uuid, blocks_by_ref  # noqa: E402

LIB = "sh-101"
NAME = "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap"
REFS = ("S2", "S3")
CURATED = HERE.parent / "holes-curated.json"
ROT_STEP = 0.5
_AT = re.compile(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)")


def mm(v):
    return pcbnew.ToMM(v)


def lib_dir(pcb):
    return (pathlib.Path(pcb).resolve().parent / ".." / "lib" / "footprints" / f"{LIB}.pretty").resolve()


def local_pads(fp):
    """{pad number: (x, y)} footprint-relative, numbered pads only."""
    return {p.GetNumber(): (mm(p.GetFPRelativePosition().x), mm(p.GetFPRelativePosition().y))
            for p in fp.Pads() if p.GetNumber()}


def rotate(xy, deg):
    """KiCad orientation (counter-clockwise as displayed, y down)."""
    a = math.radians(deg)
    x, y = xy
    return x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a)


def score(loc, centre, holes, deg):
    d = {}
    for pin, hs in ORIG_HOLE_S23.items():
        x, y = rotate(loc[pin], deg)
        h = holes[min(hs)]
        d[pin] = math.dist((centre[0] + x, centre[1] + y), h)
    return max(d.values()), sum(d.values()), d


def best_rotation(loc, centre, holes):
    best = None
    for k in range(int(360 / ROT_STEP)):
        deg = k * ROT_STEP
        mx, sm, d = score(loc, centre, holes, deg)
        if best is None or (round(mx, 6), sm) < (round(best[1], 6), best[2]):
            best = (deg, mx, sm, d)
    return best


def main():
    args = sys.argv[1:]
    rot = None
    if "--rot" in args:
        k = args.index("--rot")
        rot = float(args[k + 1])
        del args[k:k + 2]
    plan_only = "--plan" in args
    args = [a for a in args if a != "--plan"]
    pcb, rep = pathlib.Path(args[0]), pathlib.Path(args[1])
    cur = json.loads(CURATED.read_text())
    text = pcb.read_text()
    old = blocks_by_ref(text, set(REFS))
    fps = {ref: pcbnew.FootprintLoad(str(lib_dir(pcb)), NAME) for ref in REFS}   # load before any board edit
    report = {"rotation_search_step_deg": ROT_STEP, "parts": {}}
    for ref in REFS:
        ob = old[ref]
        if not ob.startswith(f'\n\t(footprint "{LIB}:{NAME}"'):
            raise SystemExit(f"{ref}: not a {NAME} block")
        m = _AT.search(ob)
        centre = (float(m.group(1)), float(m.group(2)))
        old_rot = float(m.group(3) or 0)
        loc = local_pads(fps[ref])
        holes = cur["parts"][ref]
        deg, mx, sm, d = best_rotation(loc, centre, holes)
        use = deg if rot is None else rot
        umx, usm, ud = score(loc, centre, holes, use)
        report["parts"][ref] = {"centre": list(centre), "old_rot": old_rot, "best_rot": deg, "best_max": mx,
                                "rot": use, "max": umx, "pin_to_function_hole": ud}
        print(f"{ref}: centre {centre} old rot {old_rot}; best rot {deg} max {mx:.3f}; using {use}: max {umx:.3f}")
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
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix="apply_s23_"))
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
    pcb.write_text(text)
    # measure on the written file
    board = pcbnew.LoadBoard(str(pcb))
    for ref in REFS:
        fp = board.FindFootprintByReference(ref)
        holes = cur["parts"][ref]
        pads = {p.GetNumber(): (mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in fp.Pads() if p.GetNumber()}
        report["parts"][ref]["measured"] = {
            "pos": [mm(fp.GetPosition().x), mm(fp.GetPosition().y)], "rot": fp.GetOrientationDegrees(),
            "pin_to_function_hole": {pin: math.dist(pads[pin], holes[min(hs)]) for pin, hs in ORIG_HOLE_S23.items()},
            "nets": {p.GetNumber(): p.GetNetname() for p in fp.Pads() if p.GetNumber()}}
    rep.write_text(json.dumps(report, indent=1))
    for ref in REFS:
        ms = report["parts"][ref]["measured"]
        print(ref, "rot", ms["rot"], "max", round(max(ms["pin_to_function_hole"].values()), 3),
              {k: round(v, 2) for k, v in sorted(ms["pin_to_function_hole"].items(), key=lambda kv: int(kv[0]))})


if __name__ == "__main__":
    main()
