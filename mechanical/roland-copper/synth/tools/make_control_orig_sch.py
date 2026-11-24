"""Task C-3 / C-3b: schematic `control orig` from the current control board -- wire pads P# instead of the ribbon pin
headers, S1 POWER back on the board (C&K L202011MS02Q, DPDT, R19), Roland fixing holes CMH1..CMH18 instead of H1..H7.

    python tools/make_control_orig_sch.py [--force]

Text-level edit of sh101-control/sh-101_control_board.kicad_sch (read only; CLAUDE.md: inserts and replacements only, all
other text byte for byte as it was):
- every symbol block J1, J2, J4, J5, J6, J11 is replaced by its P<n> blocks (one-pin symbol sh101-rb:P_wire,
  data/control/wire_pads.json: `control_pin` "J1.k" -> P<roland_no>). Each P pin lands exactly on the removed connector pin's
  connection point, so every wire that touched the connector pin now touches the P pin: same net, same neighbours. The P body
  takes the place of the connector body (same rotation and mirror) -- the same construction as make_orig_sch.py (Task 6b);
- KiCad names an unnamed net after a pin on it; the 40 nets named after a removed connector ("Net-(J1-Pin_3)") get a global
  label with that name on the P pin, so every net name of the current control stays;
- S1 POWER (page 9, upper half; scan/region_A.json): the sheet draws three ganged changeover poles, poles 2 and 3 in
  parallel. Task C-3b (user decisions R18 / R19): the part is C&K L202011MS02Q, a DPDT slide switch, so poles 2 and 3 of
  the sheet become the ONE pole 2 of the DPDT (4 A per pole). Symbol sh101-rb:SW_DPDT_slide (two units, one per pole, C&K
  pin numbers: pole 1 = 1 / 2 / 3, pole 2 = 4 / 5 / 6, commons 2 and 5, ON throws 3 and 6 = the side the actuator is
  thrown to), footprint sh101-rb:SW_CK_L202 (both written to synth/lib by this generator). Pole 1: common 2 -> P1, ON
  throw 3 -> P2. Pole 2: common 5 -> P5, ON throw 6 -> P6. OFF throws 1 and 4: no wire (no-connect flags, as the upper
  throws on the sheet). The units stand over poles 1 and 3 of the scan underlay: the current control still holds the wires
  that went from S1 to J1.5 (y 306.07) and J1.6 (x 87.63), pole 2 is put on their loose ends. P1 / P2 had no wire left:
  local labels join them to pole 1;
- H1..H7 (current control fixing holes) are replaced by CMH1..CMH18 (Roland fixing holes, Task C-0,
  data/control/outline_mm.json `mounting_holes`, diameter 3.2 mm estimate) in two rows below the sheet drawing;
- lib_symbols gets sh101-rb:P_wire (as Task 6b) and sh101-rb:SW_DPDT_slide.
No other part, wire or value changes.

Project files: .kicad_pro (control project, new name; board design settings and net classes from sh101-synth-rb-orig),
.kicad_dru (copy of sh101-synth-rb-euro, not orig: orig's synth scan rules are not control's), fp-lib-table / sym-lib-table (lib/ + sh101-rb).
Library files (Task C-3b, synth/lib): sh101-rb.pretty/SW_CK_L202.kicad_mod (written whole) and the symbol SW_DPDT_slide
appended to sh101-rb.kicad_sym (the symbols already there are not touched; a present block must be byte-equal).
The C-3 project-local library (sh101-control-orig.kicad_sym, sh101-control-orig.pretty/SW_3PDT_TBD.kicad_mod, a 3PDT
placeholder) is no longer used; --force removes those two stale files.
adaptations.md is written by hand. Refuses to overwrite without --force.
"""
import argparse
import hashlib
import json
import pathlib
import re
import sys
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from make_orig_sch import (P_WIRE_LIB, class_dru, TEXT_DIR, apply, font_effects, line_span, num, parse,  # noqa: E402
                           pin_abs_positions, prop, transform)

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
SRC_DIR = REPO / "sh101-control"
SRC_NAME = "sh-101_control_board"
SRC = SRC_DIR / f"{SRC_NAME}.kicad_sch"
NAME = "sh101-control-orig"
OUT = REPO / NAME
RB_ORIG = REPO / "sh101-synth-rb-orig"
RB_EURO = REPO / "sh101-synth-rb-euro"
WIRE_PADS = SYNTH / "data" / "control" / "wire_pads.json"
OUTLINE = SYNTH / "data" / "control" / "outline_mm.json"
NS = uuid.UUID("c3a1f0d2-7b45-4e8a-9c61-2d0e5b7a3f18")     # uuid5(NS, "control-orig:<id>"): stable ids

