"""KiCad Python: replace the footprints of the Task 5 parts and point the schematic at them.

usage: apply_footprints.py <pcb> <sch> <bom.csv> <targets.json> [report.json]

Edits <pcb> and <sch> IN PLACE (run it on fresh copies in candidate/, never on sh101-control/).
PCB: for every replaced ref the new footprint is loaded from lib/footprints/sh-101.pretty, placed
on its actuator axis (below), given the old footprint's nets by pad number and saved on an empty scratch board (pcbnew's Save of the real
board rewrites thousands of unrelated lines); then only the footprint blocks are spliced into the
original text (tools/splice.py) with the old uuid, path, symbol fields and unit pin list.
The mechanical report (body / lever / shaft centre against the original) is written to [report.json].
SCH (text level): Footprint field of the replaced refs; RV10-RV25 lib_id
Device:R_Potentiometer_MountingPin -> Device:R_Potentiometer (pins 1-3 unchanged, MP removed,
ruling R13); the now unused MountingPin and EG2301B lib symbols are dropped from lib_symbols.

Placement (ruling R17): every part's actuator point (lever / body centre of a slide pot, shaft of
RV9 and the rotaries, body centre of a slide switch) is put on its original axis (rc/axes.py); only
the rotation is free.  Among {0, 90, 180, 270} (a slide pot's lever must run along its lug line)
the rotation with the smallest pin max_dev that keeps the pin function (FUNC) wins.  The old
pin-only best_fit is reported for comparison.
S7 (ruling R16) moves to the project symbol sh-101:SW_DP3T_CenterOpen_CK_L203 (tools/s7_symbol.py,
must already be in lib/symbols/sh-101.kicad_sym): pins 1 and 5 removed, the cached copy added.
Colliding non-panel parts are moved afterwards by tools/plan_moves.py.
"""
import csv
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
from splice import block_uuid, blocks_by_ref, drop_unit_pins, insert_after_last, remove_blocks  # noqa: E402
import s7_symbol  # noqa: E402
from rc.axes import axis_for, kicad_rotate, place_on_axis  # noqa: E402
from rc.deviation import best_fit  # noqa: E402

CURATED = ROOT / "holes-curated.json"   # read directly: rc.targets needs OpenCV, absent in KiCad's Python


def lugs_for(cur, ref):
    return [tuple(p) for p in cur.get("lugs", {}).get(ref, [])]


LIB = "sh-101"
PTA = "Potentiometer_Bourns_PTA2043_Single_Slide_E33.5"
PTL = "Potentiometer_Bourns_PTL20_Single_Slide_LED"
PTV = "Potentiometer_Bourns_PTV09A-4_Single_RearMount"
KC = "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap"
L203_SP3T = "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T"
L203_EG = "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap"
L102 = "SW_Slide_CK_L102011MS02Q_SPDT"

# approved part per ref (task-5-decisions.md) -> footprint
APPROVED = {}
for r in (10, 11, 20):
    APPROVED[f"RV{r}"] = ("PTA2043-2010CIA104", PTA)
for r in (12, 13, 14, 15, 16, 17, 18, 19, 21, 24):
    APPROVED[f"RV{r}"] = ("PTA2043-2010CIB104", PTA)
for r in (22, 23, 25):
    APPROVED[f"RV{r}"] = ("PTL20-10O0-105B2", PTL)
APPROVED["RV9"] = ("PTV09A-4020F-B104", PTV)
APPROVED["S2"] = APPROVED["S3"] = ("KC34A30.001NPS", KC)
APPROVED["SW4"] = APPROVED["SW5"] = ("L203011MS02Q", L203_SP3T)
APPROVED["S7"] = ("L203011MS02Q", L203_EG)
APPROVED["S6"] = ("L102011MS02Q", L102)

# pads used for the fit: "numbered" = numbered pads only (PTL20 LED pins have no original hole);
# "terminals" = every non-mechanical pad (switch poles that stay unused still have original holes)
FIT_PADS = {PTA: "numbered", PTL: "numbered", PTV: "numbered",
            KC: "terminals", L203_SP3T: "terminals", L203_EG: "terminals", L102: "terminals"}

