#!/usr/bin/env python3
"""Compare DC operating points of the control XML wiring and physical copper islands.

The circuit and stimuli are identical in both columns. A separate geometry
calculation estimates supply-path resistance with ideal pad, via and zone contacts.
Run from synth/ for the default output directory.
"""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import heapq
from itertools import combinations, product
import json
import math
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


NGSPICE = Path("/opt/homebrew/opt/ngspice/bin/ngspice")
TOLERANCE_V = 0.001
EQUAL_V = 0.000001
SHEET_OHM = 0.000491
END_TOLERANCE_MM = 0.01
GEOMETRY_EPS_MM = 1e-9
ARC_SAGITTA_MM = 0.001
LOADS_A = (0.11, 0.2, 1.0)
CONTROL_PLACEMENT = Path(__file__).resolve().parents[1] / "data/control/placement.json"
POWER_INPUT = "/POWER_9V_IN"
S1_PATH = re.compile(r"/POWER_9V_(?:IN|ON)")
RIBBON = re.compile(r"P(\d+)")
DIAGNOSTICS = ("probe-a", "probe-b")
STATES = ("30pct", "70pct", "mixed", *DIAGNOSTICS)
DIAGNOSTIC_OHM = 22000

# Device models from mechanical/sim/make_deck.py.
MODELS = """.model Q2SC1815 NPN(IS=1E-14 BF=200 VAF=100 IKF=0.3 ISE=1E-13
+ NE=1.5 BR=4 NR=1 VAR=100 IKR=0.1 ISC=1E-13 NC=1.5 RB=10
+ IRB=1E-4 RBM=1 RE=0.1 RC=1 CJE=2.5E-11 VJE=0.75 MJE=0.33
+ CJC=3.5E-12 VJC=0.75 MJC=0.33 FC=0.5 TF=4E-10 XTF=2 VTF=2
+ ITF=0.3 PTF=0 TR=1E-7 XTB=1.5 EG=1.11 XTI=3)
.model Q2SA1015 PNP(IS=1E-14 BF=180 VAF=100 IKF=0.3 ISE=1E-13
+ NE=1.5 BR=4 NR=1 VAR=100 IKR=0.1 ISC=1E-13 NC=1.5 RB=10
+ IRB=1E-4 RBM=1 RE=0.1 RC=1 CJE=3.0E-11 VJE=0.75 MJE=0.33
+ CJC=4.0E-12 VJC=0.75 MJC=0.33 FC=0.5 TF=5E-10 XTF=2 VTF=2
+ ITF=0.3 PTF=0 TR=1E-7 XTB=1.5 EG=1.11 XTI=3)
.model D1N4148 D(IS=2.52E-9 N=1.752 RS=0.568 CJO=4P M=0.4 TT=20N)
.model DLED D(IS=1E-20 N=1.8 RS=10 CJO=10P)
"""


class InputError(ValueError):
    pass


class SpiceError(RuntimeError):
    def __init__(self, message, log=""):
        super().__init__(message)
        self.log = log


def parse_r(value):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([kKmMrR]?)(\d*)", value.strip().replace(" ", ""))
    if not match:
        raise InputError(f"Cannot parse resistor value {value!r}")
    number, suffix, tail = match.groups()
    scale = {"k": 1e3, "K": 1e3, "M": 1e6}.get(suffix, 1)
    return float(f"{number}.{tail}" if tail else number) * scale


def parse_c(value):
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([pnuµm]?)(?:F)?(?:\s+.*)?", value)
    if not match:
        raise InputError(f"Cannot parse capacitor value {value!r}")
    number, suffix = match.groups()
    return float(number) * {"": 1, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3}[suffix]


def parse_pot(value):
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)([kKmM])([AB])\s*", value)
    if not match:
        raise InputError(f"Cannot parse potentiometer value {value!r}")
    number, suffix, taper = match.groups()
    return float(number) * (1e3 if suffix.lower() == "k" else 1e6), taper


def pin_name(pin):
    ref, number = pin
    return f"{ref}.{number}"


def pin_order(number):
    return (0, int(number)) if number.isdecimal() else (1, number)


def mounting_pin(number):
    return bool(re.fullmatch(r"MH\d*", number, re.IGNORECASE))


@dataclass(frozen=True)
class Part:
    ref: str
    value: str
    kind: str
    pins: tuple
    parameter: object = None


def check_roles(ref, functions, expected):
    for number, aliases in expected.items():
        function = functions.get((ref, number), "")
        role = function.removesuffix(f"_{number}").casefold()
        if function and role not in aliases:
            raise InputError(f"{ref}.{number}: XML pinfunction {function!r} contradicts {aliases}")


def read_xml(path):
    root = ET.parse(path).getroot()
    if root.find("components") is None or root.find("nets") is None:
        raise InputError(f"{path}: expected XML components and nets")
    values = {}
    for comp in root.findall("components/comp"):
        ref = comp.attrib["ref"]
        if ref in values:
            raise InputError(f"{path}: duplicate component {ref}")
        values[ref] = comp.findtext("value", "")
    if not values:
        raise InputError(f"{path}: no components")
    return root, values