ROOT_UUID = "47f03fb7-9faf-4abc-9055-01713f354a2f"      # root sheet of the control schematic
PROJECT = "sh-101_control_board"                        # instance project name of every control symbol
CONNECTORS = ("J1", "J2", "J4", "J5", "J6", "J11")
HOLES = tuple(f"H{i}" for i in range(1, 8))
RB_LIB = SYNTH / "lib"
RB_SYM = RB_LIB / "sh101-rb.kicad_sym"
RB_FP_DIR = RB_LIB / "sh101-rb.pretty"
S1_SYM = "SW_DPDT_slide"
S1_FP_NAME = "SW_CK_L202"
S1_LIB_ID = f"sh101-rb:{S1_SYM}"
S1_FP = f"sh101-rb:{S1_FP_NAME}"
S1_VALUE = "L202011MS02Q"
S1_STATUS = ("selected (R19): C&K L202011MS02Q, DPDT ON-ON, 4 A @ 28 V DC per pole; poles 2 and 3 of the sheet (in "
             "parallel) are pole 2 of the DPDT (R18)")
S1_SUPPLY = ("DigiKey L202011MS02Q: Active, 4401 in stock, USD 6.82 (product page 15 Nov 2026, Task S1-alt2); "
             "Mouser: not read (HTTP 403); check stock on the product page before ordering")
STALE_LOCAL = (f"{NAME}.kicad_sym", f"{NAME}.pretty/SW_3PDT_TBD.kicad_mod")   # Task C-3 placeholder library

# S1 geometry (sheet mm). Units mirrored about the vertical axis (common on the right, throws on the left, as on the scan).
# Unit 1 (pole 1) stands over pole 1 of the scan, unit 2 (pole 2 = poles 2 + 3 of the sheet) over pole 3 of the scan.
S1_X = 92.71
S1_UNITS = {1: 285.75, 2: 306.07}                        # unit -> centre y
# lib pins of unit k: A = 3k-2 (upper throw, OFF), COM = 3k-1, B = 3k (lower throw, ON) -- C&K L202 numbers 1..6
NET_LABELS = {"P1": "POWER_1C", "P2": "POWER_1ON", "P5": "POWER_9V_IN", "P6": "POWER_9V_ON"}


def uid(key):
    return str(uuid.uuid5(NS, f"control-orig:{key}"))


def s1_pins(unit):
    """{pin number: (x, y)} of S1 unit `unit` on the sheet (mirror y: lib x -> -x, lib y up -> screen y down)."""
    cy = S1_UNITS[unit]
    a, c, b = 3 * unit - 2, 3 * unit - 1, 3 * unit
    return {str(a): (round(S1_X - 5.08, 3), round(cy - 2.54, 3)),
            str(c): (round(S1_X + 5.08, 3), round(cy, 3)),
            str(b): (round(S1_X - 5.08, 3), round(cy + 2.54, 3))}


# ----------------------------------------------------------------------------------------------- library texts

def _pin(num_, x, y, ang, name, ind):
    t = "\t" * ind
    fe = font_effects(ind + 2)
    return (f"{t}(pin passive line\n{t}\t(at {num(x)} {num(y)} {ang})\n{t}\t(length 2.54)\n"
            f"{t}\t(name \"{name}\"\n{fe}{t}\t)\n{t}\t(number \"{num_}\"\n{fe}{t}\t)\n{t})\n")


def _lib_prop(name, value, x, y, ind, hide=False):
    t = "\t" * ind
    return (f"{t}(property \"{name}\" \"{value}\"\n{t}\t(at {num(x)} {num(y)} 0)\n" + font_effects(ind + 1, hide=hide)
            + f"{t})\n")


