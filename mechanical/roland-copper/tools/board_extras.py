"""Task 12c (stdlib): the non-copper board edits that adapt.py (copper only) does not make, applied at text level
to a PCB after adapt.py:

1. the panel standoff holes (panels/standoffs.json, panel plan Task 2): one footprint per standoff, an M3 NPTH
   (3.2 mm hole, no annular ring, the same pad as H1-H7's MountingHole_3.2mm_M3), references SO1..SO8 (not H*, so
   check_fit still sees only the 7 synth-matching holes H1-H7), attribute board_only (not on the schematic: the
   parity check skips it), exclude_from_bom / exclude_from_pos_files;
2. the silkscreen numbers "49" and "56" left from the removed J7 contact row (Task 5h review minor);
3. Ruling R65: resistors whose bodies (F.Fab) clear a neighbour's body by less than 0.1 mm move by the smallest
   step across their axis (MOVES; the copper pipeline moves their pads the same way, pilot12b.load_pads), and the
   courtyard overlaps left between bodies that clear by 0.1 mm or more are excluded by a rule in the project's
   .kicad_dru (R65_RULES, apply_dru), each with its measured body-to-body clearance.

usage: board_extras.py <pcb in> <pcb out>      (in and out may be the same file; re-running changes nothing)
       board_extras.py --dru <project dir>     (adds the R65 rules to <project dir>/*.kicad_dru)
Every other byte stays as it was.
"""
import json
import pathlib
import sys
import uuid as uuidlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from splice import blocks_by_ref, insert_after_last, iter_blocks, remove_blocks  # noqa: E402

REPO = ROOT.parents[1]
STANDOFFS = REPO / "panels" / "standoffs.json"
J7_SILK = {"6f194f82-62b4-4b71-a796-08eebe3e6891": "56", "866cc39f-0690-4d6c-9882-ee5dd94371ea": "49"}
NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "sh-101/task12c/standoffs")

# R65 moves: {ref: (footprint (at) as in the base, (dx, dy) mm)}.  R184 / R185 bodies overlapped by 0.40 mm (2.1 mm
# pitch, D 2.5 mm bodies): R184 goes 0.51 mm left (bodies 0.11 apart; its pads keep 0.60 mm to R186, 0.66 to RV17's
# lug).  R186 / R187 bodies touched (2.5 mm pitch): R186 goes 0.11 mm left (bodies 0.11 apart; 0.57 mm to R184).
# R13 / R14 bodies overlapped by 0.12 mm (2.38 mm pitch): R13 goes 0.23 mm left (bodies 0.11 apart; R14 keeps its
# 5h place by RV10; R13's pads keep 1.02 mm to R14, 1.94 to R198).
MOVES = {"R184": ((362.6, 212.38), (-0.51, 0.0)), "R186": ((362.5, 200.06), (-0.11, 0.0)),
         "R13": ((87.2, 204.28), (-0.23, 0.0))}

# R65 exclusions: (refs, body-to-body clearance mm after the moves, measured on the F.Fab bodies)
# measured on the final board's F.Fab bodies (fix round 1): rectangles as drawn; the TO-92 bodies as their two F.Fab
# arcs (2000 points each, through start / mid / end) closed by the flat side; placed by the footprint's (at x y rot),
# shapely distance.  Q38 / Q39 0.1015 (the reviews read 0.103 and 0.136); RV17 / R184 0.228 (was written 0.24).
R65_PAIRS = [(("R186", "R187"), 0.11), (("R184", "R185"), 0.11), (("RV16", "R183"), 0.124), (("RV18", "R187"), 0.45),
             (("RV17", "R184"), 0.228), (("R13", "R14"), 0.112), (("Q38", "Q39"), 0.102)]


def _r65_rule(a, b, clr):
    return (f'\n# R65: Roland pitch, courtyards overlap, bodies (F.Fab) clear by {clr:.3f} mm - excluded, see task-12c\n'
            f'(rule "R65 courtyard {a} {b}"\n'
            f'  (condition "(A.Reference == \'{a}\' && B.Reference == \'{b}\') || '
            f'(A.Reference == \'{b}\' && B.Reference == \'{a}\')")\n'
            f'  (constraint courtyard_clearance (min 0mm))\n  (severity exclusion))\n')


def apply_dru(text):
    """The project's .kicad_dru with the R65 exclusion rules (once each)."""
    for (a, b), clr in R65_PAIRS:
        if f'(rule "R65 courtyard {a} {b}"' not in text:
            text = text.rstrip("\n") + "\n" + _r65_rule(a, b, clr)
    return text