# pin function: pad number -> allowed target indices (holes-curated.json order)
# Task 5 map, kept as it was (it fixed the 20 mm parts' rotation only).  NB (Task 5d fix 1): the copper evidence
# says the original pin 1 is the LOWER-RIGHT hole (index 1, in line with pin 3) and the wiper the LOWER-LEFT
# one (index 0); this map assigns them the other way round.  See tools/apply_sliders30.py ORIG_HOLE.
_POT = {"1": {0}, "2": {1}, "3": {2}}
FUNC = {f"RV{r}": _POT for r in (10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 24)}
FUNC.update({f"RV{r}": {"3": {2}} for r in (22, 23, 25)})   # PTL20: pin 3 top; 1/2 order fixed by part
FUNC["S2"] = FUNC["S3"] = {"1": {13}, "10": {14}, "2": {7}, "3": {8}, "4": {9}, "5": {10},
                           "6": {3}, "7": {4}, "8": {5}, "9": {6}}
# NB (Task 9c fix round 1, R53): the S2/S3 entry above is the Task 5 map, kept as it was (it chose today's KC34
# rotation).  The original copper shows its positions MIRRORED: S3 holes 8+9 are one track to P44 (J11.3) and 4+6
# reach P45 (J11.4), hole 10 is isolated; S2 holes 10+11 are one copper bar (R169).  With contiguous pole groups and
# one rotation sense for every pole only this map fits: pole A = holes 11,10,9,8 (positions 1-4, i.e. 2',4',8',16' /
# NOISE,RANDOM,SQUARE,TRIANGLE), pole C = holes 7,6,5,4, positions 1->4 counter-clockwise on the drawing (top view);
# pole B (unused) = holes 3..0, common 12.  Holes 5 and 9 and the commons 13/14 are the same in both maps (Task 5's
# copper check used only those).  Evidence: work/probe/9c_r1_*.png.  The gate (tools/check_replaced_nets.py
# SWITCH_FUNC) uses ORIG_HOLE_S23.
ORIG_HOLE_S23 = {"1": {13}, "10": {14}, "2": {11}, "3": {10}, "4": {9}, "5": {8},
                 "6": {7}, "7": {6}, "8": {5}, "9": {4}}
FUNC["SW4"] = FUNC["SW5"] = {"1": {0, 1}, "4": {6, 7}}      # T1 on the top row, T3 on the bottom row
FUNC["S7"] = {"2": {0}, "4": {3}, "6": {4}, "8": {7}}        # pole A = left column, throw 2 on top
FUNC["S6"] = {"3": {0, 1}, "2": {2, 3}, "1": {4, 5}}         # pin 3 on top as today, 2 = middle common
# actuator point in the footprint's local frame (ruling R17): lever / body centre of the slide pots,
# shaft of RV9 and the rotaries, body centre (= actuator) of the slide switches
CENTRE = {PTA: (33.5 / 2, 3.5 / 2), PTL: (15.0, 1.25), PTV: (0.0, 0.0), KC: (0.0, 0.0),
          L203_SP3T: (0.0, 0.0), L203_EG: (0.0, 0.0), L102: (0.0, 0.0)}
LEVER = {PTA: (1.0, 0.0), PTL: (1.0, 0.0)}     # lever travel direction, local

RV_MP = [f"RV{r}" for r in range(10, 26)]
ROTS = (0, 90, 180, 270)


def mm(v):
    return pcbnew.ToMM(v)


def fmt(v):
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def check_bom(bom_csv):
    rows = list(csv.DictReader(open(bom_csv)))
    for ref, (mpn, _) in APPROVED.items():
        if not any(r["mpn"] == mpn and ref in r["refs"].split() for r in rows):
            raise SystemExit(f"{ref}: approved {mpn} not found in {bom_csv}")


def lib_dir(pcb):
    return (pathlib.Path(pcb).resolve().parent / ".." / "lib" / "footprints" / f"{LIB}.pretty").resolve()


