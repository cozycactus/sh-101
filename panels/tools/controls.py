"""Panel controls of the control board, read from the PCB TEXT (the working board is never loaded/saved here).

read_controls(pcb_path) -> [Control]: every footprint of a control kind - pots RV*, switches S* / SW*, LEDs - with
its MPN, the parts.json dimensions and the point the panel opening is centred on (`mid`):
  * slider: the lever mid-travel point = footprint (at x y rot) + the rotated local `centre_local` (the footprint's
    F.Fab tick, as in mechanical/roland-copper/tools/apply_sliders30.py); cross-checked against the F.Fab travel line
    (the one segment whose length is the travel) when the block has it; axis_dir = rotated local lever direction;
  * rotary / pot_rotary / slide_switch: the footprint origin (descr of every sh-101 footprint: "origin = shaft centre"
    / "origin = body centre"); slide switches travel along the long side of their F.Fab body;
  * led: the middle of the numbered pads (KiCad's LED_THT origin is pin 1).
A control-kind footprint whose MPN is missing or not in parts.json raises KeyError naming the reference.

plan (panels/bom_plan.json, optional): planned MPNs that replace the board's MPN field per reference (the board keeps
`board_mpn`), and light pipes over LEDs (Control.pipe = the pipe's parts.json entry, `pipe_mpn` its MPN).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARTS = ROOT / "parts.json"
PLAN = ROOT / "bom_plan.json"

CONTROL_REF = re.compile(r"^(RV|S|SW)\d+$")
# MPN of footprints that carry no MPN property: mechanical/roland-copper/bom.md, "Светодиоды D36, D37, D40-D46"
FOOTPRINT_MPN = {"LED_THT:LED_Rectangular_W5.0mm_H2.0mm": "WP113IDT"}
# mid-travel point in footprint coordinates (the footprints' F.Fab tick) - apply_sliders30.CENTRE / LEVER
CENTRE_LOCAL = {"Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5": (21.75, 1.75),
                "Potentiometer_Bourns_PTL30_Single_Slide_LED": (20.0, 1.25)}
LEVER_LOCAL = (1.0, 0.0)

_FP_START = re.compile(r'\n\t\(footprint "([^"]*)"')
_AT = re.compile(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)")
_LAYER = re.compile(r'\n\t\t\(layer "([^"]*)"\)')
_PROP = re.compile(r'\n\t\t\(property "([^"]*)" "([^"]*)"')
_PAD = re.compile(r'\n\t\t\(pad "([^"]*)" (\S+) (\S+)\n\t\t\t\(at ([-\d.]+) ([-\d.]+)')
_GR = re.compile(r"\n\t\t\((fp_line|fp_rect|fp_circle|fp_poly|fp_arc)\n(.*?)\n\t\t\)(?=\n)", re.S)


def kicad_rotate(p, k):
    """Local footprint point -> board offset for KiCad orientation k (deg, visually CCW, y down); rc.axes."""
    t = math.radians(k)
    c, s = math.cos(t), math.sin(t)
    return (p[0] * c + p[1] * s, -p[0] * s + p[1] * c)


@dataclass
class Footprint:
    ref: str
    fpid: str
    layer: str
    x: float
    y: float
    rot: float
    props: dict
    block: str = field(repr=False)

    @property
    def name(self):
        return self.fpid.split(":", 1)[-1]

    def to_board(self, p):
        dx, dy = kicad_rotate(p, self.rot)
        return (self.x + dx, self.y + dy)

    def pads(self):
        """[(number, x_local, y_local)] of all pads."""
        return [(m.group(1), float(m.group(4)), float(m.group(5))) for m in _PAD.finditer(self.block)]

    def graphics(self, layer):
        """[(kind, {key: [floats]})] of the footprint graphics on `layer`, local coordinates."""
        out = []
        for m in _GR.finditer(self.block):
            body = m.group(2)
            lm = re.search(r'\(layer "([^"]*)"\)', body)
            if not lm or lm.group(1) != layer:
                continue
            g = {k: [float(v) for v in re.search(r"\(" + k + r" ([-\d.]+) ([-\d.]+)\)", body).groups()]
                 for k in ("start", "end", "center", "mid") if re.search(r"\(" + k + r" ", body)}
            if m.group(1) == "fp_poly":
                g["pts"] = [(float(a), float(b)) for a, b in re.findall(r"\(xy ([-\d.]+) ([-\d.]+)\)", body)]
            out.append((m.group(1), g))
        return out


def footprints(text):
    """All footprint blocks of a .kicad_pcb text."""
    starts = [m.start() for m in _FP_START.finditer(text)] + [len(text)]
    out = []
    for a, b in zip(starts, starts[1:]):
        blk = text[a:b]
        fpid = _FP_START.match(blk).group(1)
        head = blk.split("\n\t\t(property", 1)[0]
        at = _AT.search(head)
        props = dict(_PROP.findall(blk))
        out.append(Footprint(ref=props.get("Reference", ""), fpid=fpid, layer=_LAYER.search(head).group(1),
                             x=float(at.group(1)), y=float(at.group(2)), rot=float(at.group(3) or 0.0),
                             props=props, block=blk))
    return out


@dataclass
class Control:
    ref: str
    mpn: str
    kind: str
    x: float
    y: float
    rot: float
    axis_dir: tuple | None
    mid: tuple
    parts: dict
    board_mpn: str | None = None
    pipe_mpn: str | None = None
    pipe: dict | None = None


def is_led(fp):
    return fp.ref.startswith("D") and fp.fpid.split(":")[0].startswith("LED")


def is_control(fp):
    return bool(CONTROL_REF.match(fp.ref)) or is_led(fp)


def load_parts(path=PARTS):
    return json.loads(Path(path).read_text())


def load_plan(path=PLAN):
    return json.loads(Path(path).read_text())


def _unit(v):
    n = math.hypot(*v)
    return (v[0] / n, v[1] / n)


def _slider_local(fp, travel):
    """(centre_local, lever_local) of a slider: F.Fab travel line if present, else the CENTRE_LOCAL table."""
    lines = [g for k, g in fp.graphics("F.Fab") if k == "fp_line"
             and abs(math.dist(g["start"], g["end"]) - travel) < 1e-3]
    if len(lines) == 1:
        a, b = lines[0]["start"], lines[0]["end"]
        centre = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if fp.name in CENTRE_LOCAL and math.dist(centre, CENTRE_LOCAL[fp.name]) > 1e-3:
            raise ValueError(f"{fp.ref}: F.Fab mid-travel {centre} != centre_local {CENTRE_LOCAL[fp.name]}")
        return centre, _unit((b[0] - a[0], b[1] - a[1]))
    if fp.name in CENTRE_LOCAL:
        return CENTRE_LOCAL[fp.name], LEVER_LOCAL
    raise KeyError(f"{fp.ref}: slider footprint {fp.fpid} has no F.Fab travel line and no centre_local")


def _switch_axis_local(fp):
    """Travel direction of a slide switch: the long side of its largest F.Fab rectangle."""
    rects = [g for k, g in fp.graphics("F.Fab") if k == "fp_rect"]
    if not rects:
        raise KeyError(f"{fp.ref}: slide switch without an F.Fab body rectangle")
    g = max(rects, key=lambda g: abs((g["end"][0] - g["start"][0]) * (g["end"][1] - g["start"][1])))
    w, h = abs(g["end"][0] - g["start"][0]), abs(g["end"][1] - g["start"][1])
    return (1.0, 0.0) if w > h else (0.0, 1.0)


def make_control(fp, parts, plan=None):
    board_mpn = fp.props.get("MPN") or FOOTPRINT_MPN.get(fp.fpid)
    mpn = ((plan or {}).get("mpn") or {}).get(fp.ref) or board_mpn
    if not mpn:
        raise KeyError(f"{fp.ref}: control footprint {fp.fpid} has no MPN")
    if mpn not in parts:
        raise KeyError(f"{fp.ref}: {mpn} has no entry in panels/parts.json")
    e = parts[mpn]
    kind = e["kind"]
    axis = None
    if kind == "slider":
        centre, lever = _slider_local(fp, e["travel"])
        mid = fp.to_board(centre)
        axis = _unit(kicad_rotate(lever, fp.rot))
    elif kind == "slide_switch":
        mid = (fp.x, fp.y)
        axis = _unit(kicad_rotate(_switch_axis_local(fp), fp.rot))
    elif kind == "led":
        pads = [(x, y) for n, x, y in fp.pads() if n]
        mid = fp.to_board((sum(p[0] for p in pads) / len(pads), sum(p[1] for p in pads) / len(pads)))
    else:                                       # rotary, pot_rotary: origin = shaft centre
        mid = (fp.x, fp.y)
    axis = None if axis is None else tuple(0.0 if abs(v) < 1e-12 else v for v in axis)
    pipe_mpn = ((plan or {}).get("light_pipe") or {}).get(fp.ref)
    if pipe_mpn and pipe_mpn not in parts:
        raise KeyError(f"{fp.ref}: light pipe {pipe_mpn} has no entry in panels/parts.json")
    return Control(ref=fp.ref, mpn=mpn, kind=kind, x=fp.x, y=fp.y, rot=fp.rot, axis_dir=axis,
                   mid=(round(mid[0], 6), round(mid[1], 6)), parts=e, board_mpn=board_mpn, pipe_mpn=pipe_mpn,
                   pipe=parts[pipe_mpn] if pipe_mpn else None)


def read_controls(pcb_path, parts=None, plan=None):
    parts = load_parts() if parts is None else parts
    text = Path(pcb_path).read_text()
    out = [make_control(fp, parts, plan) for fp in footprints(text) if is_control(fp)]
    return sorted(out, key=lambda c: (re.match(r"\D+", c.ref).group(0), int(re.search(r"\d+", c.ref).group(0))))