def move_footprints(text):
    """Apply MOVES to the footprints' own (at x y [rot]); a footprint already moved is left; -> (text, moved)."""
    import re
    done = []
    for ref, ((x0, y0), (dx, dy)) in MOVES.items():
        blk = blocks_by_ref(text, [ref]).get(ref)
        if blk is None:
            raise SystemExit(f"R65 move: no footprint {ref}")
        m = re.search(r'\n\t\t\(at ([-\d.]+) ([-\d.]+)((?: [-\d.]+)?)\)', blk)
        x, y = float(m.group(1)), float(m.group(2))
        if abs(x - (x0 + dx)) < 1e-6 and abs(y - (y0 + dy)) < 1e-6:
            continue
        if abs(x - x0) > 1e-6 or abs(y - y0) > 1e-6:
            raise SystemExit(f"R65 move: {ref} is at {x} {y}, not {x0} {y0}")
        new = blk[:m.start()] + f"\n\t\t(at {round(x0 + dx, 6):g} {round(y0 + dy, 6):g}{m.group(3)})" + blk[m.end():]
        text = text.replace(blk, new)
        done.append(ref)
    return text, done


def _u(*parts):
    return str(uuidlib.uuid5(NS, "/".join(str(p) for p in parts)))


def standoff_block(so):
    sid, x, y, d = so["id"], so["x"], so["y"], so["d"]

    def prop(name, value, at, layer, hide=False, size=1.0, thick=0.15):
        return (f'\n\t\t(property "{name}" "{value}"\n\t\t\t(at {at} 0)\n\t\t\t(layer "{layer}")'
                + ("\n\t\t\t(hide yes)" if hide else "")
                + f'\n\t\t\t(uuid "{_u(sid, name)}")\n\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size {size} {size})'
                  f'\n\t\t\t\t\t(thickness {thick})\n\t\t\t\t)\n\t\t\t)\n\t\t)')
    return (f'\n\t(footprint "MountingHole:MountingHole_3.2mm_M3"\n\t\t(layer "F.Cu")\n\t\t(uuid "{_u(sid)}")'
            f'\n\t\t(at {x} {y})'
            f'\n\t\t(descr "Panel standoff {sid} (panels/standoffs.json): M3 NPTH {d} mm, no annular ring, board only")'
            f'\n\t\t(tags "mountinghole M3 standoff")'
            + prop("Reference", sid, "0 -4.15", "F.Fab", hide=True)
            + prop("Value", "Standoff M3", "0 4.15", "F.Fab", hide=True)
            + prop("Datasheet", "", "0 0", "F.Fab", hide=True, size=1.27)
            + prop("Description", "Panel standoff hole, no connection", "0 0", "F.Fab", hide=True, size=1.27)
            + '\n\t\t(attr board_only exclude_from_pos_files exclude_from_bom)'
            + '\n\t\t(duplicate_pad_numbers_are_jumpers no)'
            + f'\n\t\t(fp_circle\n\t\t\t(center 0 0)\n\t\t\t(end 3.45 0)\n\t\t\t(stroke\n\t\t\t\t(width 0.05)'
              f'\n\t\t\t\t(type solid)\n\t\t\t)\n\t\t\t(fill no)\n\t\t\t(layer "F.CrtYd")\n\t\t\t(uuid "{_u(sid, "crt")}")\n\t\t)'
            + f'\n\t\t(pad "" np_thru_hole circle\n\t\t\t(at 0 0)\n\t\t\t(size {d} {d})\n\t\t\t(drill {d})'
              f'\n\t\t\t(layers "*.Cu" "*.Mask")\n\t\t\t(uuid "{_u(sid, "pad")}")\n\t\t)'
            + '\n\t\t(embedded_fonts no)\n\t)')


def apply(text, standoffs=None):
    """-> (new text, {"silk_removed": [...], "standoffs_added": [...]})."""
    standoffs = json.loads(STANDOFFS.read_text()) if standoffs is None else standoffs
    gone = [u for u in J7_SILK if f'(uuid "{u}")' in text]
    for u in gone:
        blk = next((text[i:j] for i, j in iter_blocks(text, "gr_text") if f'(uuid "{u}")' in text[i:j]), None)
        if blk is None or f'(gr_text "{J7_SILK[u]}"' not in blk:
            raise SystemExit(f"silk text {u} is not the J7 number {J7_SILK[u]}")
    if gone:
        text = remove_blocks(text, gone)
    have = {b for b in (f'(property "Reference" "{so["id"]}"' for so in standoffs) if b in text}
    new = [standoff_block(so) for so in standoffs if f'(property "Reference" "{so["id"]}"' not in have]
    if new:
        text = insert_after_last(text, "footprint", new)
    text, moved = move_footprints(text)
    return text, {"silk_removed": [J7_SILK[u] for u in gone], "moved": moved,
                  "standoffs_added": [so["id"] for so in standoffs if f'(property "Reference" "{so["id"]}"' not in have]}


def main(argv):
    if len(argv) == 2 and argv[0] == "--dru":
        (f,) = pathlib.Path(argv[1]).glob("*.kicad_dru")
        f.write_text(apply_dru(f.read_text()))
        print(f"R65 rules in {f}")
        return
    if len(argv) != 2:
        raise SystemExit(__doc__)
    src, dst = pathlib.Path(argv[0]), pathlib.Path(argv[1])
    text, rep = apply(src.read_text())
    dst.write_text(text)
    print(json.dumps(rep))


if __name__ == "__main__":
    main(sys.argv[1:])
