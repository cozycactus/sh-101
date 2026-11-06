"""Add C63 (2.2u 50V, +5V/GND) and C64 (1u 50V, +14V/GND) to the control schematic.

Positions follow the service-manual sheet that the schematic is drawn over:
C63 stands upright between a +5V bar and ground, left of VR12; C64 lies
horizontally from the existing +14V corner above J5 to ground. Only new text
is inserted; every existing byte is kept.
"""
import re
import sys
import uuid
from pathlib import Path

SCH = Path(sys.argv[1])
STOCK = Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols/Device.kicad_sym")
ROOT_PATH = "/47f03fb7-9faf-4abc-9055-01713f354a2f"
FP = "Capacitor_THT:CP_Radial_D5.0mm_P2.00mm"

s = SCH.read_text()
assert '"C63"' not in s and '"C64"' not in s, "C63/C64 already present"
assert '(symbol "Device:C_Polarized"' not in s


def u():
    return str(uuid.uuid4())


def fmt(v):
    return f"{v:.4f}".rstrip("0").rstrip(".")


def prop(name, value, x, y, hide=False, justify=None, angle=0):
    lines = [f'\t\t(property "{name}" "{value}"', f"\t\t\t(at {fmt(x)} {fmt(y)} {angle})"]
    if hide:
        lines.append("\t\t\t(hide yes)")
    lines += ["\t\t\t(show_name no)", "\t\t\t(do_not_autoplace no)", "\t\t\t(effects",
              "\t\t\t\t(font", "\t\t\t\t\t(size 1.27 1.27)", "\t\t\t\t)"]
    if justify:
        lines.append(f"\t\t\t\t(justify {justify})")
    lines += ["\t\t\t)", "\t\t)"]
    return "\n".join(lines)


def symbol(lib_id, x, y, rot, ref, props, pins, autoplaced=False):
    head = ["\t(symbol", f'\t\t(lib_id "{lib_id}")', f"\t\t(at {fmt(x)} {fmt(y)} {rot})", "\t\t(unit 1)",
            "\t\t(body_style 1)", "\t\t(exclude_from_sim no)", "\t\t(in_bom yes)", "\t\t(on_board yes)",
            "\t\t(in_pos_files yes)", "\t\t(dnp no)"]
    if autoplaced:
        head.append("\t\t(fields_autoplaced yes)")
    head.append(f'\t\t(uuid "{u()}")')
    body = props + [f'\t\t(pin "{p}"\n\t\t\t(uuid "{u()}")\n\t\t)' for p in pins]
    tail = ["\t\t(instances", '\t\t\t(project "sh-101_control_board"', f'\t\t\t\t(path "{ROOT_PATH}"',
            f'\t\t\t\t\t(reference "{ref}")', "\t\t\t\t\t(unit 1)", "\t\t\t\t)", "\t\t\t)", "\t\t)", "\t)"]
    return "\n".join(head + body + tail)


def cap(ref, value, x, y, rot, ref_at, val_at, ref_just=None, val_just=None):
    # KiCad stores field angles in the symbol's frame: 90 on a 90-degree symbol reads horizontally.
    # Text sits beside the scan's own printing, not on top of it, so both stay readable.
    return symbol("Device:C_Polarized", x, y, rot, ref, [
        prop("Reference", ref, *ref_at, justify=ref_just, angle=rot),
        prop("Value", value, *val_at, justify=val_just, angle=rot),
        prop("Footprint", FP, x, y, hide=True),
        prop("Datasheet", "", x, y, hide=True),
        prop("Description", "Polarized capacitor", x, y, hide=True),
    ], ["1", "2"])


def plus5(ref, x, y):
    return symbol("sh-101:+5V", x, y, 0, ref, [
        prop("Reference", ref, x, y + 3.81, hide=True),
        prop("Value", "+5V", x, y - 5.08),
        prop("Footprint", "", x, y, hide=True),
        prop("Datasheet", "", x, y, hide=True),
        prop("Description", 'Power symbol creates a global label with name \\"+5V\\"', x, y, hide=True),
    ], ["1"], autoplaced=True)


def gnd(ref, x, y):
    return symbol("power:GNDPWR", x, y, 0, ref, [
        prop("Reference", ref, x, y + 5.08, hide=True),
        prop("Value", "GNDPWR", x - 0.127, y + 3.81, hide=True),
        prop("Footprint", "", x, y + 1.27, hide=True),
        prop("Datasheet", "", x, y + 1.27, hide=True),
        prop("Description", 'Power symbol creates a global label with name \\"GNDPWR\\" , global ground', x, y, hide=True),
    ], ["1"], autoplaced=True)


# --- library symbol: stock Device:C_Polarized, indented one level for lib_symbols
stock = STOCK.read_text()
i = stock.index('\n\t(symbol "C_Polarized"\n') + 1
j = stock.index("\n\t)\n", i) + 4
libsym = stock[i:j].replace('\t(symbol "C_Polarized"', '\t(symbol "Device:C_Polarized"', 1)
libsym = "\n".join("\t" + line if line else line for line in libsym.split("\n")).rstrip("\t")
anchor = s.index('\t\t(symbol "Device:D"\n')  # keep lib_symbols sorted: C, C_Polarized, D
s = s[:anchor] + libsym + s[anchor:]

# --- placement (mm, 1.27 grid)
C63 = (369.57, 280.67)            # pins: + at y 276.86, - at y 284.48
C64 = (631.19, 308.61)            # rot 90: + at x 627.38 (existing +14V corner), - at x 635.00
new_symbols = [
    cap("C63", "2.2u 50V", *C63, 0, (367.67, 279.4), (369.57, 288.29), ref_just="right"),
    cap("C64", "1u 50V", *C64, 90, (643.89, 304.8), (643.89, 307.34)),
    plus5("#PWR041", 369.57, 276.86),
    gnd("#PWR042", 369.57, 284.48),
    gnd("#PWR043", 635.0, 311.15),
]
wire = ("\t(wire\n\t\t(pts\n\t\t\t(xy 635 308.61) (xy 635 311.15)\n\t\t)\n\t\t(stroke (width 0) (type default))\n"
        f'\t\t(uuid "{u()}")\n\t)')
junction = ("\t(junction\n\t\t(at 627.38 308.61)\n\t\t(diameter 0)\n\t\t(color 0 0 0 0)\n"
            f'\t\t(uuid "{u()}")\n\t)')

# junction after the last junction, wire after the last wire, symbols after the last symbol
last_j = [m.end() for m in re.finditer(r"\n\t\(junction\n.*?\n\t\)(?=\n)", s, re.S)][-1]
s = s[:last_j] + "\n" + junction + s[last_j:]
last_w = [m.end() for m in re.finditer(r"\n\t\(wire\n.*?\n\t\)(?=\n)", s, re.S)][-1]
s = s[:last_w] + "\n" + wire + s[last_w:]
k = s.index("\n\t(sheet_instances")
s = s[:k] + "\n" + "\n".join(new_symbols) + s[k:]

SCH.write_text(s)
print("added C63, C64, #PWR041-043, 1 wire, 1 junction, lib symbol Device:C_Polarized")