def read_circuit(path):
    root, values = read_xml(path)
    pin_net, functions = {}, {}
    pins_by_ref = defaultdict(set)
    for net in root.findall("nets/net"):
        name = net.attrib["name"]
        for node in net.findall("node"):
            pin = node.attrib["ref"], node.attrib["pin"]
            if pin[0] not in values or pin in pin_net:
                raise InputError(f"{path}: unknown or duplicate XML pin {pin_name(pin)}")
            pin_net[pin] = name
            functions[pin] = node.get("pinfunction", "")
            if name and not mounting_pin(pin[1]):
                pins_by_ref[pin[0]].add(pin[1])

    parts, omitted = [], {}
    for ref, value in sorted(values.items()):
        pins = pins_by_ref[ref]
        prefix = re.sub(r"\d.*", "", ref)
        parameter, required = None, None
        if prefix == "CMH" or value == "MountingHole":
            omitted[ref] = "mounting hole"
            if pins:
                raise InputError(f"{ref}: mounting hole has electrical pins {sorted(pins)}")
            continue
        if not pins:
            omitted[ref] = "no pins with an XML net"
            continue
        if prefix == "R":
            kind, required, parameter = "R", {"1", "2"}, parse_r(value)
        elif prefix == "C":
            kind, required, parameter = "C", {"1", "2"}, parse_c(value)
        elif prefix == "RV":
            kind, required, parameter = "pot", {"1", "2", "3"}, parse_pot(value)
            check_roles(ref, functions, {
                "1": {"1", "end", "ccw"}, "2": {"2", "w", "wiper"}, "3": {"3", "end", "cw"},
            })
        elif prefix in {"D", "LED"} and value in {"D", "LED", "1N4148"}:
            kind, required, parameter = "D", {"1", "2"}, "DLED" if value == "LED" else "D1N4148"
            check_roles(ref, functions, {"1": {"k", "cathode"}, "2": {"a", "anode"}})
        elif prefix == "Q" and value in {"2SC1815", "2SA1015"}:
            kind, required, parameter = "Q", {"1", "2", "3"}, "Q" + value
            check_roles(ref, functions, {
                "1": {"e", "emitter"}, "2": {"c", "collector"}, "3": {"b", "base"},
            })
        elif RIBBON.fullmatch(ref) and value == "P_wire":
            kind, required = "ribbon", {"1"}
        elif len(pins) >= 2 and prefix not in {"D", "LED", "Q", "P"}:
            kind = "star"
        else:
            raise InputError(f"Unsupported part {ref}, value {value!r}, pins {sorted(pins)}")
        if required is not None and pins != required:
            raise InputError(f"{ref}: expected pins {sorted(required)}, found {sorted(pins)}")
        parts.append(Part(ref, value, kind, tuple(sorted(pins, key=pin_order)), parameter))
    return parts, values, pin_net, omitted


@dataclass(frozen=True)
class Land:
    pin: tuple
    island: object
    net: str
    xy: tuple


def read_islands(path, pin_net):
    lands, ownership, seen = [], {}, set()
    for island in json.loads(path.read_text())["islands"]:
        ident = island["id"]
        if ident in seen:
            raise InputError(f"{path}: duplicate island ID {ident!r}")
        seen.add(ident)
        names = island.get("nets", [island.get("net", "")])
        for ref, pad, x, y in island["pads"]:
            pin = ref, str(pad)
            if pin[1] and ownership.setdefault(pin, ident) != ident:
                raise InputError(f"{pin_name(pin)} is on two islands in {path}")
            # XML resolves the individual pad net when an island lists several nets.
            net = pin_net.get(pin, names[0] if len(names) == 1 else "")
            lands.append(Land(pin, ident, net, (x, y)))
    missing = sorted(pin_name(pin) for pin in pin_net if pin[1] and pin not in ownership)
    if missing:
        raise InputError(f"Missing pad in {path}: {', '.join(missing)}")
    return lands, ownership


def rail_voltages(pin_net):
    rails = {}
    for name in sorted(set(pin_net.values())):
        voltage = re.fullmatch(r"(?:/)?([+-]\d+(?:\.\d+)?)V", name)
        if voltage:
            rails[name] = float(voltage[1])
        elif name in {"GNDPWR", "GND", "AGND", "DGND", "0V"}:
            rails[name] = 0.0
        elif name == POWER_INPUT:
            rails[name] = 9.0
    return rails


@dataclass(frozen=True)
class Circuit:
    parts: list
    pin_net: dict
    rails: dict
    probes: tuple
    ribbon_voltages: dict
    diagnostic_voltages: dict


def make_circuit(parts, pin_net):
    numbers = sorted(int(RIBBON.fullmatch(part.ref)[1]) for part in parts if part.kind == "ribbon")
    # Spread the numbering over the full range of ribbon identifiers in this XML.
    last = max(numbers, default=0)
    voltages = {number: 5 * number / (last + 1) for number in numbers}
    probes = tuple((part.ref, pin) for part in parts for pin in part.pins)
    if not probes:
        raise InputError("No modelled pads")
    # Two repeatable assignments expose same-part terminals which the ribbon
    # sources alone leave within a few microvolts of each other.
    passive_probes = [pin for pin in probes if not RIBBON.fullmatch(pin[0])]
    drives = [5 * (i + 1) / (len(passive_probes) + 1) for i in range(len(passive_probes))]
    generator = random.Random(52398)
    diagnostics = {}
    for state in DIAGNOSTICS:
        generator.shuffle(drives)
        diagnostics[state] = dict(zip(passive_probes, drives))
    return Circuit(parts, pin_net, rail_voltages(pin_net), probes, voltages, diagnostics)


def position(state, ref):
    if state == "mixed" or state in DIAGNOSTICS:
        number = int(re.search(r"\d+", ref)[0])
        return 0.2 if number % 2 == 0 else 0.8
    return {"30pct": 0.3, "70pct": 0.7}[state]


@dataclass
class DeckCase:
    lines: list
    probes: dict
    conflicts: list