def dpdt_symbol(name, ind):
    """SW_DPDT_slide: two SPDT units of one part (graphics of KiCad Switch:SW_SPDT without the box, lever at A = OFF).
    Unit k: pin 3k-2 = A (OFF throw), 3k-1 = C (common), 3k = B (ON throw) -- C&K L202 terminal numbers."""
    t = "\t" * ind
    s = (f"{t}(symbol \"{name}\"\n{t}\t(pin_names\n{t}\t\t(offset 0)\n{t}\t\t(hide yes)\n{t}\t)\n"
         f"{t}\t(exclude_from_sim no)\n{t}\t(in_bom yes)\n{t}\t(on_board yes)\n")
    s += _lib_prop("Reference", "S", 0, 5.08, ind + 1)
    s += _lib_prop("Value", S1_SYM, 0, -5.08, ind + 1)
    s += _lib_prop("Footprint", S1_FP, 0, 0, ind + 1, hide=True)
    s += _lib_prop("Datasheet", "", 0, 0, ind + 1, hide=True)
    s += _lib_prop("Description", "Slide switch DPDT ON-ON (C&K L202), one unit per pole; pins 1/4 and 3/6 throws, 2/5 "
                   "commons; contacts make on the side the actuator is thrown to (3/6)", 0, 0, ind + 1, hide=True)
    s += _lib_prop("ki_keywords", "switch slide DPDT C&K L202", 0, 0, ind + 1, hide=True)
    short = name.split(":")[-1]
    g = "\t" * (ind + 2)

    def circle(x, y):
        return (f"{g}(circle\n{g}\t(center {num(x)} {num(y)})\n{g}\t(radius 0.4572)\n{g}\t(stroke\n{g}\t\t(width 0)\n"
                f"{g}\t\t(type default)\n{g}\t)\n{g}\t(fill\n{g}\t\t(type none)\n{g}\t)\n{g})\n")
    s += f"{t}\t(symbol \"{short}_0_1\"\n"
    s += circle(-2.032, 0)
    s += (f"{g}(polyline\n{g}\t(pts\n{g}\t\t(xy -1.651 0.254) (xy 1.651 2.286)\n{g}\t)\n{g}\t(stroke\n{g}\t\t(width 0)\n"
          f"{g}\t\t(type default)\n{g}\t)\n{g}\t(fill\n{g}\t\t(type none)\n{g}\t)\n{g})\n")
    s += circle(2.032, 2.54) + circle(2.032, -2.54)
    s += f"{t}\t)\n"
    for k in (1, 2):
        s += f"{t}\t(symbol \"{short}_{k}_1\"\n"
        s += _pin(3 * k - 2, 5.08, 2.54, 180, f"A{k}", ind + 2)
        s += _pin(3 * k - 1, -5.08, 0, 0, f"C{k}", ind + 2)
        s += _pin(3 * k, 5.08, -2.54, 180, f"B{k}", ind + 2)
        s += f"{t}\t)\n"
    s += f"{t}\t(embedded_fonts no)\n{t})\n"
    return s


def rb_sym_text(current):
    """sh101-rb.kicad_sym with SW_DPDT_slide appended before the closing paren (prior symbols untouched); a block that is
    already there must be byte-equal to the generated one."""
    block = dpdt_symbol(S1_SYM, 1)
    if f'(symbol "{S1_SYM}"' in current:
        assert current.count(block) == 1, f"{RB_SYM}: {S1_SYM} differs from the generator"
        return current
    close = current.rstrip().rfind(")")
    assert current[close:].strip() == ")", "unexpected end of the symbol library"
    return current[:close] + block + current[close:]


# C&K L-series data sheet (local copy mechanical/datasheets/ck-l-series/ck-l-series.pdf, Revised VL 06/03/25, page 2
# "MS PC Thru-hole, 2 Position Models, L202011MS02Q (DPDT)" and page 3 "Terminations 02"), inches (mm):
L202 = {
    "body_len": 19.1,        # .752 along the travel
    "body_wid": 10.8,        # .425 across
    "body_h": 7.32,          # .288 housing height
    "standoff": 1.78,        # 2x .07: two feet at the ends, below the housing (housing floor 1.78 above the board)
    "pin_len": 5.74,         # .226 from the housing floor to the terminal tip
    "row_pitch": 0.181 * 25.4,   # 4.6 along the travel (3 terminals per column)
    "col_pitch": 0.225 * 25.4,   # 5.72 between the two columns
    "hole": 1.651,           # .065 recommended P.C. MOUNT hole
    "term_tip": (1.27, 0.51),    # .050 x .020 terminal tip (page 3)
    "term_shoulder": 2.03,   # .080
    "act_h": 5.08,           # actuator 01: .200 above the housing top
    "act_len": 5.08,         # .20 actuator along the travel
    "act_wid": 3.18,         # .125 actuator across
    "travel": 3.81,          # .15
}
L202_PAD = 2.4               # as sh-101:SW_Slide_CK_L102011MS02Q_SPDT (ring 0.375 mm)


def l202_pads():
    """{pad: (x, y)} of SW_CK_L202 (origin = body centre = actuator mid-travel; travel along y as the other L-series
    footprints of the project). Column numbering as sh-101:SW_Slide_CK_L102011MS02Q_SPDT: right column 3, 2, 1 from top
    to bottom, left column 6, 5, 4; the two poles are identical, so which column is 1-3 does not matter electrically.
    Terminals 3 and 6 (ON) are at -y: the actuator thrown to -y joins 2-3 and 5-6."""
    cx, ry = L202["col_pitch"] / 2, L202["row_pitch"]
    return {"1": (cx, ry), "2": (cx, 0.0), "3": (cx, -ry), "4": (-cx, ry), "5": (-cx, 0.0), "6": (-cx, -ry)}


