"""SH-101-style graphics of the 3U front panel (Task 5): white silkscreen on the black mask, in the control board's
coordinates (y down), from panels/labels.json.

layout(controls, labels, openings, fab, board_pcb, outline, holes, knobs) -> Layout
    * section frames: one rectangle per labels.json section around its controls, the section name breaking the top
      line (MODULATOR, VCO, SOURCE MIXER, VCF, VCA, ENV: the SH-101 grouping, in board order);
    * control names (labels 'label', or a waveform icon) in one row above the slider caps; an indicator LED's name
      beside its light-pipe window (labels 'label_side');
    * slider scales: 11 ticks beside the cap at the cap-centre positions of 0 .. 10 along the travel, 0 at the end
      where the wiper is at pin 1, 10 at the pin-3 end (the footprint pads projected on the travel axis); numbers
      (labels 'scale_numbers') on the first slider of each section and on any slider of a section that runs the
      other way;
    * slide-switch legends beside the slot at the actuator centre of each position (labels order = from the
      footprint's local -y end of the travel), text on labels 'legend_side', icons on 'icon_side' (default: the
      same side);
    * rotary legends on rays from the shaft: position k at POS. 1 + 30 deg x (k - 1), clockwise, POS. 1 = Grayhill
      Angle A (105 deg clockwise from the bushing-flat line, the footprint's 12 o'clock) turned by the footprint
      orientation read from the PCB, plus labels.rotary.pointer_offset_deg; cross-checked against the footprint's
      F.Fab 'POS. 1' line; a short detent tick beside the knob on each ray;
    * the title (labels 'title') in the band above the first frame.
render(layout, stem) -> [str]: KiCad 10 top-level F.SilkS items: text as filled gr_poly glyph outlines (each glyph
    one closed ring, holes joined by a zero-width keyhole cut), frames / ticks / icons / detents as gr_line.
draw(controls, labels, openings, fab, **kw) = render(layout(...)).

Font: Helvetica Bold (macOS /System/Library/Fonts/Helvetica.ttc, face 1), TrueType outlines read by the small reader
below and flattened to FLAT_TOL.  The panel file carries polygons only, so the Gerber made at the fab (JLCPCB) is exactly what
KiCad shows (no font needed on the fab side).  Text sizes are cap heights (height of 'H').

Rules checked before returning (ValueError otherwise): every item >= CLEAR (0.3, task brief) from the openings, the
rail / standoff holes and the panel edge, outside the 10 mm rail strips, >= CLEAR clear of what covers the face
(slider caps over the whole travel, knobs, standoff screw heads, light-pipe domes) so it stays visible, and
>= ITEM_SEP from every other item; lines >= fab min_line, text >= fab min_text_h (panels/fab.md).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import uuid
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

import controls as ctl_mod
import panel_geom as pg

ROOT = Path(__file__).resolve().parents[2]
PANELS = ROOT / "panels"
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
LABELS = PANELS / "labels.json"
KNOBS = PANELS / "knobs.json"
FAB_MD = PANELS / "fab.md"

# ----------------------------------------------------------------------------------------------- font
FONT_FILE = Path("/System/Library/Fonts/Helvetica.ttc")
FONT_FACE = 1                     # Helvetica.ttc faces: 0 Regular, 1 Bold, 2 Oblique, 3 Bold Oblique, 4 Light, 5 ...
FONT_NAME = "Helvetica Bold"
FLAT_TOL = 0.004                  # mm, max chord error of the flattened glyph curves

# ----------------------------------------------------------------------------------------------- sizes (mm)
TITLE_CAP = 7.0
SECTION_CAP = 2.4
LABEL_CAP = 1.8
RANGE_CAP = 1.8                   # S3 16' 8' 4' 2'
LEGEND_CAP = 1.4                  # slide-switch legends
SCALE_CAP = 1.1                   # slider numbers
FRAME_W = 0.25
TICK_W = 0.2
ICON_W = 0.22
DETENT_W = 0.25

CLEAR = 0.3                       # task brief: silk >= 0.3 from every cutout / hole; also from what covers the face
ITEM_SEP = 0.25                   # between separate items
RAIL_STRIP = pg.RAIL_ZONE         # 10 mm rail strips at the top / bottom panel edge: no silk
SCREW_HEAD_R = 2.8                # ISO 7045 M3 pan head (dk 5.6) on the panel face at every standoff hole
LABEL_GAP = 0.8                   # cap sweep top to the bottom of the control-name row
TICK_GAP = 0.45                   # cap side to the tick start
TICK_MINOR, TICK_MAJOR = 1.0, 1.6
NUM_GAP = 0.35                    # long tick end to the number
LEGEND_GAP = 0.85                 # slot side to a slide-switch legend
LED_LABEL_GAP = 0.8               # light-pipe dome edge to an indicator name beside it
LEGEND_ICON = (2.6, 1.2)          # icon box beside a switch legend
LABEL_ICON = (3.6, 1.8)           # icon box used as a control name (RV13, RV14)
ROTARY_ICON = (3.2, 1.7)          # S2 waveform icons
DETENT_IN, DETENT_OUT = 0.7, 1.7  # detent tick from knob radius + IN to knob radius + OUT
ROTARY_LEGEND_GAP = 2.3           # knob radius + this = nearest point of a rotary legend
FRAME_PAD = 1.6                   # section content to the frame line
FRAME_TITLE_GAP = 1.0             # title ink to the broken top line
FRAME_MIN_SIDE = 4.0              # minimum length of the top line on each side of the title
FRAME_SEP = 1.2                   # between neighbouring frames

# Grayhill Series 56 datasheet rev 2024/10 p.1 (PC Mount front view): POS. 1 at Angle A clockwise from the bushing-flat
# line, 105 deg for the 30 deg throw; p.2: positions clockwise seen from the shaft end (control-board task-5g report).
GRAYHILL_ANGLE_A = {30: 105.0, 36: 108.0}
ROTARY_THROW = 30

NS = uuid.UUID("b8f2a0d4-1e57-4c3a-9a11-5d101f3a0b05")


# ----------------------------------------------------------------------------------------------- TrueType reader
def _u16(d, o):
    return struct.unpack(">H", d[o:o + 2])[0]


def _i16(d, o):
    return struct.unpack(">h", d[o:o + 2])[0]


def _u32(d, o):
    return struct.unpack(">I", d[o:o + 4])[0]


class Font:
    """Glyph outlines, advances and pair kerning of one TrueType face (glyf / loca / cmap 4 / kern)."""

    def __init__(self, path=FONT_FILE, face=FONT_FACE):
        d = Path(path).read_bytes()
        self.path, self.face = Path(path), face
        self.sha256 = hashlib.sha256(d).hexdigest()
        base = _u32(d, 12 + 4 * face) if d[:4] == b"ttcf" else 0
        tab = {}
        for i in range(_u16(d, base + 4)):
            tag, _, off, ln = struct.unpack(">4sIII", d[base + 12 + 16 * i:base + 28 + 16 * i])
            tab[tag.decode("latin-1")] = d[off:off + ln]
        if "glyf" not in tab:
            raise ValueError(f"{path} face {face}: no TrueType outlines (glyf)")
        head = tab["head"]
        self.upem = _u16(head, 18)
        ng = _u16(tab["maxp"], 4)
        if _i16(head, 50):
            self.loca = struct.unpack(f">{ng + 1}I", tab["loca"][:4 * (ng + 1)])
        else:
            self.loca = [2 * v for v in struct.unpack(f">{ng + 1}H", tab["loca"][:2 * (ng + 1)])]
        self.glyf = tab["glyf"]
        nh = _u16(tab["hhea"], 34)
        adv = [_u16(tab["hmtx"], 4 * i) for i in range(nh)]
        self.adv = adv + [adv[-1]] * (ng - nh)
        self.cmap = self._cmap(tab["cmap"])
        self.kern = self._kern(tab.get("kern", b""))
        self._cache = {}
        hb = self.shape(self.gid("H"))
        self.cap_units = hb.bounds[3]

    @staticmethod
    def _cmap(t):
        best = None
        for i in range(_u16(t, 2)):
            pid, eid, off = struct.unpack(">HHI", t[4 + 8 * i:12 + 8 * i])
            if _u16(t, off) == 4 and (pid, eid) in ((3, 1), (0, 3), (0, 4), (0, 1), (0, 0)):
                if best is None or (pid, eid) == (3, 1):
                    best = off
        if best is None:
            raise ValueError("no Unicode BMP cmap (format 4)")
        o = best
        seg2 = _u16(t, o + 6)
        seg = seg2 // 2
        ends = struct.unpack(f">{seg}H", t[o + 14:o + 14 + seg2])
        starts = struct.unpack(f">{seg}H", t[o + 16 + seg2:o + 16 + 2 * seg2])
        deltas = struct.unpack(f">{seg}h", t[o + 16 + 2 * seg2:o + 16 + 3 * seg2])
        rpos = o + 16 + 3 * seg2
        ros = struct.unpack(f">{seg}H", t[rpos:rpos + seg2])
        m = {}
        for k in range(seg):
            for ch in range(starts[k], min(ends[k], 0x2FF) + 1):
                if ros[k] == 0:
                    g = (ch + deltas[k]) & 0xFFFF
                else:
                    g = _u16(t, rpos + 2 * k + ros[k] + 2 * (ch - starts[k]))
                    g = (g + deltas[k]) & 0xFFFF if g else 0
                m[ch] = g
        return m

    @staticmethod
    def _kern(t):
        pairs = {}
        if len(t) < 8:
            return pairs

        def take(p, n):
            for i in range(n):
                left, right, v = struct.unpack(">HHh", t[p + 6 * i:p + 6 * i + 6])
                pairs[(left, right)] = v

        if _u16(t, 0) == 0:                                  # OpenType 'kern' version 0
            p = 4
            for _ in range(_u16(t, 2)):
                ln, cov = _u16(t, p + 2), _u16(t, p + 4)
                if (cov >> 8) == 0 and cov & 1 and not cov & 4:
                    take(p + 14, _u16(t, p + 6))
                p += ln
        else:                                                 # Apple 'kern' version 1.0
            p = 8
            for _ in range(_u32(t, 4)):
                ln, cov = _u32(t, p), _u16(t, p + 4)
                if (cov & 0xFF) == 0 and not cov & 0xE000:
                    take(p + 16, _u16(t, p + 8))
                p += ln
        return pairs

    def gid(self, ch):
        g = self.cmap.get(ord(ch), 0)
        if not g and ch != " ":
            raise KeyError(f"{FONT_NAME}: no glyph for {ch!r}")
        return g

    def contours(self, gid):
        """[[(x, y, on_curve)]] of a glyph in font units (y up); composite glyphs resolved."""
        a, b = self.loca[gid], self.loca[gid + 1]
        if a == b:
            return []
        g = self.glyf[a:b]
        nc = _i16(g, 0)
        if nc >= 0:
            ends = struct.unpack(f">{nc}H", g[10:10 + 2 * nc])
            p = 10 + 2 * nc
            p += 2 + _u16(g, p)
            npts = ends[-1] + 1 if nc else 0
            flags = []
            while len(flags) < npts:
                f = g[p]
                p += 1
                flags.append(f)
                if f & 8:
                    flags.extend([f] * g[p])
                    p += 1
            coords = []
            for short, same in ((2, 16), (4, 32)):
                v, vals = 0, []
                for f in flags:
                    if f & short:
                        v += g[p] if f & same else -g[p]
                        p += 1
                    elif not f & same:
                        v += _i16(g, p)
                        p += 2
                    vals.append(v)
                coords.append(vals)
            out, s = [], 0
            for e in ends:
                out.append([(coords[0][i], coords[1][i], bool(flags[i] & 1)) for i in range(s, e + 1)])
                s = e + 1
            return out
        out, p = [], 10
        while True:
            fl, gi = struct.unpack(">HH", g[p:p + 4])
            p += 4
            if fl & 1:
                a1, a2 = struct.unpack(">hh", g[p:p + 4])
                p += 4
            else:
                a1, a2 = struct.unpack(">bb", g[p:p + 2])
                p += 2
            if not fl & 2:
                raise ValueError(f"glyph {gid}: point-matched composite not supported")
            m = (1.0, 0.0, 0.0, 1.0)
            if fl & 8:
                sc = _i16(g, p) / 16384
                p += 2
                m = (sc, 0.0, 0.0, sc)
            elif fl & 0x40:
                m = (_i16(g, p) / 16384, 0.0, 0.0, _i16(g, p + 2) / 16384)
                p += 4
            elif fl & 0x80:
                m = tuple(_i16(g, p + 2 * i) / 16384 for i in range(4))
                p += 8
            for c in self.contours(gi):
                out.append([(m[0] * x + m[2] * y + a1, m[1] * x + m[3] * y + a2, on) for x, y, on in c])
            if not fl & 0x20:
                break
        return out

    def shape(self, gid, tol_units=None):
        """Glyph outline as a shapely geometry in font units (y up), non-zero fill of the TrueType contours."""
        key = (gid, tol_units)
        if key in self._cache:
            return self._cache[key]
        tol = tol_units or self.upem / 2000
        rings = [_flatten(c, tol) for c in self.contours(gid)]
        rings = [r for r in rings if len(r) >= 3]
        if not rings:
            shp = Polygon()
        else:
            areas = [_signed_area(r) for r in rings]
            outer_sign = math.copysign(1, areas[max(range(len(rings)), key=lambda i: abs(areas[i]))])
            pos = [Polygon(r).buffer(0) for r, a in zip(rings, areas) if a * outer_sign > 0]
            neg = [Polygon(r).buffer(0) for r, a in zip(rings, areas) if a * outer_sign < 0]
            shp = unary_union(pos)
            if neg:
                shp = shp.difference(unary_union(neg))
        self._cache[key] = shp
        return shp

    def run(self, s, cap):
        """Polygons (one geometry per glyph, mm, y down, baseline y = 0, pen starting at x = 0) of string s at cap
        height `cap`, with pair kerning."""
        sc = cap / self.cap_units
        tol = FLAT_TOL / sc
        pen, prev, out = 0, None, []
        for ch in s:
            g = self.gid(ch)
            if prev is not None:
                pen += self.kern.get((prev, g), 0)
            shp = self.shape(g, tol)
            if not shp.is_empty:
                out.append(affinity.affine_transform(shp, [sc, 0, 0, -sc, pen * sc, 0]))
            pen += self.adv[g]
            prev = g
        return out


def _signed_area(r):
    return 0.5 * sum(r[i][0] * r[(i + 1) % len(r)][1] - r[(i + 1) % len(r)][0] * r[i][1] for i in range(len(r)))


def _quad(p0, p1, p2, tol):
    dev = math.hypot(p0[0] - 2 * p1[0] + p2[0], p0[1] - 2 * p1[1] + p2[1]) / 4
    n = max(1, math.ceil(math.sqrt(dev / tol))) if dev > 0 else 1
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(n + 1))]


def _flatten(contour, tol):
    """Closed polyline of a TrueType contour (on/off-curve quadratic points)."""
    k = next((i for i, p in enumerate(contour) if p[2]), None)
    if k is None:
        a, b = contour[-1], contour[0]
        seq = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, True)] + list(contour)
    else:
        seq = contour[k:] + contour[:k]
    out = [seq[0][:2]]
    prev, ctrl = seq[0][:2], None
    for p in seq[1:] + [seq[0]]:
        if p[2]:
            if ctrl is None:
                out.append(p[:2])
            else:
                out += _quad(prev, ctrl, p[:2], tol)[1:]
                ctrl = None
            prev = p[:2]
        elif ctrl is None:
            ctrl = p[:2]
        else:
            m = ((ctrl[0] + p[0]) / 2, (ctrl[1] + p[1]) / 2)
            out += _quad(prev, ctrl, m, tol)[1:]
            prev, ctrl = m, p[:2]
    if out[-1] == out[0]:
        out.pop()
    return out


_FONT = None


def font():
    global _FONT
    if _FONT is None:
        _FONT = Font()
    return _FONT


# ----------------------------------------------------------------------------------------------- items
def _polys(g):
    if g.is_empty:
        return []
    return list(g.geoms) if isinstance(g, MultiPolygon) else [g]


@dataclass
class Item:
    kind: str                      # title | section | frame | label | icon | position | detent | ticks | scale
    ref: str                       # control ref, section name or ""
    value: str                     # text / icon name / scale value
    polys: list = field(default_factory=list)       # filled glyph outlines (board mm)
    lines: list = field(default_factory=list)       # [((x0, y0), (x1, y1), width)]
    cap: float = 0.0
    font: str = ""

    @cached_property
    def geom(self):
        parts = list(self.polys) + [LineString([a, b]).buffer(w / 2, quad_segs=8) for a, b, w in self.lines]
        return unary_union(parts)


@dataclass
class Layout:
    items: list
    ticks: dict                    # slider ref -> {value: (x, y) cap centre on the travel axis}
    detents: dict                  # rotary ref -> [clockwise-from-12 angle of position 1, 2, ...]
    frames: dict                   # section name -> (x0, y0, x1, y1)
    font: str = FONT_NAME
    font_sha256: str = ""


def text_item(kind, ref, s, cap, x, y, ax="c", ay="m"):
    """Text item: ax l/c/r = (x) is the left / centre / right of the ink; ay m = (y) is the middle of the cap height
    (baseline at y + cap / 2), c = (y) is the middle of the ink."""
    f = font()
    glyphs = f.run(s, cap)
    u = unary_union(glyphs)
    x0, y0, x1, y1 = u.bounds
    dx = x - {"l": x0, "c": (x0 + x1) / 2, "r": x1}[ax]
    dy = (y + cap / 2) if ay == "m" else (y - (y0 + y1) / 2)
    # one polygon (with its counters as holes) per glyph piece; render() writes each as one keyholed gr_poly
    polys = [p for g in glyphs for p in _polys(affinity.translate(g, dx, dy))]
    return Item(kind, ref, s, polys=polys, cap=cap, font=FONT_NAME)


def text_size(s, cap):
    u = unary_union(font().run(s, cap))
    x0, y0, x1, y1 = u.bounds
    return x1 - x0, y1 - y0


# waveform pictograms: polylines in a unit box [-0.5, 0.5]^2, y up
ICONS = {
    "triangle": [[(-0.5, 0.0), (-0.25, 0.5), (0.25, -0.5), (0.5, 0.0)]],
    "square": [[(-0.5, -0.5), (-0.5, 0.5), (0.0, 0.5), (0.0, -0.5), (0.5, -0.5), (0.5, 0.5)]],
    "pulse": [[(-0.5, -0.5), (-0.5, 0.5), (-0.22, 0.5), (-0.22, -0.5), (0.5, -0.5), (0.5, 0.5)]],
    "saw": [[(-0.5, -0.5), (0.0, 0.5), (0.0, -0.5), (0.5, 0.5), (0.5, -0.5)]],
    "random": [[(-0.5, 0.1), (-0.25, 0.1), (-0.25, 0.5), (0.0, 0.5), (0.0, -0.5), (0.25, -0.5), (0.25, -0.05),
                (0.5, -0.05)]],
    "noise": [[(-0.5, 0.0), (-0.4, 0.4), (-0.3, -0.3), (-0.2, 0.5), (-0.1, -0.5), (0.0, 0.2), (0.1, -0.15),
               (0.2, 0.45), (0.3, -0.4), (0.4, 0.3), (0.5, 0.0)]],
}


def icon_item(kind, ref, name, w, h, cx, cy, width=ICON_W):
    """Icon item: the pictogram scaled so that its stroked outline fills w x h, centred on (cx, cy)."""
    iw, ih = w - width, h - width
    lines = []
    for pl in ICONS[name]:
        pts = [(cx + x * iw, cy - y * ih) for x, y in pl]
        lines += [(a, b, width) for a, b in zip(pts, pts[1:])]
    return Item(kind, ref, name, lines=lines)


def line_item(kind, ref, value, segs, width):
    return Item(kind, ref, value, lines=[(a, b, width) for a, b in segs])


# ----------------------------------------------------------------------------------------------- inputs
def load_labels(path=LABELS):
    return json.loads(Path(path).read_text())


def load_fab(path=FAB_MD):
    """Silkscreen minimums of the chosen fab from panels/fab.md (first numeric column of the table: JLCPCB)."""
    t = Path(path).read_text()
    line = re.search(r"\|\s*Мин\. линия шелкографии\s*\|\s*([\d.]+) мм", t)
    text = re.search(r"\|\s*Мин\. высота текста\s*\|\s*([\d.]+) мм", t)
    if not line or not text:
        raise ValueError(f"{path}: silkscreen minimums not found")
    return {"min_line": float(line.group(1)), "min_text_h": float(text.group(1)), "cut_clear": CLEAR}


def load_knobs(path=KNOBS):
    return json.loads(Path(path).read_text())


def _cap(c, knobs):
    return knobs["slider_cap_ptl"] if c.mpn.startswith("PTL") and knobs.get("slider_cap_ptl") else knobs["slider_cap"]


def cap_sweep(c, knobs):
    """Panel area the slider cap covers over the whole travel (knobs.json: body_l along the travel, body_w across)."""
    k = _cap(c, knobs)
    ln, wd = c.parts["travel"] + k["body_l"], k["body_w"]
    u = c.axis_dir
    n = (-u[1], u[0])
    return Polygon([(c.mid[0] + a * u[0] * ln / 2 + b * n[0] * wd / 2, c.mid[1] + a * u[1] * ln / 2 + b * n[1] * wd / 2)
                    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def covers(cs, knobs, holes):
    """{name: geometry} of what covers the panel face: slider caps (whole travel), knobs, standoff screw heads,
    light-pipe domes."""
    out = {}
    for c in cs:
        if c.kind == "slider":
            out[c.ref] = cap_sweep(c, knobs)
        elif c.kind == "rotary":
            out[c.ref] = Point(c.mid).buffer(knobs["knob_rotary"]["d"] / 2, quad_segs=32)
        elif c.kind == "pot_rotary":
            out[c.ref] = Point(c.mid).buffer(knobs["knob_tune"]["d"] / 2, quad_segs=32)
        elif c.kind == "led" and c.pipe:
            out[c.ref] = Point(c.mid).buffer(c.pipe["dome_d"] / 2, quad_segs=16)
    for h in holes:
        if len(h) > 3 and str(h[3]).startswith("SO"):
            out[h[3]] = Point(h[0], h[1]).buffer(SCREW_HEAD_R, quad_segs=16)
    return out


# ----------------------------------------------------------------------------------------------- geometry rules
def _unit(v):
    n = math.hypot(*v)
    return (v[0] / n, v[1] / n)


def _left_normal(u):
    """Normal of the travel axis pointing to -x (the slider's left on the panel)."""
    n = (-u[1], u[0])
    if abs(n[0]) < 1e-9:
        raise ValueError("horizontal slider: no left side")
    return n if n[0] < 0 else (-n[0], -n[1])


def slider_ticks(c, pads):
    """{value 0..10: (x, y)} cap-centre points along the travel; 0 at the travel end on the pin-1 side, 10 on the
    pin-3 side (pads = {number: board (x, y)}, from the footprint)."""
    u = c.axis_dir

    def s(p):
        return (p[0] - c.mid[0]) * u[0] + (p[1] - c.mid[1]) * u[1]

    s1, s3 = s(pads["1"]), s(pads["3"])
    if s1 * s3 >= 0:
        raise ValueError(f"{c.ref}: pins 1 and 3 not on opposite ends of the travel ({s1:.2f}, {s3:.2f})")
    end3 = math.copysign(c.parts["travel"] / 2, s3)
    out = {}
    for v in range(11):
        a = -end3 + v * end3 / 5
        out[v] = (c.mid[0] + a * u[0], c.mid[1] + a * u[1])
    return out


def cw12(v):
    """Board vector (y down) -> clockwise angle from 12 o'clock, degrees in [0, 360)."""
    return math.degrees(math.atan2(v[0], -v[1])) % 360.0


def ray(angle_cw12):
    a = math.radians(angle_cw12)
    return (math.sin(a), -math.cos(a))


def rotary_angles(c, fp, n, offset=0.0):
    """Clockwise-from-12 board angles of positions 1..n of a Grayhill Series 56 switch: Angle A in the switch's own
    frame (the footprint's, bushing flats vertical) turned by the footprint orientation (KiCad: counter-clockwise on
    screen), cross-checked with the footprint's F.Fab POS. 1 line (the F.Fab line from the shaft centre)."""
    a = GRAYHILL_ANGLE_A[ROTARY_THROW]
    pos1_lines = [g for k, g in fp.graphics("F.Fab") if k == "fp_line" and abs(g["start"][0]) < 1e-9
                  and abs(g["start"][1]) < 1e-9]
    if len(pos1_lines) != 1:
        raise ValueError(f"{c.ref}: footprint {fp.fpid} has no single F.Fab POS. 1 line from the shaft centre")
    e = pos1_lines[0]["end"]
    if abs(((cw12(e) - a) + 180) % 360 - 180) > 0.5:
        raise ValueError(f"{c.ref}: footprint POS. 1 line at {cw12(e):.2f} deg, datasheet Angle A {a}")
    first = (a - fp.rot + offset) % 360.0
    return [(first + ROTARY_THROW * k) % 360.0 for k in range(n)]


# ----------------------------------------------------------------------------------------------- layout
def layout(cs, labels, openings, fab, board_pcb=PCB, outline=None, holes=(), knobs=None):
    knobs = load_knobs() if knobs is None else knobs
    outline = pg.outline(board_pcb) if outline is None else outline
    x0, y0, x1, y1 = outline
    text = Path(board_pcb).read_text()
    fps = {fp.ref: fp for fp in ctl_mod.footprints(text)}
    by = {c.ref: c for c in cs}
    ops = {o.ref: o for o in openings}
    ents = labels["controls"]
    missing = sorted(set(by) - set(ents))
    if missing:
        raise KeyError(f"panels/labels.json has no entry for {missing}")
    cov = covers(cs, knobs, holes)
    items = []
    ticks, detents = {}, {}

    # ---- control-name row above the slider caps
    sweep_top = min(g.bounds[1] for r, g in cov.items() if r in by and by[r].kind == "slider")
    row_y = sweep_top - LABEL_GAP - LABEL_CAP / 2
    for c in cs:
        e = ents[c.ref]
        if e.get("label") and c.kind == "led":         # indicator name beside its light-pipe window (labels 'label_side')
            sgn = -1 if e.get("label_side", "right") == "left" else 1
            r = (c.pipe["dome_d"] / 2 if c.pipe else c.parts["d"] / 2) + LED_LABEL_GAP
            items.append(text_item("label", c.ref, e["label"], LABEL_CAP, c.mid[0] + sgn * r, c.mid[1],
                                   ax="l" if sgn > 0 else "r"))
        elif e.get("label"):
            items.append(text_item("label", c.ref, e["label"], LABEL_CAP, c.mid[0], row_y))
        elif e.get("icon"):
            items.append(icon_item("icon", c.ref, e["icon"], *LABEL_ICON, c.mid[0], row_y))

    # ---- slider scales
    sliders = sorted((c for c in cs if c.kind == "slider"), key=lambda c: c.mid[0])
    sec_of = {r: s["name"] for s in labels["sections"] for r in s["refs"]}
    nums = labels.get("scale_numbers", [0, 5, 10])
    sec_first = None
    for i, c in enumerate(sliders):
        if ents[c.ref].get("scale") != "0-10":
            continue
        fp = fps[c.ref]
        pads = {n: fp.to_board((x, y)) for n, x, y in fp.pads() if n}
        t = slider_ticks(c, pads)
        ticks[c.ref] = t
        hw = _cap(c, knobs)["body_w"] / 2
        n = _left_normal(c.axis_dir)
        segs = []
        for v, p in t.items():
            ln = TICK_MAJOR if v in nums else TICK_MINOR
            a = (p[0] + n[0] * (hw + TICK_GAP), p[1] + n[1] * (hw + TICK_GAP))
            b = (p[0] + n[0] * (hw + TICK_GAP + ln), p[1] + n[1] * (hw + TICK_GAP + ln))
            segs.append((a, b))
        items.append(line_item("ticks", c.ref, "0-10", segs, TICK_W))
        prev = sliders[i - 1] if i else None
        if prev is None or sec_of.get(prev.ref) != sec_of.get(c.ref) or prev.ref not in ticks:
            sec_first = c
        f = ticks[sec_first.ref]
        same_way = (t[10][0] - t[0][0]) * (f[10][0] - f[0][0]) + (t[10][1] - t[0][1]) * (f[10][1] - f[0][1]) > 0
        if sec_first is c or not same_way:
            dn = hw + TICK_GAP + TICK_MAJOR + NUM_GAP
            for v in nums:
                p = t[v]
                q = (p[0] + n[0] * dn, p[1] + n[1] * dn)
                items.append(text_item("scale", c.ref, str(v), SCALE_CAP, q[0], q[1],
                                       ax="r" if n[0] < 0 else "l"))

    # ---- slide-switch legends
    for c in cs:
        if c.kind != "slide_switch":
            continue
        e, fp, o = ents[c.ref], fps[c.ref], ops[c.ref]
        pos = e["positions"]
        tr = c.parts["travel"]
        sides = {"text": e.get("legend_side", "right")}
        sides["icon"] = e.get("icon_side", sides["text"])
        for k, p in enumerate(pos):
            a = -tr / 2 + k * tr / (len(pos) - 1)
            d = ctl_mod.kicad_rotate((0.0, a), fp.rot)
            px, py = c.mid[0] + d[0], c.mid[1] + d[1]
            # beside the slot (vertical slots here): half the slot width + LEGEND_GAP; text nearest the slot, then
            # the icon when both go on one side
            cursor = {s: px + (1 if s == "right" else -1) * (o.width / 2 + LEGEND_GAP) for s in ("left", "right")}
            for kind in ("text", "icon"):
                if not p.get(kind):
                    continue
                side = sides[kind]
                sgn = 1 if side == "right" else -1
                x = cursor[side]
                if kind == "text":
                    it = text_item("position", c.ref, p["text"], LEGEND_CAP, x, py, ax="l" if sgn > 0 else "r")
                    w = it.geom.bounds[2] - it.geom.bounds[0]
                else:
                    w = LEGEND_ICON[0]
                    it = icon_item("position", c.ref, p["icon"], *LEGEND_ICON, x + sgn * w / 2, py)
                it.value = p["name"] if kind == "text" or not p.get("text") else p["name"] + " icon"
                items.append(it)
                cursor[side] = x + sgn * (w + 0.8)

    # ---- rotary legends and detent ticks
    off = labels.get("rotary", {}).get("pointer_offset_deg", 0.0)
    for c in cs:
        if c.kind != "rotary":
            continue
        e, fp = ents[c.ref], fps[c.ref]
        pos = e["positions"]
        angs = rotary_angles(c, fp, len(pos), off)
        detents[c.ref] = angs
        R = knobs["knob_rotary"]["d"] / 2
        segs = []
        for ang, p in zip(angs, pos):
            u = ray(ang)
            segs.append(((c.mid[0] + u[0] * (R + DETENT_IN), c.mid[1] + u[1] * (R + DETENT_IN)),
                         (c.mid[0] + u[0] * (R + DETENT_OUT), c.mid[1] + u[1] * (R + DETENT_OUT))))
            if p.get("text"):
                w, h = text_size(p["text"], RANGE_CAP)
            else:
                w, h = ROTARY_ICON
            ext = abs(u[0]) * w / 2 + abs(u[1]) * h / 2
            r = R + ROTARY_LEGEND_GAP + ext
            cx, cy = c.mid[0] + u[0] * r, c.mid[1] + u[1] * r
            if p.get("text"):
                it = text_item("position", c.ref, p["text"], RANGE_CAP, cx, cy, ax="c", ay="c")
            else:
                it = icon_item("position", c.ref, p["icon"], *ROTARY_ICON, cx, cy)
            it.value = p["name"]
            items.append(it)
        items.append(line_item("detent", c.ref, "detents", segs, DETENT_W))

    # ---- section frames
    owned = {}
    for it in items:
        owned.setdefault(it.ref, []).append(it.geom)
    frames = {}
    for s in labels["sections"]:
        geoms = []
        for r in s["refs"]:
            geoms += owned.get(r, [])
            if r in cov:
                geoms.append(cov[r])
            if r in ops:
                geoms.append(pg.opening_geometry(ops[r]))
        b = unary_union(geoms).bounds
        frames[s["name"]] = [b[0] - FRAME_PAD, b[1], b[2] + FRAME_PAD, b[3]]
    top = min(f[1] for f in frames.values()) - FRAME_PAD - SECTION_CAP / 2
    bot = max(f[3] for f in frames.values()) + FRAME_PAD
    for name, f in frames.items():
        f[1], f[3] = top, bot
        tw, _ = text_size(name, SECTION_CAP)
        need = tw + 2 * FRAME_TITLE_GAP + 2 * FRAME_MIN_SIDE
        if f[2] - f[0] < need:
            m = (f[0] + f[2]) / 2
            f[0], f[2] = m - need / 2, m + need / 2
    names = list(frames)
    for a, b in zip(names, names[1:]):
        if frames[a][2] + FRAME_SEP > frames[b][0]:
            raise ValueError(f"frames {a} and {b} overlap ({frames[a][2]:.2f} > {frames[b][0]:.2f} - {FRAME_SEP})")
    for name, (fx0, fy0, fx1, fy1) in frames.items():
        title = text_item("section", name, name, SECTION_CAP, (fx0 + fx1) / 2, fy0)
        tb = title.geom.bounds
        segs = [((fx0, fy0), (tb[0] - FRAME_TITLE_GAP, fy0)), ((tb[2] + FRAME_TITLE_GAP, fy0), (fx1, fy0)),
                ((fx1, fy0), (fx1, fy1)), ((fx1, fy1), (fx0, fy1)), ((fx0, fy1), (fx0, fy0))]
        items.append(title)
        items.append(line_item("frame", name, name, segs, FRAME_W))
    frames = {k: tuple(v) for k, v in frames.items()}

    # ---- title in the band above the first frame, left-aligned with it, clear of the screw heads
    t = labels["title"]
    band = (y0 + RAIL_STRIP, top - SECTION_CAP / 2)
    ty = (band[0] + band[1]) / 2
    keep = unary_union(list(cov.values())).buffer(CLEAR + 1.0)
    tx = frames[names[0]][0]
    for _ in range(400):
        it = text_item("title", "", t, TITLE_CAP, tx, ty, ax="l")
        if it.geom.distance(keep) > 0 and it.geom.bounds[2] < x1 - CLEAR:
            break
        tx += 0.5
    else:
        raise ValueError("no free place for the title")
    items.append(it)

    lay = Layout(items=items, ticks=ticks, detents=detents, frames=frames, font=FONT_NAME,
                 font_sha256=font().sha256)
    problems = validate(lay, outline, openings, holes, cov, fab)
    if problems:
        raise ValueError("panel graphics:\n  " + "\n  ".join(problems))
    return lay


def validate(lay, outline, openings, holes, cov, fab):
    """Problems of a layout against the clearance and fab rules (see the module docstring)."""
    x0, y0, x1, y1 = outline
    msgs = []
    cuts = unary_union([pg.opening_geometry(o) for o in openings]
                       + [Point(h[0], h[1]).buffer(h[2] / 2, quad_segs=32) for h in holes])
    allcov = unary_union(list(cov.values()))
    edge = box(x0, y0, x1, y1)
    for it in lay.items:
        g = it.geom
        tag = f"{it.kind} {it.ref} {it.value!r}"
        if g.distance(cuts) < CLEAR - 1e-6:
            msgs.append(f"{tag}: {g.distance(cuts):.3f} mm from a cutout / hole (< {CLEAR})")
        if g.distance(allcov) < CLEAR - 1e-6:
            hit = [r for r, c in cov.items() if g.distance(c) < CLEAR - 1e-6]
            msgs.append(f"{tag}: under / within {CLEAR} of {hit}")
        b = g.bounds
        if b[1] < y0 + RAIL_STRIP or b[3] > y1 - RAIL_STRIP or edge.exterior.distance(g) < CLEAR or \
                not edge.contains(g):
            msgs.append(f"{tag}: in a rail strip or at the panel edge")
        for a, bb, w in it.lines:
            if w < fab["min_line"] - 1e-9:
                msgs.append(f"{tag}: line {w} < {fab['min_line']}")
        if it.polys and it.cap < fab["min_text_h"] - 1e-9:
            msgs.append(f"{tag}: text {it.cap} < {fab['min_text_h']}")
    for i, a in enumerate(lay.items):
        for b in lay.items[i + 1:]:
            if a.geom.distance(b.geom) < ITEM_SEP - 1e-6:
                msgs.append(f"{a.kind} {a.ref} {a.value!r} / {b.kind} {b.ref} {b.value!r}: "
                            f"{a.geom.distance(b.geom):.3f} mm apart (< {ITEM_SEP})")
    return msgs


# ----------------------------------------------------------------------------------------------- KiCad output
def _n(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def keyhole(poly):
    """One closed ring for a polygon with holes: each hole joined to the outline by a zero-width cut (KiCad gr_poly
    has no holes); the ring's fill equals the polygon."""
    poly = orient(poly, 1.0)
    ring = list(poly.exterior.coords)[:-1]
    holes = sorted((list(h.coords)[:-1] for h in poly.interiors), key=lambda h: min(p[0] for p in h))
    solid = poly.buffer(1e-7)
    for h in holes:
        cands = sorted(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2, i, j)
                       for i, p in enumerate(ring) for j, q in enumerate(h))
        for _, i, j in cands:
            if solid.covers(LineString([ring[i], h[j]])):        # the cut runs through material only
                ring = ring[:i + 1] + h[j:] + h[:j + 1] + ring[i:]
                break
        else:
            raise ValueError("keyhole: no bridge to a hole")
    if Polygon(ring).buffer(0).symmetric_difference(poly).area > 1e-6:
        raise ValueError("keyhole ring does not reproduce the polygon")
    return ring


def _uid(stem, key):
    return str(uuid.uuid5(NS, f"{stem}/{key}"))


def render(lay, stem="panel"):
    out = []
    k = 0
    for it in lay.items:
        for p in it.polys:
            pts = keyhole(p)
            rows = []
            for i in range(0, len(pts), 6):
                rows.append("\t\t\t" + " ".join(f"(xy {_n(x)} {_n(y)})" for x, y in pts[i:i + 6]))
            out.append("\t(gr_poly\n\t\t(pts\n" + "\n".join(rows) + "\n\t\t)\n\t\t(stroke\n\t\t\t(width 0)\n"
                       "\t\t\t(type solid)\n\t\t)\n\t\t(fill yes)\n\t\t(layer \"F.SilkS\")\n"
                       f"\t\t(uuid \"{_uid(stem, f'silk/{k}')}\")\n\t)\n")
            k += 1
        for a, b, w in it.lines:
            out.append(f"\t(gr_line\n\t\t(start {_n(a[0])} {_n(a[1])})\n\t\t(end {_n(b[0])} {_n(b[1])})\n"
                       f"\t\t(stroke\n\t\t\t(width {_n(w)})\n\t\t\t(type solid)\n\t\t)\n\t\t(layer \"F.SilkS\")\n"
                       f"\t\t(uuid \"{_uid(stem, f'silk/{k}')}\")\n\t)\n")
            k += 1
    return out


def draw(cs, labels, openings, fab, stem="panel", **kw):
    return render(layout(cs, labels, openings, fab, **kw), stem)