def fit_pads(fp, mode):
    out = []
    for p in fp.Pads():
        if p.GetProperty() == pcbnew.PAD_PROP_MECHANICAL:
            continue
        if mode == "numbered" and not p.GetNumber():
            continue
        out.append((p.GetNumber(), mm(p.GetPosition().x), mm(p.GetPosition().y)))
    return out


def choose_fit(ref, pads, targets, axis, name):
    """Placement with the actuator on its original axis (R17); the rotation is the one with the
    smallest pin max_dev that also keeps the pin function (FUNC).  Also returned: the same without
    FUNC, and the old pin-only best_fit (Task 5 first pass) for comparison."""
    xy = [(x, y) for _, x, y in pads]
    func = {i: FUNC[ref][num] for i, (num, _, _) in enumerate(pads) if num in FUNC.get(ref, {})}
    kw = dict(lever_local=LEVER.get(name))
    fit = place_on_axis(xy, targets, CENTRE[name], axis, func=func, **kw)
    nofunc = place_on_axis(xy, targets, CENTRE[name], axis, **kw)
    pinfit = min((best_fit(xy, targets, rotations=(r,)) for r in ROTS), key=lambda f: f.max_dev)
    return fit, nofunc, pinfit


def copy_props(old_blk, new_blk, angle):
    """Replace the new block's field properties (all but Reference/Value) with the old block's."""
    prop_re = re.compile(r'\n\t\t\(property (?:"([^"]*)"|([A-Za-z_]+))[^\n]*(?:\n\t\t\t[^\n]*)*\n\t\t\)'
                         r'|\n\t\t\(property ([A-Za-z_]+) "[^"]*"\)')

    def props(blk):
        out = []
        for m in prop_re.finditer(blk):
            name = m.group(1) or m.group(2) or m.group(3)
            if name not in ("Reference", "Value"):
                out.append(m)
        return out

    for m in reversed(props(new_blk)):
        new_blk = new_blk[:m.start()] + new_blk[m.end():]
    keep = "".join(re.sub(r"(\n\t\t\t\(at [-\d.]+ [-\d.]+) [-\d.]+\)", r"\1 " + fmt(angle) + ")", m.group(0))
                   for m in props(old_blk))
    vm = re.search(r'\n\t\t\(property "Value"[^\n]*(?:\n\t\t\t[^\n]*)*\n\t\t\)', new_blk)
    return new_blk[:vm.end()] + keep + new_blk[vm.end():]


def copy_units(old_blk, new_blk, drop):
    """Copy the old block's units list into the new block, without the symbol pins in drop."""
    um = re.search(r"\n\t\t\(units\n(?:\t\t\t[^\n]*\n)*\t\t\)", old_blk)
    if not um:
        return new_blk
    units = drop_unit_pins(um.group(0), drop)
    if "\n\t\t(units" in new_blk:
        raise SystemExit("new block already has units")
    sm = re.search(r'\n\t\t\(sheetfile "[^"]*"\)', new_blk)
    if not sm:
        raise SystemExit("new block has no sheetfile")
    return new_blk[:sm.end()] + units + new_blk[sm.end():]