def l202_footprint():
    d = L202
    bx, by = d["body_wid"] / 2, d["body_len"] / 2
    ax, ay = d["act_wid"] / 2, (d["act_len"] + d["travel"]) / 2
    top = d["standoff"] + d["body_h"]
    descr = (f"C&K L202011MS02Q slide switch DPDT ON-ON (S1 POWER of control orig, Task C-3b, R19), PC thru-hole MS 02; "
             f"origin = body centre = actuator mid-travel, travel along Y. Data sheet: C&K L Series (Littelfuse, revised "
             f"VL 06/03/25; local mechanical/datasheets/ck-l-series/ck-l-series.pdf) p.2 'MS PC Thru-hole, 2 Position "
             f"Models': body .752 x .425 (19.1 x 10.8), housing .288 (7.32) high on two .07 (1.78) feet, terminals 2 "
             f"columns .225 (5.72) x 3 rows .181 (4.6), recommended holes .065 (1.65) dia, terminal tip .050 x .020 "
             f"(1.27 x 0.51), length .226 (5.74) below the housing; actuator 01 .200 (5.08) above the housing, .20 x .125 "
             f"(5.08 x 3.18), travel .15 (3.81). Housing top {top:.2f} mm, actuator top {top + d['act_h']:.2f} mm above "
             f"the board. DPDT: commons 2 and 5, contacts make on the side the actuator is thrown to: -Y end (3, 6) = ON. "
             f"Pad numbering and 2.4 mm pads as sh-101:SW_Slide_CK_L102011MS02Q_SPDT. No 3D model.")
    t = "\t"

    def line(a, b, layer, w):
        return (f"{t}(fp_line\n{t}\t(start {num(a[0])} {num(a[1])})\n{t}\t(end {num(b[0])} {num(b[1])})\n{t}\t(stroke\n"
                f"{t}\t\t(width {num(w)})\n{t}\t\t(type solid)\n{t}\t)\n{t}\t(layer \"{layer}\")\n{t})\n")

    def rect(a, b, layer, w):
        return (f"{t}(fp_rect\n{t}\t(start {num(a[0])} {num(a[1])})\n{t}\t(end {num(b[0])} {num(b[1])})\n{t}\t(stroke\n"
                f"{t}\t\t(width {num(w)})\n{t}\t\t(type solid)\n{t}\t)\n{t}\t(fill no)\n{t}\t(layer \"{layer}\")\n{t})\n")

    def text(kind, name, value, xy, layer, size=1.0, th=0.15):
        head = f"{t}(property \"{name}\" \"{value}\"" if kind == "property" else f"{t}(fp_text user \"{value}\""
        return (f"{head}\n{t}\t(at {num(xy[0])} {num(xy[1])} 0)\n{t}\t(layer \"{layer}\")\n{t}\t(effects\n{t}\t\t(font\n"
                f"{t}\t\t\t(size {num(size)} {num(size)})\n{t}\t\t\t(thickness {num(th)})\n{t}\t\t)\n{t}\t)\n{t})\n")
    s = (f"(footprint \"{S1_FP_NAME}\"\n{t}(version 20241229)\n{t}(generator \"task_C3b\")\n{t}(layer \"F.Cu\")\n"
         f"{t}(descr \"{descr}\")\n{t}(tags \"slide switch C&K L202 DPDT ON-ON SH-101 POWER\")\n")
    s += text("property", "Reference", "REF**", (0, -(by + 2.0)), "F.SilkS")
    s += text("property", "Value", S1_FP_NAME, (0, by + 1.3), "F.Fab")
    s += f"{t}(attr through_hole)\n{t}(duplicate_pad_numbers_are_jumpers no)\n"
    sx, sy = bx + 0.12, by + 0.12
    for a, b in (((sx, -sy), (-sx, -sy)), ((-sx, -sy), (-sx, sy)), ((-sx, sy), (sx, sy)), ((sx, sy), (sx, -sy))):
        s += line(a, b, "F.SilkS", 0.12)
    # silk arrow above the body: the ON end (-y)
    s += line((-1.0, -(sy + 0.3)), (0.0, -(sy + 0.9)), "F.SilkS", 0.12)
    s += line((0.0, -(sy + 0.9)), (1.0, -(sy + 0.3)), "F.SilkS", 0.12)
    s += rect((-(bx + 0.25), -(by + 0.25)), (bx + 0.25, by + 0.25), "F.CrtYd", 0.05)
    s += rect((-bx, -by), (bx, by), "F.Fab", 0.1)
    s += rect((-ax, -ay), (ax, ay), "F.Fab", 0.1)
    s += text("user", "", "ON", (0, -(ay + 0.9)), "F.Fab", 0.8, 0.12)
    s += text("user", "", "${REFERENCE}", (0, 0), "F.Fab")
    for n, (x, y) in sorted(l202_pads().items()):
        shape = "rect" if n == "1" else "circle"
        s += (f"{t}(pad \"{n}\" thru_hole {shape}\n{t}\t(at {num(round(x, 4))} {num(round(y, 4))})\n"
              f"{t}\t(size {num(L202_PAD)} {num(L202_PAD)})\n{t}\t(drill {num(d['hole'])})\n{t}\t(layers \"*.Cu\" \"*.Mask\")\n"
              f"{t}\t(remove_unused_layers no)\n{t})\n")
    return s + f"{t}(embedded_fonts no)\n)\n"


