#!/usr/bin/env python3
"""Generate the SH-101 envelope simulator from the two board netlists."""

import argparse
import ast
from contextlib import contextmanager
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = HERE / "work"
SYNTH = ROOT / "mechanical/roland-copper/synth"
SYNTH_XML = SYNTH / "work/task-13b/v-12/orig-netlist.xml"
CONTROL_XML = SYNTH / "work/task-C4/build/pub-11/control-orig-netlist.xml"
KICAD = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
SYMBOLS = Path(os.environ.get("KICAD10_SYMBOL_DIR",
                              KICAD.parent.parent / "SharedSupport/symbols"))
LIBRARY = "sh101-env.lib"
BOARD_REFS = (
    *(f"C{i}" for i in range(57, 60)),
    *(f"D{i}" for i in range(32, 35)),
    *(f"Q{i}" for i in range(29, 38)),
    *(f"R{i}" for i in range(141, 167)),
    "U16",
)
POTS = {"RV22": 0.2, "RV23": 0.2, "RV24": 0.5, "RV25": 0.2}
GATE_DELAY, GATE_EDGE, GATE_WIDTH, STOP = 0.010, 0.001, 0.500, 1.5
GATE_NET, CAP_NET, OUT_NET = "/GATE_IN", "/ENV_D_R_WIPER", "Net-(J1-Pin_3)"
THRESHOLD = "Net-(J1-Pin_8)"
MODEL_OPTIONS = (".options gmin=1e-12 abstol=1e-10 vntol=1e-6 reltol=1e-4\n"
                 "+ itl1=500 itl2=500 rshunt=1e12")
TI_TL022 = HERE.parent / "vendor-models/tl022-ti/unpacked/TL022C.301"
# "ti": the vendor macromodel of the op-amp (default when the file is there); "generic": the macro of make_deck.py
OPAMP = os.environ.get("SH101_ENV_OPAMP", "ti" if TI_TL022.exists() else "generic")


def kicad(*args):
    """Serialize all CLI operations with the board project's lock."""
    WORK.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kicad-cli-", dir=WORK) as directory:
        subprocess.run([SYNTH / "tools/klock.sh", KICAD, *args], cwd=HERE,
                       env={**os.environ, "TMPDIR": directory}, check=True)


@contextmanager
def staged_project(name):
    """Keep KiCad's generated local preferences with the scratch files."""
    WORK.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{name}-", dir=WORK) as directory:
        stage = Path(directory)
        for filename in (f"{name}.kicad_sch", f"{name}.kicad_pro", LIBRARY):
            shutil.copy2(HERE / filename, stage / filename)
        yield stage / f"{name}.kicad_sch"


def read_netlist(path):
    root = ET.parse(path)
    values = {p.get("ref"): p.findtext("value") for p in root.findall("./components/comp")}
    nets = defaultdict(dict)
    for net in root.findall("./nets/net"):
        for node in net.findall("node"):
            ref, pin = node.get("ref"), node.get("pin")
            if pin in nets[ref]:
                raise ValueError(f"{path}: {ref}.{pin} occurs more than once")
            nets[ref][pin] = net.get("name")
    return values, nets