def apply_pcb(pcb, targets, report):
    lib = str(lib_dir(pcb))
    text = pathlib.Path(pcb).read_text()
    old_blocks = blocks_by_ref(text, set(APPROVED))
    missing = set(APPROVED) - set(old_blocks)
    if missing:
        raise SystemExit(f"footprints not found: {sorted(missing)}")
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix="apply_fp_"))
    scratch = tmpd / "scratch.kicad_pcb"
    cur = json.loads(CURATED.read_text())
    # 1. old footprints -> plain data (the original board is only read)
    board = pcbnew.LoadBoard(str(pcb))
    olds = {}
    for ref, (_, name) in APPROVED.items():
        o = board.FindFootprintByReference(ref)
        if o.GetFPIDAsString() == f"{LIB}:{name}":
            raise SystemExit(f"{ref}: already uses {name} (run on fresh copies)")
        pads = {}
        for p in o.Pads():
            pads.setdefault(p.GetNumber(), (p.GetNetname(), p.GetPinFunction(), p.GetPinType()))
        olds[ref] = dict(value=o.GetValue(), path=o.GetPath().AsString(), sheetname=o.GetSheetname(),
                         sheetfile=o.GetSheetfile(), locked=o.IsLocked(), pads=pads)
    # 2. library footprints, all loaded before any board edit (in KiCad 10.0.7 a FootprintLoad after
    #    board.Remove()/Add() fails with a SWIG type error), and their fits
    loaded, placed = {}, {}
    for ref, (mpn, name) in sorted(APPROVED.items()):
        new = pcbnew.FootprintLoad(lib, name)
        if new is None:
            raise SystemExit(f"cannot load {lib}/{name}")
        loaded[ref] = new
        pads = fit_pads(new, FIT_PADS[name])
        lug = lugs_for(cur, ref)
        tg = targets[ref]
        axis = axis_for(ref, cur, targets)
        fit, nofunc, pinfit = choose_fit(ref, pads, tg, axis, name)
        placed[ref] = dict(mpn=mpn, footprint=f"{LIB}:{name}", kicad_rot=fit.kicad_rot, dx=fit.dx, dy=fit.dy,
                           max_dev=fit.max_dev, axis=axis, axis_err=fit.axis_err,
                           nofunc_kicad_rot=nofunc.kicad_rot, nofunc_max_dev=nofunc.max_dev,
                           pinfit_kicad_rot=pinfit.kicad_rot, pinfit_max_dev=pinfit.max_dev,
                           pinfit_pos=[pinfit.dx, pinfit.dy],
                           pairs=[[i, pads[i][0], j] for i, j in fit.pairs], fit_mode=FIT_PADS[name],
                           local_pads=pads, centre_local=CENTRE[name], centre_orig=list(axis["centre"]),
                           n_targets=len(tg), lugs=lug)
    # 3. new footprints on an empty scratch board that only carries their nets
    nb = pcbnew.BOARD()
    nets = {}
    for ref in sorted(APPROVED):
        for num, (net, _, _) in olds[ref]["pads"].items():
            if net and net not in nets:
                nets[net] = pcbnew.NETINFO_ITEM(nb, net)
                nb.Add(nets[net])
    for ref, (mpn, name) in sorted(APPROVED.items()):
        new, od, pl = loaded[ref], olds[ref], placed[ref]
        new.SetFPIDAsString(f"{LIB}:{name}")
        new.SetReference(ref)
        new.SetValue(od["value"])
        new.SetPath(pcbnew.KIID_PATH(od["path"]))
        new.SetSheetname(od["sheetname"])
        new.SetSheetfile(od["sheetfile"])
        new.SetLocked(od["locked"])
        new.SetOrientationDegrees(pl["kicad_rot"])
        new.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(pl["dx"]), pcbnew.FromMM(pl["dy"])))
        for p in new.Pads():
            num = p.GetNumber()
            if not num:
                continue
            if num not in od["pads"]:
                raise SystemExit(f"{ref}: old footprint has no pad {num}")
            net, func, ptype = od["pads"][num]
            if net:
                p.SetNet(nets[net])
            p.SetPinFunction(func)
            p.SetPinType(ptype)
        nb.Add(new)
    nb.Save(str(scratch))
    new_text = scratch.read_text()
    new_blocks = blocks_by_ref(new_text, set(APPROVED))
    out_blocks = []
    for ref in sorted(APPROVED):
        nb, ob = new_blocks[ref], old_blocks[ref]
        nb = nb.replace(f'(uuid "{block_uuid(nb)}")', f'(uuid "{block_uuid(ob)}")', 1)
        angle = placed[ref]["kicad_rot"]
        nb = copy_props(ob, nb, angle)
        drop = ("MP",) if ref in RV_MP else s7_symbol.DROP_PINS if ref == "S7" else ()
        nb = copy_units(ob, nb, drop)      # S7: pins 1 and 5 left the symbol (R16), Task 5a review fix a
        out_blocks.append(nb)
    text2 = remove_blocks(text, {block_uuid(b) for b in old_blocks.values()})
    text2 = insert_after_last(text2, "footprint", out_blocks)
    pathlib.Path(pcb).write_text(text2)
    shutil.rmtree(tmpd, ignore_errors=True)
    report["placement"] = placed


