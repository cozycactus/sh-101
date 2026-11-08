"""Task 14 + 1U panel plan Task 2 (user decisions 2026-11-08): the 1U tile's headers and buttons.

    python3 tools/task14_sch.py <tile_dir>

Tile J1 pin k = synth Rev-A J7 contact 48+k (LED lines, nets SWB_J7_49..56); tile J2 pin k = synth J8 contact k
(switch lines, nets SWB_J8_1..8).  Both cables are straight 1x8 2.54 mm female-female cables (pin k = pin k).

Text-level edit of <tile_dir>/sh101-sw-1u.kicad_sch; everything else stays byte-identical:
  - (original Task 14 sheet only) lib symbol Conn_02x08_Odd_Even -> Conn_01x08, the J1 instance -> J1 and J2, the 16
    connector-side SWB_ labels move onto the new pins, the ribbon note and title comment are reworded;
  - J1, J2: straight 1x8 header Wurth 61300811121 on B.Cu (Footprint, Datasheet, Description, MPN);
  - SW8..SW14: footprint with the black cap, MPN B3F-4050, Note with the B32-1310 cap.
"""
import re
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CTL_SCH = REPO / "sh101-control" / "sh-101_control_board.kicad_sch"
FP = "Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical"
MPN = "61300811121"
DS = "https://www.we-online.com/components/products/datasheet/61300811121.pdf"
OLD_FP, OLD_MPN = "sh-101:PinHeader_1x08_P2.54mm_Horizontal_Mirror", "61300811021"
OLD_DS = "https://www.we-online.com/components/products/datasheet/61300811021.pdf"
SW_FP_OLD, SW_FP = "sh-101:SW_SPST_Omron_B3F-40xx_white_cap", "sh-101:SW_SPST_Omron_B3F-40xx_black_cap"
SW_MPN, SW_NOTE = "B3F-4050", "Cap: Omron B32-1310, black, 12 x 12 mm"
J1_AT, J2_AT = (119.38, 147.32), (149.86, 147.32)       # pin k at (x - 5.08, y - 7.62 + 2.54 (k - 1))
NS = uuid.UUID("6a1f4c2e-3b7d-4f51-9a0c-1d2e3f405162")    # uuid5 namespace: reruns give the same uuids


def block(text, start):
    """End index (exclusive) of the s-expression that opens at text[start]."""
    d = 0
    for j in range(start, len(text)):
        if text[j] == "(":
            d += 1
        elif text[j] == ")":
            d -= 1
            if d == 0:
                return j + 1
    raise ValueError("unbalanced")


def lib_block(text, name):
    i = text.index(f'\t\t(symbol "{name}"\n')
    return i, block(text, text.index("(", i))


def prop(name, val, at, hide=True):
    h = "\t\t\t(hide yes)\n" if hide else ""
    return (f'\t\t(property "{name}" "{val}"\n\t\t\t(at {at[0]:g} {at[1]:g} 0)\n{h}\t\t\t(show_name no)\n'
            f'\t\t\t(do_not_autoplace no)\n\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1.27 1.27)\n'
            f'\t\t\t\t)\n\t\t\t)\n\t\t)\n')


def instance(ref, at, sym_uuid, pin_uuids, cable):
    x, y = at
    s = (f'\t(symbol\n\t\t(lib_id "Connector_Generic:Conn_01x08")\n\t\t(at {x:g} {y:g} 0)\n\t\t(unit 1)\n'
         f'\t\t(body_style 1)\n\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n'
         f'\t\t(in_pos_files yes)\n\t\t(dnp no)\n\t\t(uuid "{sym_uuid}")\n')
    s += prop("Reference", ref, (x, y - 12.7), hide=False)
    s += prop("Value", "Conn_01x08", (x, y + 15.24), hide=False)
    s += prop("Footprint", FP, at)
    s += prop("Datasheet", DS, at)
    s += prop("Description", "Generic connector, single row, 01x08. " + cable, at)
    s += prop("MPN", MPN, at)
    for k in range(8):
        s += f'\t\t(pin "{k + 1}"\n\t\t\t(uuid "{pin_uuids[k]}")\n\t\t)\n'
    s += (f'\t\t(instances\n\t\t\t(project "sh101-sw-1u"\n\t\t\t\t(path "/f1b6185a-aff9-5f42-ba65-bb11a2a3c80d"\n'
          f'\t\t\t\t\t(reference "{ref}")\n\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n')
    return s


