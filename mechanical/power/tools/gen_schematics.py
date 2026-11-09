#!/usr/bin/env python3
"""Generate the two new schematics: sh101-power and sh101-io-1u.

Every part and wire is placed by explicit grid coordinates (1.27 mm), one titled block per function;
net labels only cross blocks. The values come from mechanical/power/values.json, the MPNs from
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

# Symbol and pin UUIDs of the sheets the boards were laid out from (commit e1ef1de on).
# The boards link footprints to these, so a redraw keeps them: see readable-schematic.
IDS = json.loads((pathlib.Path(__file__).resolve().parent / "sch_ids.json").read_text())


def mm(u):
    """Grid units (1.27 mm connection grid) to millimetres."""
    return round(u * 1.27, 3)


class Sheet:
    """A drawing in grid units: every position and wire is given explicitly by the caller."""

    def __init__(self, project, paper, title, comments, global_nets):
        self.project = project
        self.paper = paper
        self.title = title
        self.comments = comments
        self.global_nets = set(global_nets)
        self.root_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sh101/{project}"))
        self.syms = {}
        self.parts = []
        self.wires = []
        self.dots = []
        self.labels = []
        self.items = []
        self.counter = 0
        self.power_count = 0
        self.flag_count = 0
        self.ox = 0
        self.oy = 0

    # uuid --------------------------------------------------------------

    def uid(self):
        self.counter += 1
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sh101/{self.project}/draw/{self.counter}"))

    def _lib(self, lib_id):
        if lib_id not in self.syms:
            block = lib_block(lib_id)
            self.syms[lib_id] = (block, parse_pins(block))
        return self.syms[lib_id]

    # placement ----------------------------------------------------------

    def _x(self, u):
        return mm(u + self.ox)

    def _y(self, u):
        return mm(u + self.oy)

    def part(self, lib_id, ref, value, x, y, rot=0, mirror=None, unit=1, fp=None, mpn=None,
             rt=None, vt=None, in_bom=True, hide_ref=False, hide_val=False):
        """Place a symbol at grid (x, y). rt and vt are grid positions of the Reference and Value centres."""
        _, pins = self._lib(lib_id)
        unit_pins = dict(pins.get(0, {}))
        unit_pins.update(pins.get(unit, {}))
        sym = {"lib_id": lib_id, "ref": ref, "value": value, "x": x, "y": y, "rot": rot, "mirror": mirror,
               "unit": unit, "fp": fp or "", "mpn": mpn, "in_bom": in_bom, "pins": unit_pins,
               "rt": rt or (x, y), "vt": vt or (x, y), "hide_ref": hide_ref, "hide_val": hide_val,
               "ox": self.ox, "oy": self.oy}
        self.parts.append(sym)
        return sym

    @staticmethod
    def beside(x, y, ref, value, side="right"):
        """Reference and Value text centres in two rows beside a vertical part."""
        rc = x + (2 + len(ref) / 2) * (1 if side == "right" else -1)
        vc = x + (2 + len(value) / 2) * (1 if side == "right" else -1)
        return (rc, y - 1), (vc, y + 1)

    def hpart(self, lib, ref, value, x, y, rot=90, fp=None, mpn=None):
        """Two-terminal part drawn horizontally: Reference above, Value below."""
        return self.part(lib, ref, value, x, y, rot=rot, fp=fp, mpn=mpn, rt=(x, y - 3), vt=(x, y + 3))

    def vpart(self, lib, ref, value, x, y, rot=0, fp=None, mpn=None, side="right"):
        """Two-terminal part drawn vertically: Reference and Value beside it."""
        rt, vt = self.beside(x, y, ref, value, side)
        return self.part(lib, ref, value, x, y, rot=rot, fp=fp, mpn=mpn, rt=rt, vt=vt)

    def pin(self, sym, number):
        """Grid position of a pin of a part placed without rotation or mirror."""
        px, py, _ = sym["pins"][str(number)]
        return sym["x"] + px / 1.27, sym["y"] - py / 1.27

    def gnd(self, x, y, rot=0):
        self.power_count += 1
        self.part("power:GND", f"#PWR{self.power_count:03d}", "GND", x, y, rot=rot, in_bom=False,
                  hide_ref=True, hide_val=True)

    def flag(self, x, y):
        self.flag_count += 1
        self.part("power:PWR_FLAG", f"#FLG{self.flag_count:03d}", "PWR_FLAG", x, y, in_bom=False,
                  hide_ref=True, hide_val=True)

    # connections ---------------------------------------------------------

    def wire(self, *pts):
        """Orthogonal polyline through grid points."""
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            assert x0 == x1 or y0 == y1, (x0, y0, x1, y1)
            self.wires.append(((self._x(x0), self._y(y0)), (self._x(x1), self._y(y1))))

    def dot(self, x, y):
        self.dots.append((self._x(x), self._y(y)))

    def label(self, name, x, y, left=False):
        """Local label at a wire point; left=True puts the text left of the point."""
        self.labels.append(("label", name, self._x(x), self._y(y), 180 if left else 0))

    def glabel(self, name, x, y, angle=0):
        self.labels.append(("global_label", name, self._x(x), self._y(y), angle))

    def rail(self, name, x, y):
        """Rail name at the top of a stub or wire corner, text to the right of the end."""
        if name in self.global_nets:
            self.glabel(name, x, y)
        else:
            self.label(name, x, y)

    def nc(self, x, y):
        self.items.append(f'\t(no_connect (at {self._x(x)} {self._y(y)}) (uuid "{self.uid()}"))')

    def text(self, x, y, string, size=1.27, bold=False):
        s = string.replace('"', '\\"')
        b = " (bold yes)" if bold else ""
        self.items.append(
            f'\t(text "{s}"\n\t\t(exclude_from_sim no)\n\t\t(at {self._x(x)} {self._y(y)} 0)\n'
            f"\t\t(effects (font (size {size} {size}){b}) (justify left bottom))\n"
            f'\t\t(uuid "{self.uid()}")\n\t)'
        )

    def head(self, x, y, title, sub=""):
        """A block title and its one-line description."""
        self.text(x, y, title, size=2.54, bold=True)
        if sub:
            self.text(x, y + 3, sub)

    # s-expression output --------------------------------------------------

    def _split_wires(self):
        """Break wires at junctions and labels, so that no connection rests on an unsplit span."""
        points = set(self.dots) | {(lb[2], lb[3]) for lb in self.labels}
        out = []
        for a, b in self.wires:
            cuts = [p for p in points if p != a and p != b and _on(p, a, b)]
            chain = [a] + sorted(cuts, key=lambda p: abs(p[0] - a[0]) + abs(p[1] - a[1])) + [b]
            out.extend(zip(chain, chain[1:]))
        return out

    def _wire_text(self, a, b):
        return (
            f"\t(wire (pts (xy {a[0]} {a[1]}) (xy {b[0]} {b[1]})) "
            f'(stroke (width 0) (type default)) (uuid "{self.uid()}"))'
        )

    def _dot_text(self, p):
        return f'\t(junction (at {p[0]} {p[1]}) (diameter 0) (color 0 0 0 0) (uuid "{self.uid()}"))'

    def _label_text(self, kind, name, x, y, ang):
        if kind == "label":
            just = "left bottom" if ang == 0 else "right bottom"
            return (
                f'\t(label "{name}" (at {x} {y} {ang})\n'
                f"\t\t(effects (font (size 1.27 1.27)) (justify {just}))\n"
                f'\t\t(uuid "{self.uid()}")\n\t)'
            )
        just = "left" if ang in (0, 90) else "right"
        return (
            f'\t(global_label "{name}" (shape passive) (at {x} {y} {ang})\n'
            f"\t\t(effects (font (size 1.27 1.27)) (justify {just}))\n"
            f'\t\t(uuid "{self.uid()}")\n'
            f'\t\t(property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {x} {y} 0)\n'
            f"\t\t\t(effects (font (size 1.27 1.27)) (hide yes)))\n\t)"
        )

    def _prop(self, name, value, x, y, hide=False, angle=0):
        hidden = " (hide yes)" if hide else ""
        return (
            f'\t\t(property "{name}" "{value}" (at {x} {y} {angle})\n'
            f"\t\t\t(effects (font (size 1.27 1.27)){hidden}))\n"
        )

    def _part_text(self, sym, ids):
        ox, oy = sym["ox"], sym["oy"]
        x, y = mm(sym["x"] + ox), mm(sym["y"] + oy)
        mirror = f'\t\t(mirror {sym["mirror"]})\n' if sym["mirror"] else ""
        pins = "".join(f'\t\t(pin "{n}" (uuid "{ids["pins"][n]}"))\n'
                       for n in sorted(sym["pins"], key=lambda n: (len(n), n)))
        text = (
            f'\t(symbol\n\t\t(lib_id "{sym["lib_id"]}")\n\t\t(at {x} {y} {sym["rot"]})\n{mirror}'
            f'\t\t(unit {sym["unit"]})\n\t\t(body_style 1)\n\t\t(exclude_from_sim no)\n'
            f'\t\t(in_bom {"yes" if sym["in_bom"] else "no"})\n'
            f'\t\t(on_board {"yes" if sym["in_bom"] else "no"})\n'
            f'\t\t(dnp no)\n\t\t(uuid "{ids["uuid"]}")\n'
        )
        # A field's stored angle turns with the symbol: 90 here reads horizontally on the sheet.
        angle = 90 if sym["rot"] in (90, 270) else 0
        (rx, ry), (vx, vy) = sym["rt"], sym["vt"]
        text += self._prop("Reference", sym["ref"], mm(rx + ox), mm(ry + oy), hide=sym["hide_ref"], angle=angle)
        text += self._prop("Value", sym["value"], mm(vx + ox), mm(vy + oy), hide=sym["hide_val"], angle=angle)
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
        ids = IDS[self.project]
        keys = [f'{s["ref"]}/{s["unit"]}' for s in self.parts]
        if sorted(keys) != sorted(ids):
            raise ValueError(f"placed symbols differ from the frozen set: {sorted(set(keys) ^ set(ids))}")
        comments = "".join(f'\t\t(comment {i + 1} "{c}")\n' for i, c in enumerate(self.comments))
        head = (
            f"(kicad_sch\n\t(version {FORMAT_VERSION})\n"
            f'\t(generator "gen_schematics")\n\t(generator_version "10.0")\n'
            f'\t(uuid "{self.root_uuid}")\n\t(paper "{self.paper}")\n'
            f'\t(title_block\n\t\t(title "{self.title}")\n\t\t(date "{DATE}")\n\t\t(rev "A")\n{comments}\t)\n'
        )
        libs = "\t(lib_symbols\n"
        for lib_id in sorted(self.syms):
            block, _ = self.syms[lib_id]
            name = lib_id.split(":", 1)[1]
            block = block.replace(f'(symbol "{name}"', f'(symbol "{lib_id}"', 1)
            libs += "\t\t" + block.replace("\n", "\n\t") + "\n"
        libs += "\t)\n"
        body = [self._wire_text(a, b) for a, b in self._split_wires()]
        body += [self._dot_text(p) for p in self.dots]
        body += [self._label_text(*lb) for lb in self.labels]
        body += self.items
        body += [self._part_text(s, ids[f'{s["ref"]}/{s["unit"]}']) for s in self.parts]
        tail = '\t(sheet_instances\n\t\t(path "/" (page "1"))\n\t)\n\t(embedded_fonts no)\n)\n'
        return head + libs + "\n".join(body) + "\n" + tail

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


def _on(p, a, b):
    """True when point p lies on the axis-parallel segment a-b, ends included."""
    if a[0] == b[0]:
        return p[0] == a[0] and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    return p[1] == a[1] and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])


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
# MEE1S12xxxC is not internally fused; Murata page 7: 0.2 A anti-surge input fuse.
FP_FUSE_M = "Fuse:Fuse_Littelfuse_372_D8.50mm"
MPN_FUSE_M = "37202000411"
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
L_FUSE = "Device:Fuse"
L_POT = "Device:R_Potentiometer"
L_TRIM = "Device:R_Potentiometer_Trim"

def conn(s, ref, x, y, numbers, nets, fp=None, note=None, stub=8, tie=None, skip=(), stubs=None):
    """A connector at grid (x, y), pins on the left, a short stub and a net name on each.

    tie: pairs of pin numbers joined by a wire at the stub ends (one name is enough);
    skip: pins whose label is left out because of such a tie; stubs: per-pin stub lengths.
    """
    n = len(numbers)
    default = [str(i + 1) for i in range(n)]
    if numbers == default:
        lib = f"Connector_Generic:Conn_01x{n:02d}"
    elif ref == "J_J13":
        lib = f"{CUSTOM_LIB}:Conn_J13_P3-12"
    else:
        lib = f"{CUSTOM_LIB}:Conn_J6_P110-111"
    footprint = fp or FP_HDR.format(n)
    value = f"Conn_1x{n}"
    part = s.part(lib, ref, value, x, y, mpn=HEADER[n], fp=footprint,
                  rt=(x + 4 + len(ref) / 2, y), vt=(x + 4 + len(value) / 2, y + 2))
    if note:
        first = s.pin(part, numbers[0])[1]
        s.text(x - 24, first - 2, note)
    for num, name in zip(numbers, nets):
        px, py = s.pin(part, num)
        if name is None:
            # A three-digit pin number fills the pin: the cross goes on a short stub instead.
            if len(num) > 2:
                s.wire((px, py), (px - 2, py))
                px -= 2
            s.nc(px, py)
            continue
        end = px - (stubs or {}).get(num, stub)
        s.wire((px, py), (end, py))
        if num in skip:
            continue
        if name == "GND":
            s.gnd(end, py, rot=270)
        elif name in s.global_nets:
            s.glabel(name, end, py, 180)
        else:
            s.label(name, end, py, left=True)
    for a, b in tie or ():
        ax, ay = s.pin(part, a)
        bx, by = s.pin(part, b)
        s.wire((ax - stub, ay), (bx - stub, by))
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

    # ---- Input and protection -------------------------------------------------
    s.oy = 8
    s.head(14, 22, "INPUT AND PROTECTION", "12 V adapter through PTC and reverse Schottky, out to the panel POWER switch and back as +12S")
    s.label("VIN", 24, 36, left=True)
    s.text(14, 39, "from J_12V1.1")
    s.wire((24, 36), (29, 36))
    s.hpart(L_PTC, "F_IN1", "MF-R050", 32, 36, mpn="MF-R050", fp=FP_PTC)
    s.wire((35, 36), (41, 36))
    s.label("VINF", 36, 36)
    s.part(L_DS, "D_REV1", "1N5819", 44, 36, rot=180, mpn="1N5819-TP", fp=FP_DO41, rt=(44, 33), vt=(44, 39))
    s.wire((47, 36), (72, 36))
    s.dot(54, 36)
    s.vpart(L_CP, "C_IN1", C("C_IN"), 54, 42, fp=FP_CE_BIG)
    s.wire((54, 36), (54, 39))
    s.wire((54, 45), (54, 47))
    s.gnd(54, 47)
    s.label("P12", 72, 36)
    s.text(72, 40, "to J_POWER1.1 (POWER switch)")
    s.glabel("+12S", 60, 62, 180)
    s.text(62, 60, "+12S from J_POWER1.2 (switched 12 V)")
    s.wire((60, 62), (105, 62))
    s.dot(100, 62)
    s.dot(104, 62)
    s.vpart(L_C, "C_12S1", C("C_12S"), 100, 68, fp=FP_C_10U, mpn=MPN_C_10U)
    s.wire((100, 62), (100, 65))
    s.wire((100, 71), (100, 73))
    s.gnd(100, 73)

    # ---- DC-DC modules ----------------------------------------------------------
    s.head(106, 22, "DC-DC MODULES", "M1 stacks on +12S for +24 V, M2 inverts for -12 V")
    fp_mod = "Converter_DCDC:Converter_DCDC_Murata_MEE1SxxxxSC_THT"
    s.part(f"{CUSTOM_LIB}:MEE1S1212SC", "M1", "MEE1S1212SC", 125, 38, mpn="MEE1S1212SC", fp=fp_mod, rt=(125, 30), vt=(125, 32))
    s.wire((104, 62), (104, 36), (105, 36))
    s.dot(104, 52)
    s.hpart(L_FUSE, "F_M1", "T200mA", 108, 36, mpn=MPN_FUSE_M, fp=FP_FUSE_M)
    s.wire((111, 36), (117, 36))
    s.label("M1_VIN", 111, 36)
    s.wire((117, 40), (115, 40), (115, 43))
    s.gnd(115, 43)
    s.wire((133, 40), (139, 40), (139, 52), (104, 52))
    s.part(f"{CUSTOM_LIB}:MEE1S1212SC", "M2", "MEE1S1212SC", 125, 64, mpn="MEE1S1212SC", fp=fp_mod, rt=(125, 56), vt=(125, 58))
    s.hpart(L_FUSE, "F_M2", "T200mA", 108, 62, mpn=MPN_FUSE_M, fp=FP_FUSE_M)
    s.wire((111, 62), (117, 62))
    s.label("M2_VIN", 111, 62)
    s.wire((117, 66), (115, 66), (115, 69))
    s.gnd(115, 69)
    s.wire((133, 62), (138, 62))
    s.gnd(138, 62)
    s.wire((133, 66), (152, 66))
    s.dot(142, 66)
    s.glabel("-12RAW", 152, 66)
    s.text(152, 71, "preloads M2")
    s.part(L_R, "R_PRE1", R("R_PRELOAD"), 142, 71, rot=180, fp=FP_R, rt=(148, 70), vt=(148, 72))
    s.wire((142, 66), (142, 68))
    s.wire((142, 74), (142, 76))
    s.gnd(142, 76)

    # ---- Raw + --------------------------------------------------------------------
    s.head(158, 22, "RAW + (+17.5 V)", "LC filter, LM317 trimmed through RV_RAW1, PTC, TVS and reverse Schottky")
    s.wire((133, 36), (161, 36))
    s.dot(150, 36)
    s.wire((150, 36), (150, 32))
    s.glabel("+24", 150, 32)
    s.hpart(L_L, "L_P1", cap(VALUES["L_RAW_P"]), 164, 36, fp=FP_L_RAW, mpn=MPN_L_RAW)
    s.wire((167, 36), (188, 36))
    s.label("LC_P", 168, 36)
    s.dot(174, 36)
    s.vpart(L_C, "C_LCP1", C("C_LC_P"), 174, 42, fp=FP_C_10U, mpn=MPN_C_10U)
    s.wire((174, 36), (174, 39))
    s.wire((174, 45), (174, 47))
    s.gnd(174, 47)
    s.dot(182, 36)
    s.wire((182, 36), (182, 33))
    s.flag(182, 33)
    s.part("Regulator_Linear:LM317_TO-220", "U_RAWP1", "LM317", 194, 36, mpn="LM317", fp=FP_TO220, rt=(194, 30.5), vt=(194, 32.5))
    s.wire((200, 36), (211, 36))
    s.label("REG_P", 201, 36)
    s.dot(208, 36)
    s.hpart(L_PTC, "F_RAWP1", "MF-R010", 214, 36, mpn="MF-R010", fp=FP_PTC)
    s.vpart(L_R, "R_RAWTOP1", R("R_RAW_TOP"), 208, 47, fp=FP_R)
    s.wire((208, 36), (208, 44))
    s.wire((194, 42), (194, 50), (208, 50))
    s.label("ADJ_P", 196, 50)
    s.dot(208, 50)
    s.wire((208, 50), (208, 53))
    s.vpart(L_R, "R_RAWFIX1", R("R_RAW_FIXED"), 208, 56, fp=FP_R)
    s.wire((208, 59), (208, 62), (214, 62), (214, 65))
    s.label("TRIM_P", 209, 62)
    trim_rt, trim_vt = s.beside(214, 68, "RV_RAW1", R("R_RAW_TRIM"), "left")
    s.part(L_TRIM, "RV_RAW1", R("R_RAW_TRIM"), 214, 68, fp="sh-101:TRIM_3362P-1-102", mpn="3362P-1-201LF", rt=trim_rt, vt=trim_vt)
    s.wire((214, 71), (214, 73))
    s.gnd(214, 73)
    s.wire((217, 68), (220, 68), (220, 71))
    s.gnd(220, 71)
    s.wire((217, 36), (244, 36))
    s.dot(224, 36)
    s.dot(236, 36)
    s.vpart(L_DZ, "D_TVSP1", "SMAJ18A", 224, 42, rot=270, mpn="SMAJ18A", fp=FP_SMA)
    s.wire((224, 36), (224, 39))
    s.wire((224, 45), (224, 47))
    s.gnd(224, 47)
    s.vpart(L_DS, "D_SP1", "1N5819", 236, 42, rot=270, mpn="1N5819-TP", fp=FP_DO41)
    s.wire((236, 36), (236, 39))
    s.wire((236, 45), (236, 47))
    s.gnd(236, 47)
    s.glabel("RAW+", 244, 36)
    s.text(244, 40, "to J_RAW1.1, J_OP1.1, F_9")

    # ---- +9 V ----------------------------------------------------------------------
    s.oy = 26
    s.head(14, 94, "+9 V", "LM317 from raw +, PTC at the input, TVS and reverse Schottky at the output")
    s.glabel("RAW+", 22, 108, 180)
    s.wire((22, 108), (29, 108))
    s.hpart(L_PTC, "F_9", "MF-R005", 32, 108, mpn="MF-R005-2", fp=FP_PTC)
    s.wire((35, 108), (46, 108))
    s.label("V9IN", 36, 108)
    s.dot(43, 108)
    s.wire((43, 108), (43, 105))
    s.flag(43, 105)
    s.dot(40, 108)
    s.vpart(L_C, "C_9IN1", C("C_9IN"), 40, 114, fp=FP_C_0805, mpn=MPN_C_DEC, side="left")
    s.wire((40, 108), (40, 111))
    s.wire((40, 117), (40, 119))
    s.part("Regulator_Linear:LM317_TO-220", "U_9", "LM317", 52, 108, mpn="LM317", fp=FP_TO220, rt=(52, 102.5), vt=(52, 104.5))
    s.wire((58, 108), (112, 108))
    s.glabel("+9V", 112, 108)
    s.text(112, 112, "to J_9V1.1")
    s.dot(64, 108)
    s.vpart(L_R, "R_9TOP1", R("R_9_TOP"), 64, 116, fp=FP_R)
    s.wire((64, 108), (64, 113))
    s.wire((52, 114), (52, 119), (64, 119))
    s.label("ADJ_9", 54, 119)
    s.dot(64, 119)
    s.wire((64, 119), (64, 122))
    s.vpart(L_R, "R_9BOT1", R("R_9_BOT"), 64, 125, fp=FP_R)
    s.wire((64, 128), (64, 130))
    s.gnd(64, 130)
    s.dot(76, 108)
    s.vpart(L_C, "C_9", C("C_9"), 76, 114, fp=FP_C_10U, mpn=MPN_C_10U)
    s.wire((76, 108), (76, 111))
    s.wire((76, 117), (76, 119))
    s.gnd(76, 119)
    s.dot(88, 108)
    s.vpart(L_DZ, "D_TVS9", "SMAJ11A", 88, 114, rot=270, mpn="SMAJ11A", fp=FP_SMA)
    s.wire((88, 108), (88, 111))
    s.wire((88, 117), (88, 119))
    s.gnd(88, 119)
    s.dot(100, 108)
    s.vpart(L_DS, "D_S9", "1N5819", 100, 114, rot=270, mpn="1N5819-TP", fp=FP_DO41)
    s.wire((100, 108), (100, 111))
    s.wire((100, 117), (100, 119))
    s.gnd(100, 119)

    # ---- Raw - -----------------------------------------------------------------------
    s.head(126, 94, "RAW - (-10 V)", "LC filter, TPS7A3001 negative LDO, PTC, TVS and reverse Schottky")
    s.glabel("-12RAW", 132, 108, 180)
    s.wire((132, 108), (137, 108))
    s.hpart(L_L, "L_M1", cap(VALUES["L_RAW_M"]), 140, 108, fp=FP_L_RAW, mpn=MPN_L_RAW)
    s.wire((143, 108), (169, 108))
    s.label("LC_M", 144, 108)
    s.dot(150, 108)
    s.vpart(L_C, "C_LCM1", C("C_LC_M"), 150, 114, rot=180, fp=FP_C_10U, mpn=MPN_C_10U)
    s.wire((150, 108), (150, 111))
    s.wire((150, 117), (150, 119))
    s.gnd(150, 119)
    s.dot(160, 108)
    s.wire((160, 108), (160, 112), (169, 112))
    tps = f"{CUSTOM_LIB}:TPS7A3001"
    s.part(tps, "U_RAWM1", "TPS7A3001", 179, 114, mpn="TPS7A3001DGNR",
           fp="Package_SO:HVSSOP-8-1EP_3x3mm_P0.65mm_EP1.57x1.89mm", rt=(179, 100), vt=(179, 102))
    s.wire((169, 116), (162, 116), (162, 119))
    s.label("NR_M", 163, 116)
    s.vpart(L_C, "C_NR1", C("C_TPS_NR"), 162, 122, fp=FP_C_NR, mpn=MPN_C_NR, side="left")
    s.wire((162, 125), (162, 127))
    s.gnd(162, 127)
    s.nc(169, 120)
    s.nc(189, 116)
    s.wire((177, 124), (177, 126))
    s.gnd(177, 126)
    s.wire((181, 124), (181, 126))
    s.gnd(181, 126)
    s.wire((189, 108), (218, 108))
    s.label("REG_M", 199, 108)
    s.dot(197, 108)
    s.vpart(L_R, "R_TPSTOP1", R("R_TPS_TOP"), 197, 111, fp=FP_R)
    s.wire((189, 112), (193, 112), (193, 114), (197, 114))
    s.label("FB_M", 190, 112)
    s.dot(197, 114)
    s.wire((197, 114), (197, 117))
    s.vpart(L_R, "R_TPSBOT1", R("R_TPS_BOT"), 197, 120, fp=FP_R)
    s.wire((197, 123), (197, 125))
    s.gnd(197, 125)
    s.dot(212, 108)
    s.vpart(L_C, "C_TPSO1", C("C_TPSO"), 212, 114, rot=180, fp=FP_C_10U, mpn=MPN_C_10U)
    s.wire((212, 108), (212, 111))
    s.wire((212, 117), (212, 119))
    s.gnd(212, 119)
    s.hpart(L_PTC, "F_RAWM1", "MF-R005", 221, 108, mpn="MF-R005-2", fp=FP_PTC)
    s.wire((224, 108), (252, 108))
    s.dot(230, 108)
    s.dot(242, 108)
    s.vpart(L_DZ, "D_TVSM1", "SMAJ13A", 230, 114, rot=90, mpn="SMAJ13A", fp=FP_SMA)
    s.wire((230, 108), (230, 111))
    s.wire((230, 117), (230, 119))
    s.gnd(230, 119)
    s.vpart(L_DS, "D_SM1", "1N5819", 242, 114, rot=90, mpn="1N5819-TP", fp=FP_DO41)
    s.wire((242, 108), (242, 111))
    s.wire((242, 117), (242, 119))
    s.gnd(242, 119)
    s.glabel("RAW-", 252, 108)
    s.text(252, 112, "to J_RAW1.2, J_OP1.2")

    # ---- Connectors ------------------------------------------------------------------
    s.head(274, 94, "CONNECTORS", "Board headers, drawn in pin order; pin 1 is the square pad")
    conn(s, "J_12V1", 300, 106, ["1", "2"], ["VIN", "GND"], note="J_12V1: 12 V adapter")
    conn(s, "J_POWER1", 300, 116, ["1", "2"], ["P12", "+12S"], note="J_POWER1: panel POWER switch")
    conn(s, "J_RAW1", 300, 128, ["1", "2", "3"], ["RAW+", "RAW-", "GND"], note="J_RAW1: Rev-A C1 / C8")
    conn(s, "J_OP1", 300, 138, ["1", "2"], ["RAW+", "RAW-"], note="J_OP1: 1U board J_OP1")
    conn(s, "J_9V1", 300, 148, ["1", "2"], ["+9V", None], note="J_9V1: Rev-A J13.2")

    # A power flag for the ground net (the other two sit at the nets they mark).
    s.text(274, 158, "Ground power flag:")
    s.flag(298, 158)
    s.wire((298, 158), (298, 160))
    s.gnd(298, 160)
    s.gnd(40, 119)  # C_9IN1, drawn last so the existing #PWR numbers stay
    return s


# ---------------------------------------------------------------- 1U board


def build_io():
    s = Sheet(
        "sh101-io-1u", "A3", "SH-101 1U jack board and BENDER BOARD replacement",
        [
            "Portamento, VCO MOD inverter, audio, power-on mute, jacks, panel controls",
            "Service manual p.7 and spec 2026-11-08-power-and-bender-1u",
            "Ground only via J_J13.10",
        ],
        ["RAW+", "RAW-", "P15V"],
    )

    # ---- Portamento (coordinates of the approved sample block, shifted by the origin below)
    s.ox, s.oy = 4, -10
    Y_RAIL, Y_TR4, Y_TR5, Y_GND, Y_AUTO, Y_OFF, Y_GATE, Y_F = 44, 56, 62, 72, 70, 78, 86, 100
    s.head(10, 26, "PORTAMENTO", "CV glide: VR2 + C10 low-pass, U1A follower, TR1 bypass switched by S3 through TR5 / TR4 (service manual p.7, BENDER BOARD)")
    s.text(10, 40, "CONTROL (S3 to TR1 gate)", bold=True)
    s.text(10, 92, "SIGNAL (CV to VCO)", bold=True)

    # AUTO network: two inputs joining at the S3 AUTO throw
    s.label("GATE_TAP", 18, Y_AUTO, left=True)
    s.text(8, 67, "from J_J14.8")
    s.wire((18, Y_AUTO), (22, Y_AUTO))
    s.hpart(L_R, "R15", R("R15"), 25, Y_AUTO, fp=FP_R)
    s.wire((28, Y_AUTO), (39, Y_AUTO))
    s.label("AUTO_RC", 29, Y_AUTO)
    s.hpart(L_C, "C11", C("C11"), 42, Y_AUTO, fp=FP_C)
    s.wire((45, Y_AUTO), (47, Y_AUTO), (50, Y_AUTO), (50, 64))
    s.dot(47, Y_AUTO)
    s.label("PORTA_OFF", 24, Y_OFF, left=True)
    s.text(8, 75, "from J_J10.4")
    s.wire((24, Y_OFF), (27, Y_OFF))
    s.hpart(L_R, "R16", R("R16"), 30, Y_OFF, rot=270, fp=FP_R)
    s.wire((33, Y_OFF), (47, Y_OFF), (47, Y_AUTO))
    s.label("AUTO_NODE", 35, Y_OFF)

    # S3 and TR5 base: pole on the right, throws on the left
    SX = 54
    s.part("Switch:SW_SP3T", "S_PORT1", MPN_S_PORT, SX, Y_TR5, mirror="y", mpn=MPN_S_PORT,
           fp="sh-101:SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T", rt=(59, 53.5), vt=(59, 55.8))
    s.text(45.5, 60, "OFF")
    s.text(44, 62, "ON")
    s.text(51.5, 67.5, "AUTO")
    s.part(L_R, "R24", R("R24"), 50, 54, rot=180, fp=FP_R, rt=(46, 52), vt=(46, 54))
    s.wire((50, 60), (50, 58), (50, 57))
    s.dot(50, 58)
    s.wire((50, 58), (47, 58))
    s.label("S3_OFF", 47, 58, left=True)
    s.wire((50, 51), (50, Y_RAIL))
    s.rail("14V", 50, Y_RAIL)
    s.wire((50, Y_TR5), (48, Y_TR5), (48, 66))
    s.gnd(48, 66)
    s.wire((58, Y_TR5), (92, Y_TR5))
    s.label("TR5_B", 60, Y_TR5)
    s.dot(72, Y_TR5)
    s.dot(84, Y_TR5)
    s.part(L_D, "D2", "1N4148", 72, 67, rot=270, fp=FP_DO35, mpn="1N4148TR", rt=(62.5, 67), vt=(67.5, 67))
    s.wire((72, Y_TR5), (72, 64))
    s.wire((72, 70), (72, Y_GND))
    s.gnd(72, Y_GND)
    s.part(L_R, "R23", R("R23"), 84, 67, fp=FP_R, rt=(80.5, 66), vt=(80.5, 68.2))
    s.wire((84, Y_TR5), (84, 64))
    s.wire((84, 70), (84, Y_GND))
    s.gnd(84, Y_GND)
    s.part("sh-101:2SC1815", "Q_TR5", "2SC1815", 96, Y_TR5, fp=FP_TO92, mpn="2SC1815", rt=(105, 62), vt=(105, 64.2))
    s.wire((98, 66), (98, Y_GND))
    s.gnd(98, Y_GND)

    # TR5 collector, R19, R18, TR4
    s.wire((98, 58), (98, Y_TR4), (105, Y_TR4))
    s.label("TR5_C", 99, Y_TR4)
    s.part(L_R, "R19", R("R19"), 108, Y_TR4, rot=270, fp=FP_R, rt=(108, 53), vt=(108, 59))
    s.wire((111, Y_TR4), (130, Y_TR4))
    s.label("TR4_B", 112, Y_TR4)
    s.dot(120, Y_TR4)
    s.part(L_R, "R18", R("R18"), 120, 50, fp=FP_R, rt=(124, 49.2), vt=(124, 51.2))
    s.wire((120, 47), (120, Y_RAIL))
    s.wire((120, 53), (120, Y_TR4))
    s.part("sh-101:2SA1015", "Q_TR4", "2SA1015", 134, Y_TR4, mirror="x", fp=FP_TO92, mpn="2SA1015",
           rt=(143, 55.2), vt=(143, 57.2))
    s.wire((136, 52), (136, Y_RAIL), (120, Y_RAIL))
    s.rail("14V", 120, Y_RAIL)

    # Gate return: TR4 collector back to the TR1 gate, right to left above the signal path
    s.wire((136, 60), (136, Y_GATE), (79, Y_GATE))
    s.label("TR4_C", 90, Y_GATE)
    s.dot(136, Y_GATE)
    s.part(L_D, "D1", "1N4148", 76, Y_GATE, rot=180, fp=FP_DO35, mpn="1N4148TR", rt=(76, 81.5), vt=(76, 83.7))
    s.wire((73, Y_GATE), (48, Y_GATE), (48, 90))
    s.label("PORT_GATE", 50, Y_GATE)
    s.dot(60, Y_GATE)
    s.part(L_R, "R14", R("R14"), 136, 92, fp=FP_R, rt=(140.5, 91.2), vt=(140.5, 93.2))
    s.wire((136, Y_GATE), (136, 89))
    s.wire((136, 95), (136, 97), (138, 97))
    s.rail("M5V", 138, 97)

    # Signal path
    s.label("CV_PORT", 30, Y_F, left=True)
    s.text(8, 103.5, "from J_J14.6")
    s.wire((30, Y_F), (57, Y_F))
    s.dot(48, Y_F)
    s.dot(52, Y_F)
    s.dot(56, Y_F)
    s.part(L_R, "R17", R("R17"), 48, 93, rot=180, fp=FP_R, rt=(44.5, 92), vt=(44.5, 94.2))
    s.wire((48, 96), (48, Y_F))
    # VR2 with its wiper tied to the CV end
    s.part(L_POT, "RV_PORT1", R("VR2"), 60, Y_F, rot=270, mpn="PTV09A-4025F-A105", fp=FP_POT_GUARD,
           rt=(56, 109), vt=(65, 109))
    s.text(35, 110, "VR2 PORTAMENTO")
    s.wire((60, 103), (60, 105), (52, 105), (52, Y_F))
    # TR1 across VR2, gate on top
    s.part("Transistor_FET:BF545A", "Q_TR1", "2SK208-GR", 60, 92, rot=90, mirror="x", mpn="2SK208-GR",
           fp=FP_SOT23_GUARD, rt=(70, 92), vt=(79, 92))
    s.wire((60, 88), (60, Y_GATE))
    s.wire((56, 94), (56, Y_F))
    s.wire((64, 94), (64, Y_F))
    s.dot(64, Y_F)
    s.wire((63, Y_F), (82, Y_F))
    s.label("PORT_C", 66, Y_F)
    s.dot(72, Y_F)
    s.part(L_C, "C10", C("C10"), 72, 106, fp=FP_FILM_C10, mpn=MPN_C10, rt=(76, 105.2), vt=(76, 107.2))
    s.wire((72, Y_F), (72, 103))
    s.wire((72, 109), (72, 111))
    s.gnd(72, 111)
    s.part(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 88, 102, unit=1, mpn="TL074CN", fp=FP_DIP14_GUARD, rt=(91, 95), vt=(91, 97))
    s.wire((82, 104), (80, 104), (80, 108), (98, 108), (98, 102))
    s.wire((94, 102), (106, 102))
    s.dot(98, 102)
    s.label("CV_FOLLOW", 106, 102)
    s.text(106, 105, "to J_J4.4 (pad 73)")
    s.text(84, 112.5, "S3 drawn OFF: TR5, TR4 on, TR1 shorts VR2. ON: TR1 pinched off.")
    s.text(84, 115, "S3 AUTO: base from R15, C11, R16 (gate pulses, PORTA OFF).")
    s.ox, s.oy = 0, 0

    # ---- VCO MOD inverter --------------------------------------------------------------
    s.head(164, 18, "VCO MOD INVERTER", "U1B, gain -2/3 about +5 V")
    s.label("VCO_MOD_IN", 180, 44, left=True)
    s.text(164, 41, "from J_J14.1")
    s.wire((180, 44), (183, 44))
    s.hpart(L_R, "R_MODIN1", R("R_VCO_MODIN"), 186, 44, fp=FP_R)
    s.wire((189, 44), (206, 44))
    s.label("MOD_SUM", 190, 44)
    s.dot(199, 44)
    s.label("5V", 186, 30, left=True)
    s.wire((186, 30), (189, 30))
    s.hpart(L_R, "R_MODP1", R("R_VCO_MODP"), 192, 30, fp=FP_R)
    s.wire((195, 30), (203, 30), (203, 40), (206, 40))
    s.label("MOD_REF", 196, 30)
    s.part(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 212, 42, unit=2, mpn="TL074CN", fp=FP_DIP14_GUARD, rt=(212, 34), vt=(212, 36))
    s.wire((199, 44), (199, 54), (202, 54))
    s.hpart(L_R, "R_MODFB1", R("R_VCO_MODFB"), 205, 54, fp=FP_R)
    s.wire((208, 54), (224, 54), (224, 42))
    s.wire((218, 42), (230, 42))
    s.dot(224, 42)
    s.label("VCO_MOD", 230, 42)
    s.text(230, 45, "to J_J4.3")

    # ---- Controls --------------------------------------------------------------------
    s.head(164, 66, "CONTROLS", "Panel switches and pots; RV_PORT1 and S_PORT1 are in Portamento, RV_VOL1 in Audio")
    s.label("POWER_A", 198, 82, left=True)
    s.text(176, 79.5, "from J_POWER1.1")
    s.wire((198, 82), (206, 82))
    s.part("Switch:SW_SPDT", "S_POWER1", MPN_S_POWER, 210, 82, mpn=MPN_S_POWER,
           fp="sh-101:SW_Slide_CK_L102011MS02Q_SPDT", rt=(210, 75), vt=(210, 77))
    s.wire((214, 80), (222, 80))
    s.label("POWER_B", 222, 80)
    s.text(222, 83, "to J_POWER1.2 (+12 V break)")
    s.nc(214, 84)
    s.text(218, 86.5, "Drawn ON. Pin 3 (OFF) not connected")

    # ---- Audio output with mute --------------------------------------------------------
    s.head(14, 112, "AUDIO OUTPUT WITH MUTE", "Volume, U1C buffer, output filter, TR7 shorts the output until C13 charges (JACK BOARD A, service manual p.7)")
    s.rail("5V", 30, 122)
    s.wire((30, 122), (30, 125))
    pot_rt, pot_vt = s.beside(30, 128, "RV_VOL1", R("R_VOLUME"), "left")
    s.part(L_POT, "RV_VOL1", R("R_VOLUME"), 30, 128, mpn="PTV09A-4030F-A104", fp=FP_POT, rt=pot_rt, vt=pot_vt)
    s.label("VCA_OUT", 20, 134, left=True)
    s.text(14, 137, "from J_J6.111")
    s.wire((20, 134), (30, 134), (30, 131))
    s.wire((33, 128), (44, 128))
    s.label("VOL_W", 34, 128)
    s.part(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 50, 130, unit=3, mpn="TL074CN", fp=FP_DIP14_GUARD, rt=(50, 121), vt=(50, 123))
    s.wire((56, 130), (69, 130))
    s.label("AUD_BUF", 60, 130)
    s.dot(59, 130)
    s.wire((59, 130), (59, 137), (42, 137), (42, 132), (44, 132))
    s.hpart(L_CP, "C_AUD1", C("C_AUD_COUPLE"), 72, 130, fp=FP_CE)
    s.wire((75, 130), (83, 130))
    s.label("AUD_N2", 76, 130)
    s.hpart(L_R, "R29", R("R_AUD_SERIES"), 86, 130, fp=FP_R)
    s.wire((89, 130), (137, 130))
    s.label("AUD_N3", 90, 130)
    s.dot(97, 130)
    s.vpart(L_C, "C12", C("C_AUD_LP"), 97, 137, fp=FP_C)
    s.wire((97, 130), (97, 134))
    s.wire((97, 140), (97, 142))
    s.gnd(97, 142)
    s.dot(109, 130)
    s.vpart(L_R, "R30", R("R_AUD_BLEED"), 109, 137, fp=FP_R)
    s.wire((109, 130), (109, 134))
    s.wire((109, 140), (109, 142))
    s.gnd(109, 142)
    s.dot(122, 130)
    s.part("sh-101:2SC1815", "Q_TR7", "2SC1815", 120, 140, mpn="2SC1815", fp=FP_TO92, rt=(129, 140), vt=(129, 142))
    s.wire((122, 130), (122, 136))
    s.wire((122, 144), (122, 146))
    s.gnd(122, 146)
    s.hpart(L_R, "R28", R("R_AUD_OUT"), 140, 130, fp=FP_R)
    s.wire((143, 130), (148, 130))
    s.label("OUT", 148, 130)
    s.text(148, 134, "to J_OUT1 tip")

    # Mute network, below the forward path
    s.text(14, 147, "MUTE", bold=True)
    s.label("9V", 18, 150, left=True)
    s.wire((18, 150), (47, 150))
    s.dot(22, 150)
    s.part(L_D, "D5", "1N4148", 50, 150, rot=180, mpn="1N4148TR", fp=FP_DO35, rt=(50, 146), vt=(50, 148))
    s.wire((53, 150), (96, 150), (96, 153))
    s.label("MUTE_H", 54, 150)
    s.dot(70, 150)
    s.vpart(L_CP, "C14", C("C14"), 96, 156, fp=FP_CE)
    s.wire((96, 159), (96, 161))
    s.gnd(96, 161)
    s.part("sh-101:2SA1015", "Q_TR8", "2SA1015", 68, 157, mirror="x", mpn="2SA1015", fp=FP_TO92, rt=(77, 156), vt=(77, 158))
    s.wire((70, 153), (70, 150))
    s.wire((70, 161), (70, 164))
    s.dot(45, 150)
    s.wire((45, 150), (45, 157), (51, 157))
    s.hpart(L_R, "R37", R("R37"), 54, 157, rot=270, fp=FP_R)
    s.wire((57, 157), (64, 157))
    s.label("TR8_B", 58, 157)
    s.wire((22, 150), (22, 164), (25, 164))
    s.hpart(L_CP, "C13", C("C13"), 28, 164, fp=FP_CE)
    s.wire((31, 164), (51, 164))
    s.label("MUTE_T", 37, 164)
    s.dot(36, 164)
    s.dot(44, 164)
    s.vpart(L_R, "R36", R("R36"), 36, 170, fp=FP_R, side="left")
    s.wire((36, 164), (36, 167))
    s.vpart(L_D, "D3", "1N4148", 44, 170, rot=270, fp=FP_DO35, mpn="1N4148TR")
    s.wire((44, 164), (44, 167))
    s.wire((36, 173), (36, 175), (44, 175), (48, 175))
    s.wire((44, 173), (44, 175))
    s.dot(44, 175)
    s.rail("M5V", 48, 175)
    s.part(L_D, "D4", "1N4148", 54, 164, rot=180, fp=FP_DO35, mpn="1N4148TR", rt=(54, 167), vt=(54, 169))
    s.wire((57, 164), (81, 164))
    s.label("MUTE_D", 59, 164)
    s.dot(70, 164)
    s.hpart(L_R, "R35", R("R35"), 84, 164, fp=FP_R)
    s.wire((87, 164), (112, 164), (112, 140), (116, 140))
    s.label("TR7_B", 88, 164)

    # ---- Op-amp power ------------------------------------------------------------------
    s.head(164, 112, "OP-AMP POWER", "78L15 local supply from raw +, -10 V from raw -, decoupling at the U1 pins")
    s.glabel("RAW+", 170, 128, 180)
    s.wire((170, 128), (184, 128))
    s.dot(172, 128)
    s.wire((172, 128), (172, 125))
    s.flag(172, 125)
    s.dot(178, 128)
    s.vpart(L_C, "C_15IN1", "330n", 178, 135, fp=FP_C)
    s.wire((178, 128), (178, 132))
    s.wire((178, 138), (178, 140))
    s.gnd(178, 140)
    s.part("Regulator_Linear:L78L15_TO92", "U_P15", "78L15", 190, 128, mpn="UA78L15ACLP", fp=FP_TO92, rt=(190, 121), vt=(190, 123))
    s.wire((190, 134), (190, 136))
    s.gnd(190, 136)
    s.wire((196, 128), (228, 128))
    s.dot(204, 128)
    s.vpart(L_CP, "C_15", C("C_15"), 204, 134, fp=FP_CE)
    s.wire((204, 128), (204, 131))
    s.wire((204, 137), (204, 139))
    s.gnd(204, 139)
    s.dot(216, 128)
    s.vpart(L_C, "C_U1P1", "100n", 216, 134, fp=FP_C_0805, mpn=MPN_C_DEC)
    s.wire((216, 128), (216, 131))
    s.wire((216, 137), (216, 139))
    s.gnd(216, 139)
    s.dot(222, 128)
    s.wire((222, 128), (222, 125))
    s.glabel("P15V", 222, 125)
    s.part(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 230, 134, unit=5, mpn="TL074CN", fp=FP_DIP14_GUARD, rt=(237, 133), vt=(237, 135))
    s.wire((228, 140), (228, 143), (216, 143), (216, 145))
    s.dot(228, 143)
    s.wire((228, 143), (236, 143))
    s.glabel("RAW-", 236, 143)
    s.dot(232, 143)
    s.wire((232, 143), (232, 140))
    s.flag(232, 140)
    s.vpart(L_C, "C_U1M1", "100n", 216, 148, rot=180, fp=FP_C_0805, mpn=MPN_C_DEC)
    s.wire((216, 151), (216, 153))
    s.gnd(216, 153)
    s.flag(250, 128)
    s.wire((250, 128), (250, 132))
    s.gnd(250, 132)
    s.text(238, 125, "Ground flag")

    # ---- Jacks and normalling ------------------------------------------------------------
    s.head(14, 184, "JACKS AND NORMALLING", "FC681375V panel jacks used as TS: ring not connected. Tip switch drawn closed (no plug), so with no plug an input reads the normalled net")
    jy = 202
    tip, sw, ring, slv = jy - 3, jy - 1, jy + 1, jy + 3
    jack_fp = FP_JACK
    jacks = (("J_CVIN1", 34), ("J_CVOUT1", 60), ("J_GATEIN1", 90), ("J_GATEOUT1", 116), ("J_CLKIN1", 146), ("J_HOLD1", 172), ("J_OUT1", 198))
    for ref, x in jacks:
        s.part(f"{CUSTOM_LIB}:FC681375V", ref, "FC681375V", x, jy, mpn="FC681375V", fp=jack_fp,
               rt=(x + 1, jy - 8), vt=(x + 1, jy - 6))
        s.nc(x - 4, ring)
        s.wire((x - 4, slv), (x - 4, slv + 3))
        s.gnd(x - 4, slv + 3)
    # CV: input normalled to the CV out, drawn as a wire
    s.wire((30, tip), (26, tip))
    s.label("CV_IN", 26, tip, left=True)
    s.wire((30, sw), (27, sw), (27, jy + 10), (53, jy + 10), (53, tip))
    s.wire((56, tip), (53, tip), (49, tip))
    s.dot(53, tip)
    s.label("CV_OUT", 49, tip, left=True)
    s.nc(56, sw)
    # Gate: same arrangement
    s.wire((86, tip), (82, tip))
    s.label("GATE_IN", 82, tip, left=True)
    s.wire((86, sw), (83, sw), (83, jy + 10), (109, jy + 10), (109, tip))
    s.wire((112, tip), (109, tip), (105, tip))
    s.dot(109, tip)
    s.label("GATE_OUT", 105, tip, left=True)
    s.nc(112, sw)
    # Clock input: normalled to the CLK output of Rev-A
    s.wire((142, tip), (138, tip))
    s.label("CLK_IN", 138, tip, left=True)
    s.wire((142, sw), (138, sw))
    s.label("CLK", 138, sw, left=True)
    # Hold: normalled to ground
    s.wire((168, tip), (164, tip))
    s.label("HOLD", 164, tip, left=True)
    s.wire((168, sw), (165, sw))
    s.gnd(165, sw)
    # Audio output
    s.wire((194, tip), (190, tip))
    s.label("OUT", 190, tip, left=True)
    s.nc(194, sw)

    # ---- Connectors -----------------------------------------------------------------------
    s.head(274, 18, "CONNECTORS", "Cable pin = Rev-A pin; pin 1 is the square pad")
    conn(s, "J_J14", 302, 36, list("12345678"),
         ["VCO_MOD_IN", None, None, "5V", None, "CV_PORT", None, "GATE_TAP"], note="J_J14: to Rev-A J14")
    conn(s, "J_J10", 302, 54, list("12345"),
         ["14V", "OCT_COM", "OCT_COM", "PORTA_OFF", "OCT_COM"], note="J_J10: to Rev-A J10", tie=[("2", "3")], skip=("3",))
    conn(s, "J_J4", 302, 68, list("1234"),
         ["VCF_BEND", "5V", "VCO_MOD", "CV_FOLLOW"], note="J_J4: to Rev-A J4")
    conn(s, "J_J6", 302, 80, ["110", "111"], [None, "VCA_OUT"], fp=FP_J6, note="J_J6: to Rev-A J6 pad 111")
    conn(s, "J_J13", 302, 100, [str(i) for i in range(3, 13)],
         ["HOLD", "CLK_IN", "CLK", "GATE_OUT", "CV_IN", "GATE_IN", "CV_OUT", "GND", "9V", "M5V"], fp=FP_J13,
         note="J_J13: to Rev-A J13 (pins 3-12)", stubs={"10": 4})
    conn(s, "J_OP1", 302, 118, ["1", "2"], ["RAW+", "RAW-"], note="J_OP1: power board J_OP1")
    conn(s, "J_POWER1", 302, 128, ["1", "2"], ["POWER_A", "POWER_B"], note="J_POWER1: power board J_POWER1")

    # ---- VCF IN (drawn last so the existing #PWR numbers stay) -----------------------------
    s.head(164, 156, "VCF IN", "U1D non-inverting summer: pad 70 = +5 V + 0.47 x CV, positive opens the filter")
    s.label("5V", 172, 162, left=True)
    s.wire((172, 162), (175, 162))
    s.part(L_R, "R_VCFREF1", R("R_VCFREF"), 178, 162, rot=90, fp=FP_R, rt=(174, 165), vt=(183, 165))
    s.wire((181, 162), (190, 162), (190, 168))
    s.dot(190, 168)
    s.label("VCF_IN", 172, 168, left=True)
    s.text(164, 174, "from J_VCFIN1 tip")
    s.wire((172, 168), (175, 168))
    s.part(L_R, "R_VCFIN1", R("R_VCFIN"), 178, 168, rot=90, fp=FP_R, rt=(174, 171), vt=(183, 171))
    s.wire((181, 168), (195, 168))
    s.label("VCF_PLUS", 182, 168)
    s.part(f"{CUSTOM_LIB}:TL074", "U1", "TL074CN", 201, 170, unit=4, mpn="TL074CN", fp=FP_DIP14_GUARD, rt=(211, 166), vt=(211, 168))
    s.wire((195, 172), (188, 172), (188, 173))
    s.dot(192, 172)
    g_rt, g_vt = s.beside(188, 176, "R_VCFG1", R("R_VCFG"), "left")
    s.part(L_R, "R_VCFG1", R("R_VCFG"), 188, 176, fp=FP_R, rt=g_rt, vt=g_vt)
    s.wire((188, 179), (188, 181))
    s.gnd(188, 181)
    s.wire((192, 172), (192, 178), (200, 178))
    s.label("VCF_SUM", 193, 178)
    s.hpart(L_R, "R_VCFFB1", R("R_VCFFB"), 203, 178, fp=FP_R)
    s.wire((206, 178), (212, 178), (212, 170))
    s.wire((207, 170), (216, 170))
    s.dot(212, 170)
    s.label("VCF_BEND", 216, 170)
    s.text(216, 173, "to J_J4.1 (pad 70)")

    # The eighth jack, beside the other seven: with no plug the tip switch holds the input at 0 V.
    x = 224
    s.part(f"{CUSTOM_LIB}:FC681375V", "J_VCFIN1", "FC681375V", x, jy, mpn="FC681375V", fp=FP_JACK,
           rt=(x + 1, jy - 8), vt=(x + 1, jy - 6))
    s.nc(x - 4, ring)
    s.wire((x - 4, slv), (x - 4, slv + 3))
    s.gnd(x - 4, slv + 3)
    s.wire((x - 4, tip), (x - 8, tip))
    s.label("VCF_IN", x - 8, tip, left=True)
    s.wire((x - 4, sw), (x - 7, sw))
    s.gnd(x - 7, sw)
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