def build_case(circuit, wiring, state, index):
    prefix = f"b{index}"
    aliases = {label: f"{prefix}n{i}" for i, label in enumerate(dict.fromkeys(
        wiring[pin] for pin in circuit.probes))}
    probes = {pin: aliases[wiring[pin]] for pin in circuit.probes}
    lines, conflicts = [], []
    available_nodes = set(aliases.values())
    hard = defaultdict(lambda: defaultdict(list))

    for i, part in enumerate(circuit.parts):
        name = f"{prefix}p{i}"
        nodes = [probes[(part.ref, pin)] for pin in part.pins]
        value = part.parameter
        if part.kind in {"R", "C"}:
            lines.append(f"{part.kind}{name} {' '.join(nodes)} {value:.12g}")
        elif part.kind == "pot":
            ohms, _ = value
            proportion = position(state, part.ref)
            lines.extend((f"R{name}a {nodes[0]} {nodes[1]} {ohms * proportion:.12g}",
                          f"R{name}b {nodes[1]} {nodes[2]} {ohms * (1 - proportion):.12g}"))
        elif part.kind == "D":
            lines.append(f"D{name} {nodes[1]} {nodes[0]} {value}")
        elif part.kind == "Q":
            lines.append(f"Q{name} {nodes[1]} {nodes[2]} {nodes[0]} {value}")
        elif part.kind == "star":
            star = f"{name}star"
            available_nodes.add(star)
            for j, node in enumerate(nodes, 1):
                lines.append(f"R{name}s{j} {node} {star} {47000 + j * 1000}")
        elif part.kind == "ribbon":
            pin = part.ref, part.pins[0]
            net = circuit.pin_net[pin]
            if net in circuit.rails:
                hard[nodes[0]][circuit.rails[net]].append(pin_name(pin))
            else:
                number = int(RIBBON.fullmatch(part.ref)[1])
                voltage = circuit.ribbon_voltages[number]
                drive = f"{name}drive"
                available_nodes.add(drive)
                lines.extend((f"V{name} {drive} 0 {voltage:.12g}",
                              f"R{name} {nodes[0]} {drive} 100k"))

    for i, (pin, voltage) in enumerate(circuit.diagnostic_voltages.get(state, {}).items()):
        name = f"{prefix}probe{i}"
        drive = f"{name}drive"
        available_nodes.add(drive)
        lines.extend((f"V{name} {drive} 0 {voltage:.12g}",
                      f"R{name} {probes[pin]} {drive} {DIAGNOSTIC_OHM}"))
    for i, (node, sources) in enumerate(hard.items()):
        if len(sources) > 1:
            conflicts.append({"sources": dict(sources)})
        # Equal-voltage ideal sources in parallel have the same constraint as one.
        for j, voltage in enumerate(sources):
            lines.append(f"V{prefix}rail{i}_{j} {node} 0 {voltage:.12g}")
    for i, node in enumerate(sorted(available_nodes)):
        lines.append(f"R{prefix}sh{i} {node} 0 1e9")
    return DeckCase(lines, probes, conflicts)


def operating_points(cases):
    """Solve independent circuits in one sparse matrix and read the saved OP vectors."""
    nodes = list(dict.fromkeys(node for case in cases for node in case.probes.values()))
    with tempfile.TemporaryDirectory(prefix="control-spice-") as temp:
        folder = Path(temp)
        deck = folder / "batch.cir"
        raw = folder / "op.raw"
        lines = ["Control orig DC comparison", MODELS, ".options reltol=1e-6 abstol=1e-13 vntol=1e-8"]
        for case in cases:
            lines.extend(case.lines)
        lines.extend(".save " + " ".join(f"v({node})" for node in nodes[i:i + 24])
                     for i in range(0, len(nodes), 24))
        lines.extend((".control", "set filetype=ascii", "set numdgt=15", "op",
                      "write op.raw", "quit", ".endc", ".end"))
        deck.write_text("\n".join(lines) + "\n")
        try:
            run = subprocess.run([str(NGSPICE), "-n", "-b", deck.name], cwd=folder,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, timeout=45)
        except subprocess.TimeoutExpired as error:
            log = error.stdout or b""
            raise SpiceError("ngspice timed out", log.decode(errors="replace")) from error
        if run.returncode or not raw.exists() or any(case.conflicts for case in cases):
            raise SpiceError("ngspice failed to produce a valid operating point", run.stdout)
        header, _, content = raw.read_text().partition("Values:\n")
        metadata, _, variables = header.partition("Variables:\n")
        records = [row.split() for row in variables.splitlines() if row.strip()]
        data = [row.split() for row in content.splitlines() if row.strip()]
        try:
            if ("Plotname: Operating Point\n" not in metadata or
                    not re.search(r"^No\. Points:\s+1$", metadata, re.MULTILINE) or
                    len(records) != len(data)):
                raise ValueError("Invalid single-point raw file")
            voltage = {record[1]: float(row[-1]) for record, row in zip(records, data)}
            if any(not math.isfinite(voltage[f"v({node})"]) for node in nodes):
                raise ValueError("Nonfinite operating point")
            return [{pin: voltage[f"v({node})"] for pin, node in case.probes.items()} for case in cases]
        except (ValueError, KeyError, IndexError) as error:
            raise SpiceError(f"Invalid ngspice operating point: {error}", run.stdout) from error


def solve_column(circuit, wiring):
    return dict(zip(STATES, operating_points(
        [build_case(circuit, wiring, state, i) for i, state in enumerate(STATES)])))


def labelled_points(column):
    return {state: {pin_name(pin): voltage for pin, voltage in points.items()}
            for state, points in column.items()}


def voltage_mismatches(circuit, reference, copper, wiring):
    mismatches = []
    for state, pin in product(STATES, circuit.probes):
        expected, actual = reference[state][pin], copper[state][pin]
        delta = actual - expected
        if abs(delta) > TOLERANCE_V:
            mismatches.append({"state": state, "pad": pin_name(pin), "net": circuit.pin_net[pin],
                               "island": wiring[pin], "netlist_v": expected, "copper_v": actual,
                               "delta_v": delta})
    return mismatches


def compare_values(values, path):
    if path is None:
        return {"status": "skipped", "reason": "--netlist-ref was not supplied"}
    _, reference = read_xml(path)
    differences = [{"ref": ref, "value": values.get(ref), "reference_value": reference.get(ref)}
                   for ref in sorted(values.keys() | reference.keys()) if values.get(ref) != reference.get(ref)]
    return {"status": "checked", "reference": str(path), "compared_parts": len(values.keys() | reference.keys()),
            "mismatches": differences}


def split_nodes(wiring, pins):
    return {**wiring, **{pin: f"split:{pin_name(pin)}" for pin in pins}}


def merge_nodes(wiring, islands):
    return {pin: "merged" if island in islands else island for pin, island in wiring.items()}