def lib_files():
    """{path: bytes} of the two library files this generator owns or extends (synth/lib)."""
    return {RB_FP_DIR / f"{S1_FP_NAME}.kicad_mod": l202_footprint().encode(),
            RB_SYM: rb_sym_text(RB_SYM.read_text()).encode()}


# ----------------------------------------------------------------------------------------------- schematic blocks

def instances(ref, unit=1):
    return (f"\t\t(instances\n\t\t\t(project \"{PROJECT}\"\n\t\t\t\t(path \"/{ROOT_UUID}\"\n"
            f"\t\t\t\t\t(reference \"{ref}\")\n\t\t\t\t\t(unit {unit})\n\t\t\t\t)\n\t\t\t)\n\t\t)\n")


def p_block(pad, sym, pin_xy):
    """P<n> whose pin end sits on `pin_xy` (the removed connector pin), body on the connector side (as Task 6b)."""
    m = transform(sym)
    off = apply(m, (-2.54, 0.0))
    x, y = pin_xy[0] - off[0], pin_xy[1] - off[1]
    d = apply(m, (1.0, 0.0))
    d = (int(round(d[0])), int(round(d[1])))
    rot_sym = float(sym.find("at").atoms[2]) if len(sym.find("at").atoms) > 2 else 0.0
    ang, just = TEXT_DIR[d]
    if round(rot_sym) % 180 == 90:
        ang = 90 - ang
    tx, ty = x + 1.27 * d[0], y + 1.27 * d[1]
    ref = f"P{pad['roland_no']}"
    mirror = "".join(f"\t\t(mirror {mi.atoms[0]})\n" for mi in sym.findall("mirror"))
    s = (f"\t(symbol\n\t\t(lib_id \"sh101-rb:P_wire\")\n\t\t(at {num(x)} {num(y)} {num(rot_sym)})\n{mirror}"
         "\t\t(unit 1)\n\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n\t\t(dnp no)\n"
         f"\t\t(uuid \"{uid(ref)}\")\n")
    s += prop("Reference", ref, tx, ty, ang, just)
    s += prop("Value", "P_wire", x, y, 0, hide=True)
    s += prop("Footprint", "sh101-rb:P_wire", x, y, 0, hide=True)
    s += prop("Datasheet", "", x, y, 0, hide=True)
    s += prop("Description", "One wire contact; scan-derived provisional pad", x, y, 0, hide=True)
    s += prop("Roland", f"{ref} {pad['group']}: {pad['function']}", x, y, 0, hide=True)
    s += prop("Control_pin", pad["control_pin"], x, y, 0, hide=True)
    s += f"\t\t(pin \"1\"\n\t\t\t(uuid \"{uid(ref + '.1')}\")\n\t\t)\n" + instances(ref) + "\t)\n"
    return s


def cmh_block(hole, x, y):
    ref = hole["id"]
    xr, yr = hole["xy_mm"]
    desc = (f"Roland fixing hole {ref} at ({xr:.2f}, {yr:.2f}) mm roland_mm; d {hole['d_mm']} mm estimate (Task C-0)")
    s = (f"\t(symbol\n\t\t(lib_id \"Mechanical:MountingHole\")\n\t\t(at {num(x)} {num(y)} 0)\n\t\t(unit 1)\n"
         "\t\t(exclude_from_sim no)\n\t\t(in_bom no)\n\t\t(on_board yes)\n\t\t(dnp no)\n"
         f"\t\t(uuid \"{uid(ref)}\")\n")
    s += prop("Reference", ref, x + 2.54, y - 1.27, 0, "left")
    s += prop("Value", "MountingHole", x + 2.54, y + 1.27, 0, "left")
    s += prop("Footprint", "MountingHole:MountingHole_3.2mm_M3", x, y, 0, hide=True)
    s += prop("Datasheet", "", x, y, 0, hide=True)
    s += prop("Description", desc, x, y, 0, hide=True)
    return s + instances(ref) + "\t)\n"