def board_circuit():
    synth_values, synth_nets = read_netlist(SYNTH_XML)
    control_values, control_nets = read_netlist(CONTROL_XML)
    for path, values, refs in ((SYNTH_XML, synth_values, BOARD_REFS),
                               (CONTROL_XML, control_values, POTS)):
        missing = set(refs) - values.keys()
        if missing:
            raise ValueError(f"Missing board components in {path}: {', '.join(sorted(missing))}")
    joins = []
    for i in range(83, 93):
        pad = f"P{i}"
        joins.append((pad, control_nets[pad]["1"], synth_nets[pad]["1"]))
    if len({c for _, c, _ in joins}) != len(joins):
        raise ValueError("Unexpected shared control-board ribbon nets")
    aliases = {c: s for _, c, s in joins}
    values = {r: synth_values[r] for r in BOARD_REFS}
    values.update({r: control_values[r] for r in POTS})
    nets = {r: synth_nets[r] for r in BOARD_REFS}
    nets.update({r: {p: aliases[n] for p, n in control_nets[r].items()} for r in POTS})
    expected_pad_nets = (
        "Net-(J1-Pin_1)", "Net-(J1-Pin_2)", OUT_NET, "/ENV_A_WIPER", "/ENV_R",
        CAP_NET, "+5V", THRESHOLD, "/ENV_S_WIPER", "/ENV_D",
    )
    if tuple(s for _, _, s in joins) != expected_pad_nets or synth_nets["P20"] != {"1": GATE_NET}:
        raise ValueError("Unexpected ribbon or gate pad nets")
    expected_pots = {
        "RV22": (CAP_NET, "/ENV_A_WIPER", "/ENV_A_WIPER"),
        "RV23": ("/ENV_D", CAP_NET, CAP_NET),
        "RV24": ("+5V", "/ENV_S_WIPER", THRESHOLD),
        "RV25": ("/ENV_R", CAP_NET, CAP_NET),
    }
    for ref, pins in expected_pots.items():
        if nets[ref] != dict(zip("123", pins)):
            raise ValueError(f"Unexpected slider topology: {ref} {nets[ref]}")
    if (values["U16"] != "TL022" or nets["U16"] != dict(zip("12345678", (
            "Net-(R156-Pad1)", THRESHOLD, "Net-(D33-A)", "GNDPWR", CAP_NET,
            OUT_NET, OUT_NET, "+14V")))):
        raise ValueError(f"Unexpected U16 value or pinout: {values['U16']} {nets['U16']}")
    for ref in values:
        pins = "12345678" if ref == "U16" else "123" if ref[0] == "Q" or ref in POTS else "12"
        if set(nets[ref]) != set(pins):
            raise ValueError(f"Unexpected pin set: {ref} {nets[ref]}")
    gate_resistance = (synth_values["R47"]
                       if set(synth_nets["R47"].values()) == {"+14V", "/GATE_OUT"}
                       else "10k")
    return values, nets, joins, gate_resistance


def q(value):
    return json.dumps(value, ensure_ascii=False)


def xy(p):
    return " ".join(f"{v * 1.27:.4f}".rstrip("0").rstrip(".") for v in p)


def effects(size=1.27, justify="", hide=False):
    align = f" (justify {justify})" if justify else ""
    hidden = " (hide yes)" if hide else ""
    return f"(effects (font (size {size} {size})){align}{hidden})"


def ident(name):
    return uuid.uuid5(uuid.NAMESPACE_URL, f"cozycactus/sh-101/env/{name}")


def subexpressions(block):
    """Read direct child expressions from the KiCad-distributed library format."""
    return re.split(r"(?m)(?=^\t\t\()", block)