def injected_wiring(args, wiring):
    for pins in (args.split, args.merge):
        for pin in pins:
            if pin not in wiring:
                raise InputError(f"Fault injection: missing pad {pin_name(pin)}")
    if args.merge:
        islands = {wiring[pin] for pin in args.merge}
        if len(islands) < 2:
            raise InputError("--merge pads must span at least two islands")
        wiring = merge_nodes(wiring, islands)
    return split_nodes(wiring, args.split)


@dataclass
class Mutation:
    kind: str
    pads: tuple
    details: dict
    wiring: dict
    redundant: bool = False


def mutation_candidates(lands, wiring, circuit):
    by_net = Counter(land.net for land in lands if land.net)
    instances = Counter((land.pin, land.island) for land in lands if land.pin[1])
    modelled = set(circuit.probes)
    for land in lands:
        if by_net[land.net] < 2:
            continue
        pin = land.pin
        redundant = instances[pin, land.island] > 1
        remainder = tuple(p for p in circuit.probes if p != pin and wiring[p] == wiring.get(pin))
        details = {"pad": pin_name(pin), "xy_mm": list(land.xy), "net": land.net,
                   "island": land.island}
        if redundant:
            details["note"] = "Another copper land of this XML terminal remains on the island"
        yield Mutation("splits", ((pin,), remainder), details,
                       wiring if redundant else split_nodes(wiring, (pin,)), redundant)

    by_part, by_island = defaultdict(set), defaultdict(set)
    for land in lands:
        by_part[land.pin[0]].add(land.island)
        by_island[land.island].add(land.pin)
    neighbours = defaultdict(list)
    for ref, islands in sorted(by_part.items()):
        for pair in combinations(sorted(islands, key=str), 2):
            neighbours[pair].append(ref)
    for pair, refs in neighbours.items():
        sides = tuple(tuple(sorted(by_island[i])) for i in pair)
        details = {"islands": list(pair), "neighbour_parts": refs,
                   "pads": [[pin_name(p) for p in side] for side in sides],
                   "modelled_pads": [[pin_name(p) for p in side if p in modelled] for side in sides]}
        yield Mutation("merges", sides, details, merge_nodes(wiring, pair))


def classify_miss(mutation, baseline, result, modelled):
    if mutation.redundant:
        return {"class": "pin has a second pad on the same island"}
    a, b = (tuple(pin for pin in side if pin in modelled) for side in mutation.pads)
    if not a or (not b and mutation.kind == "merges"):
        return {"class": "pad of a part that is not modelled"}
    voltages = {}
    for state in STATES:
        # A short is observable through its before-short voltage difference.
        # A split is observable through the separation it creates.
        column = baseline if mutation.kind == "merges" else result
        voltages[state] = {pin_name(pin): column[state][pin] for pin in (*a, *b)}
    spread = max(max(values.values()) - min(values.values()) for values in voltages.values())
    return {"class": "equal potential in every state" if spread <= EQUAL_V else "other",
            "node_voltages_v": voltages, "max_node_difference_v": spread}


def mutation_points(groups):
    """Bisect a failed batch so a numerical failure cannot mask other variants."""
    try:
        points = operating_points([case for group in groups for case in group])
    except SpiceError as error:
        if len(groups) == 1:
            yield error
        else:
            middle = len(groups) // 2
            yield from mutation_points(groups[:middle])
            yield from mutation_points(groups[middle:])
    else:
        for index in range(0, len(points), len(STATES)):
            yield dict(zip(STATES, points[index:index + len(STATES)]))


def run_mutations(circuit, lands, wiring, baseline):
    candidates = list(mutation_candidates(lands, wiring, circuit))
    summary = {kind: {"detected": 0, "total": 0, "misses": [], "rail_conflicts": [], "solver_failures": []}
               for kind in ("splits", "merges")}
    modelled = set(circuit.probes)
    for start in range(0, len(candidates), 16):
        pending, groups = [], []
        for index, mutation in enumerate(candidates[start:start + 16]):
            bucket = summary[mutation.kind]
            bucket["total"] += 1
            if mutation.redundant or not all(set(side) & modelled for side in mutation.pads):
                miss = classify_miss(mutation, baseline, baseline, modelled)
                bucket["misses"].append({**mutation.details, **miss})
                continue
            cases = [build_case(circuit, mutation.wiring, state, index * len(STATES) + j)
                     for j, state in enumerate(STATES)]
            if cases[0].conflicts:
                bucket["detected"] += 1
                bucket["rail_conflicts"].append({**mutation.details, "conflicts": cases[0].conflicts})
                continue
            pending.append(mutation)
            groups.append(cases)
        if not groups:
            continue
        for mutation, result in zip(pending, mutation_points(groups)):
            bucket = summary[mutation.kind]
            if isinstance(result, SpiceError):
                bucket["detected"] += 1
                bucket["solver_failures"].append({**mutation.details, "error": str(result),
                                                  "ngspice_log": result.log})
            elif voltage_mismatches(circuit, baseline, result, mutation.wiring):
                bucket["detected"] += 1
            else:
                miss = classify_miss(mutation, baseline, result, modelled)
                bucket["misses"].append({**mutation.details, **miss})
    return {"status": "checked", "sampled": False, "states": list(STATES),
            "equal_potential_tolerance_v": EQUAL_V, **summary}


class Contacts:
    """Zero-resistance contacts in the geometry network."""

    def __init__(self):
        self.parent = []

    def add(self):
        index = len(self.parent)
        self.parent.append(index)
        return index

    def root(self, index):
        while self.parent[index] != index:
            self.parent[index] = self.parent[self.parent[index]]
            index = self.parent[index]
        return index

    def join(self, first, second):
        self.parent[self.root(first)] = self.root(second)


