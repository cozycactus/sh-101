"""Templates, drawings and cutting list for the sloped plywood 4U case (Task 3).

Inputs: a `case_geom.Case`. Outputs (all in mechanical/case/out/):
  cheek.dxf            R12 (AC1009) cheek outline + holes + countersinks, mm
  cheek-template.pdf   1:1 drilling template, one A4 landscape page (or tiles + notes page)
  parts.pdf            floor / back wall / front plank, A4 landscape, view scale 1:2
  cutting.md           cutting list for the plywood shop (Russian)
  bars.dxf, bars.pdf   workshop drawing of the three aluminium bars (1:1)
  case.step            plywood parts only (built by case_step.py, needs cadquery)

PDF is written by a minimal writer below (vector paths + Helvetica, Latin text only: ruling
M9, standard Helvetica has no Cyrillic). Every PDF scale bar is a path preceded by the comment
`% RULER-100MM` so that tests can find it.

View conventions
  Cheek: plane frame of case_geom (x to the right, y up). The sheet shows the OUTER face of
  "cheek A" = the cheek whose outer face looks toward +z (viewer at +z sees x to the right, front
  of the case at the left). The other cheek is the mirror image.
  Back wall: viewed from OUTSIDE, part x grows to the right (ruling M8).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import case_geom as cg  # noqa: E402

OUT = HERE.parent / "out"
PT = 72.0 / 25.4
ORDER_ALLOW_W = 1.0       # M18: floor/back/plank ordered inner_w + 1.0, trimmed to a dry fit
BLANK_ALLOW = 3.0         # M5: cheek blank = bounding box + 3 mm both ways, cut to the template at home
M3_TAP_D = 2.5            # tap drill, M3
M3_DEPTH = 8.0            # drill depth in 8 mm stock (through allowed)
M3_THREAD = 5.0           # full thread from the top face
M4_TAP_D = 3.3            # tap drill, M4


# ----------------------------------------------------------------------------- drawing model

_W = {**{c: 0.556 for c in "0123456789"}, " ": 0.278, ".": 0.278, ",": 0.278, ":": 0.278,
      ";": 0.278, "i": 0.222, "l": 0.222, "j": 0.222, "I": 0.278, "t": 0.278, "f": 0.278,
      "m": 0.833, "w": 0.722, "M": 0.833, "W": 0.944, "-": 0.333, "(": 0.333, ")": 0.333,
      "/": 0.278, "x": 0.5, "=": 0.584, "+": 0.584, "%": 0.889, "*": 0.389}


def text_w(s: str, size_pt: float) -> float:
    """Approximate width of `s` in mm in Helvetica."""
    em = size_pt * 25.4 / 72
    return sum(_W.get(ch, 0.667 if ch.isupper() else 0.556) for ch in s) * em


def latin(s: str) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in s)


class Drawing:
    """A list of items in mm. Item kinds: line, circle, text, marker, ruler, clip."""

    def __init__(self, w=0.0, h=0.0):
        self.w, self.h = w, h
        self.items = []
        self._clip = None
        self.box = None

    # -- bbox bookkeeping
    def _grow(self, x0, y0, x1, y1):
        if self._clip:
            cx0, cy0, cx1, cy1 = self._clip
            x0, y0, x1, y1 = max(x0, cx0), max(y0, cy0), min(x1, cx1), min(y1, cy1)
            if x0 > x1 or y0 > y1:
                return
        b = self.box
        self.box = (x0, y0, x1, y1) if b is None else (min(b[0], x0), min(b[1], y0),
                                                       max(b[2], x1), max(b[3], y1))

    def line(self, x1, y1, x2, y2, layer="0", w=0.25, dash=None):
        self.items.append(("line", x1, y1, x2, y2, layer, w, dash))
        self._grow(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    def poly(self, pts, layer="0", w=0.25, dash=None, close=True):
        n = len(pts)
        for i in range(n if close else n - 1):
            a, b = pts[i], pts[(i + 1) % n]
            self.line(a[0], a[1], b[0], b[1], layer, w, dash)

    def circle(self, cx, cy, r, layer="0", w=0.25, dash=None):
        self.items.append(("circle", cx, cy, r, layer, w, dash))
        self._grow(cx - r, cy - r, cx + r, cy + r)

    def cross(self, cx, cy, r, layer="0", w=0.15):
        self.line(cx - r, cy, cx + r, cy, layer, w)
        self.line(cx, cy - r, cx, cy + r, layer, w)

    def text(self, x, y, s, size=7.0, anchor="l", layer="TEXT", rot=0):
        s = latin(s)
        self.items.append(("text", x, y, s, size, anchor, layer, rot))
        tw, th = text_w(s, size), size * 25.4 / 72
        off = {"l": 0.0, "c": -tw / 2, "r": -tw}[anchor]
        if rot == 90:
            self._grow(x - th, y + off, x + th * 0.3, y + off + tw)
        else:
            self._grow(x + off, y - th * 0.25, x + off + tw, y + th)

    def marker(self, comment):
        self.items.append(("marker", comment))

    def ruler(self, x, y, length_mm=100.0, scale=1.0, size=6.0):
        """Scale bar `length_mm` of real size drawn at `scale`; a path preceded by a marker."""
        L = length_mm * scale
        self.items.append(("ruler", x, y, L))
        self._grow(x, y - 8.0, x + L, y + 2.5)
        for i in range(0, int(round(length_mm)) + 1, 10):
            tx = x + i * scale
            self.line(tx, y, tx, y + (2.0 if i % 50 == 0 else 1.2), "RULER", 0.2)
        for i, an in ((0, "l"), (50, "c"), (100, "r")):
            self.text(x + i * scale, y - 3.6, str(i), size=size, anchor=an, layer="RULER")
        lab = "mm  (scale bar = 100 mm real size%s)" % ("" if scale == 1.0 else ", drawn at 1:%g" % (1 / scale))
        self.text(x, y - 7.2, lab, size=size, layer="RULER")

    def clip_begin(self, x0, y0, x1, y1):
        self.items.append(("clip", x0, y0, x1, y1))
        self._clip = (x0, y0, x1, y1)

    def clip_end(self):
        self.items.append(("clipend",))
        self._clip = None

    # -- dimension helpers
    def dim_h(self, x1, x2, y, label, layer="DIM", size=6.5):
        self.line(x1, y, x2, y, layer, 0.15)
        for x in (x1, x2):
            self.line(x, y - 1.5, x, y + 1.5, layer, 0.15)
        self.text((x1 + x2) / 2, y + 1.2, label, size, "c", layer)

    def dim_v(self, x, y1, y2, label, layer="DIM", size=6.5):
        self.line(x, y1, x, y2, layer, 0.15)
        for y in (y1, y2):
            self.line(x - 1.5, y, x + 1.5, y, layer, 0.15)
        self.text(x - 1.2, (y1 + y2) / 2 - text_w(label, size) / 2, label, size, "l", layer, rot=90)


# ----------------------------------------------------------------------------- PDF writer

def _n(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _pdf_content(d: Drawing) -> str:
    o = []
    cur_w = None
    cur_d = None

    def style(w, dash):
        nonlocal cur_w, cur_d
        if w != cur_w:
            o.append(f"{_n(w * PT)} w")
            cur_w = w
        if dash != cur_d:
            if dash:
                o.append(f"[{_n(dash[0] * PT)} {_n(dash[1] * PT)}] 0 d")
            else:
                o.append("[] 0 d")
            cur_d = dash

    o.append("1 J 1 j 0 G 0 g")
    k = PT
    for it in d.items:
        kind = it[0]
        if kind == "line":
            _, x1, y1, x2, y2, layer, w, dash = it
            style(w, dash)
            o.append(f"{_n(x1 * k)} {_n(y1 * k)} m {_n(x2 * k)} {_n(y2 * k)} l S")
        elif kind == "circle":
            _, cx, cy, r, layer, w, dash = it
            style(w, dash)
            c = 0.5522847498 * r
            pts = [(cx + r, cy), (cx + r, cy + c, cx + c, cy + r, cx, cy + r),
                   (cx - c, cy + r, cx - r, cy + c, cx - r, cy),
                   (cx - r, cy - c, cx - c, cy - r, cx, cy - r),
                   (cx + c, cy - r, cx + r, cy - c, cx + r, cy)]
            o.append(f"{_n(pts[0][0] * k)} {_n(pts[0][1] * k)} m")
            for p in pts[1:]:
                o.append(" ".join(_n(v * k) for v in p) + " c")
            o.append("S")
        elif kind == "text":
            _, x, y, s, size, anchor, layer, rot = it
            tw = text_w(s, size)
            off = {"l": 0.0, "c": -tw / 2, "r": -tw}[anchor]
            esc = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if rot == 90:
                tm = f"0 1 -1 0 {_n(x * k)} {_n((y + off) * k)} Tm"
            else:
                tm = f"1 0 0 1 {_n((x + off) * k)} {_n(y * k)} Tm"
            o.append(f"BT /F1 {_n(size)} Tf {tm} ({esc}) Tj ET")
        elif kind == "marker":
            o.append(f"% {it[1]}")
        elif kind == "ruler":
            _, x, y, L = it
            style(0.3, None)
            o.append("% RULER-100MM")
            o.append(f"{_n(x * k)} {_n(y * k)} m {_n((x + L) * k)} {_n(y * k)} l S")
        elif kind == "clip":
            _, x0, y0, x1, y1 = it
            o.append(f"q {_n(x0 * k)} {_n(y0 * k)} {_n((x1 - x0) * k)} {_n((y1 - y0) * k)} re W n")
            cur_w = cur_d = None
        elif kind == "clipend":
            o.append("Q")
            cur_w = cur_d = None
    return "\n".join(o)


def write_pdf(pages: list, path, title="SH-101 case"):
    """pages: list of Drawing with .w/.h in mm. Writes an uncompressed PDF 1.4."""
    objs = []                         # bytes bodies, 1-based ids
    n = len(pages)
    page_ids = [4 + 2 * i for i in range(n)]
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for i, d in enumerate(pages):
        pid = page_ids[i]
        wpt, hpt = d.w * PT, d.h * PT
        objs.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_n(wpt)} {_n(hpt)}] "
                     f"/Resources << /Font << /F1 3 0 R >> >> /Contents {pid + 1} 0 R >>").encode())
        body = _pdf_content(d).encode("latin-1")
        objs.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, b in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + b + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for o_ in offs:
        out += f"{o_:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info << /Title ({latin(title)}) >> >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(out))


# ----------------------------------------------------------------------------- DXF writer (R12)

def _dxf_pairs(code, val):
    return f"{code}\n{val}\n"


def write_dxf_file(d: Drawing, path, layers: dict, with_text=False):
    """R12 (AC1009): LINE, CIRCLE (and TEXT when with_text). layers: name -> ACI colour."""
    s = ["0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n"]
    ents = []
    for it in d.items:
        if it[0] == "line":
            _, x1, y1, x2, y2, layer, _w, _d = it
            ents.append(f"0\nLINE\n8\n{layer}\n10\n{x1:.4f}\n20\n{y1:.4f}\n30\n0.0\n"
                        f"11\n{x2:.4f}\n21\n{y2:.4f}\n31\n0.0\n")
        elif it[0] == "circle":
            _, cx, cy, r, layer, _w, _d = it
            ents.append(f"0\nCIRCLE\n8\n{layer}\n10\n{cx:.4f}\n20\n{cy:.4f}\n30\n0.0\n40\n{r:.4f}\n")
        elif it[0] == "text" and with_text:
            _, x, y, txt, size, anchor, layer, rot = it
            tw = text_w(txt, size)
            off = {"l": 0.0, "c": -tw / 2, "r": -tw}[anchor]
            px, py = (x, y + off) if rot == 90 else (x + off, y)
            ents.append(f"0\nTEXT\n8\n{layer}\n10\n{px:.4f}\n20\n{py:.4f}\n30\n0.0\n"
                        f"40\n{size * 25.4 / 72:.3f}\n1\n{txt}\n50\n{rot}\n")
    b = d.box or (0, 0, 0, 0)
    s.append(f"9\n$EXTMIN\n10\n{b[0]:.3f}\n20\n{b[1]:.3f}\n9\n$EXTMAX\n10\n{b[2]:.3f}\n20\n{b[3]:.3f}\n")
    s.append("0\nENDSEC\n0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLTYPE\n70\n1\n"
             "0\nLTYPE\n2\nCONTINUOUS\n70\n0\n3\nSolid line\n72\n65\n73\n0\n40\n0.0\n0\nENDTAB\n")
    s.append(f"0\nTABLE\n2\nLAYER\n70\n{len(layers)}\n")
    for name, col in layers.items():
        s.append(f"0\nLAYER\n2\n{name}\n70\n0\n62\n{col}\n6\nCONTINUOUS\n")
    s.append("0\nENDTAB\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n")
    s.extend(ents)
    s.append("0\nENDSEC\n0\nEOF\n")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(s))


# ----------------------------------------------------------------------------- cheek helpers

def _bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _hole_rows(c):
    """[(id, kind, x, y, dia, csk_dia)] in plane coordinates; ids R1.. for rail M4, S1.. for screws."""
    rows, nr, ns = [], 0, 0
    for x, y, d, kind in c.cheek_holes:
        if kind == "rail_m4":
            nr += 1
            rows.append((f"R{nr}", kind, x, y, d, None))   # M15: no countersink
        else:
            ns += 1
            rows.append((f"S{ns}", kind, x, y, d, c.params.screw_csk_d))
    return rows


def write_dxf(c, path):
    d = Drawing()
    d.poly(c.cheek, "CHEEK")
    for hid, kind, x, y, dia, csk in _hole_rows(c):
        d.circle(x, y, dia / 2, "HOLES_M4" if kind == "rail_m4" else "HOLES_SCREW")
        if csk:
            d.circle(x, y, csk / 2, "CSK")
    write_dxf_file(d, path, {"CHEEK": 7, "HOLES_M4": 1, "HOLES_SCREW": 3, "CSK": 5})


def _draw_cheek(d: Drawing, c, tf, labels=True):
    pts = [tf(x, y) for x, y in c.cheek]
    d.poly(pts, "CHEEK", 0.5)
    for hid, kind, x, y, dia, csk in _hole_rows(c):
        X, Y = tf(x, y)
        rr = (csk or dia) / 2
        if csk:
            d.circle(X, Y, csk / 2, "CSK", 0.25)
        d.circle(X, Y, dia / 2, "HOLES", 0.35)
        d.cross(X, Y, rr + 2.0, "CENTER", 0.15)
        if labels:
            d.text(X + rr + 0.8, Y + rr + 0.3, hid, 6.0, "l", "LABEL")


def _wrap(s, width_mm, size):
    words, lines, cur = s.split(), [], ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if text_w(t, size) <= width_mm or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def _cheek_notes(c):
    t = c.params.ply_t
    return [
        "PRINT AT 100% - DO NOT SCALE (page scaling off). Check the 100 mm ruler with a rule before use.",
        "View of the OUTER face of cheek A (front of the case / 1U plank at the left). Datum for the table: "
        "front-bottom corner of the cheek bounding box.",
        "COUNTERSINK ON THIS (OUTER) FACE for the wood screws S only: dia %.1f, 90 deg. Holes S dia %.1f. "
        "Rail holes R (M4 bar ends): dia %.1f clearance, NO countersink (pan head + washer). ASSEMBLY ORDER: "
        "screw the panel to the bars first, then tighten the M4 rail screws."
        % (c.params.screw_csk_d, c.params.screw_hole_d, c.params.m4_hole_d),
        "CHEEK BLANK is ordered as a rectangle (bounding box + %.0f mm both ways): cut the outline and the "
        "slope at home from this template." % BLANK_ALLOW,
        "MIRROR FOR THE SECOND CHEEK: it is the mirror image. Turn this sheet over (printed side down) "
        "and lay it on the second cheek, or drill both cheeks together as a stack; hole positions are "
        "symmetric in the cheek plane, only the countersink side differs.",
        "Datum of the table = front-bottom corner of the cheek = DXF point (%.3f, %.3f); DXF x = table x %+.3f."
        % (_bbox(c.cheek)[0], _bbox(c.cheek)[1], _bbox(c.cheek)[0]),
        "Plywood %.1f mm (nominal: measure the sheet and regenerate). Raise y0 = %.2f mm (extra %.2f), "
        "power zone mode: %s." % (t, c.y0, c.y0_extra, c.power_zone["mode"]),
    ]


def _table(d, c, x, ytop, rows, step=3.1, size=6.5):
    cols = [0, 9, 34, 53, 72, 85]
    hdr = ["ID", "TYPE", "X mm", "Y mm", "DIA", "CSK"]
    for cx, hname in zip(cols, hdr):
        d.text(x + cx, ytop, hname, size, "l", "TABLE")
    y = ytop - step
    dx0, dy0 = _bbox(c.cheek)[:2]
    for hid, kind, hx, hy, dia, csk in rows:
        vals = [hid, "rail M4" if kind == "rail_m4" else "screw", f"{hx - dx0:.2f}", f"{hy - dy0:.2f}",
                f"{dia:.1f}", f"{csk:.1f}" if csk else "none"]
        for cx, v in zip(cols, vals):
            d.text(x + cx, y, v.strip(), size, "l", "TABLE")
        y -= step
    return y


def write_template_pdf(c, path, page=(297.0, 210.0), margin=10.0):
    pw, ph = page
    m = margin
    minx, miny, maxx, maxy = _bbox(c.cheek)
    cw, chh = maxx - minx, maxy - miny
    rows = _hole_rows(c)
    pad_x, pad_y, band = 14.0, 12.0, 40.0
    single = (cw + 2 * pad_x <= pw - 2 * m and chh + pad_y + band <= ph - 2 * m)
    pages, boxes = [], []
    title = "SH-101 CASE - CHEEK DRILLING TEMPLATE, A4 1:1" if single else \
        "SH-101 CASE - CHEEK DRILLING TEMPLATE, TILED"

    if single:
        d = Drawing(pw, ph)
        ox, oy = m + pad_x, m + pad_y
        tf = lambda x, y: (ox + x - minx, oy + y - miny)
        _draw_cheek(d, c, tf)
        # dimensions
        d.dim_h(ox, ox + cw, oy - 7, "%.2f" % cw)
        d.dim_v(ox - 7, oy, oy + c.front_h, "%.2f" % c.front_h)
        d.dim_v(ox + cw + 7, oy, oy + c.back_h, "%.2f" % c.back_h)
        (xa, ya), (xb, yb) = c.top_edge
        xm = xa + 0.45 * (xb - xa)
        ex, ey = tf(xm, ya + 0.45 * (yb - ya))
        d.text(ex - 14, ey + 4, "top edge %.1f deg" % cg.top_edge_angle(c), 6.5, "l", "DIM")
        # text inside the cheek
        d.text(ox + 40, oy + 36, "COUNTERSINK ON THIS (OUTER) FACE", 8, "l", "NOTE")
        d.text(ox + 40, oy + 31, "MIRROR FOR THE SECOND CHEEK", 8, "l", "NOTE")
        d.text(ox + 40, oy + 26, "FRONT (1U plank)  <--   |   --> BACK WALL", 6.5, "l", "NOTE")
        # header block
        ytop = ph - m - 4
        d.text(m, ytop, title, 11, "l", "TITLE")
        y = ytop - 6
        for note in _cheek_notes(c):
            for ln in _wrap(note, 140, 7.5):
                d.text(m, y, ln, 7.5, "l", "NOTE")
                y -= 3.5
        step = min(3.1, 30.0 / (len(rows) + 1))
        _table(d, c, 158, ytop - 6, rows, step=step)
        d.ruler(158, oy + chh + 14, 100.0)
        pages.append(d)
        boxes.append(d.box)
        tiles = []
    else:
        # Accepted limitation: tiling is horizontal only and dimension lines are drawn only in
        # single-page mode.
        usable = pw - 2 * m
        overlap = 20.0
        if chh > ph - 2 * m:
            raise cg.CaseError("cheek taller than the page; tiling is horizontal only")
        step = usable - overlap
        n = max(2, math.ceil((cw - overlap) / step))
        tiles = []
        for i in range(n):
            a = minx + i * step
            tiles.append((a, min(a + usable, maxx)))
        # notes page
        d = Drawing(pw, ph)
        ytop = ph - m - 4
        d.text(m, ytop, title, 11, "l", "TITLE")
        y = ytop - 6
        notes = _cheek_notes(c) + [
            "The cheek is %.2f x %.2f mm and does not fit one %.0f x %.0f page with %.0f mm margins: "
            "it is split into %d TILES with %.0f mm OVERLAP. Print all tiles at 100%%, cut the tile "
            "margins, and join the tiles by the ALIGN marks (vertical lines at both ends of the overlap)."
            % (cw, chh, pw, ph, m, n, overlap)]
        for note in notes:
            for ln in _wrap(note, pw - 2 * m, 7.5):
                d.text(m, y, ln, 7.5, "l", "NOTE")
                y -= 3.5
        y = _table(d, c, m, y - 2, rows, step=min(3.1, 26.0 / (len(rows) + 1)))
        d.ruler(m, max(y - 6, m + 10), 100.0)
        pages.append(d)
        boxes.append(d.box)
        for i, (a, b) in enumerate(tiles):
            d = Drawing(pw, ph)
            oy = m
            tf = lambda x, y, a=a: (m + x - a, oy + y - miny)
            d.clip_begin(m, m, pw - m, ph - m)
            _draw_cheek(d, c, tf)
            d.clip_end()
            for j, (xa, xb) in enumerate(tiles):
                if j == i:
                    continue
                lo, hi = (max(a, xa), min(b, xb))
                if hi - lo < 1e-6:
                    continue
                for xm in (lo, hi):
                    X = m + xm - a
                    d.marker("ALIGN-MARK")
                    d.line(X, oy, X, oy + chh, "ALIGN", 0.2, dash=(2.0, 1.5))
                    xa_, xb_ = max(m, X - 3), min(pw - m, X + 3)
                    d.line(xa_, oy + 1.5, xb_, oy + 1.5, "ALIGN", 0.2)
                    d.line(xa_, oy + chh - 1.5, xb_, oy + chh - 1.5, "ALIGN", 0.2)
            d.text(m, ph - m - 3, "TILE %d/%d  PRINT AT 100%%  OVERLAP %.0f mm" % (i + 1, n, overlap),
                   7, "l", "NOTE")
            pages.append(d)
            boxes.append(d.box)
    write_pdf(pages, path, title)
    return {"mode": "single" if single else "tiles", "sheets": 1 if single else len(tiles),
            "page_mm": (pw, ph), "margin_mm": m, "bbox_mm": boxes,
            "tile_x_ranges": tiles, "cheek_bbox_mm": (cw, chh)}


# ----------------------------------------------------------------------------- parts.pdf

def _edge_holes(c):
    """Pilot (cheek screw) positions on the edge faces of floor / back wall / plank, from the
    cheek hole list. Returns dict part -> [(a, b)] in the edge-face frame (a along the face
    length, b across the thickness from the cheek-contact start)."""
    t = c.params.ply_t
    x_front = c.cheek[0][0]
    x_back = c.cheek[1][0]
    out = {"floor": [], "back": [], "plank": []}
    for x, y, dia, kind in c.cheek_holes:
        if kind != "screw":
            continue
        if abs(y - t / 2) < 1e-6:
            out["floor"].append((x - x_front, t / 2))
        elif abs(x - (x_back - t / 2)) < 1e-6:
            out["back"].append((y - t, t / 2))
        elif abs(x - (x_front + t / 2)) < 1e-6:
            out["plank"].append((y - t, t / 2))
    return out


def write_parts_pdf(c, path):
    pw, ph, m = 297.0, 210.0, 10.0
    S = 0.5
    t = c.params.ply_t
    W = c.inner_w
    edge = _edge_holes(c)
    pages = []

    def header(d, name, extra):
        y = ph - m - 4
        d.text(m, y, "SH-101 CASE - " + name, 11, "l", "TITLE")
        d.text(m, y - 5, "SCALE 1:2 (plan views); EDGE FACE views are 1:1. Dimensions in mm. Plywood %.1f mm, "
               "nominal width %.2f; order the width %.2f (+%.0f mm, trim to a dry fit with the bars)." % (t, W, W + ORDER_ALLOW_W, ORDER_ALLOW_W),
               7, "l", "NOTE")
        yy = y - 9
        for ex in extra:
            for ln in _wrap(ex, pw - 2 * m, 7):
                d.text(m, yy, ln, 7, "l", "NOTE")
                yy -= 3.4
        d.ruler(pw - m - 60, m + 8, 100.0, scale=S, size=5.5)
        return yy

    def edge_face(d, ox, oy, length, label, pil):
        d.poly([(ox, oy), (ox + length, oy), (ox + length, oy + t), (ox, oy + t)], "OUTLINE", 0.4)
        for a, b in pil:
            d.circle(ox + a, oy + b, c.params.screw_hole_d / 2, "HOLES", 0.3)
            d.cross(ox + a, oy + b, 3.0, "CENTER")
            d.text(ox + a, oy + t + 1.0, "%.1f" % a, 5.5, "c", "DIM")
        d.text(ox, oy - 4.5, label, 6.5, "l", "NOTE")

    # --- page 1: floor
    d = Drawing(pw, ph)
    fh = c.parts[0]["h"]
    yy = header(d, "FLOOR (1 pc)",
                ["Plan view from above; depth runs front (bottom) to back (top). Power zone %g x %g x %g mm "
                 "against the back wall, centred across the width; 4 pilot holes dia %.1f (M3 standoffs)."
                 % (c.power_zone["w"], c.power_zone["depth"], c.power_zone["h"], c.params.standoff_d),
                 "Floor length %.2f mm (front edge to back wall outer face)." % fh])
    ox, oy = 24.0, 60.0
    d.poly([(ox, oy), (ox + W * S, oy), (ox + W * S, oy + fh * S), (ox, oy + fh * S)], "OUTLINE", 0.5)
    pz = c.power_zone
    zx0, zy0 = ox + pz["v0"] * S, oy + pz["u0"] * S
    d.poly([(zx0, zy0), (zx0 + pz["w"] * S, zy0), (zx0 + pz["w"] * S, zy0 + pz["depth"] * S),
            (zx0, zy0 + pz["depth"] * S)], "ZONE", 0.3, dash=(2.0, 1.2))
    d.text(zx0 + pz["w"] * S / 2, zy0 + pz["depth"] * S / 2, "POWER ZONE %g x %g" % (pz["w"], pz["depth"]), 7, "c", "NOTE")
    for u, v, sd in pz["holes"]:
        X, Y = ox + v * S, oy + u * S
        d.circle(X, Y, max(sd * S / 2, 0.6), "HOLES", 0.3)
        d.cross(X, Y, 2.5, "CENTER")
        left = v < W / 2
        d.text(X + (-5 if left else 5), Y - 1, "v%.1f u%.1f" % (v, u), 5.5, "r" if left else "l", "DIM")
    d.text(ox + W * S / 2, oy + 2, "FRONT EDGE (plank side)", 6.5, "c", "NOTE")
    d.text(ox + W * S / 2, oy + fh * S - 4, "BACK EDGE (back wall side)", 6.5, "c", "NOTE")
    d.dim_h(ox, ox + W * S, oy - 6, "%.2f (nominal) / %.2f (order)" % (W, W + ORDER_ALLOW_W))
    d.dim_v(ox - 6, oy, oy + fh * S, "%.2f" % fh)
    d.dim_h(zx0, zx0 + pz["w"] * S, oy + fh * S + 6, "%g" % pz["w"])
    edge_face(d, 24.0, 22.0, fh, "EDGE FACE against a cheek (1:1), pilot holes dia %.1f at %.1f mm "
              "from the top, positions from the front edge" % (c.params.screw_hole_d, t / 2), edge["floor"])
    pages.append(d)

    # --- page 2: back wall
    d = Drawing(pw, ph)
    bh = c.parts[1]["h"]
    j = c.dc_jack
    header(d, "BACK WALL (1 pc), VIEW FROM OUTSIDE",
           ["Seen from OUTSIDE: x grows to the right. DC jack hole dia %.1f through; COUNTERBORE dia %.1f x "
            "%.1f deep on the INSIDE face (dashed), %.1f mm wall left. Jack %s." %
            (j["hole_d"], j["cb_d"], j["cb_depth"], j["remaining"], c.params.jack["mpn"]),
            "Height %.2f mm from the floor top to the cheek top edge; jack axis %.1f above the bottom edge."
            % (bh, j["y"])])
    ox, oy = 24.0, 90.0
    d.poly([(ox, oy), (ox + W * S, oy), (ox + W * S, oy + bh * S), (ox, oy + bh * S)], "OUTLINE", 0.5)
    X, Y = ox + j["x"] * S, oy + j["y"] * S
    d.circle(X, Y, j["hole_d"] * S / 2, "HOLES", 0.4)
    d.circle(X, Y, j["cb_d"] * S / 2, "COUNTERBORE", 0.3, dash=(1.5, 1.0))
    d.cross(X, Y, j["cb_d"] * S / 2 + 3, "CENTER")
    d.text(X + j["cb_d"] * S / 2 + 3, Y + 1, "counterbore dia %g x %g deep (inside)" % (j["cb_d"], j["cb_depth"]),
           6.5, "l", "NOTE")
    d.text(X + j["cb_d"] * S / 2 + 3, Y - 4, "hole dia %g through" % j["hole_d"], 6.5, "l", "NOTE")
    d.dim_h(ox, ox + W * S, oy - 6, "%.2f (nominal) / %.2f (order)" % (W, W + ORDER_ALLOW_W))
    d.dim_v(ox - 6, oy, oy + bh * S, "%.2f" % bh)
    d.dim_h(ox, X, oy + bh * S + 6, "%.2f" % j["x"])
    d.dim_h(X, ox + W * S, oy + bh * S + 6, "%.2f" % (W - j["x"]))
    d.dim_v(X + j["cb_d"] * S / 2 + 6 + 30, oy, Y, "%.1f" % j["y"])
    edge_face(d, 24.0, 40.0, bh, "EDGE FACE against a cheek (1:1), pilot holes dia %.1f, heights from the "
              "bottom edge" % c.params.screw_hole_d, edge["back"])
    pages.append(d)

    # --- page 3: front plank
    d = Drawing(pw, ph)
    ph_back = c.parts[2]["h"]
    ph_front = ph_back - t * math.tan(math.radians(c.params.tilt_deg))
    header(d, "FRONT PLANK (1 pc), BEVELLED",
           ["Top edge bevel %.1f deg: the face toward the INSIDE is %.2f high, the front (outer) face "
            "%.2f high. Order the blank %.2f x %.2f and bevel the top edge." %
            (c.params.tilt_deg, ph_back, ph_front, W + ORDER_ALLOW_W, ph_back)])
    ox, oy = 24.0, 120.0
    d.poly([(ox, oy), (ox + W * S, oy), (ox + W * S, oy + ph_back * S), (ox, oy + ph_back * S)], "OUTLINE", 0.5)
    d.line(ox, oy + ph_front * S, ox + W * S, oy + ph_front * S, "BEVEL", 0.3, dash=(2.0, 1.2))
    d.text(ox + 3, oy + ph_front * S - 4, "front (outer) arris %.2f" % ph_front, 6.5, "l", "NOTE")
    d.dim_h(ox, ox + W * S, oy - 6, "%.2f (nominal) / %.2f (order)" % (W, W + ORDER_ALLOW_W))
    d.dim_v(ox - 6, oy, oy + ph_back * S, "%.2f" % ph_back)
    # section at 1:1: trapezoid, front face left
    sx, sy = 24.0, 40.0
    pil = edge["plank"]
    d.poly([(sx, sy), (sx + t, sy), (sx + t, sy + ph_back), (sx, sy + ph_front)], "OUTLINE", 0.5)
    for a, b in pil:
        d.circle(sx + t / 2, sy + a, c.params.screw_hole_d / 2, "HOLES", 0.3)
        d.cross(sx + t / 2, sy + a, 3.0, "CENTER")
    d.dim_v(sx - 5, sy, sy + ph_front, "%.2f" % ph_front)
    d.dim_v(sx + t + 6, sy, sy + ph_back, "%.2f" % ph_back)
    d.dim_h(sx, sx + t, sy - 5, "%.1f" % t)
    d.text(sx + t + 14, sy + ph_back - 3, "bevel %.1f deg" % c.params.tilt_deg, 7, "l", "NOTE")
    d.text(sx + t + 14, sy + 10, "SECTION / END FACE 1:1: front face at the left; pilot holes dia %.1f "
           "at %.1f mm from the front face, heights from the bottom edge: %s" %
           (c.params.screw_hole_d, t / 2, ", ".join("%.1f" % a for a, _ in pil)), 6.5, "l", "NOTE")
    pages.append(d)
    write_pdf(pages, path, "SH-101 case parts")
    return {"sheets": len(pages), "page_mm": (pw, ph)}


# ----------------------------------------------------------------------------- cutting.md

def write_cutting_md(c, path):
    pj = cg.json.loads(cg.PARTS_JSON.read_text())["plywood"]
    sw, sh, kerf = pj["sheet_w"], pj["sheet_h"], pj["kerf"]
    t = c.params.ply_t
    wc = c.inner_w + ORDER_ALLOW_W
    minx, miny, maxx, maxy = _bbox(c.cheek)
    cw, chh = maxx - minx, maxy - miny
    P = {q["name"]: q for q in c.parts}
    plank_front = P["plank"]["h"] - t * math.tan(math.radians(c.params.tilt_deg))
    rows = [
        ("cheek_L", "боковина левая", 1, f"{cw + BLANK_ALLOW:.2f} x {chh + BLANK_ALLOW:.2f}", "прямоугольная заготовка (габарит контура + 3 мм в обе стороны); контур и скос выпилить дома по шаблону cheek-template.pdf; отверстия по шаблону"),
        ("cheek_R", "боковина правая", 1, f"{cw + BLANK_ALLOW:.2f} x {chh + BLANK_ALLOW:.2f}", "зеркальная левой; та же заготовка"),
    ]
    cut = [("floor", "дно"), ("back", "задняя стенка"), ("plank", "передняя планка")]
    parts_cut = []
    for name, ru in cut:
        q = P[name]
        note = f"номинал {q['w']:.2f} x {q['h']:.2f}; заказ на 1 мм шире номинала, подгонка до 528.72 ±0.2 по сухой сборке с шинами"
        if name == "plank":
            note += (f"; скос верхней кромки {c.params.tilt_deg:g} градусов: высота задней (внутренней) "
                     f"грани {q['h']:.2f}, передней (наружной) {plank_front:.2f}")
        if name == "back":
            note += "; отверстие под гнездо питания и цековка с внутренней стороны, см. parts.pdf"
        rows.append((name, ru, 1, f"{wc:.2f} x {q['h']:.2f}", note))
        parts_cut.append({"name": name, "w": wc, "h": q["h"]})
    sheet_items = [{"name": "cheek_L", "w": cw + BLANK_ALLOW, "h": chh + BLANK_ALLOW},
                   {"name": "cheek_R", "w": cw + BLANK_ALLOW, "h": chh + BLANK_ALLOW}] + parts_cut
    layout = cg.pack_sheet(sheet_items, sw, sh, kerf)
    dims = {q["name"]: (q["w"], q["h"]) for q in sheet_items}

    L = []
    L.append("# SH-101, наклонный корпус 4U: список распила")
    L.append("")
    L.append(f"Лист фанеры {pj['name']}, {sw} x {sh} мм, толщина {t:g} мм (номинал; перед печатью шаблонов "
             f"измерить лист и передать толщину в генератор). Рез {kerf:.1f} мм: ДОПУЩЕНИЕ из parts.json, "
             "страница магазина его не называет, уточнить в магазине.")
    L.append("")
    L.append("**Этот раскрой (детали на 1 мм шире номинала, боковины прямоугольными заготовками +3 мм) ЗАМЕНЯЕТ `sheet_layout` в geometry.json "
             "(там номинальные размеры). geometry.json хранит номинальные данные.**")
    L.append("")
    L.append("Отверстия под M4 торцов шин: диаметр %.1f мм, БЕЗ зенковки (винт с круглой головкой и шайбой). "
             "Порядок сборки: сначала привинтить панель к шинам, потом затянуть M4 боковин. Отверстия под "
             "шурупы: диаметр %.1f мм, зенковка %.1f мм снаружи." % (c.params.m4_hole_d, c.params.screw_hole_d, c.params.screw_csk_d))
    L.append("")
    L.append("## Детали")
    L.append("")
    L.append("| Деталь | Название | Шт. | Размер, мм (ширина x высота/глубина) | Примечание |")
    L.append("|---|---|---|---|---|")
    for name, ru, qn, size, note in rows:
        L.append(f"| {name} | {ru} | {qn} | {size} | {note} |")
    L.append("")
    L.append("Допуск распила в магазине около ±1 мм (спецификация, «Риски»). Ширину между боковинами "
             f"задают алюминиевые шины (528.3 мм), поэтому дно, задник и планка заказываются на 1 мм ШИРЕ "
             f"номинала {c.inner_w:.2f} мм, то есть {wc:.2f} мм, и подгоняются дома рубанком или шлифовкой по "
             "сухой сборке с привинченными шинами до 528.72 ±0.2 мм между боковинами (короткую деталь не исправить, "
             f"длинную можно). Боковины заказываются прямоугольными заготовками: габарит контура {cw:.2f} x {chh:.2f} "
             f"плюс {BLANK_ALLOW:g} мм в обе стороны; контур и скос верхней кромки выпиливают дома по шаблону.")
    L.append("")
    L.append("## Раскрой листа")
    L.append("")
    L.append(f"Полочная укладка (`pack_sheet`), рез {kerf:.1f} мм, размеры деталей как в таблице (с припуском). "
             "Начало координат: угол листа, x вдоль длинной стороны 2440 мм.")
    L.append("")
    L.append("| Деталь | x, мм | y, мм | Повёрнута | Размер на листе, мм |")
    L.append("|---|---|---|---|---|")
    for name, x, y, rot in layout:
        w, h = dims[name]
        if rot:
            w, h = h, w
        L.append(f"| {name} | {x:.1f} | {y:.1f} | {'да' if rot else 'нет'} | {w:.2f} x {h:.2f} |")
    L.append("")
    L.append("## Планка со скосом")
    L.append("")
    L.append(f"Заготовка {wc:.2f} x {P['plank']['h']:.2f} x {t:g} мм. Верхняя кромка срезана под "
             f"{c.params.tilt_deg:g} градусов поперёк толщины: внутренняя грань {P['plank']['h']:.2f} мм, "
             f"наружная {plank_front:.2f} мм (разница {t * math.tan(math.radians(c.params.tilt_deg)):.2f} мм).")
    L.append("")
    L.append("## Файлы")
    L.append("")
    L.append("- `cheek-template.pdf`: шаблон боковины, A4 альбомная, масштаб 1:1. Печатать 100%, без масштабирования. "
             "Проверить линейку 100 мм. Зенковка снаружи; вторая боковина зеркальная: класть шаблон обратной стороной "
             "или сверлить обе боковины стопкой.")
    L.append("- `cheek.dxf`: контур, отверстия и зенковки боковины (R12, мм).")
    L.append("- `parts.pdf`: дно, задняя стенка (вид снаружи, цековка с внутренней стороны) и планка.")
    L.append("- `bars.dxf`, `bars.pdf`: чертёж трёх алюминиевых шин для мастерской.")
    L.append("- `case.step`: фанерные детали в собранном положении (без шин).")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(L) + "\n")


# ----------------------------------------------------------------------------- bars

BAR_LAYERS = {"1U-bottom": "BAR_1U_BOTTOM", "mid": "BAR_MID", "3U-top": "BAR_3U_TOP"}


def cols_mid(b, cols=None):
    cols = b["m3_cols_x"] if cols is None else cols
    return (cols[0] + cols[-1]) / 2


def _bars_drawing(c, pdf: bool):
    p = c.params
    L = p.bar_len
    ox = 55.0
    pw = 640.0
    row_pitch = 50.0
    ph = 268.0
    d = Drawing(pw, ph)
    top = ph - 10
    d.text(10, top - 4, "SH-101 CASE - ALUMINIUM BARS (3 PCS), WORKSHOP DRAWING, SCALE 1:1", 11, "l", "TITLE")
    d.text(10, top - 10, "Material: aluminium (black anodised or matt black preferred). Length %.1f mm, thickness "
           "%.1f mm. All dimensions in mm. The face with the M3 holes is the panel side (top view)." %
           (L, p.bar_t), 7, "l", "NOTE")
    d.text(10, top - 14, "M3: tap drill %.1f, thread >= %.0f mm full from the TOP face, drill %.0f mm deep "
           "(through allowed), columns on the 3U panel hole grid, ONLY on the axes drawn as circles. "
           "M4: tapped M4, thread %.0f mm full, tap drill %.1f x %.0f mm deep, in BOTH end faces, on the centre "
           "line of the bar, axis %.0f mm below the top face." %
           (M3_TAP_D, M3_THREAD, M3_DEPTH, p.m4_thread_len, M4_TAP_D, p.m4_drill_len, p.m4_axis_depth),
           7, "l", "NOTE")
    d.text(10, top - 18, "s axis (across the bar width) runs up the slope of the case. NOT MACHINED axes are "
           "tapped at home after the 1U panel spec. Outer bars: first and last column NOT tapped (M4 bore "
           "passes beside them).", 7, "l", "NOTE")
    if pdf:
        d.ruler(pw - 10 - 110, top - 8, 100.0)
    layers = {}
    y = top - 30
    for b in c.bars:
        lay = BAR_LAYERS[b["name"]]
        w = b["s1"] - b["s0"]
        yb = y - 22 - w                    # bottom of the top view
        d.text(10, y - 4, "BAR %s: %.1f x %.1f x %.1f" % (b["name"], w, p.bar_t, L), 8, "l", lay)
        # top view
        d.poly([(ox, yb), (ox + L, yb), (ox + L, yb + w), (ox, yb + w)], lay + "_TOP", 0.5)
        for a, acols in zip(b["m3_axes"], b["m3_axis_cols_x"]):
            ya = yb + (a - b["s0"])
            if a in b["m3_tap_axes"]:
                d.line(ox - 3, ya, ox + L + 3, ya, lay, 0.12)
                for xc in b["m3_tap_cols_x"]:
                    d.circle(ox + xc, ya, M3_TAP_D / 2, lay, 0.3)
                    d.cross(ox + xc, ya, 2.5, lay, 0.12)
            else:
                d.line(ox - 3, ya, ox + L + 3, ya, lay, 0.12, dash=(4.0, 2.0))
                for xc in acols:                  # planned home-tapped holes: crosses only, no circles
                    d.cross(ox + xc, ya, 2.5, lay + "_HOME", 0.12)
                d.text(ox + cols_mid(b, acols), ya + 1.0,
                       "NOT MACHINED: tap at home after the 1U panel spec (planned x = %s)" %
                       ", ".join("%.2f" % v for v in acols), 6, "c", lay)
        # M3 axis offsets from the edges
        for k, a in enumerate(b["m3_axes"]):
            d.text(ox, yb - 5 - 4 * k, "M3 axis s=%.3f: %.3f from the lower edge, %.3f from the upper edge%s" %
                   (a, a - b["s0"], b["s1"] - a, "" if a in b["m3_tap_axes"] else "  (NOT MACHINED)"),
                   6, "l", lay)
        # column dimensions
        # the dimensioned columns belong to the first machined axis; a bar with none (1U-bottom) shows
        # its home-tapped columns instead
        ax_i = next((i for i, a in enumerate(b["m3_axes"]) if a in b["m3_tap_axes"]), 0)
        cols = b["m3_axis_cols_x"][ax_i]
        home = b["m3_axes"][ax_i] not in b["m3_tap_axes"]
        d.dim_h(ox, ox + cols[0], yb + w + 4, "%.2f" % cols[0], lay, 6)
        # the 3U grid has one pitch; the home-tapped 1U columns (two panels) get every gap dimensioned
        for i in (range(len(cols) - 1) if home else range(1)):
            d.dim_h(ox + cols[i], ox + cols[i + 1], yb + w + 4, "%.2f" % (cols[i + 1] - cols[i]), lay, 6)
        d.dim_h(ox + cols[-1], ox + L, yb + w + 4, "%.2f" % (L - cols[-1]), lay, 6)
        d.dim_h(ox, ox + L, yb + w + 11, "%.1f" % L, lay, 7)
        xm = cols_mid(b, cols) if home else cols[1] + (cols[2] - cols[1]) / 2
        d.text(ox + xm, yb + w + (8.3 if home else 4.2), ("HOME-TAPPED columns (not machined) at x = " if home
                                       else "columns at x = ") + ", ".join("%.2f" % v for v in cols),
               6, "c", lay)
        # hidden M4 holes in the top view (from both ends)
        for xe, sgn in ((ox, 1), (ox + L, -1)):
            ym = yb + (b["m4_s"] - b["s0"])
            for dy in (-M4_TAP_D / 2, M4_TAP_D / 2):
                d.line(xe, ym + dy, xe + sgn * p.m4_drill_len, ym + dy, lay + "_HIDDEN", 0.15, dash=(1.0, 0.8))
            d.line(xe + sgn * p.m4_drill_len, ym - M4_TAP_D / 2, xe + sgn * p.m4_drill_len, ym + M4_TAP_D / 2,
                   lay + "_HIDDEN", 0.15)
        # end views (left and right), section w x bar_t, d=0 at the top
        for k, xs in enumerate((ox - 14 - w, ox + L + 14)):
            yt = yb + w                     # top of end view aligned with the top view's upper edge
            ye0 = yt - p.bar_t
            d.poly([(xs, ye0), (xs + w, ye0), (xs + w, yt), (xs, yt)], lay + "_END", 0.5)
            hx, hy = xs + (b["m4_s"] - b["s0"]), yt - b["m4_d"]
            d.circle(hx, hy, M4_TAP_D / 2, lay, 0.3)
            d.cross(hx, hy, 3.0, lay, 0.12)
            d.dim_h(xs, xs + w, ye0 - 4, "%.1f" % w, lay, 6)
            d.dim_v(xs + w + 3, ye0, yt, "%.1f" % p.bar_t, lay, 6)
            d.text(xs + w / 2, yt + 3, "END %s" % ("LEFT" if k == 0 else "RIGHT"), 6, "c", lay)
            d.text(xs + w / 2, ye0 - 9, "M4 thread %.0f, drill %.1f x %.0f" % (p.m4_thread_len, M4_TAP_D, p.m4_drill_len), 6, "c", lay)
        layers[lay] = 1
        y = yb - 24
        row_end = y
    # section strip
    sy = row_end - 8
    d.text(10, sy + 2, "SECTIONS through an M3 column (scale 1:1), M3 drill %.0f deep, thread >= %.0f full:" % (M3_DEPTH, M3_THREAD), 8, "l", "NOTE")
    sx = ox
    for b in c.bars:
        lay = BAR_LAYERS[b["name"]]
        w = b["s1"] - b["s0"]
        yt = sy - 10
        d.poly([(sx, yt - p.bar_t), (sx + w, yt - p.bar_t), (sx + w, yt), (sx, yt)], lay + "_END", 0.5)
        for a in b["m3_tap_axes"]:
            xa = sx + (a - b["s0"])
            for dx in (-M3_TAP_D / 2, M3_TAP_D / 2):
                d.line(xa + dx, yt, xa + dx, yt - M3_DEPTH, lay, 0.2)
            d.line(xa - M3_TAP_D / 2, yt - M3_DEPTH, xa + M3_TAP_D / 2, yt - M3_DEPTH, lay, 0.2)
            d.line(xa, yt + 2, xa, yt - p.bar_t - 2, lay, 0.1, dash=(3.0, 1.0))
        d.text(sx + w / 2, yt + 3, b["name"], 6.5, "c", lay)
        d.dim_h(sx, sx + w, yt - p.bar_t - 5, "%.1f" % w, lay, 6)
        sx += w + 60
        layers[lay + "_TOP"] = 7
    d.text(sx - 20, sy - 14, "Depths are measured from the TOP (panel-side) face; tolerance +-0.1 on hole "
           "positions, +-0.2 on length.", 6.5, "l", "NOTE")
    return d, layers, row_end


def write_bars_dxf(c, path):
    d, _, _ = _bars_drawing(c, pdf=False)
    layers = {"TEXT": 7, "TITLE": 7, "NOTE": 7, "DIM": 8}
    for b in c.bars:
        lay = BAR_LAYERS[b["name"]]
        for suf, col in (("", 3), ("_TOP", 7), ("_END", 5), ("_HIDDEN", 8), ("_HOME", 6)):
            layers[lay + suf] = col
    write_dxf_file(d, path, layers, with_text=True)


def write_bars_pdf(c, path):
    d, _, _ = _bars_drawing(c, pdf=True)
    write_pdf([d], path, "SH-101 case aluminium bars")
    return {"page_mm": (d.w, d.h), "sheets": 1, "bbox_mm": [d.box]}


# ----------------------------------------------------------------------------- main

def main(out_dir=OUT):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    c = cg.build(cg.Params())
    write_dxf(c, out / "cheek.dxf")
    info = write_template_pdf(c, out / "cheek-template.pdf")
    write_parts_pdf(c, out / "parts.pdf")
    write_cutting_md(c, out / "cutting.md")
    write_bars_dxf(c, out / "bars.dxf")
    write_bars_pdf(c, out / "bars.pdf")
    print("template:", info["mode"], info["page_mm"], info["bbox_mm"])


if __name__ == "__main__":
    main()
