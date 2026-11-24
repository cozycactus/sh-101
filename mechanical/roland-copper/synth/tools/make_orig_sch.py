"""Task 6b (part 1): schematic `orig` from schematic `euro` -- wire pads P1..P111 instead of the Eurorack connectors.

    python tools/make_orig_sch.py [--force]

Text-level edit of sh101-synth-rb-euro/sh101-synth-rb-euro.kicad_sch (CLAUDE.md: inserts and replacements only, all other text
byte for byte as it was):
- every symbol block J1..J15 is replaced by its P<n> blocks (one-pin symbol sh101-rb:P_wire, data/wire_pads.json:
  `reva_pin` "J15.k" -> P<roland_no>). Each P pin lands exactly on the removed connector pin's connection point, so every wire,
  label, junction and no-connect flag that touched the connector pin now touches the P pin: same net, same neighbours.
  The P body takes the place of the connector body (same rotation and mirror), so each group stays a row at its connector;
- H1..H7 (Rev-A mounting holes) are replaced by MH1..MH7 (Roland fixing holes, data/variants.json `orig.mounting`,
  MountingHole_3.2mm_M3 -- diameter 3.2 mm is a Task 3a estimate);
- lib_symbols gets sh101-rb:P_wire (copied from synth/lib/sh101-rb.kicad_sym);
- unnamed Rev-A nets whose automatic name came from a removed connector ("Net-(J15-Pin_7)") would be renamed by KiCad; a global
  label with the Rev-A name is put on such a net so all Rev-A net names stay (the list is in RENAMED, checked by the test);
- JP1 stays (decision D6); the power corner (C1, C8, Q3, U1/U2 supply ...) is not touched (step 6b-2).
No breadboard: it is a board-only pad field in Rev-A, absent from the schematic.

Project files: .kicad_pro (euro project, new name), .kicad_dru (copy of euro), fp-lib-table / sym-lib-table (lib/ + sh101-rb).
Refuses to overwrite without --force.
"""
import argparse
import hashlib
import json
import math
import pathlib
import re
import sys
import uuid

SYNTH = pathlib.Path(__file__).resolve().parents[1]
REPO = SYNTH.parents[2]
EURO_NAME = "sh101-synth-rb-euro"
NAME = "sh101-synth-rb-orig"
EURO = REPO / EURO_NAME
OUT = REPO / NAME
WIRE_PADS = SYNTH / "data" / "wire_pads.json"
VARIANTS = SYNTH / "data" / "variants.json"
RB_SYM = SYNTH / "lib" / "sh101-rb.kicad_sym"
NS = uuid.UUID("6b0f2b1e-5d1c-4c4e-9a43-0b1d2c3e4f60")     # uuid5(NS, "orig:<id>"), plan: stable ids, uuid5(id, variant)

# ----------------------------------------------------------------------------------------------- s-expression reader


class Node:
    """One parenthesised list; `start`/`end` are offsets into the source text (end exclusive)."""
    __slots__ = ("head", "items", "start", "end")

    def __init__(self, start):
        self.start, self.end, self.head, self.items = start, None, None, []

    @property
    def kids(self):
        return [i for i in self.items if isinstance(i, Node)]

    @property
    def atoms(self):
        return [i for i in self.items if not isinstance(i, Node)]

    def find(self, head):
        return next((k for k in self.kids if k.head == head), None)

    def findall(self, head):
        return [k for k in self.kids if k.head == head]

    def prop(self, name):
        for k in self.findall("property"):
            if k.atoms[0] == name:
                return k.atoms[1]
        return None


TOKEN = re.compile(r'\s+|\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', re.S)


def parse(text):
    stack, root = [], None
    for m in TOKEN.finditer(text):
        t = m.group()
        if t[0].isspace():
            continue
        if t == "(":
            n = Node(m.start())
            if stack:
                stack[-1].items.append(n)
            stack.append(n)
        elif t == ")":
            n = stack.pop()
            n.end = m.end()
            if not stack:
                root = n
        else:
            v = t[1:-1].replace('\\"', '"').replace("\\\\", "\\") if t[0] == '"' else t
            if stack[-1].head is None and t[0] != '"':
                stack[-1].head = v
            else:
                stack[-1].items.append(v)
    return root