def edit(text, ctl_text):
    # 1. lib symbol
    i, j = lib_block(text, "Connector_Generic:Conn_02x08_Odd_Even")
    ci, cj = lib_block(ctl_text, "Connector_Generic:Conn_01x08")
    text = text[:i] + ctl_text[ci:cj] + text[j:]
    # 2. J1 instance -> J1 + J2
    i = text.index('\t(symbol\n\t\t(lib_id "Connector_Generic:Conn_02x08_Odd_Even")')
    j = block(text, i + 1)
    old = text[i:j]
    j1_uuid = re.search(r'\n\t\t\(uuid "([^"]+)"\)', old).group(1)
    pins = dict(re.findall(r'\(pin "(\d+)"\n\t\t\t\(uuid "([^"]+)"\)', old))
    j1_pins = [pins[str(k)] for k in range(1, 9)]
    j2_pins = [str(uuid.uuid5(NS, f"J2.{k}")) for k in range(1, 9)]
    new = (instance("J1", J1_AT, j1_uuid, j1_pins, "Cable to synth Rev-A J7 (contacts 49-56, LED lines): "
                    f"pin k = J7 contact 48+k. Wurth {MPN}, straight, on B.Cu.")
           + instance("J2", J2_AT, str(uuid.uuid5(NS, "J2")), j2_pins, "Cable to synth Rev-A J8 (contacts 1-8, "
                      f"switch lines): pin k = J8 contact k. Wurth {MPN}, straight, on B.Cu."))
    text = text[:i] + new + text[j + 1:] if text[j] == "\n" else text[:i] + new + text[j:]
    # 3. connector-side labels (those after the J2 instance)
    tail_at = text.index(new) + len(new)
    head, tail = text[:tail_at], text[tail_at:]

    def move(m):
        name = m.group(1)
        if name.startswith("SWB_J7_"):
            k, at = int(name[7:]) - 48, J1_AT
        else:
            k, at = int(name[7:]), J2_AT
        x, y = at[0] - 5.08, at[1] - 7.62 + 2.54 * (k - 1)
        return (f'\t(label "{name}"\n\t\t(at {x:.2f} {y:.2f} 180)\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n'
                f'\t\t\t)\n\t\t\t(justify right bottom)\n\t\t)\n')
    tail, n = re.subn(r'\t\(label "(SWB_J[78]_\d+)"\n\t\t\(at [^)]*\)\n\t\t\(effects\n\t\t\t\(font\n\t\t\t\t\(size 1.27 '
                      r'1.27\)\n\t\t\t\)\n\t\t\t\(justify (?:left|right) bottom\)\n\t\t\)\n', move, tail)
    if n != 16:
        raise SystemExit(f"expected 16 connector labels, found {n}")
    text = head + tail
    # 4. note and title block
    old_note = '(text "to the control board: sh101-control J20 (16-way IDC ribbon, pin k = pin k)"'
    new_note = ('(text "J1: cable to synth Rev-A J7 (pin k = J7 contact 48+k); J2: cable to synth Rev-A J8 '
                '(pin k = J8 contact k); two 1x8 2.54 mm cables, pin k = pin k"')
    assert text.count(old_note) == 1
    text = text.replace(old_note, new_note)
    old_c = '(comment 2 "J1 pin k = sh101-control J20 pin k (16-way ribbon)")'
    assert text.count(old_c) == 1
    text = text.replace(old_c, '(comment 2 "J1 = synth J7.49-56, J2 = synth J8.1-8 (two 1x8 cables, pin k = pin k)")')
    return text


def retarget(text):
    """Headers J1, J2 -> straight (Task 14 sheet to the 2026-11-08 parts); buttons -> B3F-4050 with the B32-1310 cap."""
    for ref in ("J1", "J2"):
        i = text.index(f'(property "Reference" "{ref}"')
        i = text.rindex("\t(symbol\n", 0, i)
        j = block(text, i + 1)
        b = (text[i:j].replace(f'"Footprint" "{OLD_FP}"', f'"Footprint" "{FP}"')
             .replace(f'"Datasheet" "{OLD_DS}"', f'"Datasheet" "{DS}"')
             .replace(f'"MPN" "{OLD_MPN}"', f'"MPN" "{MPN}"')
             .replace(f"Wurth {OLD_MPN}, right angle, on B.Cu.", f"Wurth {MPN}, straight, on B.Cu."))
        assert f'"Footprint" "{FP}"' in b and f'"MPN" "{MPN}"' in b, ref
        text = text[:i] + b + text[j:]
    n = 0
    for k in range(8, 15):
        i = text.index(f'(property "Reference" "SW{k}"')
        i = text.rindex("\t(symbol\n", 0, i)
        j = block(text, i + 1)
        b = text[i:j].replace(f'"Footprint" "{SW_FP_OLD}"', f'"Footprint" "{SW_FP}"')
        assert f'"Footprint" "{SW_FP}"' in b, k
        at = re.search(r'\(at ([0-9.]+) ([0-9.]+) -?[0-9.]+\)\n\t\t\(unit', b)
        if '"MPN"' not in b:
            pos = (float(at.group(1)), float(at.group(2)))
            pin = b.index('\t\t(pin "1"')
            b = b[:pin] + prop("MPN", SW_MPN, pos) + prop("Note", SW_NOTE, pos) + b[pin:]
        text = text[:i] + b + text[j:]
        n += 1
    assert n == 7
    return text


if __name__ == "__main__":
    sch = Path(sys.argv[1]) / "sh101-sw-1u.kicad_sch"
    t = sch.read_text()
    if "Conn_02x08_Odd_Even" in t:
        t = edit(t, CTL_SCH.read_text())
    sch.write_text(retarget(t))
    print("edited", sch)
