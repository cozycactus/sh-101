"""Write the Task 5 footprints into lib/footprints/sh-101.pretty (pure Python + shapely).

usage: make_footprints.py [out_dir]      (default: <repo>/lib/footprints/sh-101.pretty)

Every geometry value below is taken from the manufacturer document cited in the footprint's
descr (ruling R14).  Local frame: KiCad footprint coordinates, mm, y down, top (component side)
view.  Unused part pins and mechanical lugs get an empty pad number "" so they carry no net
(ruling R13); lugs / brackets also get the "mechanical" fabrication property, which
apply_footprints.py uses to keep them out of the pin fit.

Courtyard: datasheet body outline united with the lead holes, grown by 0.25 mm, rounded out to
0.05 mm (ruling R14: courtyard per body outline; copper rings may reach past it, as in KiCad's
stock PTA footprints).
Silkscreen: body outline grown by 0.12 mm, cut back 0.2 mm from every pad.
"""
import math
import pathlib
import sys

from shapely.geometry import LineString, MultiLineString, Point, box
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "lib" / "footprints" / "sh-101.pretty"

SILK_W, FAB_W, CRT_W = 0.12, 0.1, 0.05
SILK_PAD_GAP = 0.2
CRT_MARGIN = 0.25


def n(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class Pad:
    def __init__(self, num, x, y, size, drill, shape="circle", mech=False, oval_drill=None, lead=None, npth=False):
        self.num, self.x, self.y, self.lead = num, x, y, lead
        self.size = size if isinstance(size, tuple) else (size, size)
        self.drill, self.shape, self.mech, self.oval_drill = drill, shape, mech, oval_drill
        self.npth = npth                  # unplated hole (no copper, no number): Task 5g Grayhill T5 / T11

    def geom(self, grow=0.0):
        w, h = self.size
        if self.shape in ("circle",) or (self.shape == "oval" and abs(w - h) < 1e-9):
            return Point(self.x, self.y).buffer(w / 2 + grow, 64)
        if self.shape == "oval":
            r = min(w, h) / 2
            dx, dy = (w / 2 - r, 0) if w > h else (0, h / 2 - r)
            return LineString([(self.x - dx, self.y - dy), (self.x + dx, self.y + dy)]).buffer(r + grow, 64)
        return box(self.x - w / 2 - grow, self.y - h / 2 - grow, self.x + w / 2 + grow, self.y + h / 2 + grow)

    def text(self):
        if self.npth:
            return (f'\t(pad "" np_thru_hole {self.shape}\n\t\t(at {n(self.x)} {n(self.y)})\n'
                    f"\t\t(size {n(self.size[0])} {n(self.size[1])})\n\t\t(drill {n(self.drill)})\n"
                    f'\t\t(layers "*.Cu" "*.Mask")\n\t)\n')
        drill = (f"(drill oval {n(self.oval_drill[0])} {n(self.oval_drill[1])})" if self.oval_drill
                 else f"(drill {n(self.drill)})")
        prop = "\n\t\t(property pad_prop_mechanical)" if self.mech else ""
        return (f"\t(pad {q(self.num)} thru_hole {self.shape}\n\t\t(at {n(self.x)} {n(self.y)})\n"
                f"\t\t(size {n(self.size[0])} {n(self.size[1])})\n\t\t{drill}{prop}\n"
                f'\t\t(layers "*.Cu" "*.Mask")\n\t\t(remove_unused_layers no)\n\t)\n')


def line(x0, y0, x1, y1, layer, w):
    return (f"\t(fp_line\n\t\t(start {n(x0)} {n(y0)})\n\t\t(end {n(x1)} {n(y1)})\n"
            f"\t\t(stroke\n\t\t\t(width {n(w)})\n\t\t\t(type solid)\n\t\t)\n\t\t(layer {q(layer)})\n\t)\n")


def circle(cx, cy, r, layer, w):
    return (f"\t(fp_circle\n\t\t(center {n(cx)} {n(cy)})\n\t\t(end {n(cx + r)} {n(cy)})\n"
            f"\t\t(stroke\n\t\t\t(width {n(w)})\n\t\t\t(type solid)\n\t\t)\n\t\t(fill no)\n\t\t(layer {q(layer)})\n\t)\n")


def rect(x0, y0, x1, y1, layer, w):
    return (f"\t(fp_rect\n\t\t(start {n(x0)} {n(y0)})\n\t\t(end {n(x1)} {n(y1)})\n"
            f"\t\t(stroke\n\t\t\t(width {n(w)})\n\t\t\t(type solid)\n\t\t)\n\t\t(fill no)\n\t\t(layer {q(layer)})\n\t)\n")


def text(kind, value, x, y, layer, hide=False):
    head = f"\t(property {q(kind)} {q(value)}" if kind in ("Reference", "Value") else f"\t(fp_text user {q(value)}"
    h = "\n\t\t(hide yes)" if hide else ""
    return (f"{head}\n\t\t(at {n(x)} {n(y)} 0)\n\t\t(layer {q(layer)}){h}\n"
            f"\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1 1)\n\t\t\t\t(thickness 0.15)\n\t\t\t)\n\t\t)\n\t)\n")


def silk_lines(outline, pads):
    """outline: shapely polygon (body).  Returns fp_line text of its boundary grown by the silk
    offset, with every piece closer than SILK_PAD_GAP to a pad removed."""
    ring = outline.buffer(SILK_W, join_style=2).exterior
    keep = ring.difference(unary_union([p.geom(SILK_PAD_GAP + SILK_W / 2) for p in pads]))
    parts = list(keep.geoms) if isinstance(keep, MultiLineString) else [keep]
    out = []
    for g in parts:
        if g.is_empty or g.length < 0.3:
            continue
        cs = list(g.coords)
        for (x0, y0), (x1, y1) in zip(cs, cs[1:]):
            if math.hypot(x1 - x0, y1 - y0) > 1e-6:
                out.append(line(x0, y0, x1, y1, "F.SilkS", SILK_W))
    return "".join(out)


def lead_box(p):
    """Physical lead / tab envelope of a pad: the datasheet lead section if given, else the drilled
    hole (the copper ring is not body)."""
    dx, dy = p.lead or (p.oval_drill if p.oval_drill else (p.drill, p.drill))
    return box(p.x - dx / 2, p.y - dy / 2, p.x + dx / 2, p.y + dy / 2)


def courtyard(outline, pads, round_body=None):
    """Datasheet body outline united with the lead holes, grown by CRT_MARGIN (rectangle, or circle
    for round bodies).  Copper rings may reach past it, as in KiCad's stock PTA footprints."""
    if round_body is not None:
        cx, cy, r = round_body
        rr = max([r] + [math.hypot(p.x - cx, p.y - cy) + p.drill / 2 for p in pads]) + CRT_MARGIN
        rr = math.ceil(rr / 0.05 - 1e-9) * 0.05
        return circle(cx, cy, rr, "F.CrtYd", CRT_W), (cx - rr, cy - rr, cx + rr, cy + rr)
    u = unary_union([outline] + [lead_box(p) for p in pads])
    x0, y0, x1, y1 = u.bounds
    g = 0.05
    x0, y0 = math.floor((x0 - CRT_MARGIN) / g + 1e-9) * g, math.floor((y0 - CRT_MARGIN) / g + 1e-9) * g
    x1, y1 = math.ceil((x1 + CRT_MARGIN) / g - 1e-9) * g, math.ceil((y1 + CRT_MARGIN) / g - 1e-9) * g
    return rect(x0, y0, x1, y1, "F.CrtYd", CRT_W), (x0, y0, x1, y1)


def model_block(path, offset=(0, 0, 0), rotate=(0, 0, 0)):
    if not path:
        return ""
    o, r = " ".join(n(v) for v in offset), " ".join(n(v) for v in rotate)
    return (f"\t(model {q(path)}\n\t\t(offset\n\t\t\t(xyz {o})\n\t\t)\n\t\t(scale\n\t\t\t(xyz 1 1 1)\n\t\t)\n"
            f"\t\t(rotate\n\t\t\t(xyz {r})\n\t\t)\n\t)\n")


def footprint(name, descr, tags, pads, body, fab_extra="", silk_extra="", model=None, round_body=None,
              model_offset=(0, 0, 0), model_rotate=(0, 0, 0)):
    crt, (cx0, cy0, cx1, cy1) = courtyard(body, pads, round_body)
    if round_body is not None:
        cx, cy, r = round_body
        fab = circle(cx, cy, r, "F.Fab", FAB_W)
        silk = circle(cx, cy, r + SILK_W, "F.SilkS", SILK_W)
    else:
        bx0, by0, bx1, by1 = body.bounds
        if body.equals(box(bx0, by0, bx1, by1)):
            fab = rect(bx0, by0, bx1, by1, "F.Fab", FAB_W)
        else:
            cs = list(body.exterior.coords)
            fab = "".join(line(x0, y0, x1, y1, "F.Fab", FAB_W) for (x0, y0), (x1, y1) in zip(cs, cs[1:]))
        silk = silk_lines(body, pads)
    bx0, by0, bx1, by1 = body.bounds
    mx = (bx0 + bx1) / 2
    s = (f"(footprint {q(name)}\n\t(version 20260206)\n\t(generator \"sh101_make_footprints\")\n"
         f"\t(layer \"F.Cu\")\n\t(descr {q(descr)})\n\t(tags {q(tags)})\n")
    s += text("Reference", "REF**", mx, cy0 - 1.0, "F.SilkS")
    s += text("Value", name, mx, cy1 + 1.0, "F.Fab")
    s += "\t(attr through_hole)\n\t(duplicate_pad_numbers_are_jumpers no)\n"
    s += silk + silk_extra + crt + fab + fab_extra
    s += text("user", "${REFERENCE}", mx, (by0 + by1) / 2, "F.Fab")
    s += "".join(p.text() for p in pads)
    s += "\t(embedded_fonts no)\n" + model_block(model, model_offset, model_rotate) + ")\n"
    return s


# ---------------------------------------------------------------- slide pots
def pta2043():
    """Bourns PTA2043, datasheet pta.pdf (REV. 08/25) p.2."""
    E, C, D, ROWS, A, W = 33.5, 22.8, 25.2, 8.5, 35.0, 9.0
    cy = 3.5 / 2                      # body centreline: between pin 1 and pin 2
    cx = E / 2                        # body / lever centre: midway pin column .. pin 3
    pads = [Pad("1", 0, 0, 2.0, 1.2, "rect"), Pad("2", 0, 3.5, 2.0, 1.2), Pad("3", E, 0, 2.0, 1.2)]
    for x in (cx - C / 2, cx + C / 2):
        pads.append(Pad("", x, cy - ROWS / 2, 2.7, 1.7, mech=True, lead=(1.5, 0.5)))
    for x in (cx - D / 2, cx + D / 2):
        pads.append(Pad("", x, cy + ROWS / 2, 2.7, 1.7, mech=True, lead=(1.5, 0.5)))
    body = box(cx - A / 2, cy - W / 2, cx + A / 2, cy + W / 2)
    fab = line(cx - 10, cy, cx + 10, cy, "F.Fab", FAB_W) + circle(cx - 10, cy, 0.5, "F.Fab", FAB_W)
    mark = line(-1.6, -1.6, -0.6, -1.6, "F.SilkS", SILK_W) + line(-1.6, -1.6, -1.6, -0.6, "F.SilkS", SILK_W)
    descr = ("Bourns PTA2043 single-gang slide potentiometer, 20 mm travel (PTA2043-2010CIA104 / -CIB104). "
             "Bourns PTA datasheet pta.pdf REV. 08/25 p.2 'PTAxx43' PCB layout + 'Single Gang Dimensions' table: "
             "E=33.5 (pin 1/2 column to pin 3), pin 1-2 3.5, mount holes C=22.8 / D=25.2 on rows 8.5 apart, "
             "symmetric about the body centre, pins 1 and 3 on one line; body A=35 x 9.0; holes 1.2 min (pins), "
             "1.7 min (mount), mount tabs 1.5 x 0.5. Courtyard = body + tabs + 0.25. KiCad's stock Potentiometer_Bourns_PTA2043_Single_Slide uses E=33.0 and 8.4 rows; "
             "the datasheet values are used (ruling R14). The 3D model is KiCad's stock PTA2043 model (built for "
             "E=33.0: its pin 3 is 0.5 mm short). Mount lugs are unnumbered (no net, ruling R13). Fab line = 20 mm "
             "lever travel. https://www.bourns.com/docs/Product-Datasheets/pta.pdf")
    return footprint("Potentiometer_Bourns_PTA2043_Single_Slide_E33.5", descr,
                     "Bourns PTA2043 slide potentiometer 20mm", pads, body, fab, mark,
                     "${KICAD10_3DMODEL_DIR}/Potentiometer_THT.3dshapes/Potentiometer_Bourns_PTA2043_Single_Slide.step")


def ptl20():
    """Bourns PTL20 (with LED), datasheet PTL.pdf p.1."""
    P, SPAN, A, W = 2.5, 30.0, 35.0, 9.0
    cy = P / 2                        # dashed centreline between pin 1 and L
    cx = SPAN / 2                     # pins centred along the 35 mm body (side view)
    pads = [Pad("2", 0, -P, 2.0, 1.2), Pad("1", 0, 0, 2.0, 1.2, "rect"),
            Pad("", 0, P, 2.0, 1.2), Pad("", 0, 2 * P, 2.0, 1.2),          # L, E (LED, unused)
            Pad("3", SPAN, 0, 2.0, 1.2), Pad("", SPAN, 2 * P, 2.0, 1.2)]    # 3, B (LED, unused)
    body = box(cx - A / 2, cy - W / 2, cx + A / 2, cy + W / 2)
    fab = line(cx - 10, cy, cx + 10, cy, "F.Fab", FAB_W) + circle(cx - 10, cy, 0.5, "F.Fab", FAB_W)
    mark = line(-1.6, -0.6, -1.6, 0.6, "F.SilkS", SILK_W)
    descr = ("Bourns PTL20 slide potentiometer with LED, 20 mm travel (PTL20-10O0-105B2). Bourns PTL datasheet "
             "PTL.pdf p.1 'Mounting Hole Detail': column 2,1,L,E at 2.5 (7.5 span), pin 3 and B at 30.0 in line "
             "with 1 and E, holes 1.1 +0.2/-0 (drilled 1.2) 6 plcs; body 35.0 x 9.0 (p.1 top view) with its "
             "centreline between pins 1 and L (hole detail) and the pins centred along the body (p.1 side view). "
             "LED pins L, E, B are unnumbered pads (LED unused, no net, ruling R13). No KiCad stock 3D model.")
    return footprint("Potentiometer_Bourns_PTL20_Single_Slide_LED", descr,
                     "Bourns PTL20 slide potentiometer LED 20mm", pads, body, fab, mark)


def travel_fab(cx, cy, travel):
    """F.Fab lever travel line, a circle at its start and a tick at mid-travel (the panel slot centre)."""
    h = travel / 2
    return (line(cx - h, cy, cx + h, cy, "F.Fab", FAB_W) + circle(cx - h, cy, 0.5, "F.Fab", FAB_W)
            + line(cx, cy - 1.0, cx, cy + 1.0, "F.Fab", FAB_W))


LIB3D = "${KIPRJMOD}/../lib/3dmodels/Potentiometer_THT.3dshapes/"
# Task 5e (R57): STEP models built from the datasheets, each already in its footprint's own frame (offset 0, rotate 0);
# comparison with the drawings in mechanical/roland-copper/work/models3d/report.md
MADE3D = "${KIPRJMOD}/../lib/3dmodels/sh101_made/"


PTA_LUG = 2.5                         # land: 0.4 mm ring on the 1.7 mm hole (Task 5d fix 1; 2.7 was 0.32 mm from R184/R190)
# Task 5h part B (spec Amendment 3, R59): with all sliders at RV24's level, RV10's lug comes 0.279 mm from R14.1 and
# RV18's 0.200 mm from R185.2 (board rule 0.4).  Those two get this smaller land first: the datasheet gives only the
# 1.7 mm minimum hole and no land, so the hole stays 1.7 and the ring goes to 0.25 mm, the floor of this project
# (the Task 5d review's reference); what is still short is closed by moving the resistor (tools/apply_5h.py clear).
PTA_LUG_SMALL = 2.2
PTA_LUG_SMALL_NAME = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5_Lug2.2"


def pta3043(lug=PTA_LUG, name="Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5"):
    """Bourns PTA3043, datasheet pta.pdf (REV. 08/25) p.2 (Task 5d); `lug`: the mount-lug land (Task 5h variant)."""
    E, C, D, ROWS, A, W, TRAVEL = 43.5, 32.8, 35.2, 8.5, 45.0, 9.0, 30.0
    cy = 3.5 / 2                      # body centreline: between pin 1 and pin 2
    cx = E / 2                        # body / lever mid-travel: midway pin column .. pin 3
    pads = [Pad("1", 0, 0, 2.0, 1.2, "rect"), Pad("2", 0, 3.5, 2.0, 1.2), Pad("3", E, 0, 2.0, 1.2)]
    LUG = lug
    for x in (cx - C / 2, cx + C / 2):
        pads.append(Pad("", x, cy - ROWS / 2, LUG, 1.7, mech=True, lead=(1.5, 0.5)))
    for x in (cx - D / 2, cx + D / 2):
        pads.append(Pad("", x, cy + ROWS / 2, LUG, 1.7, mech=True, lead=(1.5, 0.5)))
    body = box(cx - A / 2, cy - W / 2, cx + A / 2, cy + W / 2)
    mark = line(-1.6, -1.6, -0.6, -1.6, "F.SilkS", SILK_W) + line(-1.6, -1.6, -1.6, -0.6, "F.SilkS", SILK_W)
    descr = ("Bourns PTA3043 single-gang slide potentiometer, 30 mm travel (PTA3043-2015DPA104 / -2015DPB104, "
             "15 mm DP metal lever). Bourns PTA datasheet pta.pdf REV. 08/25 p.2 'PTAxx43' PCB layout + 'Single Gang "
             "Dimensions' table: E=43.5 (pin 1/2 column to pin 3), pin 1-2 3.5, mount holes C=32.8 (pin 1 side) / "
             "D=35.2 on rows 8.5 apart, symmetric about the body centre, pins 1 and 3 on one line; body A=45 x 9.0 "
             "centred on the pins; lever travel 30 centred on the body (p.2 side and top views); holes 1.2 min "
             "(pins), 1.7 min (mount; " + (
                 "land 2.5 = 0.4 mm ring, the datasheet gives no land size" if lug == PTA_LUG else
                 f"land {lug:g} = {(lug - 1.7) / 2:.2f} mm ring, the datasheet gives no land size; Task 5h variant "
                 "for the sliders whose 2.5 mm land comes closer than 0.4 mm to a resistor pad once all sliders sit "
                 "at RV24's level") + "), mount tabs 1.5 x 0.5. "
             "Layout read as the component-side view: the manufacturer STEP (lib file PTA3043-2010CIB104.STEP, "
             "internally PTA3043-2010CPB103) has pin 3 in line with pin 1 and the C tabs on that side. "
             "KiCad's stock Potentiometer_Bourns_PTA3043_Single_Slide (and this library's older copy) uses 8.4 "
             "rows; the datasheet 8.5 is used (ruling R14). Mount lugs are unnumbered (no net, ruling R13). "
             "Mid-travel = (21.75, 1.75), F.Fab tick; F.Fab line = 30 mm lever travel. 3D model (Task 5e): "
             "sh101_made/PTA3043-2015DP.step = the Bourns PTA3043-2010CIB104 STEP with its 10.4 mm CP lever replaced by "
             "the 15 mm DP metal lever (p.1: L=15 from the 6.6 x 1.0 flange bottom, placed like Bourns' CP-lever foot at "
             "6.0 above the seat: tip 21.0), in this footprint's frame. "
             "https://www.bourns.com/docs/Product-Datasheets/pta.pdf")
    return footprint(name, descr,
                     "Bourns PTA3043 slide potentiometer 30mm", pads, body, travel_fab(cx, cy, TRAVEL), mark,
                     model=MADE3D + "PTA3043-2015DP.step")


def ptl30():
    """Bourns PTL30 (with LED), datasheet PTL.pdf (REV. 10/19) p.2 '30 mm Length of Travel' (Task 5d)."""
    P, SPAN, A, W, TRAVEL = 2.5, 40.0, 45.0, 9.0, 30.0
    cy = P / 2                        # dashed centreline between pin 1 and L
    cx = SPAN / 2                     # pins centred along the 45 mm body; centre mark at mid-travel
    pads = [Pad("2", 0, -P, 2.0, 1.2), Pad("1", 0, 0, 2.0, 1.2, "rect"),
            Pad("", 0, P, 2.0, 1.2), Pad("", 0, 2 * P, 2.0, 1.2),          # L, E (LED, unused)
            Pad("3", SPAN, 0, 2.0, 1.2), Pad("", SPAN, 2 * P, 2.0, 1.2)]    # 3, B (LED, unused)
    body = box(cx - A / 2, cy - W / 2, cx + A / 2, cy + W / 2)
    mark = line(-1.6, -0.6, -1.6, 0.6, "F.SilkS", SILK_W)
    descr = ("Bourns PTL30 slide potentiometer with LED, 30 mm travel (PTL30-15O0-105A2, 15 mm lever). Bourns PTL "
             "datasheet PTL.pdf REV. 10/19 p.2 '30 mm Length of Travel', 'Mounting Hole Detail': column 2,1,L,E at "
             "2.5 (7.5 span), pin 3 and B at 40.0 in line with 1 and E, holes 1.1 +0.2/-0 (drilled 1.2) 6 plcs, no "
             "mounting tabs; body 45.0 x 9.0 (top view) with its centreline between pins 1 and L (hole detail), "
             "pins centred along the body and the 30.0 travel centred on the body centre mark (side view). Layout "
             "read as the component-side view: in the manufacturer STEP (lib file PTL30-15O0-105A2.STEP, internally "
             "PTL30-15A1-102B1, same 15 mm-lever mechanics) the 2-pin end lines up with the 2nd and 4th pins of "
             "the 4-pin column (3 with 1, B with E). LED pins L, E, B are unnumbered pads (LED unused, no net, "
             "ruling R13). Mid-travel = (20, 1.25), F.Fab tick; F.Fab line = 30 mm lever travel. "
             "https://www.bourns.com/docs/Product-Datasheets/PTL.pdf")
    return footprint("Potentiometer_Bourns_PTL30_Single_Slide_LED", descr,
                     "Bourns PTL30 slide potentiometer LED 30mm", pads, body, travel_fab(cx, cy, TRAVEL), mark,
                     LIB3D + "PTL30-15O0-105A2.STEP", model_offset=(cx, -cy, 0), model_rotate=(-90, 0, 0))


def ptv09a4():
    """Bourns PTV09A-4 (horizontal/rear mount, bushingless), datasheet PTV09.pdf p.1 + p.2."""
    pin = dict(lead=(1.5, 0.8))       # pin section 1.5 x 0.8 (p.2 / p.3 front and side views)
    pads = [Pad("1", -2.5, 7.0, 1.9, 1.1, "rect", **pin), Pad("2", 0, 7.0, 1.9, 1.1, **pin),
            Pad("3", 2.5, 7.0, 1.9, 1.1, **pin),
            Pad("", -4.4, 0, (2.7, 3.1), None, "oval", mech=True, oval_drill=(1.9, 2.3)),
            Pad("", 4.4, 0, (2.7, 3.1), None, "oval", mech=True, oval_drill=(1.9, 2.3))]
    body = unary_union([box(-5.0, -5.5, 5.0, 6.5), box(-5.7, -0.75, 5.7, 0.75)])   # + bracket tabs, 11.4 over
    fab = circle(0, 0, 3.0, "F.Fab", FAB_W) + line(-2.1, 2.1, 2.1, -2.1, "F.Fab", FAB_W)
    mark = line(-3.85, 7.8, -3.85, 6.2, "F.SilkS", SILK_W)
    descr = ("Bourns PTV09A-4 9 mm potentiometer, horizontal/rear mount, bushingless (PTV09A-4025F-B104, 25 mm "
             "F-type shaft, Task 5f; the layout is the same for every PTV09A-4 shaft length); "
             "origin = shaft centre. Bourns PTV09 datasheet PTV09.pdf p.1 'Recommended PCB layout "
             "(horizontal/rear mount)': pins 1,2,3 at 2.5 (5.0 span), holes 1.0 +0.2/-0 (drilled 1.1); bracket "
             "slots 1.8 x 2.2 +0.2/-0 (drilled 1.9 x 2.3), 10.6 over the slot outer edges (8.8 between centres), "
             "7.0 from the pin row; p.2 PTV09A-4 front view: body 10.0 wide, shaft centre on the bracket line, "
             "5.5 to the body top, bracket tabs 11.4 over; 6.5 to the bottom (PTV09A-5/-6 front views, same body); "
             "pins 1.5 wide (front view), 0.8 thick (PTV09A-3/-7 views). KiCad's stock "
             "PTV09A-1 footprint has pins 1 and 3 swapped relative to this layout; the datasheet is followed, as "
             "in the project's previous PTV09A4020FB103 footprint. Bracket slots are unnumbered (no net, R13). "
             "No KiCad stock model for -4; 3D model (Task 5f): sh101_made/PTV09A-4025F-B104.step = the Bourns "
             "PTV09A-4225F-B104 STEP (tip at 25.5) with 0.5 mm taken out of the round part of the shaft: L=25, F=12 "
             "(p.2 F-type table), in this footprint's frame.")
    return footprint("Potentiometer_Bourns_PTV09A-4_Single_RearMount", descr,
                     "Bourns PTV09A-4 potentiometer 9mm rear mount", pads, body, fab, mark,
                     model=MADE3D + "PTV09A-4025F-B104.step")


# ---------------------------------------------------------------- KC34 rotary
# E-Switch configured drawing G510460 rev C (KC34A30.001NPS) "RECOMMENDED P.C.B. LAYOUT" (Task 5e, R57): 12 terminals on
# 22.20 dia, commons on 7.70 dia, holes 1.50 dia (15 PL).  The catalog p.234 ring (22.0 / 8.0, 1.3 drill from the
# 1.07 x 0.51 pin) put the 1.1 x 0.51 blades 0.10 / 0.15 mm off the pad centres; the commons would not enter.
KC_RING, KC_COMMON = 22.20 / 2, 7.70 / 2
KC_DRILL = 1.50
KC_PAD = 2.30                     # 0.40 mm annular ring on the 1.50 hole (the drawing gives no land size)


def kc_terminal(k):
    """KC 3P4T terminal k (1..12) on the 22.20 circle: terminal 1 15 deg from the bottom, numbers
    increasing clockwise on screen (front / top view, pos.1 fully CCW)."""
    t = math.radians(15 + 30 * (k - 1))
    return -KC_RING * math.sin(t), KC_RING * math.cos(t)


KC_COMMONS = {"A": (-KC_COMMON * math.cos(math.radians(30)), KC_COMMON * math.sin(math.radians(30))),
              "B": (0.0, -KC_COMMON),
              "C": (KC_COMMON * math.cos(math.radians(30)), KC_COMMON * math.sin(math.radians(30)))}
# KC terminal -> pad number for symbol sh-101:SR1712F-0204-20F0A-N9-N-027 (S2, S3)
# Symbol pins MH1/MH2 (mechanical, unconnected) go to the unused pole-B terminals T6/T7, so every
# symbol pin has a pad (KiCad's DRC parity reports a symbol pin without a pad, even an unconnected one).
# Ruling R55 (Task 9c fix round 2): the pad map is MIRRORED within each pole, so the knob steps as on the SH-101
# (S3 16' and S2 TRIANGLE fully CCW, the original copper and panel): T1..T4 -> 5,4,3,2 and T9..T12 -> 9,8,7,6
# (catalog p.234 read as the component-side / front view; KC34 view side to be confirmed on a sample).
KC34_MAP = {"A": "1", 1: "5", 2: "4", 3: "3", 4: "2",
            "C": "10", 9: "9", 10: "8", 11: "7", 12: "6", 6: "MH1", 7: "MH2"}


def kc34():
    pads = []
    for k in list(range(1, 13)) + ["A", "B", "C"]:
        x, y = kc_terminal(k) if isinstance(k, int) else KC_COMMONS[k]
        num = KC34_MAP.get(k, "")
        pads.append(Pad(num, x, y, KC_PAD, KC_DRILL, "rect" if num == "1" else "circle"))
    body = Point(0, 0).buffer(13.0, 128)
    fab = circle(0, 0, 3.175, "F.Fab", FAB_W)
    descr = ("E-Switch KC34A30.001NPS rotary switch, 3 poles 4 positions, PC pins; origin = shaft centre. "
             "E-Switch configured drawing G510460 rev C 'RECOMMENDED P.C.B. LAYOUT' (Task 5e): 12 terminals on "
             "22.20 dia at 30 deg, terminal 1 at 15 deg from the vertical, numbers clockwise; commons A,B,C on "
             "7.70 dia (B above the shaft, A / C 30 deg below the horizontal); holes 1.50 dia, 15 PL (pads 2.30, "
             "0.40 ring); pins 1.1 x 0.51. KC catalog: poles A=1-4, B=5-8, C=9-12 (p.234 schematic), pos.1 "
             "fully CCW (p.233); body outline 26.00 dia (p.232; G510460: 26.20, outline not changed). "
             "Drawing read as the front (shaft side) view: CCW-to-CW rotation then runs 1->2->3->4 as the model table requires. Pad numbers follow symbol "
             "sh-101:SR1712F-0204-20F0A-N9-N-027, pad map mirrored per R55 (knob order as on the SH-101): A->1 "
             "COMMON_1, T1,T2,T3,T4->5,4,3,2 (NO_3,NO_2,NO_1,NC_1), C->10 COMMON_2, T9,T10,T11,T12->9,8,7,6 "
             "(NO_6,NO_5,NO_4,NC_2); pole B unused: T6->MH1, T7->MH2 (the symbol's unconnected mechanical pins; the "
             "KC has no mounting legs), B, T5, T8 unnumbered. KC34 view side to be confirmed on a sample. "
             "No KiCad stock model; 3D model (Task 5e): sh101_made/KC34A30.001NPS.step, built from G510460.")
    return footprint("SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap", descr,
                     "rotary switch E-Switch KC34 3P4T", pads, body, fab, model=MADE3D + "KC34A30.001NPS.step",
                     round_body=(0, 0, 13.0))


# ---------------------------------------------------------------- Grayhill 56 rotary (Task 5g)
# Grayhill Series 56 datasheet rev 2024/10 (grayhill.com/wp-content/uploads/media/56-datasheet.pdf), PC mount, 30 deg,
# two poles: 12 terminals on a .366 (9.30) circle of centres 30 deg apart, 15 deg off the horizontal; the 2-pole commons
# on a .190 (4.83) circle straight above / below the shaft (p.2).  View side: the p.2 "Rear View" has POS. 1 on the left,
# the p.2 circuit diagrams ("Circuit as Viewed from Shaft End") and the p.1 front view (bushing flats and shaft visible,
# POS. 1 at Angle A = 105 deg clockwise from the bushing-flat line) have it on the right, 15 deg below the horizontal:
# the circuit diagram is the shaft-end view = KiCad's top view of a top-side part.  There terminals run clockwise
# 1 -> 12 from POS. 1, pole 1 = C1 (below the shaft) + T1-T6, pole 2 = C2 (above) + T7-T12, positions advance clockwise,
# the stops (set to 4) end at position 1 = fully CCW.
GH_RING, GH_COMMON = 0.366 * 25.4 / 2, 0.190 * 25.4 / 2
GH_BODY = 0.500 * 25.4 / 2        # .500 dia body
GH_DRILL = 1.0                    # pins .016 SQ (max diag .72) / commons dia .025; < the .046 (1.07 min) terminal shoulder
GH_PAD = 1.6                      # 0.30 ring; adjacent pads 2.41 apart -> 0.81 gap (board clearance 0.4)


def gh_terminal(k):
    """Grayhill 56 terminal k (1..12) on the 9.30 circle, shaft-end (top) view, y down: T1 15 deg below +x, numbers
    increasing clockwise on screen."""
    t = math.radians(15 + 30 * (k - 1))
    return GH_RING * math.cos(t), GH_RING * math.sin(t)


GH_COMMONS = {"C1": (0.0, GH_COMMON), "C2": (0.0, -GH_COMMON)}
# terminal -> pad number for symbol sh-101:SR1712F-0204-20F0A-N9-N-027 (S2, S3), the same pin semantics as KC34_MAP
# (R55, knob order as on the SH-101: S3 16' / S2 TRIANGLE at position 1 = fully CCW): C1 -> 1 COMMON_1,
# T1..T4 (positions 1..4) -> 5,4,3,2; C2 -> 10 COMMON_2, T7..T10 -> 9,8,7,6.  The terminals beyond the stops: T6 / T12
# carry the symbol's unconnected MH1 / MH2 (DRC parity wants a pad for every symbol pin); T5 / T11 next to the used
# runs are unplated holes, so a track can reach each common between T4|T5 and T10|T11 (0.46 mm wide at 0.4 / 0.25 mm
# copper / hole clearance; between two plated pads 2.41 apart nothing fits).
GH56_MAP = {"C1": "1", 1: "5", 2: "4", 3: "3", 4: "2", "C2": "10", 7: "9", 8: "8", 9: "7", 10: "6", 6: "MH1", 12: "MH2"}
GH56_NPTH = (5, 11)
GH56_NAME = "SW_Rotary_Grayhill_56DP30_DP6T_SR1712F-pinmap"


def grayhill56():
    pads = []
    for k in ["C1"] + list(range(1, 13)) + ["C2"]:
        x, y = gh_terminal(k) if isinstance(k, int) else GH_COMMONS[k]
        if k in GH56_NPTH:
            pads.append(Pad("", x, y, GH_DRILL, GH_DRILL, npth=True))
            continue
        num = GH56_MAP[k]
        pads.append(Pad(num, x, y, GH_PAD, GH_DRILL, "rect" if num == "1" else "circle"))
    body = Point(0, 0).buffer(GH_BODY, 128)
    fy = math.sqrt((0.250 * 25.4 / 2) ** 2 - (0.203 * 25.4 / 2) ** 2)
    fab = (circle(0, 0, 0.125 * 25.4 / 2, "F.Fab", FAB_W)                                      # shaft
           + line(-0.203 * 25.4 / 2, -fy, -0.203 * 25.4 / 2, fy, "F.Fab", FAB_W)               # bushing flats
           + line(0.203 * 25.4 / 2, -fy, 0.203 * 25.4 / 2, fy, "F.Fab", FAB_W)
           + line(0, 0, 3.6 * math.cos(math.radians(15)), 3.6 * math.sin(math.radians(15)), "F.Fab", FAB_W))  # POS. 1
    descr = ("Grayhill 56DP30-01-2-AJN rotary switch (Series 56, PC mount, 30 deg, 2 poles x 6 positions, adjustable "
             "stops set to positions 1-4), 1/4-28 bushing, 1/8 in D shaft; origin = shaft centre. Grayhill Series 56 "
             "datasheet rev 2024/10 (grayhill.com/wp-content/uploads/media/56-datasheet.pdf) p.2: 12 terminals on "
             "9.30 dia at 30 deg, 15 deg off the horizontal; 2-pole commons on 4.83 dia above / below the shaft; body "
             "12.70 dia; terminals .016 SQ with a .046 shoulder, commons .025 dia; holes 1.0 (pads 1.6). View side: "
             "the p.2 'Rear View' puts POS. 1 on the left, the 'Circuit as Viewed from Shaft End' diagrams and the "
             "p.1 front view (Angle A 105 deg from the bushing flats) on the right; this footprint is the shaft-end "
             "(top) view: T1 15 deg below +x, numbers clockwise, C1 (pole 1, T1-T6) below, C2 (pole 2, T7-T12) "
             "above; positions advance clockwise, position 1 fully CCW. Pad numbers follow symbol "
             "sh-101:SR1712F-0204-20F0A-N9-N-027 (knob order as on the SH-101, R55): C1->1 COMMON_1, T1,T2,T3,T4->"
             "5,4,3,2 (NO_3,NO_2,NO_1,NC_1), C2->10 COMMON_2, T7,T8,T9,T10->9,8,7,6 (NO_6,NO_5,NO_4,NC_2); beyond "
             "the stops T6->MH1, T12->MH2 (the symbol's unconnected mechanical pins), T5 / T11 unplated holes (no "
             "net, a track channel to the commons). Fab: shaft, bushing flats, POS. 1 line. 3D model (Task 5g): "
             "sh101_made/56DP30-01-2-AJN.step = Grayhill's 56DP30-01-1-AJN STEP (same body and terminals) with the "
             "two 2-pole commons in place of the 1-pole centre common.")
    return footprint(GH56_NAME, descr, "rotary switch Grayhill 56 DP6T adjustable stop", pads, body, fab,
                     model=MADE3D + "56DP30-01-2-AJN.step", round_body=(0, 0, GH_BODY))


# ---------------------------------------------------------------- C&K L-series slides
IN = 25.4
L_COL, L_ROW = 0.225 * IN, 0.181 * IN      # 5.715 / 4.597 mm (catalog prints 5,72 / 4,60)


def l203_terminals():
    """C&K L203 terminal k -> (x, y), centre origin.  Terminal view (catalog page I-21):
    right column 4,3,2,1 top->bottom (pole 1), left column 8,7,6,5 (pole 2)."""
    out = {}
    for i, k in enumerate((4, 3, 2, 1)):
        out[k] = (L_COL / 2, (i - 1.5) * L_ROW)
    for i, k in enumerate((8, 7, 6, 5)):
        out[k] = (-L_COL / 2, (i - 1.5) * L_ROW)
    return out


L203_COMMON = ("C&K L-series catalog (LCSC copy C2817536, pdf p.544 = page I-21) 'MS PC thru-hole, 3 position "
               "models': terminals in 2 columns .225 (5.72) x 4 rows .181 (4.60), body .425 x .941 (10.80 x 23.90) "
               "centred on the terminals, holes .065 (1.65) dia as in the MS layout; pdf p.543 'Switch and lock "
               "function': L203 DP3T, each pole is a 4-terminal BRIDGING contact (positions join 1-2 / 2-3 / 3-4 "
               "and 5-6 / 6-7 / 7-8), no single common terminal. No KiCad stock 3D model; 3D model (Task 5f): "
               "sh101_made/L203031MS02Q.step (actuator 03 .375 high, page I-20), built from pages I-20 / I-21 / I-23.")


def l203(name, mapping, extra):
    t = l203_terminals()
    pads = [Pad(mapping[k], *t[k], 2.4, 0.065 * IN, "circle") for k in range(1, 9)]
    body = box(-0.425 * IN / 2, -0.941 * IN / 2, 0.425 * IN / 2, 0.941 * IN / 2)
    fab = rect(-1.4, -6.0, 1.4, 6.0, "F.Fab", FAB_W)          # actuator slot (travel area)
    descr = (f"C&K L203031MS02Q slide switch DP3T, actuator 03 (Task 5f; the pattern is the same for every L203 MS 02 "
             f"part, e.g. L203011MS02Q), PC thru-hole; origin = body centre. {L203_COMMON} {extra}")
    return footprint(name, descr, "slide switch C&K L203 DP3T", pads, body, fab,
                     model=MADE3D + "L203031MS02Q.step")


def l203_as_sp3t():
    m = {4: "1", 3: "3", 2: "2", 1: "", 8: "", 7: "2", 6: "3", 5: "4"}
    extra = ("Wired as an SP3T for symbol Switch:SW_SP3T (common 3, throws 1,2,4) using BOTH poles, because one "
             "bridging pole cannot be an SP3T: C&K 4->1 (T1), 3->3 (C), 2->2 (T2), 1->unused; 8->unused, "
             "7->2 (T2), 6->3 (C), 5->4 (T3). Top position joins 4-3 = T1-C, middle 3-2 and 7-6 = C-T2, bottom "
             "6-5 = C-T3. Duplicate pad numbers 2 and 3 must be joined by copper.")
    return l203("SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T", m, extra)


def l203_as_eg2301b():
    m = {8: "2", 7: "3", 6: "3", 5: "4", 4: "6", 3: "7", 2: "7", 1: "8"}
    extra = ("Pad numbers for symbol sh-101:SW_DP3T_CenterOpen_CK_L203 (ruling R16; the EG2301B pin numbers "
             "kept: pole A common 3, position 1 = 2, position 3 = 4; pole B common 7, 6, 8; the open middle "
             "position has no pin): left column = pole A, C&K 8->2, "
             "7->3, 6->3, 5->4; right column = pole B, C&K 4->6, 3->7, 2->7, 1->8. The two middle terminals of "
             "each pole are the common (top position 8-7 = 2-3, middle 7-6 = common only = open throw, bottom "
             "6-5 = 3-4). Duplicate pad numbers 3 and 7 must be joined by copper.")
    return l203("SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap", m, extra)


def l102():
    x = L_COL / 2
    d = 0.065 * IN
    pads = [Pad("1", x, L_ROW, 2.4, d, "rect"), Pad("2", x, 0, 2.4, d), Pad("3", x, -L_ROW, 2.4, d)]
    body = box(-0.425 * IN / 2, -0.752 * IN / 2, 0.425 * IN / 2, 0.752 * IN / 2)
    fab = rect(-1.4, -3.0, 1.4, 3.0, "F.Fab", FAB_W)
    descr = ("C&K L102021MS02Q slide switch SPDT, actuator 02 (.335 high; Task 5f, ruling P5; the pattern is the same "
             "for every L102 MS 02 part, e.g. L102011MS02Q), PC thru-hole; origin = body centre. C&K L-series catalog "
             "(LCSC copy C2817536, pdf p.544 = page I-21) 'MS PC thru-hole, 2 position models': terminals .225 "
             "(5.71) columns x .181 (4.60) rows, body .425 x .752 (10.79 x 19.10) centred on the 2-column "
             "pattern, holes .065 (1.65) dia; terminal view numbers 3,2,1 (right column, top->bottom) and 6,5,4; "
             "an SP model has the 1-2-3 column only (taken as the right column, terminal view read as top view - "
             "not stated in the catalog). pdf p.543: L102 SPDT, bridging contact 1-2 / 2-3, common = 2. Pad "
             "numbers = C&K numbers = symbol sh-101:OS102011MS2QN1 pins 1,2,3. No KiCad stock 3D model; 3D model "
             "(Task 5f): sh101_made/L102021MS02Q.step (actuator 02, page I-20), built from pages I-20 / I-21 / I-23.")
    return footprint("SW_Slide_CK_L102011MS02Q_SPDT", descr, "slide switch C&K L102 SPDT", pads, body, fab,
                     model=MADE3D + "L102021MS02Q.step")


# ---------------------------------------------------------------- C61 lying (Task 5f, ruling C2)
C61_D, C61_L = 6.3, 11.2          # Panasonic ECE-A1HN100U (SU bi-polar 10 uF 50 V): D 6.3 x L 11.2, leads 2.5 mm
C61_GAP = 2.0                     # lead hole centre line -> can end face (90 deg bend at least ~1.5 mm from the seal)
KICAD3D = "${KICAD10_3DMODEL_DIR}/"


def c_radial_lying():
    """Panasonic ECE-A1HN100U bent over: the can lies along +y (footprint frame) next to its 2.5 mm lead holes.
    Pads = KiCad Capacitor_THT:C_Radial_D6.3mm_H7.0mm_P2.50mm (pin 1 at the origin, 1.6 / 0.8)."""
    pads = [Pad("1", 0, 0, 1.6, 0.8), Pad("2", 2.5, 0, 1.6, 0.8)]
    cx = 1.25
    body = box(cx - C61_D / 2, C61_GAP, cx + C61_D / 2, C61_GAP + C61_L)
    fab = line(0, 0, 0, C61_GAP, "F.Fab", FAB_W) + line(2.5, 0, 2.5, C61_GAP, "F.Fab", FAB_W)
    descr = ("Bi-polar electrolytic capacitor D 6.3 x L 11.2 mm (Panasonic ECE-A1HN100U, SU bi-polar, datasheet "
             "ABA0000C1053) mounted LYING ON ITS SIDE (Task 5f, ruling C2: standing, its 11.2 mm hit the panel "
             "underside 10 mm above the board): the 2.5 mm leads are bent 90 deg about 2 mm from the can, the can "
             "lies towards +y, body 2.0..13.2 mm from the lead holes, top about 6.3 mm (6.8 max) above the board. "
             "Pads as KiCad Capacitor_THT:C_Radial_D6.3mm_H7.0mm_P2.50mm (same holes on the board). 3D model: "
             "KiCad C_Radial_D6.3mm_H11.0mm_P2.50mm laid down (rotate x -90, axis 3.15 mm above the board).")
    return footprint("C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying", descr, "C radial bi-polar lying horizontal D6.3mm",
                     pads, body, fab, model=KICAD3D + "Capacitor_THT.3dshapes/C_Radial_D6.3mm_H11.0mm_P2.50mm.step",
                     model_offset=(0, -C61_GAP, C61_D / 2), model_rotate=(-90, 0, 0))


FOOTPRINTS = {
    "Potentiometer_Bourns_PTA2043_Single_Slide_E33.5": pta2043,
    "Potentiometer_Bourns_PTL20_Single_Slide_LED": ptl20,
    "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5": pta3043,
    PTA_LUG_SMALL_NAME: lambda: pta3043(PTA_LUG_SMALL, PTA_LUG_SMALL_NAME),
    "Potentiometer_Bourns_PTL30_Single_Slide_LED": ptl30,
    "Potentiometer_Bourns_PTV09A-4_Single_RearMount": ptv09a4,
    "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap": kc34,
    GH56_NAME: grayhill56,
    "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T": l203_as_sp3t,
    "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap": l203_as_eg2301b,
    "SW_Slide_CK_L102011MS02Q_SPDT": l102,
    "C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying": c_radial_lying,
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in FOOTPRINTS.items():
        p = OUT / f"{name}.kicad_mod"
        p.write_text(fn())
        print(p)


if __name__ == "__main__":
    main()