def s1_block(unit):
    cy = S1_UNITS[unit]
    s = (f"\t(symbol\n\t\t(lib_id \"{S1_LIB_ID}\")\n\t\t(at {num(S1_X)} {num(cy)} 0)\n\t\t(mirror y)\n\t\t(unit {unit})\n"
         "\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n\t\t(dnp no)\n"
         f"\t\t(uuid \"{uid(f'S1.{unit}')}\")\n")
    s += prop("Reference", "S1", S1_X, cy - 4.445, 0, hide=unit != 1)
    s += prop("Value", S1_VALUE, S1_X, cy - 6.35, 0, hide=unit != 1)
    s += prop("Footprint", S1_FP, S1_X, cy, 0, hide=True)
    s += prop("Datasheet", "", S1_X, cy, 0, hide=True)
    s += prop("Description", "POWER switch, page 9: DPDT slide, pole 1 = pole 1 of the sheet, pole 2 = poles 2 + 3 of the "
              "sheet (R18)", S1_X, cy, 0, hide=True)
    s += prop("MPN", S1_VALUE, S1_X, cy, 0, hide=True)
    s += prop("Manufacturer", "C&K", S1_X, cy, 0, hide=True)
    s += prop("Supplier", S1_SUPPLY, S1_X, cy, 0, hide=True)
    s += prop("Status", S1_STATUS, S1_X, cy, 0, hide=True)
    s += prop("Roland", "S1 POWER: pole 1 P1 (common, pin 2) / P2 (ON, pin 3); poles 2+3 of the sheet = pole 2: P5 "
              "(common, pin 5) / P6 (ON, pin 6); OFF throws 1 and 4 open", S1_X, cy, 0, hide=True)
    for p in sorted(s1_pins(unit), key=int):
        s += f"\t\t(pin \"{p}\"\n\t\t\t(uuid \"{uid(f'S1.pin{p}')}\")\n\t\t)\n"
    return s + instances("S1", unit) + "\t)\n"


def wire(a, b):
    return (f"\t(wire\n\t\t(pts\n\t\t\t(xy {num(a[0])} {num(a[1])}) (xy {num(b[0])} {num(b[1])})\n\t\t)\n"
            f"\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n\t\t(uuid \"{uid(f'wire:{a}:{b}')}\")\n\t)\n")


def junction(xy):
    return (f"\t(junction\n\t\t(at {num(xy[0])} {num(xy[1])})\n\t\t(diameter 0)\n\t\t(color 0 0 0 0)\n"
            f"\t\t(uuid \"{uid(f'junction:{xy}')}\")\n\t)\n")


def no_connect(xy):
    return f"\t(no_connect\n\t\t(at {num(xy[0])} {num(xy[1])})\n\t\t(uuid \"{uid(f'nc:{xy}')}\")\n\t)\n"


LABEL_DIR = {(1, 0): (0, "left bottom"), (-1, 0): (180, "right bottom"), (0, -1): (90, "left bottom"),
             (0, 1): (270, "right bottom")}


def local_label(name, xy, direction):
    ang, just = LABEL_DIR[direction]
    return (f"\t(label \"{name}\"\n\t\t(at {num(xy[0])} {num(xy[1])} {ang})\n" + font_effects(2, just)
            + f"\t\t(uuid \"{uid(f'label:{name}:{xy}')}\")\n\t)\n")


def global_label(name, xy, direction):
    """Global label on a P pin end, pointing along `direction` (away from the P body, along its wire) -- as Task 6b."""
    ang, just = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, -1): (90, "left"), (0, 1): (270, "right")}[direction]
    return (f"\t(global_label \"{name}\"\n\t\t(shape passive)\n\t\t(at {num(xy[0])} {num(xy[1])} {ang})\n"
            + font_effects(2, just) + f"\t\t(uuid \"{uid('glabel:' + name)}\")\n"
            f"\t\t(property \"Intersheetrefs\" \"${{INTERSHEET_REFS}}\"\n\t\t\t(at {num(xy[0])} {num(xy[1])} 0)\n"
            + font_effects(3, "left", hide=True) + "\t\t)\n\t)\n")