def measure(pcb, targets, report):
    """Reload the written PCB: measured pad-to-target distances, nets per pad number, body centre."""
    board = pcbnew.LoadBoard(str(pcb))
    out = {}
    for ref, d in report["placement"].items():
        fp = board.FindFootprintByReference(ref)
        tg = targets[ref]
        cand = [p for p in fp.Pads() if p.GetProperty() != pcbnew.PAD_PROP_MECHANICAL]
        pads = []   # the placed pad for every fit pad: same number, same local position
        for num, lx, ly in d["local_pads"]:
            hit = [p for p in cand if p.GetNumber() == num
                   and math.hypot(mm(p.GetFPRelativePosition().x) - lx, mm(p.GetFPRelativePosition().y) - ly) < 1e-3]
            if len(hit) != 1:
                raise SystemExit(f"{ref}: fit pad {num!r} at ({lx},{ly}) not found once on the board")
            pads.append(hit[0])
        dist = [math.hypot(mm(pads[i].GetPosition().x) - tg[j][0], mm(pads[i].GetPosition().y) - tg[j][1])
                for i, _, j in d["pairs"]]
        a = math.radians(fp.GetOrientationDegrees())
        cx, cy = d["centre_local"]
        bx = mm(fp.GetPosition().x) + cx * math.cos(a) + cy * math.sin(a)
        by = mm(fp.GetPosition().y) - cx * math.sin(a) + cy * math.cos(a)
        ox, oy = d["centre_orig"]
        out[ref] = dict(measured_max=max(dist), pos=[mm(fp.GetPosition().x), mm(fp.GetPosition().y)],
                        orient=fp.GetOrientationDegrees(), centre=[bx, by],
                        centre_offset=[bx - ox, by - oy], centre_dist=math.hypot(bx - ox, by - oy),
                        nets={p.GetNumber(): p.GetNetname() for p in fp.Pads() if p.GetNumber()},
                        unnumbered_nets=sorted({p.GetNetname() for p in fp.Pads() if not p.GetNumber()}))
        if abs(out[ref]["measured_max"] - d["max_dev"]) > 0.01:
            raise SystemExit(f"{ref}: measured {out[ref]['measured_max']:.3f} != fit {d['max_dev']:.3f}")
        if any(out[ref]["unnumbered_nets"]):
            raise SystemExit(f"{ref}: an unnumbered pad carries a net")
    report["measured"] = out


# ---------------------------------------------------------------- schematic (text level)
def sym_blocks(text):
    """Top-level symbol instance blocks: (start, end, reference)."""
    out = []
    for m in re.finditer(r"\n\t\(symbol\n", text):
        i = m.start()
        j = text.find("\n\t)", i + 1) + 3
        blk = text[i:j]
        r = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', blk)
        out.append((i, j, r.group(1) if r else None))
    return out


