"""Task 12c (stdlib): the non-copper board edits that adapt.py (copper only) does not make, applied at text level
to a PCB after adapt.py:

1. the panel standoff holes (panels/standoffs.json, panel plan Task 2): one footprint per standoff, an M3 NPTH
   (3.2 mm hole, no annular ring, the same pad as H1-H7's MountingHole_3.2mm_M3), references SO1..SO8 (not H*, so
   check_fit still sees only the 7 synth-matching holes H1-H7), attribute board_only (not on the schematic: the
   parity check skips it), exclude_from_bom / exclude_from_pos_files;
2. the silkscreen numbers "49" and "56" left from the removed J7 contact row (Task 5h review minor).

usage: board_extras.py <pcb in> <pcb out>      (in and out may be the same file; re-running changes nothing)
Every other byte stays as it was.
"""
import json
import pathlib
import sys
import uuid as uuidlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from splice import insert_after_last, iter_blocks, remove_blocks  # noqa: E402

REPO = ROOT.parents[1]
STANDOFFS = REPO / "panels" / "standoffs.json"
J7_SILK = {"6f194f82-62b4-4b71-a796-08eebe3e6891": "56", "866cc39f-0690-4d6c-9882-ee5dd94371ea": "49"}
NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "sh-101/task12c/standoffs")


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
    return text, {"silk_removed": [J7_SILK[u] for u in gone],
                  "standoffs_added": [so["id"] for so in standoffs if f'(property "Reference" "{so["id"]}"' not in have]}


def main(argv):
    if len(argv) != 2:
        raise SystemExit(__doc__)
    src, dst = pathlib.Path(argv[0]), pathlib.Path(argv[1])
    text, rep = apply(src.read_text())
    dst.write_text(text)
    print(json.dumps(rep))


if __name__ == "__main__":
    main(sys.argv[1:])
