#!/usr/bin/env python3
"""Generate the two new schematics: sh101-power and sh101-io-1u.

Every part is placed by hand-chosen coordinates and joined by short stubs and
net labels. The values come from mechanical/power/values.json, the MPNs from
mechanical/power/parts.json. Stock symbols are copied from the KiCad library;
parts without a usable stock symbol are in lib/symbols/sh101-io.kicad_sym,
which this script also writes.

Run: python3 mechanical/power/tools/gen_schematics.py
"""
import json
import math
import pathlib
import re
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[3]
KICAD_SYM = pathlib.Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols")
VALUES = json.loads((ROOT / "mechanical/power/values.json").read_text())
PARTS = json.loads((ROOT / "mechanical/power/parts.json").read_text())
CUSTOM_LIB = "sh101-io"
FORMAT_VERSION = 20260306
DATE = "2026-11-09"

# ---------------------------------------------------------------- value text


def _trim(x):
    return f"{x:.3f}".rstrip("0").rstrip(".")


def res(ohm):
    if ohm >= 1e6:
        return _trim(ohm / 1e6) + "M"
    if ohm >= 1e3:
        return _trim(ohm / 1e3) + "k"
    return _trim(ohm)


def cap(farad):
    for div, suffix in ((1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if farad >= div * 0.999:
            return _trim(farad / div) + suffix
    raise ValueError(farad)


def R(key):
    return res(VALUES[key])


def C(key):
    return cap(VALUES[key])


# ---------------------------------------------------------------- s-expression text


def block_end(text, start):
    """Index just past the balanced parenthesis expression that starts at start."""
    depth = 0
    in_str = False
    i = start
    while i < len(text):
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced")


def stock_block(lib, name):
    text = (KICAD_SYM / f"{lib}.kicad_sym").read_text()
    m = re.search(r'\n\t\(symbol "%s"\s' % re.escape(name), text)
    if not m:
        raise KeyError((lib, name))
    start = m.start() + 2
    return text[start : block_end(text, start)]


def _properties(block):
    """The top-level (property ...) expressions of a symbol block."""
    props = []
    pos = 0
    while True:
        start = block.find("(property", pos)
        if start < 0:
            return props
        end = block_end(block, start)
        props.append(block[start:end])
        pos = end


def flatten(lib, name):
    """Stock symbol text, with a derived symbol resolved to its parent's drawing."""
    block = stock_block(lib, name)
    ext = re.search(r'\(extends "([^"]+)"\)', block)
    if not ext:
        return block
    parent = ext.group(1)
    body = stock_block(lib, parent)
    body = body.replace(f'"{parent}_', f'"{name}_')
    body = body.replace(f'(symbol "{parent}"', f'(symbol "{name}"', 1)
    # A derived symbol keeps the parent's drawing but has its own properties.
    child_props = "".join("\t\t" + p + "\n" for p in _properties(block))
    for prop in _properties(body):
        body = body.replace(prop, "", 1)
    head_end = body.index("\n", body.index("(symbol")) + 1
    return body[:head_end] + child_props + body[head_end:]


def parse_pins(block):
    """{unit: {number: (x, y, angle)}}, unit 0 meaning common to all units."""
    units = {}
    for m in re.finditer(r'\(symbol "[^"]*_(\d+)_(\d+)"', block):
        sub = block[m.start() : block_end(block, m.start())]
        unit = int(m.group(1))
        for p in re.finditer(r"\(pin\s+\w+\s+\w+\s*\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)", sub):
            pin_block = sub[p.start() : block_end(sub, p.start())]
            number = re.search(r'\(number\s+"([^"]*)"', pin_block).group(1)
            units.setdefault(unit, {})[number] = (float(p.group(1)), float(p.group(2)), float(p.group(3)))
    return units


# ---------------------------------------------------------------- custom symbols

FONT = "(effects (font (size 1.27 1.27)))"
HIDDEN = "(effects (font (size 1.27 1.27)) (hide yes))"


def _pin(number, name, x, y, angle, length=2.54, kind="passive"):
    return (
        f'(pin {kind} line (at {x} {y} {angle}) (length {length}) '
        f'(name "{name}" {FONT}) (number "{number}" {FONT}))'
    )


def _symbol(name, ref, descr, rect, pins, footprint="", hide_names=False):
    x0, y0, x1, y1 = rect
    names = "(pin_names (offset 1.016) (hide yes))" if hide_names else "(pin_names (offset 1.016))"
    return (
        f'\t(symbol "{name}"\n'
        f"\t\t{names}\n"
        f"\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n"
        f'\t\t(property "Reference" "{ref}" (at {x0} {y1 + 1.27} 0) {FONT})\n'
        f'\t\t(property "Value" "{name}" (at {x0} {y0 - 1.27} 0) {FONT})\n'
        f'\t\t(property "Footprint" "{footprint}" (at 0 0 0) {HIDDEN})\n'
        f'\t\t(property "Datasheet" "" (at 0 0 0) {HIDDEN})\n'
        f'\t\t(property "Description" "{descr}" (at 0 0 0) {HIDDEN})\n'
        f'\t\t(symbol "{name}_0_1"\n'
        f"\t\t\t(rectangle (start {x0} {y0}) (end {x1} {y1}) "
        f"(stroke (width 0.254) (type default)) (fill (type background)))\n\t\t)\n"
        f'\t\t(symbol "{name}_1_1"\n\t\t\t' + "\n\t\t\t".join(pins) + "\n\t\t)\n"
        f"\t\t(embedded_fonts no)\n\t)"
    )


def _conn(name, numbers, descr):
    """Single-row connector with arbitrary pad numbers, pins on the left."""
    n = len(numbers)
    top = 2.54 * (n // 2)
    pins = [_pin(num, f"Pin_{num}", -5.08, top - 2.54 * i, 0, 3.81) for i, num in enumerate(numbers)]
    return _symbol(name, "J", descr, (-1.27, top - 2.54 * n, 2.54, top + 1.27), pins, hide_names=True)


CUSTOM = {
    "MEE1S1212SC": _symbol(
        "MEE1S1212SC", "M",
        "Murata MEE1S1212SC isolated DC-DC, 12 V to 12 V 83 mA, 4-SIP: 1 -Vin, 2 +Vin, 3 -Vo, 4 +Vo",
        (-7.62, -5.08, 7.62, 5.08),
        [
            _pin("2", "+Vin", -10.16, 2.54, 0),
            _pin("1", "-Vin", -10.16, -2.54, 0),
            _pin("4", "+Vo", 10.16, 2.54, 180),
            _pin("3", "-Vo", 10.16, -2.54, 180),
        ],
        "Converter_DCDC:Converter_DCDC_Murata_MEE1SxxxxSC_THT",
    ),
    "TPS7A3001": _symbol(
        "TPS7A3001", "U",
        "TI TPS7A3001 negative LDO, DGN (HVSSOP-8 PowerPAD): OUT 1, FB 2, NC 3, GND 4, EN 5, NR 6, DNC 7, IN 8, PAD 9",
        (-10.16, -10.16, 10.16, 10.16),
        [
            _pin("8", "IN", -12.7, 7.62, 0),
            _pin("5", "EN", -12.7, 2.54, 0),
            _pin("6", "NR", -12.7, -2.54, 0),
            _pin("3", "NC", -12.7, -7.62, 0),
            _pin("1", "OUT", 12.7, 7.62, 180),
            _pin("2", "FB", 12.7, 2.54, 180),
            _pin("7", "DNC", 12.7, -2.54, 180),
            _pin("4", "GND", -2.54, -12.7, 90),
            _pin("9", "PAD", 2.54, -12.7, 90),
        ],
        "Package_SO:HVSSOP-8-1EP_3x3mm_P0.65mm_EP1.57x1.89mm",
    ),
    "FC681375V": _symbol(
        "FC681375V", "J",
        "CLIFF FC681375V 3.5 mm vertical switched jack: 1 sleeve, 2 ring, 3 tip, 4 tip switch (closed to tip with no plug)",
        (-2.54, -6.35, 5.08, 6.35),
        [
            _pin("3", "T", -5.08, 3.81, 0),
            _pin("4", "TN", -5.08, 1.27, 0),
            _pin("2", "R", -5.08, -1.27, 0),
            _pin("1", "S", -5.08, -3.81, 0),
        ],
    ),
    "Conn_J13_P3-12": _conn(
        "Conn_J13_P3-12", [str(i) for i in range(3, 13)],
        "10-way 2.54 mm header, pins numbered 3 to 12 as Rev-A J13 (J13.1 and J13.2 are not on this cable)",
    ),
    "Conn_J6_P110-111": _conn(
        "Conn_J6_P110-111", ["110", "111"],
        "2-way 2.54 mm header, pins numbered as Rev-A J6 pads 110 and 111",
    ),
}


# TL074 is a derived symbol in the KiCad library; a flattened copy here keeps the
# embedded symbol identical to its library entry.
CUSTOM["TL074"] = "\t" + flatten("Amplifier_Operational", "TL074")


def write_custom_lib():
    text = (
        "(kicad_symbol_lib\n\t(version 20251024)\n"
        '\t(generator "gen_schematics")\n\t(generator_version "10.0")\n'
        + "\n".join(CUSTOM[n] for n in sorted(CUSTOM))
        + "\n)\n"
    )
    (ROOT / "lib/symbols" / f"{CUSTOM_LIB}.kicad_sym").write_text(text)


def lib_block(lib_id):
    lib, name = lib_id.split(":", 1)
    if lib == CUSTOM_LIB:
        block = CUSTOM[name].lstrip("\t")
    elif lib == "sh-101":
        text = (ROOT / "lib/symbols/sh-101.kicad_sym").read_text()
        m = re.search(r'\n\t\(symbol "%s"\s' % re.escape(name), text)
        block = text[m.start() + 2 : block_end(text, m.start() + 2)]
    else:
        block = flatten(lib, name)
    return block


# ---------------------------------------------------------------- sheet model


class Sheet:
    def __init__(self, project, paper, title, comments, global_nets):
        self.project = project
        self.paper = paper
        self.title = title
        self.comments = comments
        self.globals = set(global_nets)
        self.root_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sh101/{project}"))
        self.syms = {}
        self.placed = []
        self.items = []
        self.counter = 0
        self.power_count = 0
        self.flag_count = 0

    # uuid --------------------------------------------------------------

    def uid(self):
        self.counter += 1
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sh101/{self.project}/{self.counter}"))

    # symbols ------------------------------------------------------------

    def _symbol(self, lib_id):
        if lib_id not in self.syms:
            block = lib_block(lib_id)
            self.syms[lib_id] = (block, parse_pins(block))
        return self.syms[lib_id]

    def place(self, lib_id, ref, value, x, y, rot=0, unit=1, mpn=None, fp=None, style="side", in_bom=True, hide_value=False):
        x, y = self.snap(x), self.snap(y)
        _, pins = self._symbol(lib_id)
        unit_pins = dict(pins.get(0, {}))
        unit_pins.update(pins.get(unit, {}))
        placed = {"lib_id": lib_id, "ref": ref, "value": value, "x": x, "y": y, "rot": rot, "unit": unit,
                  "mpn": mpn, "fp": fp or "", "style": style, "in_bom": in_bom, "pins": unit_pins, "hide_value": hide_value}
        self.placed.append(placed)
        return placed

    # geometry ------------------------------------------------------------

    @staticmethod
    def snap(value):
        """Nearest multiple of the 1.27 mm connection grid."""
        return round(round(value / 1.27) * 1.27, 2)

    @staticmethod
    def pin_point(sym, number):
        px, py, ang = sym["pins"][number]
        rad = math.radians(sym["rot"])
        xr = px * math.cos(rad) - py * math.sin(rad)
        yr = px * math.sin(rad) + py * math.cos(rad)
        out = math.radians(ang + 180 + sym["rot"])
        return round(sym["x"] + xr, 3), round(sym["y"] - yr, 3), round(math.cos(out)), -round(math.sin(out))

    # connections ---------------------------------------------------------

    def net(self, sym, number, name, stub=2.54):
        """Join a pin to a named net with a short stub ending in the net's label or GND symbol."""
        x, y, dx, dy = self.pin_point(sym, str(number))
        ex, ey = round(x + dx * stub, 3), round(y + dy * stub, 3)
        self.items.append(self._wire(x, y, ex, ey))
        self.attach(ex, ey, dx, dy, name)

    def attach(self, x, y, dx, dy, name):
        if name == "GND":
            self.ground(x, y, dx, dy)
        elif name in self.globals:
            self.items.append(self._global_label(name, x, y, dx, dy))
        else:
            self.items.append(self._label(name, x, y, dx, dy))

    def nc(self, sym, number):
        x, y, _, _ = self.pin_point(sym, str(number))
        self.items.append(f'\t(no_connect (at {x} {y}) (uuid "{self.uid()}"))')

    def ground(self, x, y, dx, dy):
        self.power_count += 1
        rot = {(0, 1): 0, (1, 0): 90, (-1, 0): 270, (0, -1): 180}[(dx, dy)]
        self.place("power:GND", f"#PWR{self.power_count:03d}", "GND", x, y, rot=rot, style="power",
                   in_bom=False, hide_value=rot != 0)

    def flag(self, x, y, name):
        """A PWR_FLAG with a stub down to the named net."""
        self.flag_count += 1
        x, y = self.snap(x), self.snap(y)
        self.place("power:PWR_FLAG", f"#FLG{self.flag_count:03d}", "PWR_FLAG", x, y, style="flag", in_bom=False)
        self.items.append(self._wire(x, y, x, y + 2.54))
        self.attach(x, y + 2.54, 0, 1, name)

    def text(self, x, y, string, size=2.0):
        s = string.replace('"', '\\"')
        self.items.append(
            f'\t(text "{s}"\n\t\t(exclude_from_sim no)\n\t\t(at {x} {y} 0)\n'
            f"\t\t(effects (font (size {size} {size}) (bold yes)) (justify left bottom))\n"
            f'\t\t(uuid "{self.uid()}")\n\t)'
        )

    # s-expression output --------------------------------------------------

    def _wire(self, x0, y0, x1, y1):
        return (
            f"\t(wire (pts (xy {x0} {y0}) (xy {x1} {y1})) "
            f'(stroke (width 0) (type default)) (uuid "{self.uid()}"))'
        )

    @staticmethod
    def _label_angle(dx, dy):
        return {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[(dx, dy)]

    def _label(self, name, x, y, dx, dy):
        ang = self._label_angle(dx, dy)
        just = "left bottom" if ang in (0, 90) else "right bottom"
        return (
            f'\t(label "{name}" (at {x} {y} {ang})\n'
            f"\t\t(effects (font (size 1.27 1.27)) (justify {just}))\n"
            f'\t\t(uuid "{self.uid()}")\n\t)'
        )

    def _global_label(self, name, x, y, dx, dy):
        ang = self._label_angle(dx, dy)
        just = "left" if ang in (0, 90) else "right"
        return (
            f'\t(global_label "{name}" (shape passive) (at {x} {y} {ang})\n'
            f"\t\t(effects (font (size 1.27 1.27)) (justify {just}))\n"
            f'\t\t(uuid "{self.uid()}")\n'
            f'\t\t(property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {x} {y} 0)\n'
            f"\t\t\t(effects (font (size 1.27 1.27)) (hide yes)))\n\t)"
        )

    def _prop(self, name, value, x, y, hide=False, just=None, angle=0):
        justify = f" (justify {just})" if just and just != "center" else ""
        hidden = " (hide yes)" if hide else ""
        return (
            f'\t\t(property "{name}" "{value}" (at {x} {y} {angle})\n'
            f"\t\t\t(effects (font (size 1.27 1.27)){justify}{hidden}))\n"
        )

    def _field_positions(self, sym):
        x, y, style = sym["x"], sym["y"], sym["style"]
        if style == "h2":
            return (x, y - 2.03, "center"), (x, y + 2.03, "center")
        if style == "op":
            return (x - 5.08, y - 8.0, "left"), (x - 5.08, y + 8.0, "left")
        if style == "top":
            return (x - 7.62, y - 8.5, "left"), (x + 2.54, y + 8.5, "left")
        if style == "power":
            return (x, y + 7.5, "center"), (x, y + 4.5, "center")
        if style == "flag":
            return (x, y - 6.0, "center"), (x, y - 3.5, "center")
        if style == "pot":
            return (x - 2.54, y - 1.27, "right"), (x - 2.54, y + 1.27, "right")
        if style == "conn":
            return (x + 3.81, y - 5.08, "left"), (x + 3.81, y - 2.54, "left")
        return (x + 5.08, y - 1.27, "left"), (x + 5.08, y + 1.27, "left")

    def _placed_text(self, sym):
        x, y = sym["x"], sym["y"]
        (rx, ry, rj), (vx, vy, vj) = self._field_positions(sym)
        hide_ref = sym["style"] in ("power", "flag")
        hide_val = sym["hide_value"] or sym["style"] == "flag"
        pins = "".join(
            f'\t\t(pin "{num}" (uuid "{self.uid()}"))\n'
            for num in sorted(sym["pins"], key=lambda n: (len(n), n))
        )
        text = (
            f'\t(symbol\n\t\t(lib_id "{sym["lib_id"]}")\n\t\t(at {x} {y} {sym["rot"]})\n'
            f'\t\t(unit {sym["unit"]})\n\t\t(body_style 1)\n\t\t(exclude_from_sim no)\n'
            f'\t\t(in_bom {"yes" if sym["in_bom"] else "no"})\n'
            f'\t\t(on_board {"yes" if sym["in_bom"] else "no"})\n'
            f'\t\t(dnp no)\n\t\t(uuid "{self.uid()}")\n'
        )
        # A field's stored angle turns with the symbol: keep the text horizontal on the sheet.
        angle = 90 if sym["rot"] in (90, 270) else 0
        text += self._prop("Reference", sym["ref"], rx, ry, hide=hide_ref, just=rj, angle=angle)
        text += self._prop("Value", sym["value"], vx, vy, hide=hide_val, just=vj, angle=angle)
        text += self._prop("Footprint", sym["fp"], x, y, hide=True)
        text += self._prop("Datasheet", "", x, y, hide=True)
        text += self._prop("Description", "", x, y, hide=True)
        if sym["mpn"]:
            text += self._prop("MPN", sym["mpn"], x, y, hide=True)
        text += pins
        text += (
            f'\t\t(instances\n\t\t\t(project "{self.project}"\n\t\t\t\t(path "/{self.root_uuid}"\n'
            f'\t\t\t\t\t(reference "{sym["ref"]}")\n\t\t\t\t\t(unit {sym["unit"]})\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)'
        )
        return text

    def render(self):
        comments = "".join(f'\t\t(comment {i + 1} "{c}")\n' for i, c in enumerate(self.comments))
        head = (
            f"(kicad_sch\n\t(version {FORMAT_VERSION})\n"
            f'\t(generator "gen_schematics")\n\t(generator_version "10.0")\n'
            f'\t(uuid "{self.root_uuid}")\n\t(paper "{self.paper}")\n'
            f'\t(title_block\n\t\t(title "{self.title}")\n\t\t(date "{DATE}")\n\t\t(rev "A")\n{comments}\t)\n'
        )
        # A symbol is drawn for each placement; collect their library definitions.
        libs = "\t(lib_symbols\n"
        for lib_id in sorted(self.syms):
            block, _ = self.syms[lib_id]
            name = lib_id.split(":", 1)[1]
            block = block.replace(f'(symbol "{name}"', f'(symbol "{lib_id}"', 1)
            libs += "\t\t" + block.replace("\n", "\n\t") + "\n"
        libs += "\t)\n"
        body = "\n".join(self.items) + "\n" + "\n".join(self._placed_text(s) for s in self.placed) + "\n"
        tail = '\t(sheet_instances\n\t\t(path "/" (page "1"))\n\t)\n\t(embedded_fonts no)\n)\n'
        return head + libs + body + tail

    def write(self, directory, board_rules=None, net_clearance=None):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{self.project}.kicad_sch").write_text(self.render())
        pro = json.loads((ROOT / "sh101-sw-1u/sh101-sw-1u.kicad_pro").read_text())
        if board_rules:
            pro["board"]["design_settings"]["rules"].update(board_rules)
        if net_clearance is not None:
            pro["net_settings"]["classes"][0]["clearance"] = net_clearance
        pro["meta"]["filename"] = f"{self.project}.kicad_pro"
        pro["sheets"] = [[self.root_uuid, self.project]]
        pro["schematic"]["top_level_sheets"][0].update(filename=f"{self.project}.kicad_sch", name=self.project)
        (directory / f"{self.project}.kicad_pro").write_text(json.dumps(pro, indent=2) + "\n")
        (directory / "sym-lib-table").write_text(
            "(sym_lib_table\n  (version 7)\n"
            '  (lib (name "sh-101")(type "KiCad")(uri "${KIPRJMOD}/../lib/symbols/sh-101.kicad_sym")(options "")(descr ""))\n'
            f'  (lib (name "{CUSTOM_LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/../lib/symbols/{CUSTOM_LIB}.kicad_sym")(options "")(descr ""))\n'
            ")\n"
        )
        (directory / "fp-lib-table").write_text(
            "(fp_lib_table\n  (version 7)\n"
            '  (lib (name "sh-101")(type "KiCad")(uri "${KIPRJMOD}/../lib/footprints/sh-101.pretty")(options "")(descr ""))\n'
            ")\n"
        )


# ---------------------------------------------------------------- footprints

FP_R = "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal"
FP_C = "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm"
FP_CE = "Capacitor_THT:CP_Radial_D6.3mm_P2.50mm"
FP_CE_BIG = "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm"
FP_SMA = "Diode_SMD:D_SMA"
FP_DO41 = "Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal"
FP_DO35 = "sh-101:D_DO-35_SOD27_P10.16mm_Horizontal"
FP_TO92 = "sh-101:TO-92_Inline_Wide"
FP_TO220 = "Package_TO_SOT_THT:TO-220-3_Vertical"
FP_POT = "sh-101:Potentiometer_Bourns_PTV09A-4_Single_RearMount"
# Parts on the portamento node (Task 5): silk removed near the node; see tools/make_io_footprints.py.
FP_POT_GUARD = "sh-101:Potentiometer_Bourns_PTV09A-4_Single_RearMount_Guard"
FP_DIP14_GUARD = "sh-101:DIP-14_W7.62mm_Guard"
FP_SOT23_GUARD = "sh-101:SOT-23_Guard"
FP_FILM_C10 = "sh-101:C_Rect_L7.2mm_W4.5mm_P5.00mm_Guard"
MPN_C10 = "MKS2C036801E00JSSD"
FP_JACK = "sh-101:Jack_CLIFF_FC681375V"
FP_J6 = "sh-101:PinHeader_1x02_P2.54mm_Vertical_J6_P110-111"
FP_J13 = "sh-101:PinHeader_1x10_P2.54mm_Vertical_J13_P3-12"
# The panel is 14.6 mm above the board: actuator 02/03 reach through it, as on the 3U panel (panels/parts.json).
MPN_S_POWER = "L102021MS02Q"
# 100 nF decoupling of the TL074 on the back side, between the DIP columns, at pins 4 and 11.
FP_C_0805 = "Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder"
MPN_C_DEC = "C0805C104K5RACTU"
MPN_S_PORT = "L203031MS02Q"
FP_HDR = "Connector_PinHeader_2.54mm:PinHeader_1x{:02d}_P2.54mm_Vertical"
FP_PTC = "sh-101:Fuse_Bourns_MF-R_P5.10mm"
FP_L_RAW = "Inductor_THT:L_Radial_D9.5mm_P5.00mm_Fastron_07HVP"
MPN_L_RAW = "RLB0914-101KL"
# 10 uF ceramic: TDK C3225X7R1H106K250AC, 50 V X7R 1210 (the +24 V rail sets the rating; same part on the other rails).
FP_C_10U = "Capacitor_SMD:C_1210_3225Metric_Pad1.33x2.70mm_HandSolder"
MPN_C_10U = "C3225X7R1H106K250AC"
# C_NR1 sits right at the NR pin of the TPS7A3001, so it is SMD: TDK C1608X7R1H103K080AA, 10 nF 50 V X7R 0603.
FP_C_NR = "Capacitor_SMD:C_0603_1608Metric_Pad1.08x0.95mm_HandSolder"
MPN_C_NR = "C1608X7R1H103K080AA"
# Würth WR-PHD straight headers on the boards; the cable housings stay in parts.json for the cable BOM.
HEADER = {n: f"613{n:03d}11121" for n in (2, 3, 4, 5, 8, 10)}

L_R = "Device:R"
L_C = "Device:C"
L_CP = "Device:C_Polarized"
L_L = "Device:L"
L_D = "Device:D"
L_DS = "Device:D_Schottky"
L_DZ = "Device:D_Zener"
L_PTC = "Device:Polyfuse"
L_POT = "Device:R_Potentiometer"
L_TRIM = "Device:R_Potentiometer_Trim"


def two(sheet, lib, ref, value, x, y, n1, n2, fp=None, mpn=None, rot=90):
    """A two-terminal part drawn horizontally, pin 1 on the left, labels on both sides."""
    part = sheet.place(lib, ref, value, x, y, rot=rot, mpn=mpn, fp=fp, style="h2")
    sheet.net(part, 1, n1)
    sheet.net(part, 2, n2)
    return part


def conn(sheet, ref, x, y, numbers, nets, fp=None):
    n = len(numbers)
    default = [str(i + 1) for i in range(n)]
    if numbers == default:
        lib = f"Connector_Generic:Conn_01x{n:02d}"
    elif ref == "J_J13":
        lib = f"{CUSTOM_LIB}:Conn_J13_P3-12"
    else:
        lib = f"{CUSTOM_LIB}:Conn_J6_P110-111"
    footprint = fp or FP_HDR.format(n)
    part = sheet.place(lib, ref, f"Conn_1x{n}", x, y, mpn=HEADER[n], fp=footprint, style="conn")
    for num, name in zip(numbers, nets):
        if name is None:
            sheet.nc(part, num)
        else:
            sheet.net(part, num, name)
    return part


# ---------------------------------------------------------------- power board


def build_power():
    s = Sheet(
        "sh101-power", "A3", "SH-101 power board",
        [
            "12 V adapter, two MEE1S1212SC, LM317 raw +, TPS7A3001 raw -, LM317 +9 V",
            "Per spec 2026-11-08-power-and-bender-1u, simulated in sim/circuits/psu.cir",
        ],
        ["+12S", "+24", "-12RAW", "RAW+", "RAW-", "+9V"],
    )
    s.text(30, 25, "Connectors (J_12V adapter, J_POWER to the panel switch, J_RAW to Rev-A C1/C8, J_9V to Rev-A J13.2, J_OP to the 1U board)")
    conn(s, "J_12V1", 50, 42, ["1", "2"], ["VIN", "GND"])
    conn(s, "J_POWER1", 50, 58, ["1", "2"], ["P12", "+12S"])
    conn(s, "J_RAW1", 50, 76, ["1", "2", "3"], ["RAW+", "RAW-", "GND"])
    conn(s, "J_OP1", 50, 96, ["1", "2"], ["RAW+", "RAW-"])
    conn(s, "J_9V1", 50, 112, ["1", "2"], ["+9V", None])

    s.text(88, 32, "Input")
    two(s, L_PTC, "F_IN1", "MF-R050", 110, 40, "VIN", "VINF", mpn="MF-R050", fp=FP_PTC)
    d = s.place(L_DS, "D_REV1", "1N5819", 110, 48, mpn="1N5819-TP", fp=FP_DO41, style="h2")
    s.net(d, 2, "VINF")
    s.net(d, 1, "P12")
    two(s, L_CP, "C_IN1", C("C_IN"), 110, 56, "P12", "GND", fp=FP_CE_BIG)
    two(s, L_R, "R_PRE1", R("R_PRELOAD"), 110, 64, "GND", "-12RAW", fp=FP_R)
    two(s, L_C, "C_12S1", C("C_12S"), 110, 72, "+12S", "GND", fp=FP_C_10U, mpn=MPN_C_10U)

    s.text(148, 32, "Raw + (+17.5 V)")
    two(s, L_L, "L_P1", cap(VALUES["L_RAW_P"]), 170, 40, "+24", "LC_P", fp=FP_L_RAW, mpn=MPN_L_RAW)
    two(s, L_C, "C_LCP1", C("C_LC_P"), 170, 48, "LC_P", "GND", fp=FP_C_10U, mpn=MPN_C_10U)
    two(s, L_R, "R_RAWTOP1", R("R_RAW_TOP"), 170, 56, "REG_P", "ADJ_P", fp=FP_R)
    two(s, L_R, "R_RAWFIX1", R("R_RAW_FIXED"), 170, 64, "ADJ_P", "TRIM_P", fp=FP_R)
    two(s, L_PTC, "F_RAWP1", "MF-R010", 170, 72, "REG_P", "RAW+", mpn="MF-R010", fp=FP_PTC)
    d = s.place(L_DZ, "D_TVSP1", "SMAJ18A", 170, 80, mpn="SMAJ18A", fp=FP_SMA, style="h2")
    s.net(d, 1, "RAW+")
    s.net(d, 2, "GND")
    d = s.place(L_DS, "D_SP1", "1N5819", 170, 88, mpn="1N5819-TP", fp=FP_DO41, style="h2")
    s.net(d, 1, "RAW+")
    s.net(d, 2, "GND")

    s.text(208, 32, "+9 V")
    two(s, L_PTC, "F_9", "MF-R005", 230, 40, "RAW+", "V9IN", mpn="MF-R005-2", fp=FP_PTC)
    two(s, L_R, "R_9TOP1", R("R_9_TOP"), 230, 48, "+9V", "ADJ_9", fp=FP_R)
    two(s, L_R, "R_9BOT1", R("R_9_BOT"), 230, 56, "ADJ_9", "GND", fp=FP_R)
    two(s, L_C, "C_9", C("C_9"), 230, 64, "+9V", "GND", fp=FP_C_10U, mpn=MPN_C_10U)
    d = s.place(L_DZ, "D_TVS9", "SMAJ11A", 230, 72, mpn="SMAJ11A", fp=FP_SMA, style="h2")
    s.net(d, 1, "+9V")
    s.net(d, 2, "GND")
    d = s.place(L_DS, "D_S9", "1N5819", 230, 80, mpn="1N5819-TP", fp=FP_DO41, style="h2")
    s.net(d, 1, "+9V")
    s.net(d, 2, "GND")

    s.text(268, 32, "Raw - (-10 V)")
    two(s, L_L, "L_M1", cap(VALUES["L_RAW_M"]), 290, 40, "-12RAW", "LC_M", fp=FP_L_RAW, mpn=MPN_L_RAW)
    two(s, L_C, "C_LCM1", C("C_LC_M"), 290, 48, "GND", "LC_M", fp=FP_C_10U, mpn=MPN_C_10U)
    two(s, L_R, "R_TPSTOP1", R("R_TPS_TOP"), 290, 56, "REG_M", "FB_M", fp=FP_R)
    two(s, L_R, "R_TPSBOT1", R("R_TPS_BOT"), 290, 64, "FB_M", "GND", fp=FP_R)
    two(s, L_C, "C_NR1", C("C_TPS_NR"), 290, 72, "NR_M", "GND", fp=FP_C_NR, mpn=MPN_C_NR)
    two(s, L_C, "C_TPSO1", C("C_TPSO"), 290, 80, "GND", "REG_M", fp=FP_C_10U, mpn=MPN_C_10U)
    two(s, L_PTC, "F_RAWM1", "MF-R005", 290, 88, "REG_M", "RAW-", mpn="MF-R005-2", fp=FP_PTC)
    d = s.place(L_DZ, "D_TVSM1", "SMAJ13A", 290, 96, mpn="SMAJ13A", fp=FP_SMA, style="h2")
    s.net(d, 2, "RAW-")
    s.net(d, 1, "GND")
    d = s.place(L_DS, "D_SM1", "1N5819", 290, 104, mpn="1N5819-TP", fp=FP_DO41, style="h2")
    s.net(d, 2, "RAW-")
    s.net(d, 1, "GND")

    trim = s.place(L_TRIM, "RV_RAW1", R("R_RAW_TRIM"), 370, 50, fp="sh-101:TRIM_3362P-1-102", mpn="3362P-1-201LF", style="pot")
    s.text(350, 32, "Raw + trim")
    s.net(trim, 1, "TRIM_P")
    s.net(trim, 2, "GND")
    s.net(trim, 3, "GND")

    s.text(70, 138, "Isolated modules: M1 stacks on +12S for +24 V, M2 inverts for -12 V")
    m1 = s.place(f"{CUSTOM_LIB}:MEE1S1212SC", "M1", "MEE1S1212SC", 100, 165, mpn="MEE1S1212SC",
                 fp="Converter_DCDC:Converter_DCDC_Murata_MEE1SxxxxSC_THT", style="top")
    s.net(m1, 2, "+12S")
    s.net(m1, 1, "GND")
    s.net(m1, 4, "+24")
    s.net(m1, 3, "+12S")
    m2 = s.place(f"{CUSTOM_LIB}:MEE1S1212SC", "M2", "MEE1S1212SC", 175, 165, mpn="MEE1S1212SC",
                 fp="Converter_DCDC:Converter_DCDC_Murata_MEE1SxxxxSC_THT", style="top")
    s.net(m2, 2, "+12S")
    s.net(m2, 1, "GND")
    s.net(m2, 4, "GND")
    s.net(m2, 3, "-12RAW")

    s.text(225, 138, "Regulators")
    reg = s.place("Regulator_Linear:LM317_TO-220", "U_RAWP1", "LM317", 250, 165, mpn="LM317", fp=FP_TO220, style="top")
    s.net(reg, 3, "LC_P")
    s.net(reg, 2, "REG_P")
    s.net(reg, 1, "ADJ_P")
    reg = s.place("Regulator_Linear:LM317_TO-220", "U_9", "LM317", 300, 165, mpn="LM317", fp=FP_TO220, style="top")
    s.net(reg, 3, "V9IN")
    s.net(reg, 2, "+9V")
    s.net(reg, 1, "ADJ_9")
    tps = s.place(f"{CUSTOM_LIB}:TPS7A3001", "U_RAWM1", "TPS7A3001", 365, 165, mpn="TPS7A3001DGNR",
                  fp="Package_SO:HVSSOP-8-1EP_3x3mm_P0.65mm_EP1.57x1.89mm", style="top")
    s.net(tps, 8, "LC_M")
    s.net(tps, 5, "LC_M")
    s.net(tps, 6, "NR_M")
    s.nc(tps, 3)
    s.net(tps, 1, "REG_M")
    s.net(tps, 2, "FB_M")
    s.nc(tps, 7)
    s.net(tps, 4, "GND")
    s.net(tps, 9, "GND")

    s.text(70, 215, "Power flags (these nets are driven through passive parts)")
    for i, name in enumerate(["GND", "LC_P", "V9IN"]):
        s.flag(90 + i * 30, 225, name)
    return s


# ---------------------------------------------------------------- 1U board


def build_io():
    s = Sheet(
        "sh101-io-1u", "A3", "SH-101 1U jack board and BENDER BOARD replacement",
        [
            "Portamento, VCO MOD inverter, audio, power-on mute, jacks, panel controls",
            "Service manual p.7 and spec 2026-11-08-power-and-bender-1u. Ground only via J_J13.10",
        ],
        ["RAW+", "RAW-", "P15V"],
    )
    s.text(30, 25, "To Rev-A J14, J10, J4, J6, J13, power board, panel switch (cable pins = Rev-A pins)")
    conn(s, "J_J14", 50, 42, list("12345678"),
         ["VCO_MOD_IN", None, None, "5V", None, "CV_PORT", None, "GATE_TAP"])
    conn(s, "J_J10", 50, 74, list("12345"),
         ["14V", "OCT_COM", "OCT_COM", "PORTA_OFF", "OCT_COM"])
    conn(s, "J_J4", 50, 98, list("1234"),
         ["5V", "5V", "VCO_MOD", "CV_FOLLOW"])
    conn(s, "J_J6", 50, 116, ["110", "111"], [None, "VCA_OUT"], fp=FP_J6)
    conn(s, "J_J13", 50, 142, [str(i) for i in range(3, 13)],
         ["HOLD", "CLK_IN", "CLK", "GATE_OUT", "CV_IN", "GATE_IN", "CV_OUT", "GND", "9V", "M5V"], fp=FP_J13)
    conn(s, "J_OP1", 50, 180, ["1", "2"], ["RAW+", "RAW-"])
    conn(s, "J_POWER1", 50, 196, ["1", "2"], ["POWER_A", "POWER_B"])

    # Portamento -----------------------------------------------------------
    s.text(88, 32, "Portamento (TR1 across VR2, TR4/TR5 drive, S3 OFF/ON/AUTO), service manual p.7")
    two(s, L_R, "R17", R("R17"), 110, 40, "CV_PORT", "PORT_GATE", fp=FP_R)
    two(s, L_R, "R14", R("R14"), 110, 48, "TR4_C", "M5V", fp=FP_R)
    two(s, L_R, "R18", R("R18"), 110, 56, "14V", "TR4_B", fp=FP_R)
    two(s, L_R, "R19", R("R19"), 110, 64, "TR4_B", "TR5_C", fp=FP_R)
    two(s, L_R, "R23", R("R23"), 110, 72, "TR5_B", "GND", fp=FP_R)
    two(s, L_R, "R24", R("R24"), 110, 80, "S3_OFF", "14V", fp=FP_R)
    two(s, L_R, "R15", R("R15"), 110, 88, "GATE_TAP", "AUTO_RC", fp=FP_R)
    two(s, L_C, "C11", C("C11"), 110, 96, "AUTO_RC", "AUTO_NODE", fp=FP_C)
    two(s, L_R, "R16", R("R16"), 110, 104, "AUTO_NODE", "PORTA_OFF", fp=FP_R)
    two(s, L_C, "C10", C("C10"), 110, 112, "PORT_C", "GND", fp=FP_FILM_C10, mpn=MPN_C10)
    d = s.place(L_D, "D1", "1N4148", 110, 120, mpn="1N4148TR", fp=FP_DO35, style="h2")
    s.net(d, 2, "PORT_GATE")
    s.net(d, 1, "TR4_C")
    d = s.place(L_D, "D2", "1N4148", 110, 128, mpn="1N4148TR", fp=FP_DO35, style="h2")
    s.net(d, 1, "TR5_B")
    s.net(d, 2, "GND")

    jfet = s.place("Transistor_FET:BF545A", "Q_TR1", "2SK208-GR", 175, 60, mpn="2SK208-GR",
                   fp=FP_SOT23_GUARD)
    s.net(jfet, 3, "PORT_GATE")
    s.net(jfet, 2, "CV_PORT")
    s.net(jfet, 1, "PORT_C")
    tr4 = s.place("sh-101:2SA1015", "Q_TR4", "2SA1015", 222, 60, mpn="2SA1015", fp=FP_TO92)
    s.net(tr4, 3, "TR4_B")
    s.net(tr4, 2, "TR4_C")
    s.net(tr4, 1, "14V")
    tr5 = s.place("sh-101:2SC1815", "Q_TR5", "2SC1815", 270, 60, mpn="2SC1815", fp=FP_TO92)
    s.net(tr5, 3, "TR5_B")
    s.net(tr5, 2, "TR5_C")
    s.net(tr5, 1, "GND")
    pot = s.place(L_POT, "RV_PORT1", R("VR2"), 318, 60, mpn="PTV09A-4030F-A105", fp=FP_POT_GUARD, style="pot")
    s.net(pot, 1, "PORT_C")
    s.net(pot, 2, "CV_PORT")
    s.net(pot, 3, "CV_PORT")
    sw = s.place("Switch:SW_SP3T", "S_PORT1", MPN_S_PORT, 372, 60, mpn=MPN_S_PORT,
                 fp="sh-101:SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T", style="top")
    s.net(sw, 3, "TR5_B")
    s.net(sw, 1, "S3_OFF")
    s.net(sw, 2, "GND")
    s.net(sw, 4, "AUTO_NODE")
    u = s.place(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 180, 108, unit=1, mpn="TL074CN",
                fp=FP_DIP14_GUARD, style="op")
    s.net(u, 3, "PORT_C")
    s.net(u, 2, "CV_FOLLOW")
    s.net(u, 1, "CV_FOLLOW")

    # VCO MOD --------------------------------------------------------------
    s.text(240, 90, "VCO MOD inverter, gain -2/3 about +5 V")
    two(s, L_R, "R_MODIN1", R("R_VCO_MODIN"), 262, 98, "VCO_MOD_IN", "MOD_SUM", fp=FP_R)
    two(s, L_R, "R_MODFB1", R("R_VCO_MODFB"), 262, 106, "MOD_SUM", "VCO_MOD", fp=FP_R)
    two(s, L_R, "R_MODP1", R("R_VCO_MODP"), 262, 114, "5V", "MOD_REF", fp=FP_R)
    u = s.place(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 340, 106, unit=2, mpn="TL074CN",
                fp=FP_DIP14_GUARD, style="op")
    s.net(u, 5, "MOD_REF")
    s.net(u, 6, "MOD_SUM")
    s.net(u, 7, "VCO_MOD")

    # Audio and mute ---------------------------------------------------------
    s.text(88, 146, "Audio output and power-on mute (JACK BOARD A, service manual p.7)")
    two(s, L_CP, "C_AUD1", C("C_AUD_COUPLE"), 110, 154, "AUD_BUF", "AUD_N2", fp=FP_CE)
    two(s, L_R, "R29", R("R_AUD_SERIES"), 110, 162, "AUD_N2", "AUD_N3", fp=FP_R)
    two(s, L_C, "C12", C("C_AUD_LP"), 110, 170, "AUD_N3", "GND", fp=FP_C)
    two(s, L_R, "R30", R("R_AUD_BLEED"), 110, 178, "AUD_N3", "GND", fp=FP_R)
    two(s, L_R, "R28", R("R_AUD_OUT"), 110, 186, "AUD_N3", "OUT", fp=FP_R)
    two(s, L_CP, "C13", C("C13"), 110, 194, "9V", "MUTE_T", fp=FP_CE)
    two(s, L_R, "R36", R("R36"), 110, 202, "MUTE_T", "M5V", fp=FP_R)
    d = s.place(L_D, "D3", "1N4148", 110, 210, mpn="1N4148TR", fp=FP_DO35, style="h2")
    s.net(d, 2, "M5V")
    s.net(d, 1, "MUTE_T")
    d = s.place(L_D, "D4", "1N4148", 110, 218, mpn="1N4148TR", fp=FP_DO35, style="h2")
    s.net(d, 2, "MUTE_T")
    s.net(d, 1, "MUTE_D")
    two(s, L_R, "R35", R("R35"), 110, 226, "MUTE_D", "TR7_B", fp=FP_R)
    two(s, L_R, "R37", R("R37"), 110, 234, "TR8_B", "9V", fp=FP_R)
    d = s.place(L_D, "D5", "1N4148", 110, 242, mpn="1N4148TR", fp=FP_DO35, style="h2")
    s.net(d, 2, "9V")
    s.net(d, 1, "MUTE_H")
    two(s, L_CP, "C14", C("C14"), 110, 250, "MUTE_H", "GND", fp=FP_CE)

    tr7 = s.place("sh-101:2SC1815", "Q_TR7", "2SC1815", 175, 160, mpn="2SC1815", fp=FP_TO92)
    s.net(tr7, 3, "TR7_B")
    s.net(tr7, 2, "AUD_N3")
    s.net(tr7, 1, "GND")
    tr8 = s.place("sh-101:2SA1015", "Q_TR8", "2SA1015", 222, 160, mpn="2SA1015", fp=FP_TO92)
    s.net(tr8, 3, "TR8_B")
    s.net(tr8, 2, "MUTE_D")
    s.net(tr8, 1, "MUTE_H")
    pot = s.place(L_POT, "RV_VOL1", R("R_VOLUME"), 270, 160, mpn="PTV09A-4030F-A104", fp=FP_POT, style="pot")
    s.net(pot, 3, "VCA_OUT")
    s.net(pot, 1, "5V")
    s.net(pot, 2, "VOL_W")
    u = s.place(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 330, 160, unit=3, mpn="TL074CN",
                fp=FP_DIP14_GUARD, style="op")
    s.net(u, 10, "VOL_W")
    s.net(u, 9, "AUD_BUF")
    s.net(u, 8, "AUD_BUF")
    u = s.place(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 330, 200, unit=4, mpn="TL074CN",
                fp=FP_DIP14_GUARD, style="op")
    s.net(u, 12, "5V")
    s.net(u, 13, "SPARE")
    s.net(u, 14, "SPARE")
    s.text(310, 188, "Spare section: follower at +5 V, output free", size=1.27)

    # Op-amp power ---------------------------------------------------------
    s.text(150, 192, "Op-amp power: local 78L15 from raw +, -10 V from raw -")
    reg = s.place("Regulator_Linear:L78L15_TO92", "U_P15", "78L15", 170, 212, mpn="UA78L15ACLP",
                  fp=FP_TO92, style="top")
    s.net(reg, 3, "RAW+")
    s.net(reg, 1, "P15V")
    s.net(reg, 2, "GND")
    u = s.place(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 215, 212, unit=5, mpn="TL074CN",
                fp=FP_DIP14_GUARD, style="op")
    s.net(u, 4, "P15V")
    s.net(u, 11, "RAW-")
    two(s, L_C, "C_15IN1", "330n", 262, 200, "RAW+", "GND", fp=FP_C)
    two(s, L_CP, "C_15", C("C_15"), 262, 208, "P15V", "GND", fp=FP_CE)
    two(s, L_C, "C_U1P1", "100n", 262, 216, "P15V", "GND", fp=FP_C_0805, mpn=MPN_C_DEC)
    two(s, L_C, "C_U1M1", "100n", 262, 224, "GND", "RAW-", fp=FP_C_0805, mpn=MPN_C_DEC)

    # POWER switch ------------------------------------------------------------
    sw = s.place("Switch:SW_SPDT", "S_POWER1", MPN_S_POWER, 372, 160, mpn=MPN_S_POWER,
                 fp="sh-101:SW_Slide_CK_L102011MS02Q_SPDT", style="top")
    s.text(350, 146, "POWER (+12 V break, cable to the power board)", size=1.27)
    s.net(sw, 2, "POWER_A")
    s.net(sw, 1, "POWER_B")
    s.nc(sw, 3)

    # Jacks ------------------------------------------------------------------
    s.text(150, 234, "Panel jacks FC681375V, used as TS: ring not connected, tip switch closed with no plug")
    jacks = [
        ("J_CVIN1", "CV_IN", "CV_OUT"), ("J_GATEIN1", "GATE_IN", "GATE_OUT"), ("J_CLKIN1", "CLK_IN", "CLK"),
        ("J_HOLD1", "HOLD", "GND"), ("J_CVOUT1", "CV_OUT", None), ("J_GATEOUT1", "GATE_OUT", None), ("J_OUT1", "OUT", None),
    ]
    for i, (ref, tip, normal) in enumerate(jacks):
        x = 165 + i * 35
        j = s.place(f"{CUSTOM_LIB}:FC681375V", ref, "FC681375V", x, 245, mpn="FC681375V", fp=FP_JACK, style="side")
        s.net(j, 3, tip)
        if normal is None:
            s.nc(j, 4)
        else:
            s.net(j, 4, normal)
        s.nc(j, 2)
        s.net(j, 1, "GND")

    # Power flags ------------------------------------------------------------
    s.text(30, 215, "Power flags (these nets arrive through a connector)", size=1.27)
    for i, name in enumerate(["GND", "RAW+", "RAW-"]):
        s.flag(40 + i * 25, 222, name)
    return s


def main():
    write_custom_lib()
    # JLCPCB silkscreen minimum, panels/fab.md: 1.0 mm text, 0.15 mm stroke
    build_power().write(ROOT / "sh101-power", board_rules={"min_text_height": 1.0, "min_text_thickness": 0.15})
    build_io().write(
        ROOT / "sh101-io-1u",
        board_rules={"min_text_height": 1.0, "min_text_thickness": 0.15, "min_clearance": 0.25},
        net_clearance=0.25,  # 22 mm strip with long signal runs; JLCPCB 2-layer capability is 0.127 mm
    )


if __name__ == "__main__":
    main()
