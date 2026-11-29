"""Load the two KiCad XML exports and join their electrically common nets."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
from types import MappingProxyType
from typing import Mapping
import xml.etree.ElementTree as ET


COMMON_DIR = Path(__file__).resolve().parents[1]
EXPORT_DIR = COMMON_DIR.parents[2] / "roland-copper/synth/work"
SYNTH_XML = EXPORT_DIR / "task-13b/v-12/orig-netlist.xml"
CONTROL_XML = EXPORT_DIR / "task-C4/build/pub-12/control-orig-netlist.xml"
SHARED_NETS = ("GNDPWR", "+5V", "-5V", "+9V", "+14V", "+15V")
BOARDS = ("synth", "control")


def spice_net(name: str) -> str:
    """Convert a KiCad net label to a single SPICE node token."""
    return re.sub(r"[^a-zA-Z0-9_+./~-]", "_", name)


@dataclass(frozen=True)
class Part:
    board: str
    ref: str
    value: str
    pins: Mapping[str, str]


def _read(path, board):
    root = ET.parse(path).getroot()
    parts = {}
    pin_nets = defaultdict(dict)
    names = set()
    if root.tag != "export":
        raise ValueError(f"{path}: expected a KiCad XML export")
    for comp in root.findall("./components/comp"):
        ref, value = comp.get("ref"), comp.findtext("value")
        if not ref or value is None or ref in parts:
            raise ValueError(f"{path}: invalid or duplicate component {ref!r}")
        parts[ref] = value
    for net in root.findall("./nets/net"):
        name = net.get("name")
        if not name or name in names:
            raise ValueError(f"{path}: invalid or duplicate net {name!r}")
        names.add(name)
        for node in net.findall("node"):
            ref, pin = node.get("ref"), node.get("pin")
            if ref not in parts or not pin or pin in pin_nets[ref]:
                raise ValueError(f"{path}: invalid or duplicate pin {ref}.{pin} on {name}")
            pin_nets[ref][pin] = name
    if not parts or not names:
        raise ValueError(f"{path}: missing components or nets")
    return {
        ref: Part(board, ref, value, MappingProxyType(pin_nets[ref]))
        for ref, value in parts.items()
    }, names


class Board:
    """Read-only view of both boards and their joined connectivity."""

    @classmethod
    def load(cls, synth_path=SYNTH_XML, control_path=CONTROL_XML):
        sources = dict(zip(BOARDS, (synth_path, control_path)))
        parts, nets = {}, {}
        for board, path in sources.items():
            parts[board], nets[board] = _read(path, board)
        return cls(parts, nets)

    def __init__(self, parts, nets):
        self._parts = parts
        pads = {
            board: {ref: part for ref, part in parts[board].items()
                    if re.fullmatch(r"P[0-9]+", ref)}
            for board in BOARDS
        }
        shared_pads = sorted(pads["synth"].keys() & pads["control"].keys(),
                             key=lambda ref: (int(ref[1:]), ref))
        parent = {(board, name): (board, name) for board in BOARDS for name in nets[board]}

        def find(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        def join(a, b):
            parent[find(b)] = find(a)

        for name in SHARED_NETS:
            if all(name in nets[board] for board in BOARDS):
                join(("synth", name), ("control", name))
        for ref in shared_pads:
            ends = []
            for board in BOARDS:
                part = pads[board][ref]
                if set(part.pins) != {"1"}:
                    raise ValueError(f"{board}:{ref}: expected a single pad on pin 1")
                ends.append((board, part.pins["1"]))
            join(*ends)

        groups = defaultdict(list)
        for key in parent:
            groups[find(key)].append(key)

        def rank(key):
            board, name = key
            return (BOARDS.index(board), name not in SHARED_NETS, name)

        aliases = {}
        used = {"0"}
        # Reserve unprefixed joined names before allocating the local names.
        for group in sorted(groups.values(), key=lambda g: (len(g) == 1, min(map(rank, g)))):
            board, name = min(group, key=rank)
            label = name if len(group) > 1 or name in SHARED_NETS else f"{board}__{name}"
            token = spice_net(label)
            unique = token
            suffix = 2
            while unique.lower() in used:
                unique = f"{token}__{suffix}"
                suffix += 1
            used.add(unique.lower())
            for key in group:
                aliases[key] = unique

        self._aliases = aliases
        self.pad_joins = MappingProxyType({
            ref: self.merged_net("synth", pads["synth"][ref].pins["1"]) for ref in shared_pads
        })
        pins_on = defaultdict(list)
        for board in BOARDS:
            for part in parts[board].values():
                for pin, name in part.pins.items():
                    pins_on[aliases[board, name].lower()].append((board, part.ref, pin))
        self._pins_on = dict(pins_on)

    def part(self, ref, board=None) -> Part:
        if board is not None:
            try:
                return self._parts[board][ref]
            except KeyError:
                raise KeyError(f"unknown component {board}:{ref}") from None
        matches = [parts[ref] for parts in self._parts.values() if ref in parts]
        if len(matches) != 1:
            message = "specify board for ambiguous component" if matches else "unknown component"
            raise KeyError(f"{message} {ref}")
        return matches[0]

    def parts(self, prefix="", board=None) -> tuple[Part, ...]:
        boards = BOARDS if board is None else (board,)
        return tuple(part for name in boards for part in self._parts[name].values()
                     if part.ref.startswith(prefix))

    def merged_net(self, board, name) -> str:
        try:
            return self._aliases[board, name]
        except KeyError:
            raise KeyError(f"unknown XML net {board}:{name}") from None

    def net_of(self, ref, pin, board=None) -> str:
        part = self.part(ref, board)
        try:
            name = part.pins[str(pin)]
        except KeyError:
            raise KeyError(f"{part.board}:{ref} has no XML net on pin {pin}") from None
        return self.merged_net(part.board, name)

    def pins_on(self, net) -> tuple[tuple[str, str, str], ...]:
        return tuple(self._pins_on.get(spice_net(net).lower(), ()))

    def expect(self, table, board=None):
        """Check exact XML values and, if provided, the complete XML pin map."""
        errors = []
        for ref, spec in table.items():
            value, pins = (spec, None) if isinstance(spec, str) else spec
            try:
                part = self.part(ref, board)
            except KeyError as error:
                errors.append(error.args[0])
                continue
            label = f"{part.board}:{ref}"
            if part.value != value:
                errors.append(f"{label}: value expected {value!r}, found {part.value!r}")
            if pins is None:
                continue
            expected = {str(pin): net for pin, net in pins.items()}
            for pin in sorted(expected.keys() | part.pins.keys()):
                want, got = expected.get(pin), part.pins.get(pin)
                if want != got:
                    errors.append(f"{label}.{pin}: net expected {want!r}, found {got!r}")
        if errors:
            raise SystemExit("XML netlist mismatch:\n" + "\n".join(errors))