def track_centreline(track):
    """Return equally spaced samples along the centreline and its exact length."""
    ax, ay = track["start"]
    bx, by = track["end"]
    segment = [track["start"], track["end"]], math.hypot(bx - ax, by - ay)
    if track.get("type") not in (None, "arc") or track.get("mid") is None:
        return segment
    mx, my = track["mid"]
    ux, uy = mx - ax, my - ay
    vx, vy = bx - ax, by - ay
    determinant = 2 * (ux * vy - uy * vx)
    if abs(determinant) < 1e-12:
        return segment
    uu, vv = ux * ux + uy * uy, vx * vx + vy * vy
    cx = (uu * vy - vv * uy) / determinant
    cy = (ux * vv - vx * uu) / determinant
    radius = math.hypot(cx, cy)
    start = math.atan2(-cy, -cx)
    mid = (math.atan2(uy - cy, ux - cx) - start) % math.tau
    end = (math.atan2(vy - cy, vx - cx) - start) % math.tau
    sweep = end if mid <= end else end - math.tau
    # The angular step bounds the chord sagitta by r * step**2 / 8.
    step = min(math.radians(5), math.sqrt(8 * ARC_SAGITTA_MM / radius))
    count = max(1, math.ceil(abs(sweep) / step))
    points = [track["start"]]
    for i in range(1, count):
        angle = start + sweep * i / count
        points.append((ax + cx + radius * math.cos(angle), ay + cy + radius * math.sin(angle)))
    points.append(track["end"])
    return points, radius * abs(sweep)


@dataclass
class CopperTrack:
    id: str
    layer: str
    width: float
    length: float
    points: list
    cuts: list

    def join_at_projection(self, contacts, node, xy, radius):
        """Join the node to the nearest point of this track within radius."""
        x, y = xy
        nearest = None
        radius += GEOMETRY_EPS_MM
        limit_sq = radius ** 2
        count = len(self.points) - 1
        for i, ((ax, ay), (bx, by)) in enumerate(zip(self.points, self.points[1:])):
            if not (min(ax, bx) - radius <= x <= max(ax, bx) + radius and
                    min(ay, by) - radius <= y <= max(ay, by) + radius):
                continue
            dx, dy = bx - ax, by - ay
            length_sq = dx * dx + dy * dy
            if not length_sq:
                continue
            part = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / length_sq))
            distance_sq = (x - (ax + part * dx)) ** 2 + (y - (ay + part * dy)) ** 2
            if distance_sq <= limit_sq:
                nearest = (i + part) * self.length / count
                limit_sq = distance_sq
        if nearest is not None:
            for along, cut_node in self.cuts:
                if abs(along - nearest) <= GEOMETRY_EPS_MM:
                    contacts.join(node, cut_node)
                    return
            self.cuts.append((nearest, node))


def restored_pad_sizes():
    """Read copper diameters for pads whose geometry comes from the placed footprint."""
    if not CONTROL_PLACEMENT.is_file():
        return {}
    restored = json.loads(CONTROL_PLACEMENT.read_text())["restored"]
    return {
        (ref, part["fpid"], str(pin["num"])): ((pin["x"], pin["y"]), pin["pad_mm"])
        for ref, part in restored.items() for pin in part["pins"] if pin.get("pad_mm") is not None
    }


def polygon_contains(point, outline):
    """Test a point against a polygon, including its boundary."""
    x, y = point
    inside = False
    previous = outline[-1]
    for current in outline:
        ax, ay = previous
        bx, by = current
        if (min(ax, bx) - 1e-9 <= x <= max(ax, bx) + 1e-9 and
                min(ay, by) - 1e-9 <= y <= max(ay, by) + 1e-9 and
                abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) <= 1e-9):
            return True
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
        previous = current
    return inside


def zone_contains(point, zone, bounds):
    x, y = point
    left, right, bottom, top = bounds
    return (left <= x <= right and bottom <= y <= top and
            polygon_contains(point, zone["outline"]) and
            not any(polygon_contains(point, hole) for hole in zone.get("holes", ())))


def copper_network(doc, net, restored_sizes):
    contacts = Contacts()
    endpoints, elements = [], []
    tracks = []
    for track in doc["tracks"]:
        layer = track["layer"]
        if track["net"] != net or layer not in {"B.Cu", "F.Cu"}:
            continue
        points, length = track_centreline(track)
        width = track["width_mm"]
        if width <= 0 or length <= 0:
            raise InputError(f"Invalid track geometry for {track['id']}")
        first, second = contacts.add(), contacts.add()
        trace = CopperTrack(track["id"], layer, width, length, points, [(0, first), (length, second)])
        tracks.append(trace)
        for node, end in ((first, "start"), (second, "end")):
            xy = track[end]
            endpoints.append((node, xy, trace))
            elements.append((node, {"id": trace.id, "end": end, "layer": layer, "xy_mm": xy}))

    for node, xy, trace in endpoints:
        for other in tracks:
            if other is not trace and other.layer == trace.layer:
                other.join_at_projection(contacts, node, xy, other.width / 2)
    for (first, xy, trace), (second, other_xy, other) in combinations(endpoints, 2):
        if trace.layer == other.layer and math.dist(xy, other_xy) <= END_TOLERANCE_MM:
            contacts.join(first, second)

    pads, missing_diameter = {}, set()
    pad_centres = []
    for footprint in doc["footprints"]:
        for pad in footprint["pads"]:
            if pad.get("net") != net:
                continue
            pin = footprint["ref"], str(pad["num"])
            if pin not in pads:
                pads[pin] = contacts.add()
            node = pads[pin]
            xy = pad["xy"]
            diameter = pad.get("d")
            if diameter is None and pad.get("no_drawing_pad"):
                size = restored_sizes.get((pin[0], footprint.get("fpid"), pin[1]))
                if size and math.dist(xy, size[0]) <= END_TOLERANCE_MM:
                    diameter = size[1]
            if diameter is None:
                missing_diameter.add(pin_name(pin))
            pad_centres.append((node, xy, diameter / 2 if diameter is not None else 0))
            elements.append((node, {"id": pin_name(pin), "end": "pad centre", "xy_mm": xy}))

    for index, via in enumerate(doc.get("vias", ())):
        if via.get("net") == net:
            node = contacts.add()
            xy = via["xy"]
            pad_centres.append((node, xy, via["d"] / 2))
            elements.append((node, {"id": via.get("id") or via.get("of") or f"via {index}",
                                    "end": "via centre", "xy_mm": xy}))

    for node, xy, radius in pad_centres:
        for end, end_xy, _ in endpoints:
            if math.dist(xy, end_xy) <= radius + GEOMETRY_EPS_MM:
                contacts.join(node, end)
        for track in tracks:
            track.join_at_projection(contacts, node, xy, radius)

    for zone in doc["zones"]:
        if zone["net"] != net or not zone["outline"]:
            continue
        xs, ys = zip(*zone["outline"])
        bounds = min(xs), max(xs), min(ys), max(ys)
        layer = zone.get("layer", "B.Cu")
        candidates = [(node, xy) for node, xy, _ in pad_centres]
        candidates.extend((node, xy) for node, xy, track in endpoints if layer == track.layer)
        zone_node = contacts.add()
        for node, xy in candidates:
            if zone_contains(xy, zone, bounds):
                contacts.join(zone_node, node)

    graph = defaultdict(list)
    for track in tracks:
        cuts = sorted(track.cuts)
        for (start, first), (end, second) in zip(cuts, cuts[1:]):
            first, second = contacts.root(first), contacts.root(second)
            if first == second:
                continue
            length = end - start
            section = {"id": track.id, "layer": track.layer, "length_mm": length,
                       "width_mm": track.width, "resistance_ohm": SHEET_OHM * length / track.width}
            graph[first].append((second, section))
            graph[second].append((first, section))
    return (graph, {pin: contacts.root(node) for pin, node in pads.items()}, sorted(missing_diameter),
            [(contacts.root(node), element) for node, element in elements])