def apply_sch(sch, report):
    text = pathlib.Path(sch).read_text()
    blocks = {r: (i, j) for i, j, r in sym_blocks(text) if r in APPROVED}
    missing = set(APPROVED) - set(blocks)
    if missing:
        raise SystemExit(f"schematic symbols not found: {sorted(missing)}")
    changes = []
    for ref in sorted(blocks, key=lambda r: -blocks[r][0]):      # back to front keeps offsets valid
        i, j = blocks[ref]
        blk = text[i:j]
        new = re.sub(r'(\n\t\t\(property "Footprint" )"[^"]*"', r'\1"' + f"{LIB}:{APPROVED[ref][1]}" + '"', blk, 1)
        if ref in RV_MP:
            if '(lib_id "Device:R_Potentiometer_MountingPin")' not in new:
                raise SystemExit(f"{ref}: not a R_Potentiometer_MountingPin symbol")
            new = new.replace('(lib_id "Device:R_Potentiometer_MountingPin")', '(lib_id "Device:R_Potentiometer")', 1)
            new, k = re.subn(r'\n\t\t\(pin "MP"\n\t\t\t\(uuid "[^"]*"\)\n\t\t\)', "", new)
            if k != 1:
                raise SystemExit(f"{ref}: MP pin entry not found exactly once")
        if ref == "S7":                                   # ruling R16: L203 project symbol, no pins 1 / 5
            old_id = f'(lib_id "{s7_symbol.LIB_NICK}:{s7_symbol.OLD}")'
            if old_id not in new:
                raise SystemExit("S7: not an EG2301B symbol")
            new = new.replace(old_id, f'(lib_id "{s7_symbol.LIB_NICK}:{s7_symbol.NEW}")', 1)
            for num in s7_symbol.DROP_PINS:
                new, k = re.subn(r'\n\t\t\(pin "' + num + r'"\n\t\t\t\(uuid "[^"]*"\)\n\t\t\)', "", new)
                if k != 1:
                    raise SystemExit(f"S7: pin {num} entry not found exactly once")
        if new == blk:
            raise SystemExit(f"{ref}: nothing changed")
        text = text[:i] + new + text[j:]
        changes.append(ref)
    if '(lib_id "Device:R_Potentiometer_MountingPin")' not in text:
        m = re.search(r'\n\t\t\(symbol "Device:R_Potentiometer_MountingPin"\n', text)
        if m:
            end = text.find("\n\t\t)", m.start() + 1) + 4
            text = text[:m.start()] + text[end:]
            changes.append("lib_symbols: removed Device:R_Potentiometer_MountingPin")
    if '\n\t\t(symbol "Device:R_Potentiometer"\n' not in text:
        raise SystemExit("Device:R_Potentiometer missing from lib_symbols")
    # S7: cache the new symbol next to EG2301B, then drop EG2301B if nothing uses it any more
    i, j = s7_symbol.find_symbol(text, f"{s7_symbol.LIB_NICK}:{s7_symbol.OLD}", "\t\t")
    text = text[:j] + s7_symbol.cache_block(text) + text[j:]
    changes.append(f"lib_symbols: added {s7_symbol.LIB_NICK}:{s7_symbol.NEW}")
    if f'(lib_id "{s7_symbol.LIB_NICK}:{s7_symbol.OLD}")' not in text:
        text = text[:i] + text[j:]
        changes.append(f"lib_symbols: removed {s7_symbol.LIB_NICK}:{s7_symbol.OLD}")
    pathlib.Path(sch).write_text(text)
    report["schematic"] = changes


def main():
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    pcb, sch, bom, tjson = map(pathlib.Path, sys.argv[1:5])
    rep_path = pathlib.Path(sys.argv[5]) if len(sys.argv) > 5 else None
    work = (REPO / "sh101-control").resolve()
    for f in (pcb, sch):
        if f.resolve().parent == work:
            raise SystemExit(f"refusing to edit the working project in place: {f}")
    check_bom(bom)
    targets = json.loads(tjson.read_text())
    report = {}
    apply_pcb(pcb, targets, report)
    measure(pcb, targets, report)
    apply_sch(sch, report)
    if rep_path:
        rep_path.write_text(json.dumps(report, indent=1))
    for ref, d in sorted(report["placement"].items()):
        m = report["measured"][ref]
        print(f"{ref:5s} {d['footprint']:60s} rot={d['kicad_rot']:3d} pos=({d['dx']:.3f},{d['dy']:.3f}) "
              f"pins={d['max_dev']:.3f} measured={m['measured_max']:.3f} axis_err={d['axis_err']:.4f} "
              f"(no-func rot {d['nofunc_kicad_rot']} {d['nofunc_max_dev']:.3f}; old pin fit rot "
              f"{d['pinfit_kicad_rot']} {d['pinfit_max_dev']:.3f})")


if __name__ == "__main__":
    main()