def s1_wiring(pin_xy):
    """Wires, no-connects and labels of S1 (see module doc). `pin_xy`: {"J1.5": (x, y), ...}."""
    p = {u: s1_pins(u) for u in S1_UNITS}
    com2, on2 = p[2]["5"], p[2]["6"]
    tee_in = (102.87, com2[1])                 # loose left end of the old P5 wire (y 306.07 -> J1.5)
    stub_on = (87.63, 311.15)                  # loose top end of the old P6 wire (x 87.63 -> y 312.42 -> J1.6)
    assert com2 == (round(S1_X + 5.08, 3), 306.07) and on2[0] == stub_on[0], (com2, on2)
    out = ""
    out += wire(com2, tee_in) + wire(on2, stub_on)
    for u in S1_UNITS:                          # OFF throws: no wire, as the upper throws on the sheet
        out += no_connect(p[u][str(3 * u - 2)])
    out += local_label(NET_LABELS["P1"], p[1]["2"], (1, 0))
    out += local_label(NET_LABELS["P2"], p[1]["3"], (-1, 0))
    out += local_label(NET_LABELS["P5"], com2, (1, 0))
    out += local_label(NET_LABELS["P6"], on2, (-1, 0))
    out += local_label(NET_LABELS["P1"], pin_xy["J1.1"], (0, -1))
    out += local_label(NET_LABELS["P2"], pin_xy["J1.2"], (0, -1))
    return out


# ----------------------------------------------------------------------------------------------- build

def load_pads():
    pads = json.loads(WIRE_PADS.read_text())["pads"]
    by_pin = {}
    for p in pads:
        assert p["control_pin"] not in by_pin, p["control_pin"]
        by_pin[p["control_pin"]] = p
    return pads, by_pin


def mounting():
    return json.loads(OUTLINE.read_text())["mounting_holes"]