def shortest_paths(graph, source):
    distances, previous = {source: 0.0}, {}
    pending = [(0.0, source)]
    while pending:
        distance, node = heapq.heappop(pending)
        if distance > distances[node]:
            continue
        for neighbour, track in graph.get(node, ()):
            total = distance + track["resistance_ohm"]
            if total < distances.get(neighbour, math.inf):
                distances[neighbour] = total
                previous[neighbour] = node, track
                heapq.heappush(pending, (total, neighbour))
    return distances, previous


def equivalent_resistance(graph, connected, source, target):
    """Eliminate internal nodes by the conductance form of a star-mesh transform."""
    if source == target:
        return 0.0
    conductance = {node: defaultdict(float) for node in connected}
    for node, edges in conductance.items():
        for neighbour, track in graph.get(node, ()):
            edges[neighbour] += 1 / track["resistance_ohm"]
    internal = set(connected) - {source, target}
    while internal:
        node = min(internal, key=lambda index: len(conductance[index]))
        internal.remove(node)
        edges = conductance.pop(node)
        total = sum(edges.values())
        for first, gain in edges.items():
            conductance[first].pop(node)
        for (first, gain), (second, other_gain) in combinations(edges.items(), 2):
            coupled = gain * other_gain / total
            conductance[first][second] += coupled
            conductance[second][first] += coupled
    return 1 / conductance[source][target]


def copper_components(graph, elements):
    remaining = {node for node, _ in elements}
    groups = []
    while remaining:
        connected, _ = shortest_paths(graph, min(remaining))
        groups.append([element for node, element in elements if node in connected])
        remaining.difference_update(connected)
    return groups


def describe_copper_point(point):
    x, y = point["xy_mm"]
    layer = f" {point['layer']}" if "layer" in point else ""
    return f"`{point['id']}` {point['end']}{layer} ({x:.6f}, {y:.6f})"


