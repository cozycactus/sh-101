"""Build SPICE circuits from the XML parts and an explicit test harness."""

from math import isfinite
from pathlib import Path
import re

from .netlist import BOARDS, COMMON_DIR


MODELS_DIR = COMMON_DIR / "models"
BJT_MODELS = {value: f"Q{value}" for value in ("2SC1815", "2SA1015", "2SC945")}
DIODE_MODELS = {
    **{value: f"D{value}" for value in ("1N4148", "1N4007", "1SZ46A", "SS14", "1N5819", "LED")},
    "D": "DGENERIC",
}
OPAMP_MODELS = {
    "TL022": ("TL022_DUAL", "tl022.lib"),
    "TL062": ("TL062_DUAL", "tl062.lib"),
    "M5218L": ("GENERIC_OPAMP_DUAL", "generic_opamp.lib"),
}
_SUFFIXES = {"": "", "r": "", "R": "", "M": "Meg", "meg": "Meg", "Meg": "Meg", "MEG": "Meg",
             "k": "k", "K": "k", "g": "g", "G": "g", "t": "t", "T": "t",
             "m": "m", "u": "u", "U": "u", "µ": "u", "μ": "u",
             "n": "n", "N": "n", "p": "p", "P": "p", "f": "f", "F": "f"}
_NAME = re.compile(r"[a-zA-Z0-9_]+")


def spice_value(value) -> str:
    """Translate a nominal such as 4n7, 1M5 or '10u 16v' into SPICE notation."""
    tokens = str(value).split()
    token = tokens[0] if tokens else ""
    embedded = re.fullmatch(r"([+-]?\d+)([a-zA-Zµμ]+)(\d+)", token)
    plain = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)([a-zA-Zµμ]*)", token)
    if plain and plain[2] in _SUFFIXES:
        number, suffix = plain.groups()
    elif embedded:
        integer, suffix, fraction = embedded.groups()
        number = f"{integer}.{fraction}"
    else:
        raise ValueError(f"unrecognized SPICE nominal: {value!r}")
    if suffix not in _SUFFIXES:
        raise ValueError(f"unrecognized SPICE suffix in {value!r}")
    return number + _SUFFIXES[suffix]


def _position(value):
    value = float(value)
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"potentiometer position must be in [0, 1], got {value}")
    # A vanishing arm would make XSPICE use a zero resistance.
    return min(1.0 - 1e-9, max(1e-9, value))