def top_children(root):
    return root.kids


# ----------------------------------------------------------------------------------------------- geometry


def lib_pins(lib):
    """{number: (x, y, angle)} of a lib_symbols entry (all units; Conn_01xNN has one)."""
    out = {}
    for unit in lib.findall("symbol"):
        for p in unit.findall("pin"):
            at = p.find("at").atoms
            out[p.find("number").atoms[0]] = tuple(float(a) for a in at[:3])
    return out


def transform(sym):
    """Matrix taking lib coordinates (y up) to schematic coordinates (y down) for a placed symbol."""
    at = sym.find("at").atoms
    rot = float(at[2]) if len(at) > 2 else 0.0
    c, s = round(math.cos(math.radians(rot))), round(math.sin(math.radians(rot)))
    # lib (x, y) -> screen (x, -y), then rotate counter-clockwise on screen by rot
    m = [[c, -s], [-s, -c]]
    for mi in sym.findall("mirror"):
        if mi.atoms[0] == "x":      # mirror about the horizontal axis: screen y -> -y
            m = [[m[0][0], m[0][1]], [-m[1][0], -m[1][1]]]
        elif mi.atoms[0] == "y":    # mirror about the vertical axis: screen x -> -x
            m = [[-m[0][0], -m[0][1]], [m[1][0], m[1][1]]]
    return m


def apply(m, v):
    return (m[0][0] * v[0] + m[0][1] * v[1], m[1][0] * v[0] + m[1][1] * v[1])


def pin_abs_positions(sym, libs):
    at = sym.find("at").atoms
    x0, y0 = float(at[0]), float(at[1])
    m = transform(sym)
    lib = libs[sym.find("lib_id").atoms[0]]
    out = {}
    for num, (px, py, _a) in lib_pins(lib).items():
        dx, dy = apply(m, (px, py))
        out[num] = (round(x0 + dx, 3), round(y0 + dy, 3))
    return out


# ----------------------------------------------------------------------------------------------- text blocks

ROOT_UUID = "140495af-cc85-4d96-830c-24198e5d013d"     # root sheet of the Rev-A schematic (path of every instance)
PROJECT = "sh-101"                                     # instance project name used by most Rev-A symbols


def uid(key):
    return str(uuid.uuid5(NS, f"orig:{key}"))