def copper_resistance(path, circuit):
    doc = json.loads(path.read_text())
    restored_sizes = restored_pad_sizes()
    networks = {}
    for net in sorted(set(circuit.rails) | {name for name in circuit.pin_net.values()
                                           if S1_PATH.fullmatch(name)}):
        pins = [pin for pin, name in circuit.pin_net.items() if name == net]
        sources = [pin for pin in pins if RIBBON.fullmatch(pin[0])]
        s1_pins = [pin for pin in pins if pin[0] == "S1"]
        is_s1_path = bool(S1_PATH.fullmatch(net) and s1_pins)
        graph, pads, missing_diameter, elements = copper_network(doc, net, restored_sizes)
        paths, reached = [], set()
        for source in sources:
            if source not in pads:
                continue
            distances, previous = shortest_paths(graph, pads[source])
            for target in s1_pins if is_s1_path else pins:
                if source == target:
                    continue
                route = {"from": pin_name(source), "to": pin_name(target)}
                paths.append(route)
                if pads.get(target) not in distances:
                    route.update(status="not modelled",
                                 reason=("No target pad geometry" if target not in pads else
                                         "Ribbon and target are in separate copper components"))
                    continue
                reached.update((source, target))
                node = pads[target]
                tracks = []
                while node in previous:
                    node, track = previous[node]
                    tracks.append(track)
                resistance = equivalent_resistance(graph, distances, pads[source], pads[target])
                route.update(status="modelled", resistance_ohm=resistance,
                             narrowest_track=min(tracks, key=lambda track: track["width_mm"], default=None),
                             loads=[{"current_a": amps, "drop_v": amps * resistance,
                                     "power_w": amps ** 2 * resistance} for amps in LOADS_A])
        targets = s1_pins if is_s1_path else pins
        paths.extend({"from": pin_name(source), "to": pin_name(target), "status": "not modelled",
                      "reason": "No ribbon pad geometry"}
                     for source, target in product((pin for pin in sources if pin not in pads), targets)
                     if source != target)
        networks[net] = {"s1_path": is_s1_path, "paths": paths, "no_pad_diameter": missing_diameter,
                         "unreached_pads": [{"pad": pin_name(pin), "status": "not modelled"}
                                            for pin in pins if pin not in reached]}
        if is_s1_path and any(route["status"] == "not modelled" for route in paths):
            networks[net]["copper_components"] = copper_components(graph, elements)
    return {
        "status": "checked", "doc": str(path), "copper_thickness_um": 35, "sheet_ohm": SHEET_OHM,
        "endpoint_tolerance_mm": END_TOLERANCE_MM,
        "approximation": (
            "Each zone is one 0-ohm node joining same-layer track ends and pad/via centres inside "
            "its outline and outside holes. Zones with no layer are B.Cu. Same-layer track ends "
            "within half the receiving track width join its centreline. Pads and vias join tracks "
            "on either layer within their radii. Interior contacts split tracks at the projection, "
            "using sampled centrelines for arcs and true arc length for resistance. "
            "Matching restored pads use diameters from data/control/placement.json. "
            "Pads of unknown diameter use their centres only. Resistance uses all parallel "
            "branches. The narrowest section is selected along the minimum-resistance route."
        ),
        "nets": networks,
    }


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def report_lines(tag, results, mutations, copper):
    lines = [f"# Control orig DC comparison — {tag}", "",
             f"**{results['status'].capitalize()}**. {results['compared_pads']} XML terminals compared "
             f"across {len(results['states'])} states with a 1 mV absolute tolerance. "
             f"{len(results['voltage_mismatches'])} pad-state voltage mismatches.", "",
             "Each column uses the same devices, ribbon stimulus and 1 GΩ node shunts. "
             "Pot positions give the electrical fraction from pin 1 to the wiper. "
             "Pot tapers are recorded from the XML. Two additional mixed-position states "
             "apply deterministic 0–5 V biases through 22 kΩ at non-ribbon terminals.", "",
             "Hard-tied rails " + ", ".join(f"`{net}` ({value:g} V)" for net, value in results["rails_v"].items())
             + ". Each other ribbon pad, including `/POWER_9V_ON`, has a distinct "
             "0–5 V drive through 100 kΩ.", "",
             "Pin roles: transistor 1 E / 2 C / 3 B, diode 1 K / 2 A, pot 1 and 3 ends / 2 wiper. "
             "The tool checks supplied XML pinfunctions.", ""]
    values = results["value_comparison"]
    if values["status"] == "skipped":
        lines.extend(("Value-string comparison skipped because `--netlist-ref` was omitted.", ""))
    else:
        lines.extend((f"Compared {values['compared_parts']} XML part value strings. "
                      f"{len(values['mismatches'])} differences.", ""))
        lines.extend(f"- {row['ref']}: {row['value']!r} versus {row['reference_value']!r}"
                     for row in values["mismatches"])
    lines.extend(("Stand-in stars (one distinct resistor per pin): " +
                  (", ".join(f"{part['ref']} ({part['value']})" for part in results["stand_ins"]) or "none") + ".",
                  f"Unmodelled items: {len(results['not_modelled']['parts'])} XML parts and "
                  f"{len(results['not_modelled']['lands'])} copper lands. See the results JSON for the list.", ""))
    if results.get("solver_failure"):
        error = results["solver_failure"]
        lines.extend((f"Copper ngspice operating point failed. See `{error['log']}`.", ""))
    if results["voltage_mismatches"]:
        lines.extend(("| XML net | Pad | States over tolerance | Peak absolute difference (V) |",
                      "|---|---|---:|---:|"))
        by_pad = defaultdict(list)
        for mismatch in results["voltage_mismatches"]:
            by_pad[mismatch["net"], mismatch["pad"]].append(abs(mismatch["delta_v"]))
        ordered = sorted(by_pad.items(), key=lambda row: (row[0][0], -max(row[1]), row[0][1]))
        for (net, pad), deltas in ordered:
            lines.append(f"| {net} | {pad} | {len(deltas)} | {max(deltas):.6g} |")
        lines.append("")
    if mutations["status"] == "checked":
        lines.extend(("## Mutation coverage", ""))
        for kind in ("splits", "merges"):
            bucket = mutations[kind]
            counts = Counter(row["class"] for row in bucket["misses"])
            reasons = ", ".join(f"{count} {reason}" for reason, count in sorted(counts.items())) or "no misses"
            lines.append(f"- {kind.capitalize()} {bucket['detected']}/{bucket['total']} detected ({reasons}).")
        lines.extend(("", "The mutation JSON lists every miss and all ideal-rail conflicts.", ""))
    if copper["status"] == "checked":
        load_columns = " | ".join(f"Drop / power at {amps:g} A (mV / mW)" for amps in LOADS_A)
        lines.extend(("## Supply copper resistance", "", copper["approximation"], "",
                      "The 0.11 A load represents the Roland rating of 1 W at 9 V.", "",
                      f"| 9 V net | Copper path | R (mΩ) | Narrowest track (id, section length × width in mm) | "
                      f"{load_columns} |",
                      "|---|---|---:|---|" + "---:|" * len(LOADS_A)))
        for net, network in copper["nets"].items():
            if not network["s1_path"]:
                continue
            for route in network["paths"]:
                start = f"| {net} | {route['from']} → {route['to']}"
                if route["status"] == "not modelled":
                    lines.append(start + f" | not modelled | {route['reason']} |" + " — |" * len(LOADS_A))
                    continue
                track = route["narrowest_track"]
                narrow = (f"{track['id']}, {track['length_mm']:.4f} × {track['width_mm']:.4f}"
                          if track else "no resistive track on route")
                loads = " | ".join(f"{load['drop_v'] * 1e3:.4f} / {load['power_w'] * 1e3:.4f}"
                                   for load in route["loads"])
                lines.append(f"{start} | {route['resistance_ohm'] * 1e3:.4f} | {narrow} | {loads} |")
        for net, network in copper["nets"].items():
            groups = network.get("copper_components", [])
            if not groups:
                continue
            lines.extend(("", f"### Disconnected path geometry for `{net}`", ""))
            if len(groups) == 1:
                lines.append("- Modelled points (mm) — " + ", ".join(map(describe_copper_point, groups[0])))
            for group_a, group_b in combinations(groups, 2):
                a, b = min(product(group_a, group_b),
                           key=lambda pair: math.dist(pair[0]["xy_mm"], pair[1]["xy_mm"]))
                gap = math.dist(a["xy_mm"], b["xy_mm"])
                lines.append(f"- Closest recorded points across components (mm) — "
                             f"{describe_copper_point(a)} and {describe_copper_point(b)} "
                             f"are {gap:.6f} mm apart. All component coordinates are in the copper JSON.")
        lines.extend(("", "Rail paths, disconnected pads and missing pad diameters are listed in the copper JSON.", ""))
    return lines