def _number(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError(f"expected a finite number, got {value!r}")
    return f"{number:.15g}"


class Deck:
    """Assemble a circuit, with notes for every stand-in and behavioral model."""

    def __init__(self, board=None, title="SH-101 simulation"):
        if not title.strip() or "\n" in title or "\r" in title:
            raise ValueError("deck title must be a nonempty single line")
        self.board = board
        self.title = title
        self._lines = []
        self._includes = {}
        self._instances = set()
        self._stubs = []
        self._behaviors = []

    def include(self, path):
        """Include a library, resolving the path at the call site."""
        path = Path(path).expanduser().resolve(strict=True)
        if not path.is_file() or any(char in str(path) for char in '"\n\r'):
            raise ValueError(f"invalid SPICE include: {path}")
        self._includes[path] = None

    def directive(self, text):
        """Append trusted SPICE directives, for example .options."""
        self._lines.extend(text.strip().splitlines())

    def _add_instance(self, name, *fields):
        if not _NAME.fullmatch(name):
            raise ValueError(f"invalid SPICE device name: {name!r}")
        if name.lower() in self._instances:
            raise ValueError(f"duplicate SPICE device name: {name}")
        if any(not field or any(char.isspace() for char in field) for field in fields):
            raise ValueError(f"invalid SPICE token in {name}: {fields!r}")
        self._instances.add(name.lower())
        self._lines.append(" ".join((name, *fields)))
        return name

    def _part_nodes(self, ref, board, pins):
        if self.board is None:
            raise ValueError("this operation requires Deck(Board.load())")
        part = self.board.part(ref, board)
        if pins is None:
            pins = range(1, len(part.pins) + 1)
            if set(part.pins) != set(map(str, pins)):
                raise ValueError(f"{part.board}:{ref}: specify pins= for a non-contiguous pinout")
        nodes = tuple(self.board.net_of(ref, pin, part.board) for pin in pins)
        label = part.ref
        other = next(name for name in BOARDS if name != part.board)
        try:
            self.board.part(ref, other)
        except KeyError:
            pass
        else:
            label = f"{ref}_{part.board}"
        return part, label, nodes

    def add(self, refs, board=None) -> tuple[str, ...]:
        """Add supported XML parts in order and return their SPICE instance names."""
        if isinstance(refs, str):
            refs = refs.split()
        return tuple(self.add_part(ref, board) for ref in refs)

    def add_part(self, ref, board=None, *, position=0.5, model=None) -> str:
        """Add one XML part; model= may override a diode or BJT card."""
        if self.board is None:
            raise ValueError("this operation requires Deck(Board.load())")
        part = self.board.part(ref, board)
        prefix = part.ref.rstrip("0123456789")
        if model is not None and prefix not in ("D", "Q"):
            raise ValueError(f"{ref}: model override is available for diodes and BJTs")
        try:
            return self._add_part(part, prefix, position, model)
        except (KeyError, ValueError) as error:
            raise ValueError(f"{part.board}:{ref} ({part.value}): {error}") from error

    def _add_part(self, part, prefix, position, model):
        ref, board, value = part.ref, part.board, part.value
        orders = {"R": (1, 2), "C": (1, 2), "RV": (1, 2, 3), "D": (2, 1), "Q": (2, 3, 1)}
        if prefix in orders:
            _, label, nodes = self._part_nodes(ref, board, orders[prefix])
            if prefix in ("R", "C"):
                return self._add_instance(label, *nodes, spice_value(value))
            if prefix == "RV":
                resistance = spice_value(value.split()[0].rstrip("AB"))
                pos = _number(_position(position))
                name = self._add_instance(f"A{label}", *nodes, f"__{label}")
                self._lines.append(f".model __{label} potentiometer(r={resistance} position={pos})")
                return name
            if model is None:
                models = DIODE_MODELS if prefix == "D" else BJT_MODELS
                model = models.get(value.upper())
                if model is None:
                    raise ValueError(f"unknown device model for {value!r}; include a model and pass model=")
                self.include(MODELS_DIR / "discrete.lib")
            return self._add_instance(label, *nodes, model)
        if prefix == "U" and value.upper() in OPAMP_MODELS:
            model, filename = OPAMP_MODELS[value.upper()]
            self.include(MODELS_DIR / filename)
            _, label, nodes = self._part_nodes(ref, board, range(1, 9))
            if model == "TL022_DUAL":
                return self._add_instance(f"X{label}", *nodes, model)
            reason = ("TI SLOJ063 dual op-amp" if model == "TL062_DUAL"
                      else "generic non-vendor dual op-amp")
            return self.subckt(label, model, nodes, reason=f"{value}: {reason}")
        raise ValueError("unsupported component; use add_subckt() for a supplied subcircuit")

    def add_subckt(self, ref, model, board=None, *, pins=None, reason=None) -> str:
        """Bind a subcircuit to XML pins; default order is contiguous 1…N."""
        part, label, nodes = self._part_nodes(ref, board, pins)
        if part.value.upper() == "TL062" and model == "TL062_DUAL":
            self.include(MODELS_DIR / OPAMP_MODELS["TL062"][1])
        description = reason or f"XML component {part.board}:{ref} ({part.value})"
        return self.subckt(label, model, nodes, reason=description)

    def subckt(self, name, model, nodes, *, reason):
        """Add a subcircuit at explicit SPICE nodes and record its role."""
        nodes = tuple(nodes)
        if not nodes:
            raise ValueError(f"{name}: subcircuit needs at least one pin")
        instance = self._add_instance(f"X{name}", *nodes, model)
        self._behaviors.append(f"{instance} {model}: {reason}")
        return instance

    def stub_v(self, name, p, n, voltage, *, reason="ideal DC voltage source"):
        instance = self._add_instance(f"V{name}", p, n, "DC", _number(voltage))
        self._stubs.append(f"{instance} {p} → {n}, {_number(voltage)} V: {reason}")
        return instance

    def stub_pwl(self, name, p, n, points, *, reason="ideal PWL voltage source"):
        points = tuple((float(t), float(v)) for t, v in points)
        if (not points or points[0][0] < 0
                or any(a[0] >= b[0] for a, b in zip(points, points[1:]))):
            raise ValueError("PWL times must be nonnegative and strictly increasing")
        tokens = [_number(x) for pair in points for x in pair]
        instance = self._add_instance(f"V{name}", p, n, "PWL(", *tokens, ")")
        self._stubs.append(f"{instance} {p} → {n}, PWL({' '.join(tokens)}): {reason}")
        return instance

    def stub_switch(self, name, p, n, control_p, control_n="0", *, ron=1e-3, roff=1e12,
                    vt=0.5, vh=0, reason="ideal voltage-controlled switch"):
        if not 0 < float(ron) < float(roff):
            raise ValueError("switch requires 0 < ron < roff")
        parameters = " ".join(f"{key}={_number(value)}" for key, value in
                              (("Ron", ron), ("Roff", roff), ("Vt", vt), ("Vh", vh)))
        model = f"__SW_{name}"
        instance = self._add_instance(f"S{name}", p, n, control_p, control_n, model)
        self._lines.append(f".model {model} SW({parameters})")
        self._stubs.append(f"{instance} {p} ↔ {n}, control {control_p}/{control_n}, "
                           f"{parameters}: {reason}")
        return instance

    def stub_r(self, name, p, n, resistance, *, reason="fixed test resistance"):
        value = spice_value(resistance)
        instance = self._add_instance(f"R{name}", p, n, value)
        self._stubs.append(f"{instance} {p} ↔ {n}, {value} ohm: {reason}")
        return instance

    def stubs(self) -> tuple[str, ...]:
        return tuple(self._stubs)

    def behaviors(self) -> tuple[str, ...]:
        return tuple(self._behaviors)

    def render(self) -> str:
        lines = [self.title]
        for tag, descriptions in (("Stub", self._stubs), ("Subcircuit", self._behaviors)):
            for description in descriptions:
                lines.extend(f"* {tag}: {line}" for line in description.splitlines())
        lines.extend(f'.include "{path}"' for path in self._includes)
        return "\n".join([*lines, *self._lines, ".end", ""])

    def write(self, path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.render(), encoding="utf-8")
        return path