def cmh_positions(n):
    """Two rows below the sheet drawing, where H1..H7 were (x from H1, 25.4 mm apart)."""
    return [(123.19 + 25.4 * (i % 9), 392.43 + 10.16 * (i // 9)) for i in range(n)]


def build(text):
    """Return (control-orig schematic text, {connector pin: xy}, {J-derived net name: connector pin})."""
    root = parse(text)
    kids = root.kids
    lib = next(k for k in kids if k.head == "lib_symbols")
    libs = {s.atoms[0]: s for s in lib.kids}
    pads, by_pin = load_pads()
    holes = mounting()
    edits = []
    pin_xy, pin_dir, seen, found = {}, {}, set(), set()
    for k in kids:
        if k.head != "symbol":
            continue
        ref = k.prop("Reference") or ""
        if ref in CONNECTORS:
            found.add(ref)
            pos = pin_abs_positions(k, libs)
            d = apply(transform(k), (-1.0, 0.0))
            blocks = []
            for n in sorted(pos, key=int):
                rp = f"{ref}.{n}"
                seen.add(rp)
                pin_xy[rp], pin_dir[rp] = pos[n], (int(round(d[0])), int(round(d[1])))
                blocks.append(p_block(by_pin[rp], k, pos[n]))
            edits.append((*line_span(text, k), "".join(blocks)))
        elif ref in HOLES:
            found.add(ref)
            a, b = line_span(text, k)
            rep = "".join(cmh_block(h, *xy) for h, xy in zip(holes, cmh_positions(len(holes)))) if ref == "H1" else ""
            edits.append((a, b, rep))
        elif re.fullmatch(r"J\d+|H\d+", ref):
            raise AssertionError(f"unexpected {ref}")
    assert found == set(CONNECTORS) | set(HOLES), found
    assert seen == set(by_pin), sorted(set(by_pin) ^ seen)
    close = text.rfind("\t)", lib.start, lib.end)
    edits.append((close, close, P_WIRE_LIB + dpdt_symbol(S1_LIB_ID, 2)))
    # nets named after a removed connector pin keep their name: global label on that pin (Task 6b)
    renamed = {f"Net-({rp.split('.')[0]}-Pin_{rp.split('.')[1]})": rp for rp in seen}
    renamed = {n: rp for n, rp in renamed.items() if net_named(text, n)}
    extra = s1_wiring(pin_xy)
    for name, rp in sorted(renamed.items(), key=lambda t: (t[1].split(".")[0], int(t[1].split(".")[1]))):
        extra += global_label(name, pin_xy[rp], pin_dir[rp])
    last = [k for k in kids if k.head in ("label", "junction", "wire", "no_connect", "text")][-1]
    a, b = line_span(text, last)
    edits.append((b, b, extra))
    last_sym = [k for k in kids if k.head == "symbol"][-1]
    a, b = line_span(text, last_sym)
    edits.append((b, b, "".join(s1_block(u) for u in S1_UNITS)))
    out, pos = [], 0
    for a, b, rep in sorted(edits, key=lambda e: (e[0], e[1])):
        assert a >= pos
        out.append(text[pos:a])
        out.append(rep)
        pos = b
    out.append(text[pos:])
    return "".join(out), pin_xy, renamed


_NAMED = {}


def net_named(text, name):
    """True if the current control netlist has a net called `name` (cached export of the source schematic)."""
    if not _NAMED:
        _NAMED.update({n: True for n in current_net_names()})
    return name in _NAMED


def current_net_names():
    """Net names of the current control (kicad-cli export of the source schematic into a temporary folder)."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        nets, _ = export_netlist(SRC, pathlib.Path(td) / "control.xml")
    return sorted(nets)


# ----------------------------------------------------------------------------------------------- netlists

KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"


def export_netlist(sch, out):
    import subprocess
    import xml.etree.ElementTree as ET
    r = subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(sch)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    root = ET.parse(out).getroot()
    nets = {n.get("name"): frozenset((x.get("ref"), x.get("pin"), x.get("pintype") or "") for x in n)
            for n in root.find("nets")}
    comps = {c.get("ref"): (c.findtext("value"), c.findtext("footprint")) for c in root.find("components")}
    return nets, comps


# ----------------------------------------------------------------------------------------------- project files

FP_LIB = f"""(fp_lib_table
  (version 7)
  (lib (name "sh-101")(type "KiCad")(uri "${{KIPRJMOD}}/../lib/footprints/sh-101.pretty")(options "")(descr ""))
  (lib (name "sh101-rb")(type "KiCad")(uri "${{KIPRJMOD}}/../mechanical/roland-copper/synth/lib/sh101-rb.pretty")(options "")(descr "Rev-B: wire pads P#, S1 C&K L202"))
)
"""
SYM_LIB = f"""(sym_lib_table
  (version 7)
  (lib (name "sh-101")(type "KiCad")(uri "${{KIPRJMOD}}/../lib/symbols/sh-101.kicad_sym")(options "")(descr ""))
  (lib (name "sh101-rb")(type "KiCad")(uri "${{KIPRJMOD}}/../mechanical/roland-copper/synth/lib/sh101-rb.kicad_sym")(options "")(descr "Rev-B: wire pads P#, S1 DPDT"))
)
"""


def project_bytes():
    pro = json.loads((SRC_DIR / f"{SRC_NAME}.kicad_pro").read_text())
    rb = json.loads((RB_ORIG / "sh101-synth-rb-orig.kicad_pro").read_text())
    pro["meta"]["filename"] = f"{NAME}.kicad_pro"
    pro["board"] = rb["board"]                  # board rules as sh101-synth-rb-orig (mirrors its .kicad_dru)
    pro["net_settings"] = rb["net_settings"]
    return (json.dumps(pro, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    text, _, renamed = build(SRC.read_text(encoding="utf-8"))
    return {
        f"{NAME}.kicad_sch": text.encode("utf-8"),
        f"{NAME}.kicad_pro": project_bytes(),
        f"{NAME}.kicad_dru": class_dru((RB_EURO / "sh101-synth-rb-euro.kicad_dru").read_bytes()),   # not orig: its synth scan rules are not control's; + the class widths (user 24.11)
        "fp-lib-table": FP_LIB.encode(),
        "sym-lib-table": SYM_LIB.encode(),
    }, renamed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if OUT.exists() and any(OUT.iterdir()) and not a.force:
        sys.exit(f"{OUT} exists; use --force to rebuild it from {SRC_DIR.name}")
    lib = lib_files()
    for path, b in lib.items():
        path.write_bytes(b)
    fs, renamed = files()
    OUT.mkdir(parents=True, exist_ok=True)
    for n, b in fs.items():
        (OUT / n).write_bytes(b)
    for n in STALE_LOCAL:                       # Task C-3 placeholder library, replaced by sh101-rb (C-3b)
        if (OUT / n).exists():
            (OUT / n).unlink()
            print(f"removed stale {NAME}/{n}")
    if (OUT / f"{NAME}.pretty").is_dir() and not any((OUT / f"{NAME}.pretty").iterdir()):
        (OUT / f"{NAME}.pretty").rmdir()
    sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    print(f"{SRC.relative_to(REPO)} {sha(SRC.read_bytes())}")
    for path, b in lib.items():
        print(f"{path.relative_to(REPO)} {sha(b)}")
    for n, b in fs.items():
        print(f"{NAME}/{n} {sha(b)}")
    print(f"global labels keeping control net names: {len(renamed)}")


if __name__ == "__main__":
    main()