def split_arg(value):
    pins = []
    for label in value.split(","):
        ref, dot, pin = label.partition(".")
        if not dot or not ref or not pin:
            raise argparse.ArgumentTypeError(f"Expected REF.PIN, found {label!r}")
        pins.append((ref, pin))
    return pins


def safe_name(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise argparse.ArgumentTypeError("Use only letters, digits, underscores and hyphens")
    return name


def compare(args):
    parts, values, pin_net, omitted = read_circuit(args.netlist)
    circuit = make_circuit(parts, pin_net)
    lands, ownership = read_islands(args.islands, pin_net)
    wiring = injected_wiring(args, ownership)
    value_comparison = compare_values(values, args.netlist_ref)
    copper = (copper_resistance(args.doc, circuit) if args.doc else
              {"status": "skipped", "reason": "--doc was not supplied"})
    args.out.mkdir(parents=True, exist_ok=True)
    tag = args.tag + (f"--{args.state}" if args.state else "")
    mutations = {"status": "skipped", "reason": "--mutations was not requested"}
    results = {
        "status": "match",
        "inputs": {"netlist": str(args.netlist), "islands": str(args.islands)},
        "states": list(STATES), "tolerance_v": TOLERANCE_V,
        "modelled_pads": len(circuit.probes), "compared_pads": 0,
        "rails_v": circuit.rails, "rail_ribbon_pads": {
            net: [pin_name(pin) for pin in circuit.probes if circuit.pin_net[pin] == net
                  and RIBBON.fullmatch(pin[0])] for net in circuit.rails},
        "ribbon_drives_v": {part.ref: circuit.ribbon_voltages[int(RIBBON.fullmatch(part.ref)[1])]
                            for part in parts if part.kind == "ribbon"
                            and pin_net[part.ref, part.pins[0]] not in circuit.rails},
        "diagnostic_bias": {"series_ohm": DIAGNOSTIC_OHM, "voltages_v": {
            state: {pin_name(pin): voltage for pin, voltage in drives.items()}
            for state, drives in circuit.diagnostic_voltages.items()}},
        "fault_injection": {"split": [pin_name(pin) for pin in args.split],
                            "merge": [pin_name(pin) for pin in args.merge]},
        "stand_ins": [{"ref": part.ref, "value": part.value, "pins": list(part.pins)}
                      for part in parts if part.kind == "star"],
        "pot_tapers": {part.ref: part.parameter[1] for part in parts if part.kind == "pot"},
        "not_modelled": {"parts": omitted, "lands": []},
        "terminal_nets": {pin_name(pin): pin_net[pin] for pin in circuit.probes},
        "value_comparison": value_comparison, "voltage_mismatches": [],
    }
    modelled = set(circuit.probes)
    for land in lands:
        if land.pin in modelled:
            continue
        ref, pad = land.pin
        reason = ("mounting hole" if mounting_pin(pad) else
                  omitted.get(ref, "no XML net" if not land.net else "no XML electrical terminal"))
        results["not_modelled"]["lands"].append({
            "pad": pin_name(land.pin), "xy_mm": list(land.xy), "island": land.island, "reason": reason})
    baseline = solve_column(circuit, pin_net)
    results["operating_points_v"] = {"netlist": labelled_points(baseline)}
    try:
        actual = solve_column(circuit, wiring)
    except SpiceError as error:
        log_path = args.out / f"ngspice-control-{tag}.log"
        log_path.write_text(error.log)
        results["solver_failure"] = {"error": str(error), "log": log_path.name}
        if args.mutations:
            mutations = {"status": "skipped", "reason": "Copper baseline failed"}
    else:
        results["operating_points_v"]["copper"] = labelled_points(actual)
        results["compared_pads"] = len(circuit.probes)
        results["compared_copper_lands"] = sum(land.pin in modelled for land in lands)
        results["voltage_mismatches"] = voltage_mismatches(circuit, baseline, actual, wiring)
        if args.mutations:
            mutations = run_mutations(circuit, lands, ownership, actual)
    mismatch = bool(results["voltage_mismatches"] or results.get("solver_failure")
                    or value_comparison.get("mismatches"))
    results["status"] = "mismatch" if mismatch else "match"
    results["mismatch_count"] = (len(results["voltage_mismatches"]) + bool(results.get("solver_failure"))
                                 + len(value_comparison.get("mismatches", ())))
    write_json(args.out / f"results-compare-control-{tag}.json", results)
    write_json(args.out / f"mutations-control-{tag}.json", mutations)
    write_json(args.out / f"copper-r-control-{tag}.json", copper)
    report = args.out / f"report-control-{tag}.md"
    report.write_text("\n".join(report_lines(tag, results, mutations, copper)) + "\n")
    print(f"{tag}: {results['status']}, {results['mismatch_count']} mismatches, "
          f"{results['compared_pads']} pads × {len(STATES)} states. {report}")
    return int(mismatch)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlist", type=Path, required=True)
    parser.add_argument("--netlist-ref", type=Path)
    parser.add_argument("--islands", type=Path, required=True)
    parser.add_argument("--doc", type=Path)
    parser.add_argument("--tag", type=safe_name, required=True)
    parser.add_argument("--out", type=Path, default=Path("work/task-C4/sim"))
    parser.add_argument("--state", type=safe_name, help="suffix for injected-fault results")
    parser.add_argument("--merge", type=split_arg, default=[])
    parser.add_argument("--split", type=split_arg, default=[])
    parser.add_argument("--mutations", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.merge or args.split) != bool(args.state):
        parser.error("--state and fault injection must be supplied together")
    if args.mutations and args.state:
        parser.error("--mutations requires an unfaulted copper baseline")
    try:
        return compare(args)
    except (ValueError, ET.ParseError, KeyError, TypeError, OSError, SpiceError) as error:
        print(f"Could not check: {error}", file=sys.stderr)
        if isinstance(error, SpiceError) and error.log:
            print(error.log, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