def num(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def font_effects(indent, justify=None, hide=False):
    t = "\t" * indent
    s = f"{t}(effects\n{t}\t(font\n{t}\t\t(size 1.27 1.27)\n{t}\t)\n"
    if justify:
        s += f"{t}\t(justify {justify})\n"
    if hide:
        s += f"{t}\t(hide yes)\n"
    return s + f"{t})\n"


def prop(name, value, x, y, angle=0, justify=None, hide=False):
    return (f'\t\t(property "{name}" "{value}"\n\t\t\t(at {num(x)} {num(y)} {num(angle)})\n'
            + font_effects(3, justify, hide) + "\t\t)\n")


P_WIRE_LIB = """\t\t(symbol "sh101-rb:P_wire"
\t\t\t(pin_names
\t\t\t\t(offset 0)
\t\t\t\t(hide yes)
\t\t\t)
\t\t\t(exclude_from_sim no)
\t\t\t(in_bom yes)
\t\t\t(on_board yes)
\t\t\t(property "Reference" "P"
\t\t\t\t(at 0 2.54 0)
\t\t\t\t(effects
\t\t\t\t\t(font
\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t)
\t\t\t\t)
\t\t\t)
\t\t\t(property "Value" "P_wire"
\t\t\t\t(at 0 -2.54 0)
\t\t\t\t(effects
\t\t\t\t\t(font
\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t)
\t\t\t\t)
\t\t\t)
\t\t\t(property "Footprint" "sh101-rb:P_wire"
\t\t\t\t(at 0 0 0)
\t\t\t\t(effects
\t\t\t\t\t(font
\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t)
\t\t\t\t\t(hide yes)
\t\t\t\t)
\t\t\t)
\t\t\t(property "Datasheet" ""
\t\t\t\t(at 0 0 0)
\t\t\t\t(effects
\t\t\t\t\t(font
\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t)
\t\t\t\t\t(hide yes)
\t\t\t\t)
\t\t\t)
\t\t\t(property "Description" "One wire contact; scan-derived provisional pad"
\t\t\t\t(at 0 0 0)
\t\t\t\t(effects
\t\t\t\t\t(font
\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t)
\t\t\t\t\t(hide yes)
\t\t\t\t)
\t\t\t)
\t\t\t(symbol "P_wire_0_1"
\t\t\t\t(circle
\t\t\t\t\t(center 0 0)
\t\t\t\t\t(radius 0.635)
\t\t\t\t\t(stroke
\t\t\t\t\t\t(width 0.254)
\t\t\t\t\t\t(type default)
\t\t\t\t\t)
\t\t\t\t\t(fill
\t\t\t\t\t\t(type none)
\t\t\t\t\t)
\t\t\t\t)
\t\t\t)
\t\t\t(symbol "P_wire_1_1"
\t\t\t\t(pin passive line
\t\t\t\t\t(at -2.54 0 0)
\t\t\t\t\t(length 2.54)
\t\t\t\t\t(name "P"
\t\t\t\t\t\t(effects
\t\t\t\t\t\t\t(font
\t\t\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t\t\t)
\t\t\t\t\t\t)
\t\t\t\t\t)
\t\t\t\t\t(number "1"
\t\t\t\t\t\t(effects
\t\t\t\t\t\t\t(font
\t\t\t\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t\t\t\t)
\t\t\t\t\t\t)
\t\t\t\t\t)
\t\t\t\t)
\t\t\t)
\t\t\t(embedded_fonts no)
\t\t)
"""

# Reference text direction: screen direction of the P body (from pin end to circle) -> (file angle, justify).
# KiCad draws a field of a symbol rotated by 90/270 degrees turned by 90 degrees, so the file angle is the other one.
TEXT_DIR = {(1, 0): (0, "left"), (-1, 0): (0, "right"), (0, -1): (90, "left"), (0, 1): (90, "left")}


def p_block(pad, sym, pin_xy, libs):
    """P<n> symbol whose pin end sits on `pin_xy` (the removed connector pin), body on the connector side."""
    m = transform(sym)
    off = apply(m, (-2.54, 0.0))                       # pin end of P_wire in lib coordinates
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
    s += prop("RevA_pin", pad["reva_pin"], x, y, 0, hide=True)
    s += (f"\t\t(pin \"1\"\n\t\t\t(uuid \"{uid(ref + '.1')}\")\n\t\t)\n"
          f"\t\t(instances\n\t\t\t(project \"{PROJECT}\"\n\t\t\t\t(path \"/{ROOT_UUID}\"\n"
          f"\t\t\t\t\t(reference \"{ref}\")\n\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n")
    return s


def no_connect(xy, key):
    return f"\t(no_connect\n\t\t(at {num(xy[0])} {num(xy[1])})\n\t\t(uuid \"{uid('nc:' + key)}\")\n\t)\n"


def global_label(name, xy, direction):
    """Global label anchored on a P pin end, pointing along `direction` (away from the P body, along its wire)."""
    ang, just = {(1, 0): (0, "left"), (-1, 0): (180, "right"), (0, -1): (90, "left"), (0, 1): (270, "right")}[direction]
    t = (f"\t(global_label \"{name}\"\n\t\t(shape passive)\n\t\t(at {num(xy[0])} {num(xy[1])} {ang})\n"
         + font_effects(2, just) + f"\t\t(uuid \"{uid('label:' + name)}\")\n"
         f"\t\t(property \"Intersheetrefs\" \"${{INTERSHEET_REFS}}\"\n\t\t\t(at {num(xy[0])} {num(xy[1])} 0)\n"
         + font_effects(3, "left", hide=True) + "\t\t)\n\t)\n")
    return t


def line_span(text, node):
    """Span of a top-level block including its leading indentation and trailing newline."""
    a = text.rfind("\n", 0, node.start) + 1
    b = node.end + 1 if text[node.end:node.end + 1] == "\n" else node.end
    assert text[a:node.start].strip() == "", text[a:node.start]
    return a, b


# ----------------------------------------------------------------------------------------------- build


def load_pads():
    pads = json.loads(WIRE_PADS.read_text())["pads"]
    by_pin = {}
    for p in pads:
        assert p["reva_pin"] not in by_pin, p["reva_pin"]
        by_pin[p["reva_pin"]] = p
    return pads, by_pin


def mounting():
    v = json.loads(VARIANTS.read_text())["variants"]["orig"]["mounting"]
    return {m["id"]: m for m in v}


# Footprint field overrides of Rev-A parts (Task 13b-rv8): the board carries the Piher PT-10 V10 on Roland's holes (R25 1A);
# Task 13b-D: RV2 on the pins of the Roland VR2 symbol (ends at the bar, wiper at the arrow tail).
FOOTPRINT_OVERRIDES = {"RV8": "sh101-rb:RV8_Piher_PT-10-V10_Roland",
                       "RV2": "sh101-rb:RV2_Trim_P5.08x5.08mm_Roland"}  # Task 13b-D (controller 24.11): RV2 pins 1#2 / 2#1 / 3#2


def override_footprint(block, ref):
    """Replace the Footprint field value of one symbol block text (exactly one occurrence)."""
    new = FOOTPRINT_OVERRIDES[ref]
    out, n = re.subn(r'(\(property "Footprint" )"[^"]*"', lambda m: m.group(1) + f'"{new}"', block, count=1)
    assert n == 1 and out != block
    return out


def build(text, renamed=None, nc_pins=("J6.109",)):
    """Return the orig schematic text. `renamed`: {Rev-A net name: reva_pin to hang its global label on}."""
    root = parse(text)
    kids = root.kids
    libs = {s.atoms[0]: s for s in next(k for k in kids if k.head == "lib_symbols").kids}
    pads, by_pin = load_pads()
    mh = mounting()
    edits = []                                  # (start, end, replacement)
    pin_xy, pin_dir, seen = {}, {}, set()
    for k in kids:
        if k.head != "symbol":
            continue
        ref = k.prop("Reference") or ""
        if re.fullmatch(r"J\d+", ref):
            pos = pin_abs_positions(k, libs)
            m = transform(k)
            d = apply(m, (-1.0, 0.0))           # away from the body, along the pin
            blocks = []
            for n in sorted(pos, key=int):
                rp = f"{ref}.{n}"
                pad = by_pin[rp]
                seen.add(rp)
                pin_xy[rp], pin_dir[rp] = pos[n], (int(round(d[0])), int(round(d[1])))
                blocks.append(p_block(pad, k, pos[n], libs))
            edits.append((*line_span(text, k), "".join(blocks)))
        elif ref in FOOTPRINT_OVERRIDES:
            a, b = line_span(text, k)
            edits.append((a, b, override_footprint(text[a:b], ref)))
        elif re.fullmatch(r"H\d+", ref):
            a, b = line_span(text, k)
            blk = text[a:b]
            mref = "M" + ref
            mm = mh[mref]
            old_uuid = k.find("uuid").atoms[0]
            new = blk.replace(f'"{ref}"', f'"{mref}"').replace(old_uuid, uid(mref))
            new = new.replace('"Mounting Hole without connection"',
                              f'"Roland fixing hole {mref} at ({mm["xy_roland"][0]:.2f}, {mm["xy_roland"][1]:.2f}) mm roland_mm; '
                              f'd {mm["d_mm"]} mm estimate (Task 3a)"')
            assert new.count(f'"{mref}"') == 2 and uid(mref) in new
            edits.append((a, b, new))
    missing = set(by_pin) - seen
    assert not missing, f"wire pads without a connector pin: {sorted(missing)}"
    lib = next(k for k in kids if k.head == "lib_symbols")
    close = text.rfind("\t)", lib.start, lib.end)
    edits.append((close, close, P_WIRE_LIB))
    extra = ""
    for rp in nc_pins:
        extra += no_connect(pin_xy[rp], rp)
    for name, rp in sorted((renamed or {}).items()):
        extra += global_label(name, pin_xy[rp], pin_dir[rp])
    if extra:
        last = [k for k in kids if k.head in ("label", "junction", "wire", "no_connect", "text")][-1]
        a, b = line_span(text, last)
        edits.append((b, b, extra))
    out = []
    pos = 0
    for a, b, rep in sorted(edits, key=lambda e: (e[0], e[1])):
        assert a >= pos
        out.append(text[pos:a])
        out.append(rep)
        pos = b
    out.append(text[pos:])
    return "".join(out), pin_xy


# ----------------------------------------------------------------------------------------------- netlists

KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"


def export_netlist(sch, out):
    import subprocess
    import xml.etree.ElementTree as ET
    r = subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(sch)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    root = ET.parse(out).getroot()
    nets = {n.get("name"): frozenset((x.get("ref"), x.get("pin")) for x in n) for n in root.find("nets")}
    comps = {c.get("ref"): (c.findtext("value"), c.findtext("footprint")) for c in root.find("components")}
    return nets, comps


def euro_to_orig_nodes(nodes, by_pin):
    """Node set of a euro net in orig terms: connector pin J<k>.<n> -> P<roland_no>.1; H* has no pins."""
    out = set()
    for ref, pin in nodes:
        rp = f"{ref}.{pin}"
        if rp in by_pin:
            out.add((f"P{by_pin[rp]['roland_no']}", "1"))
        else:
            assert not re.fullmatch(r"J\d+", ref), rp
            out.add((ref, pin))
    return frozenset(out)


def renamed_nets(euro_nets, orig_nets, by_pin):
    """{Rev-A name: reva_pin} for every euro net whose name KiCad would change in orig (unconnected-* excluded)."""
    orig_by_nodes = {v: k for k, v in orig_nets.items()}
    out = {}
    for name, nodes in euro_nets.items():
        o = orig_by_nodes[euro_to_orig_nodes(nodes, by_pin)]
        if o != name and not name.startswith("unconnected-"):
            pins = sorted((f"{r}.{p}" for r, p in nodes if f"{r}.{p}" in by_pin), key=lambda rp: by_pin[rp]["roland_no"])
            assert pins, (name, o)
            named = re.match(r"Net-\((J\d+)-", name)        # the label goes on the connector the Rev-A name came from
            pins = [rp for rp in pins if named and rp.split(".")[0] == named[1]] or pins
            out[name] = pins[0]
    return out


# ----------------------------------------------------------------------------------------------- project files

FP_LIB = """(fp_lib_table
  (version 7)
  (lib (name "sh-101")(type "KiCad")(uri "${KIPRJMOD}/../lib/footprints/sh-101.pretty")(options "")(descr ""))
  (lib (name "sh101-rb")(type "KiCad")(uri "${KIPRJMOD}/../mechanical/roland-copper/synth/lib/sh101-rb.pretty")(options "")(descr "Rev-B: wire pads P#"))
)
"""
SYM_LIB = """(sym_lib_table
  (version 7)
  (lib (name "sh-101")(type "KiCad")(uri "${KIPRJMOD}/../lib/symbols/sh-101.kicad_sym")(options "")(descr ""))
  (lib (name "sh101-rb")(type "KiCad")(uri "${KIPRJMOD}/../mechanical/roland-copper/synth/lib/sh101-rb.kicad_sym")(options "")(descr "Rev-B: wire pads P#"))
)
"""


# Task 13b-3e (R39, user 24.11): bridges of the "thin track" class are 0.3 mm (edge 59: 0.25 mm), outside the euro width set.
# The orig project only (euro / control are not touched): the width-set assertion and the minimum track width take the two
# class widths.  Mirrored in sc.repair.BRIDGE_CLASS_WIDTHS.
CLASS_WIDTHS = (0.25, 0.3)


def class_dru(euro_dru: bytes) -> bytes:
    """euro .kicad_dru with the class widths 0.3 / 0.25 mm for bridges (orig and control orig take it)."""
    t = euro_dru.decode()
    a = '(rule "RB min track width"\n  (constraint track_width (min 0.3mm)))'
    k = "A.Width == 2mm"
    c = "# Track and arc widths only from the set 0.4 / 0.5 / 0.6 / 0.8 / 1 / 1.27 / 1.5 / 2 mm (zones and teardrops are not tracks)."
    assert t.count(a) == 1 and t.count(k) == 1 and t.count(c) == 1
    t = t.replace(a, a.replace("0.3mm", "0.25mm"))
    t = t.replace(k, k + "".join(f" || A.Width == {w:g}mm" for w in CLASS_WIDTHS[::-1]))
    t = t.replace(c, c[:-1] + "; plus 0.3 / 0.25 mm for the bridges of the thin-track class (user 24.11, Task 13b-3e).")
    return t.encode()


def orig_dru(euro_dru: bytes) -> bytes:
    """orig .kicad_dru = class_dru + blank line + the scan rules (data/rb-13b2b-rules.kicad_dru.part)."""
    part = (SYNTH / "data" / "rb-13b2b-rules.kicad_dru.part").read_bytes()
    return class_dru(euro_dru) + b"\n" + part


def project_bytes():
    pro = json.loads((EURO / f"{EURO_NAME}.kicad_pro").read_text())
    pro["meta"]["filename"] = f"{NAME}.kicad_pro"
    ds = pro["board"]["design_settings"]
    ds["rules"]["min_track_width"] = min(CLASS_WIDTHS)
    ds["track_widths"] = [ds["track_widths"][0]] + sorted(set(ds["track_widths"][1:]) | set(CLASS_WIDTHS))
    return (json.dumps(pro, indent=2, ensure_ascii=False) + "\n").encode()


def main():
    import tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if OUT.exists() and not a.force:
        sys.exit(f"{OUT} exists; use --force to rebuild it from {EURO_NAME}")
    src_path = EURO / f"{EURO_NAME}.kicad_sch"
    text = src_path.read_text(encoding="utf-8")
    _pads, by_pin = load_pads()
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        euro_nets, _ = export_netlist(src_path, td / "euro.xml")
        first, _ = build(text)
        (td / "pass1.kicad_sch").write_text(first, encoding="utf-8")
        orig_nets, _ = export_netlist(td / "pass1.kicad_sch", td / "pass1.xml")
        renamed = renamed_nets(euro_nets, orig_nets, by_pin)
        final, _ = build(text, renamed)
    OUT.mkdir(exist_ok=True)
    files = {
        f"{NAME}.kicad_sch": final.encode("utf-8"),
        f"{NAME}.kicad_pro": project_bytes(),
        f"{NAME}.kicad_dru": orig_dru((EURO / f"{EURO_NAME}.kicad_dru").read_bytes()),
        "fp-lib-table": FP_LIB.encode(),
        "sym-lib-table": SYM_LIB.encode(),
    }
    for n, b in files.items():
        (OUT / n).write_bytes(b)
    sha = lambda b: hashlib.sha256(b).hexdigest()
    print(f"{EURO_NAME}/{EURO_NAME}.kicad_sch {sha(src_path.read_bytes())}")
    for n, b in files.items():
        print(f"{NAME}/{n} {sha(b)}")
    print(f"global labels keeping Rev-A names: {len(renamed)}")
    for k, v in sorted(renamed.items()):
        print(f"  {k} <- {v}")


if __name__ == "__main__":
    main()