class Sheet:
    def __init__(self, project):
        self.project = project
        self.id = ident(project)
        self.library = {}
        self.items = []
        self.wires = set()
        self.pin_nets = {}
        self.anchor_nets = {}
        self.pins = {}
        self.power_index = 0

    def load_symbol(self, lib_id):
        if lib_id not in self.library:
            lib, name = lib_id.split(":")
            source = (SYMBOLS / f"{lib}.kicad_sym").read_text(encoding="utf-8")
            pattern = rf'^\t\(symbol "{re.escape(name)}"\s.*?(?=^\t\(symbol |^\))'
            match = re.search(pattern, source, re.M | re.S)
            if not match or '(extends ' in match[0]:
                raise ValueError(f"Expected a standalone stock symbol: {lib_id}")
            block = match[0].strip()
            self.library[lib_id] = block.replace(q(name), q(lib_id), 1)
        return self.library[lib_id]

    def add(self, ref, lib_id, value, p, *, angle=0, mirror=False, unit=1,
            sim=None, nets=None, fields=None, exclude=False):
        lib = self.load_symbol(lib_id)
        x, y = p
        name = lib_id.split(":")[1]
        pins = {}
        for block in subexpressions(lib):
            body = re.match(rf'\s*\(symbol "{re.escape(name)}_(\d+)_[01]"', block)
            if not body or int(body[1]) not in (0, unit):
                continue
            for pin in re.finditer(
                    r'\(pin [^\n]+\n\s*\(at ([^ ]+) ([^ ]+) [^\n]+\).*?'
                    r'\(number "([^"]+)"', block, re.S):
                dx, dy = (round(float(n) / 1.27) for n in pin.group(1, 2))
                if mirror:
                    dy = -dy
                for _ in range(angle // 90):
                    dx, dy = -dy, dx
                point = x + dx, y - dy
                pins[pin[3]] = point
                if nets is not None:
                    self.pin_nets[(ref, pin[3])] = (point, nets[pin[3]])
                self.pins[(ref, pin[3])] = point
        if not pins:
            raise ValueError(f"No pins in {lib_id}, unit {unit}")

        virtual = ref.startswith("#")
        if fields is None:
            fields = (((x, y - 2), ""), ((x, y + 2), "")) if angle in (90, 270) else (
                ((x + 2, y - 1), "left"), ((x + 2, y + 1), "left"))
        field_angle = angle % 180
        properties = []
        for idx, (key, val) in enumerate((("Reference", ref), ("Value", value))):
            at, justify = fields[idx]
            if angle != 0 and justify:
                justify = {"left": "right", "right": "left"}[justify]
            properties.append(f'(property {q(key)} {q(val)} (at {xy(at)} {field_angle}) '
                              f'{effects(justify=justify, hide=virtual and idx == 0)})')
        for key, val in (sim or {}).items():
            properties.append(f'(property "Sim.{key}" {q(val)} (at {xy(p)} 0) {effects(hide=True)})')
        for key in ("Footprint", "Datasheet", "Description"):
            properties.append(f'(property "{key}" "" (at {xy(p)} 0) {effects(hide=True)})')
        tag = f"{self.project}/{ref}/{unit}"
        pin_ids = " ".join(f'(pin "{n}" (uuid {ident(tag + "/" + n)}))' for n in pins)
        bom = "no" if virtual or exclude else "yes"
        self.items.append(
            f'(symbol (lib_id {q(lib_id)}) (at {xy(p)} {angle}) (unit {unit})'
            f'{" (mirror x)" if mirror else ""} (exclude_from_sim {"yes" if exclude else "no"})'
            f' (in_bom {bom}) (on_board no) (in_pos_files no) (dnp no) (uuid {ident(tag)})\n'
            f'  {" ".join(properties)}\n  {pin_ids}\n'
            f'  (instances (project {q(self.project)} (path "/{self.id}" '
            f'(reference {q(ref)}) (unit {unit})))))')
        return pins

    def point(self, node):
        if isinstance(node, str):
            ref, pin = node.split(".")
            return self.pins[(ref, pin)]
        return node

    def wire(self, *nodes):
        pts = [self.point(node) for node in nodes]
        for a, b in zip(pts, pts[1:]):
            if a == b or (a[0] != b[0] and a[1] != b[1]):
                raise ValueError(f"Invalid wire segment: {a}, {b}")
            self.wires.add(tuple(sorted((a, b))))

    def power(self, name, p):
        self.power_index += 1
        lib = {"+14V": "VDD"}.get(name, name)
        prefix = "#FLG" if name == "PWR_FLAG" else "#PWR"
        upwards = name not in ("GNDPWR", "GND")
        at = p[0], p[1] + (-3 if upwards else 4)
        self.add(f"{prefix}{self.power_index:03d}", f"power:{lib}", name, p,
                 fields=((p, ""), (at, "")), exclude=True)
        if prefix == "#PWR":
            self.anchor_nets[p] = name

    def label(self, name, node, *, direction=None):
        p = self.point(node)
        self.anchor_nets[p] = name
        tag = f"{self.project}/label/{name}/{p}"
        ang = 0 if direction != "left" else 180
        if name.startswith("/") and direction is None:
            self.items.append(f'(label {q(name[1:])} (at {xy(p)} 0) '
                              f'{effects(justify="left bottom")} (uuid {ident(tag)}))')
        else:
            # Global labels preserve the unprefixed names of the original board nets.
            printed = name.removeprefix("/")
            self.items.append(f'(global_label {q(printed)} (shape passive) (at {xy(p)} {ang}) '
                              f'{effects(justify="left" if not ang else "right")} '
                              f'(uuid {ident(tag)}))')

    def note(self, message, p, size=1.27):
        self.items.append(f'(text {q(message)} (at {xy(p)} 0) '
                          f'{effects(size, "left top")} (uuid {ident(self.project + message)}))')

    def wire_items(self):
        # Split at branch endpoints and pins, never at independent crossovers.
        vertices = {p for segment in self.wires for p in segment}
        vertices.update(self.pins.values())
        vertices.update(self.anchor_nets)
        pieces = set()
        for a, b in self.wires:
            inside = sorted(p for p in vertices if
                            a[0] <= p[0] <= b[0] and a[1] <= p[1] <= b[1])
            pieces.update(zip(inside, inside[1:]))
        graph = defaultdict(set)
        for a, b in sorted(pieces):
            graph[a].add(b)
            graph[b].add(a)
            label = f"{self.project}/wire/{a}/{b}"
            yield f'(wire (pts (xy {xy(a)}) (xy {xy(b)})) (stroke (width 0) (type default)) (uuid {ident(label)}))'
        for p, neighbors in sorted(graph.items()):
            if len(neighbors) >= 3:
                yield f'(junction (at {xy(p)}) (diameter 0) (color 0 0 0 0) (uuid {ident(self.project + str(p))}))'

        names = defaultdict(set)
        for (ref, pin), (p, net) in self.pin_nets.items():
            if p not in graph:
                raise ValueError(f"Unwired {ref}.{pin} at {p} ({net})")
            names[p].add(net)
        for p, net in self.anchor_nets.items():
            names[p].add(net)
        visited = set()
        for origin in graph:
            pending = [origin]
            component = set()
            net_names = set()
            while pending:
                p = pending.pop()
                if p in visited:
                    continue
                visited.add(p)
                component.add(p)
                net_names.update(names[p])
                pending.extend(graph[p])
            if len(net_names) > 1:
                raise ValueError(f"Layout joins different source nets {sorted(net_names)} near {origin}: "
                                 f"{sorted((p, sorted(names[p])) for p in component if names[p])}")

    def write(self):
        wires = list(self.wire_items())
        lib = "\n".join(self.library.values())
        content = "\n".join([*self.items, *wires])
        (HERE / f"{self.project}.kicad_sch").write_text(
            f'(kicad_sch (version 20260306) (generator "make_env_sch") (generator_version "10.0")\n'
            f'(uuid {self.id}) (paper "A3")\n'
            '(title_block (title "SH-101 Envelope Generator") (rev "1") '
            '(comment 1 "Transient simulation | S7: GATE"))\n'
            f'(lib_symbols\n{lib}\n)\n{content}\n'
            '(sheet_instances (path "/" (page "1")))\n(embedded_fonts no)\n)\n',
            encoding="utf-8")
        (HERE / f"{self.project}.kicad_pro").write_text(json.dumps({
            "meta": {"filename": f"{self.project}.kicad_pro", "version": 1},
            "schematic": {"drawing": {"intersheets_ref_show": False},
                          # the simulator opens this workbook by itself (plots ready, no set-up by hand)
                          "ngspice": {"workbook_filename": f"{self.project}.wbk"}},
            "sheets": [[str(self.id), ""]],
        }, indent=2) + "\n", encoding="utf-8")
        # Simulator workbook, format version 6 (as KiCad saves it): one transient tab with the three plots.
        spice = lambda net: "V(" + net.replace("(", "_").replace(")", "_") + ")"
        (HERE / f"{self.project}.wbk").write_text(json.dumps({
            "last_sch_text_sim_command": "",
            "tabs": [{
                "analysis": "TRAN",
                "commands": [f".tran 1m {STOP:g}", ".kicad adjustpaths", ".save all", ".probe alli", ".probe allp"],
                "dottedSecondary": True,
                "margins": {"bottom": 45, "left": 70, "right": 70, "top": 30},
                "measurements": [],
                "showGrid": True,
                "traces": [
                    {"color": "rgb(55, 126, 184)", "signal": spice(GATE_NET), "trace_type": 257},
                    {"color": "rgb(255, 127, 0)", "signal": spice(CAP_NET), "trace_type": 257},
                    {"color": "rgb(77, 175, 74)", "signal": spice(OUT_NET), "trace_type": 257},
                ],
            }],
            "user_defined_signals": [],
            "version": 6,
        }, indent=2) + "\n", encoding="utf-8")


def model_library():
    """Copy the model cards and TL022 macro from the control-board deck."""
    source = ast.parse((HERE.parent / "make_deck.py").read_text(encoding="utf-8"))
    deck = next(node for node in source.body if isinstance(node, ast.ClassDef) and node.name == "Deck")
    method = next(node for node in deck.body if isinstance(node, ast.FunctionDef) and node.name == "models")
    lines = [ast.literal_eval(stmt.value.args[0]) for stmt in method.body]
    models = []
    copy = False
    for line in lines:
        if line.startswith(".model"):
            copy = line.split()[1] in {"Q2SC1815", "Q2SA1015", "D1N4148"}
        if line.startswith(".subckt TL022 "):
            copy = True
        if line.startswith(".options"):
            break
        if copy and line and not line.startswith("*"):
            models.append(line)
    vendor = []
    if OPAMP == "ti":
        # Texas Instruments macromodel TL022C.301 (sloj055.zip from ti.com, downloaded 28.11.2026 on the user's
        # request).  Text as in the file; only the DOS line ends and the trailing Ctrl-Z are dropped.
        text = TI_TL022.read_bytes().decode("latin-1").replace("\r", "").replace("\x1a", "")
        vendor = [line.rstrip() for line in text.split("\n") if line.strip()]
        if not any(line.upper().startswith(".SUBCKT TL022C ") for line in vendor):
            raise SystemExit(f"{TI_TL022}: no .SUBCKT TL022C")
    half = "TL022C" if vendor else "TL022"
    # TI pin order: non-inverting, inverting, V+, V-, output; the generic macro: inp inn out vcc vee
    order = "{p} {n} vcc vee {o}" if vendor else "{p} {n} {o} vcc vee"
    return "\n".join([
        "* SH-101 envelope models from mechanical/sim/make_deck.py",
        ("* 2SC1815, 2SA1015, 1N4148: community / generic models.  TL022: the Texas Instruments macromodel TL022C"
         if vendor else "* Community/generic models; TL022 is a rail-limited macro, not a vendor model."),
        *models,
        *vendor,
        "* One eight-pin SPICE instance for the two amplifier units and shared supplies.",
        ".subckt TL022_DUAL outa ina_n ina_p vee inb_p inb_n outb vcc",
        "XA " + order.format(p="ina_p", n="ina_n", o="outa") + " " + half,
        "XB " + order.format(p="inb_p", n="inb_n", o="outb") + " " + half,
        ".ends TL022_DUAL", "",
    ])


def generate(fallback):
    values, nets, _, rg = board_circuit()
    sh = Sheet("sh101-env-r" if fallback else "sh101-env")
    w, label, power = sh.wire, sh.label, sh.power

    def part(ref, p, angle=0, *, mirror=False, unit=1, fields=None):
        value = values[ref]
        pin_nets = nets[ref]
        prefix = ref.rstrip("0123456789")
        if prefix == "R":
            lib = "Device:R"
            sim = {"Device": "R", "Params": f"r={value}", "Pins": "1=+ 2=-"}
        elif prefix == "C":
            lib = "Device:C_Polarized" if len(value.split()) > 1 else "Device:C"
            sim = {"Device": "C", "Params": f"c={value.split()[0]}", "Pins": "1=+ 2=-"}
        elif prefix == "D":
            lib = "Device:D"
            if value != "1N4148":
                raise ValueError(f"Unsupported diode model: {ref} {value}")
            sim = {"Device": "D", "Library": LIBRARY, "Name": "D1N4148", "Pins": "1=K 2=A"}
        elif prefix == "Q":
            if fields is None:
                x, y = p
                fields = (((x + 5, y - 1), "left"), ((x + 5, y + 1), "left"))
            kind = {"2SC1815": "NPN", "2SA1015": "PNP"}[value]
            lib = f"Transistor_BJT:Q_{kind}_ECB"
            sim = {"Device": kind, "Type": "GUMMELPOON", "Library": LIBRARY,
                   "Name": f"Q{value}", "Pins": "1=E 2=C 3=B"}
        elif prefix == "RV":
            match = re.fullmatch(r"(\d+(?:\.\d+)?)(k|M)[AB]", value)
            if not match:
                raise ValueError(f"Unsupported pot value: {ref} {value}")
            ohms = float(match[1]) * {"k": 1000, "M": 1000000}[match[2]]
            if fallback and ref != "RV24":
                value = f"{ohms * POTS[ref] / 1000:g}k"
                lib = "Device:R"
                sim = {"Device": "R", "Params": f"r={value}", "Pins": "1=+ 2=-"}
                pin_nets = {"1": pin_nets["1"], "2": pin_nets["3"]}
            else:
                lib = "Device:R_Potentiometer"
                sim = {"Device": "R", "Type": "POT",
                       "Params": f"r={ohms:g} pos={POTS[ref]:g}", "Pins": "1=r0 2=wiper 3=r1"}
        else:
            lib = "Amplifier_Operational:LM2904"
            sim = {"Device": "SUBCKT", "Library": LIBRARY, "Name": "TL022_DUAL",
                   "Pins": "1=outa 2=ina_n 3=ina_p 4=vee 5=inb_p 6=inb_n 7=outb 8=vcc"}
        sh.add(ref, lib, value, p, angle=angle, mirror=mirror, unit=unit,
               fields=fields, sim=sim, nets=pin_nets)

    def load(ref, value, p, above, bottom):
        sh.add(ref, "Device:R", value, p, sim={"Device": "R", "Params": f"r={value}"},
               nets={"1": above, "2": bottom})

    def source(ref, p, value, above, bottom, pulse=False, angle=0, fields=None):
        params = (f"y1=0 y2=12 td={GATE_DELAY:g} tr={GATE_EDGE:g} tf={GATE_EDGE:g} "
                  f"tw={GATE_WIDTH:g} per=2") if pulse else f"dc={value}"
        kind = "PULSE" if pulse else "DC"
        sh.add(ref, f"Simulation_SPICE:V{kind}", value, p, angle=angle,
               sim={"Device": "V", "Type": kind, "Params": params, "Pins": "1=+ 2=-"},
               nets={"1": above, "2": bottom}, fields=fields)

    def ground(pin, p, name="GNDPWR"):
        w(pin, p)
        power(name, p)

    def rail(pin, p, name="+14V"):
        w(pin, p)
        power(name, p)

    def testpoint(ref, net, p):
        sh.add(ref, "Connector:TestPoint", "Open pad", p, exclude=True,
               fields=(((p[0] + 2, p[1] - 3), "left"), ((p[0] + 2, p[1] - 1), "left")),
               nets={"1": net})

    sh.note("Gate input and VCA gate", (14, 24), 1.8)
    source("V4", (14, 82), "0–12 V", "GATE_SOURCE", "GNDPWR", pulse=True)
    sh.add("R1", "Device:R", rg, (22, 65), angle=90,
           sim={"Device": "R", "Params": f"r={rg}"},
           nets={"1": "GATE_SOURCE", "2": GATE_NET})
    part("R151", (38, 65), 90)
    testpoint("P20", GATE_NET, (29, 58))
    part("Q29", (55, 65))
    part("R150", (45, 78), 180)
    part("R144", (70, 54), 90)
    part("R145", (77, 44), 180)
    part("Q30", (88, 54), mirror=True)
    part("R142", (90, 69))
    part("R143", (80, 67), 180)
    part("C57", (73, 88), 180)
    load("R2", "100k", (90, 88), "Net-(J1-Pin_1)", "GNDPWR")
    w("V4.1", (14, 65), "R1.1")
    ground("V4.2", (14, 91))
    w("R1.2", "R151.1")
    w("P20.1", (29, 65))
    label(GATE_NET, (29, 65))
    w("R151.2", "Q29.3")
    w("R150.2", (45, 65))
    ground("R150.1", (45, 84))
    ground("Q29.1", (57, 74))
    w("Q29.2", (57, 33))
    w((57, 54), "R144.1")
    w("R144.2", "Q30.3")
    rail("R145.2", (77, 38))
    w("R145.1", (77, 54))
    rail("Q30.1", (90, 45))
    w("Q30.2", "R142.1")
    w("R142.2", "R2.1")
    rail("R143.2", (80, 61), "+5V")
    w("R143.1", (80, 81))
    w("C57.2", (73, 81), (90, 81))
    ground("C57.1", (73, 96))
    ground("R2.2", (90, 96))
    w((73, 81), (66, 81))
    label("Net-(J1-Pin_1)", (66, 81), direction="left")

    sh.note("Gate switching and release", (104, 24), 1.8)
    part("R149", (100, 33), 90)
    part("R147", (109, 59))
    part("Q32", (120, 47))
    part("R152", (135, 35), 90)
    part("R153", (144, 27))
    part("Q33", (154, 35), mirror=True)
    part("R146", (169, 39), 180)
    part("D32", (156, 54), 90, fields=(((159, 53), "left"), ((159, 55), "left")))
    part("R157", (142, 66))
    part("Q31", (150, 81))
    part("R148", (164, 73), 270)
    part("R163", (142, 88), 270)
    part("C58", (161, 93))
    w((57, 33), "R149.1")
    w("R149.2", (109, 33), (109, 47), "Q32.3")
    w("R147.1", (109, 47))
    testpoint("P84", "Net-(J1-Pin_2)", (114, 68))
    w("R147.2", (109, 72), (114, 72), "P84.1")
    label("Net-(J1-Pin_2)", (114, 72))
    sh.note("S7 in GATE position", (107, 77))
    ground("Q32.1", (122, 55))
    w("Q32.2", (122, 35), "R152.1")
    w((126, 35), (126, 31))
    label("Net-(D33-K)", (126, 31), direction="left")
    w("R152.2", "Q33.3")
    w("R153.2", (144, 35))
    rail("R153.1", (144, 21))
    rail("Q33.1", (156, 27))
    w("Q33.2", "D32.2")
    w("R146.1", (169, 44), (156, 44))
    rail("R146.2", (169, 34), "+5V")
    w((156, 47), (142, 47), "R157.1")
    w("R157.2", (142, 81), "Q31.3")
    w("Q31.2", (152, 73), "R148.2")
    w("R148.1", (169, 73))
    label("/ENV_R", (169, 73))
    w("Q31.1", (152, 88), "R163.1")
    w((152, 88), (161, 88), "C58.1")
    w("R163.2", (135, 88))
    power("+5V", (135, 88))
    ground("C58.2", (161, 101))

    sh.note("Attack switch", (176, 30), 1.8)
    part("R155", (174, 52), 90)
    part("R154", (180, 43))
    part("Q34", (188, 52), mirror=True)
    part("R141", (199, 65), 270)
    w("D32.1", (156, 61), (166, 61), (166, 52), "R155.1")
    w((160, 61), (160, 65))
    label("Net-(D32-K)", (160, 65), direction="left")
    w("R155.2", "Q34.3")
    w("R154.2", (180, 52))
    rail("R154.1", (180, 36))
    rail("Q34.1", (190, 42))
    w("Q34.2", (190, 65), "R141.2")
    w("R141.1", (205, 65))
    label("/ENV_A_WIPER", (205, 65))

    sh.note("Decay switch and sustain clamp", (174, 78), 1.8)
    part("R159", (178, 100), 90)
    part("Q35", (191, 100))
    part("R165", (185, 109))
    part("R164", (206, 88), 270)
    part("Q36", (205, 116), 180, fields=(((207, 122), "left"), ((207, 124), "left")))
    part("Q37", (221, 102), fields=(((224, 104), "left"), ((225, 106), "left")))
    part("R166", (229, 124))
    w("R159.1", (171, 100), (171, 110))
    label("Net-(R156-Pad1)", (171, 110), direction="left")
    w("R159.2", "Q35.3")
    w("R165.1", (185, 100))
    w("R165.2", (185, 116), (193, 116), "Q35.1")
    w("Q35.2", (193, 88), "R164.2")
    w("R164.1", (211, 88))
    label("/ENV_D", (211, 88))
    w("Q36.1", (203, 109), (193, 109))
    ground("Q36.2", (203, 125))
    w("Q36.3", (229, 116), "R166.1")
    ground("R166.2", (229, 131))
    w("Q37.1", (223, 116))
    rail("Q37.2", (223, 93))

    sh.note("Peak detector and output buffer", (257, 18), 1.8)
    part("D33", (233, 44), fields=(((233, 41), ""), ((233, 47), "")))
    part("D34", (245, 35), 90, fields=(((248, 34), "left"), ((248, 36), "left")))
    part("R161", (245, 23))
    part("R160", (266, 30), 90)
    part("R156", (293, 35), 90)
    part("R158", (257, 55), 180)
    part("R162", (252, 65), 270)
    part("U16", (267, 46), fields=(((267, 39), ""), ((267, 41), "")))
    part("U16", (267, 99), unit=2, mirror=True, fields=(((267, 105), ""), ((267, 107), "")))
    part("U16", (278, 119), unit=3, fields=(((280, 117), "left"), ((280, 119), "left")))
    part("C59", (245, 111))
    load("R3", "100k", (300, 111), OUT_NET, "GNDPWR")
    # Each physical U16 pin has a single coordinate. Units have one reference.
    w("D33.1", (224, 44))
    label("Net-(D33-K)", (224, 44), direction="left")
    w("D33.2", "U16.3")
    w("D34.1", (245, 44))
    rail("R161.1", (245, 18))
    w("R161.2", "D34.2")
    w((245, 30), "R160.1")
    w("R160.2", (279, 30), (279, 46), "U16.1")
    w((279, 35), "R156.1")
    w("R156.2", (307, 35))
    label("Net-(D32-K)", (307, 35))
    w((279, 46), (293, 46))
    label("Net-(R156-Pad1)", (293, 46))
    w("R158.2", (257, 48), "U16.2")
    w((257, 48), (253, 48), (253, 52))
    label(THRESHOLD, (253, 52), direction="left")
    w("R158.1", (257, 60), (267, 60))
    power("+14V", (267, 60))
    w((238, 44), (238, 65), "R162.2")
    w("R162.1", (289, 65), (289, 99))
    w("U16.6", (256, 97), (256, 90), (281, 90), (281, 99))
    w("U16.7", (304, 99))
    label(OUT_NET, (304, 99))
    w("R3.1", (300, 99))
    ground("R3.2", (300, 121))
    w("U16.5", (238, 101))
    w("C59.1", (245, 101))
    ground("C59.2", (245, 124))
    rail("U16.8", (276, 109))
    ground("U16.4", (276, 129))

    sh.note("Front-panel sliders", (49, 130), 1.8)
    for ref, x, caption in (("RV22", 72, "АТАКА"), ("RV23", 133, "СПАД"),
                            ("RV24", 194, "УРОВЕНЬ"), ("RV25", 255, "ЗАТУХАНИЕ")):
        part(ref, (x, 155), fields=(((x - 2, 154), "right"), ((x - 2, 156), "right")))
        sh.note(caption, (x - 6, 169), 1.5)
        if ref != "RV24" and not fallback:
            w(f"{ref}.2", (x + 8, 155), (x + 8, 162), (x, 162), f"{ref}.3")
    w("RV22.1", (72, 139), (268, 139))
    w((238, 101), (238, 139))
    label(CAP_NET, (241, 101))
    label(CAP_NET, (75, 139))
    for ref, x, top in (("RV23", 133, "/ENV_D"), ("RV25", 255, "/ENV_R")):
        w(f"{ref}.1", (x, 146), (x + 1, 146))
        label(top, (x + 1, 146))
        if fallback:
            w(f"{ref}.2", (x, 162))
        w((x, 162), (x + 13, 162), (x + 13, 139))
    if fallback:
        w("RV22.2", (72, 162))
    w((72, 162), (58, 162))
    label("/ENV_A_WIPER", (58, 162))
    rail("RV24.1", (194, 146), "+5V")
    w("Q37.3", (215, 102), (215, 155), "RV24.2")
    label("/ENV_S_WIPER", (199, 155))
    w("RV24.3", (194, 162), (205, 162))
    label(THRESHOLD, (205, 162))

    sh.note("Test supplies", (11, 129), 1.8)
    source("V1", (14, 148), "14", "+14V", "GNDPWR")
    source("V2", (29, 148), "5", "+5V", "GNDPWR")
    source("V3", (21, 170), "0", "GNDPWR", "GND", angle=90,
           fields=(((21, 166), ""), ((21, 174), "")))
    for ref, x, name in (("V1", 14, "+14V"), ("V2", 29, "+5V")):
        w(f"{ref}.1", (x, 140), (x + 6, 140))
        power(name, (x, 140))
        power("PWR_FLAG", (x + 6, 140))
        ground(f"{ref}.2", (x, 157))
    w("V3.1", (13, 170), (13, 174))
    power("GNDPWR", (13, 174))
    w((13, 170), (13, 166))
    power("PWR_FLAG", (13, 166))
    w("V3.2", (30, 170), (30, 174))
    power("GND", (30, 174))
    w((30, 170), (30, 166))
    power("PWR_FLAG", (30, 166))

    sh.note(f".tran 1m {STOP:g}\n{MODEL_OPTIONS}", (12, 189))
    sh.note("Графики: Net-(J1-Pin_3), /ENV_D_R_WIPER и /GATE_IN.", (92, 189), 1.5)
    sh.note("Tune: RV22 (атака), RV23 (спад), RV24 (уровень), RV25 (затухание).",
            (92, 193), 1.5)
    sh.write()
    (HERE / LIBRARY).write_text(model_library(), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pots-as-resistors", action="store_true",
                        help="also generate the rheostat fallback project")
    args = parser.parse_args()
    generate(False)
    if args.pots_as_resistors:
        generate(True)


if __name__ == "__main__":
    main()
