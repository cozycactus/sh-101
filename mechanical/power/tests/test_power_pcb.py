"""Power board sh101-power: outline, holes, heights, connectors at the cable-pass edge, layout, DRC.

Rear edge (KiCad top, ymin) sits against the back wall. mechanical/case/out/geometry.json power_zone puts
the board against the back wall with the cable pass (`cable_pass`, 15 mm) over its rear-top corner, so
every connector is on the rear edge. The DC jack is beside the zone; the geometry says "to the right
looking at the back wall from outside", which is KiCad's left in this view (assumption of that file).
"""
import json
import pathlib
import subprocess
import sys

import pytest
from pytest import approx

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "mechanical/power/tools"))
import netlist  # noqa: E402

PCB = ROOT / "sh101-power/sh101-power.kicad_pcb"
SCH = ROOT / "sh101-power/sh101-power.kicad_sch"
PARTS = json.loads((ROOT / "mechanical/power/parts.json").read_text())
VALUES = json.loads((ROOT / "mechanical/power/values.json").read_text())
PRO = json.loads((ROOT / "sh101-power/sh101-power.kicad_pro").read_text())
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
HOLES = [(6, 6), (114, 6), (6, 74), (114, 74)]
CONNECTORS = ("J_12V1", "J_POWER1", "J_RAW1", "J_OP1", "J_9V1")
REAR_BAND = 8.0  # every connector pad within this distance of the rear edge
SLOT_X = 54.0  # centre of the gap between the module half and the regulator half of the ground pour
SLOT = (52.5, 55.5)
NECK = (10.0, 14.0)
TI_MIN_CAP = 2.2e-6  # SBVS125D 9.1.2.1: minimum at IN and OUT
TI_MAX_DISTANCE = 10.0  # SBVS125D 9.3: capacitor no more than 10 mm from the regulator

# Seated height above the board in mm: maximum of the body drawing, or of the mated cable housing.
HEIGHTS = {
    "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical": 15.0,
    "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical": 15.0,
    "Converter_DCDC:Converter_DCDC_Murata_MEE1SxxxxSC_THT": 10.0,
    "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm": 12.5,
    "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm": 9.0,
    "Capacitor_SMD:C_1210_3225Metric_Pad1.33x2.70mm_HandSolder": 2.8,
    "Capacitor_SMD:C_0603_1608Metric_Pad1.08x0.95mm_HandSolder": 0.9,
    "Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder": 1.4,
    "Fuse:Fuse_Littelfuse_372_D8.50mm": 8.0,
    "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal": 3.0,
    "Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal": 3.5,
    "Diode_SMD:D_SMA": 2.7,
    "Package_TO_SOT_THT:TO-220-3_Vertical": 20.0,
    "Package_SO:HVSSOP-8-1EP_3x3mm_P0.65mm_EP1.57x1.89mm": 1.1,
    "Inductor_THT:L_Radial_D9.5mm_P5.00mm_Fastron_07HVP": 13.0,
    "sh-101:Fuse_Bourns_MF-R_P5.10mm": 13.7,
    "sh-101:TRIM_3362P-1-102": 7.0,
    "MountingHole:MountingHole_3.2mm_M3": 0.0,
}


def parse_sexpr(text):
    """Nested lists of tokens, quoted strings kept as str without quotes."""
    stack, cur = [], []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "(":
            stack.append(cur)
            new = []
            cur.append(new)
            cur = new
            i += 1
        elif c == ")":
            cur = stack.pop()
            i += 1
        elif c.isspace():
            i += 1
        elif c == '"':
            j = i + 1
            while text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            cur.append(text[i + 1:j])
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in '()" \t\r\n':
                j += 1
            cur.append(text[i:j])
            i = j
    return cur[0]


def find(node, tag):
    return next((x for x in node if isinstance(x, list) and x and x[0] == tag), None)


def find_all(node, tag):
    return [x for x in node if isinstance(x, list) and x and x[0] == tag]


class Board:
    def __init__(self):
        root = parse_sexpr(PCB.read_text())
        self.root = root
        xs, ys = [], []
        for item in find_all(root, "gr_rect") + find_all(root, "gr_line"):
            if find(item, "layer")[1] == "Edge.Cuts":
                for pt in (find(item, "start"), find(item, "end")):
                    xs.append(float(pt[1]))
                    ys.append(float(pt[2]))
        self.x0, self.x1, self.y0, self.y1 = min(xs), max(xs), min(ys), max(ys)
        self.footprints = {}
        for fp in find_all(root, "footprint"):
            ref = next(p[2] for p in find_all(fp, "property") if p[1] == "Reference")
            at = find(fp, "at")
            ang = float(at[3]) if len(at) > 3 else 0.0
            pads = {}
            for pad in find_all(fp, "pad"):
                pat = find(pad, "at")
                net = find(pad, "net")
                drill = find(pad, "drill")
                pads.setdefault(pad[1], []).append({
                    "at": self._rotate(float(pat[1]), float(pat[2]), ang, float(at[1]), float(at[2])),
                    "net": net[-1].lstrip("/") if net else "",
                    "drill": float(drill[1]) if drill and len(drill) > 1 and drill[1] != "oval" else 0.0,
                    "kind": pad[2],
                })
            self.footprints[ref] = {"lib": fp[1], "at": (float(at[1]), float(at[2])), "pads": pads}
        self.segments = [
            {"width": float(find(s, "width")[1]), "net": find(s, "net")[1], "layer": find(s, "layer")[1],
             "a": (float(find(s, "start")[1]), float(find(s, "start")[2])),
             "b": (float(find(s, "end")[1]), float(find(s, "end")[2]))}
            for s in find_all(root, "segment")
        ]
        self.vias = [
            {"net": find(v, "net")[1], "at": (float(find(v, "at")[1]), float(find(v, "at")[2]))}
            for v in find_all(root, "via")
        ]
        self.texts = [
            {"text": t[1], "layer": find(t, "layer")[1],
             "at": (float(find(t, "at")[1]), float(find(t, "at")[2]))}
            for t in find_all(root, "gr_text")
        ]
        self.zones = find_all(root, "zone")

    @staticmethod
    def _rotate(x, y, ang, ox, oy):
        import math
        a = math.radians(-ang)
        return (ox + x * math.cos(a) - y * math.sin(a), oy + x * math.sin(a) + y * math.cos(a))

    def rel(self, point):
        return point[0] - self.x0, point[1] - self.y0

    def pad(self, ref, number):
        return self.footprints[ref]["pads"][number][0]

    def net_of(self, seg):
        return str(seg["net"]).lstrip("/")


@pytest.fixture(scope="module")
def board():
    if not PCB.exists():
        pytest.fail(f"{PCB} does not exist")
    return Board()


def test_outline(board):
    assert board.x1 - board.x0 == approx(120.0, abs=0.01)
    assert board.y1 - board.y0 == approx(80.0, abs=0.01)


def test_mounting_holes(board):
    found = []
    for ref, fp in board.footprints.items():
        if "MountingHole" in fp["lib"]:
            pad = next(iter(fp["pads"].values()))[0]
            assert pad["drill"] == approx(3.2, abs=0.05), ref
            found.append(board.rel(fp["at"]))
    assert len(found) == 4
    for hole in HOLES:
        assert any(approx(hole, abs=0.01) == p for p in found), hole


def test_ref_designators_end_in_digit(board):
    for ref in board.footprints:
        assert ref[-1].isdigit(), ref


def part_height(lib, mpn):
    """Seated height: the selected MPN's drawing where parts.json has it, else the footprint table."""
    if mpn in PARTS and PARTS[mpn].get("height_mm") is not None:
        return PARTS[mpn]["height_mm"]
    return HEIGHTS.get(lib)


@pytest.fixture(scope="module")
def comps():
    return netlist.components(SCH)


def test_part_heights_within_25mm(board, comps):
    for ref, fp in board.footprints.items():
        height = part_height(fp["lib"], comps.get(ref, {}).get("MPN", ""))
        assert height is not None, f"{ref}: no seated height known for {fp['lib']}"
        assert height <= 25.0, ref


def test_height_comes_from_the_mpn_and_catches_a_tall_part():
    for mpn in ("C3225X7R1H106K250AC", "RLB0914-101KL", "MF-R050", "MF-R010", "MF-R005-2", "MEE1S1212SC"):
        assert PARTS[mpn]["height_mm"] > 0, mpn
    # the MPN wins over the table entry for its footprint
    assert part_height("Inductor_THT:L_Radial_D9.5mm_P5.00mm_Fastron_07HVP", "RLB0914-101KL") == PARTS["RLB0914-101KL"]["height_mm"]
    PARTS["FAKE"] = {"height_mm": 30.0}
    try:
        assert part_height("Capacitor_THT:CP_Radial_D8.0mm_P3.50mm", "FAKE") > 25.0
    finally:
        del PARTS["FAKE"]


def test_connectors_on_cable_pass_edge(board):
    for ref in CONNECTORS:
        for number, pads in board.footprints[ref]["pads"].items():
            for pad in pads:
                assert board.rel(pad["at"])[1] <= REAR_BAND, f"{ref}.{number}"


def test_adapter_connector_on_the_jack_side(board):
    # DC jack sits past the zone on the KiCad-left side (geometry.json dc_jack, jack_position note).
    assert board.rel(board.footprints["J_12V1"]["at"])[0] < 30.0


def test_all_schematic_parts_have_footprint_and_mpn_where_chosen():
    comps = netlist.components(SCH)
    for ref, comp in comps.items():
        assert comp["footprint"], ref
    for ref in ("L_P1", "L_M1", "RV_RAW1"):
        mpn = comps[ref]["MPN"]
        assert mpn in PARTS, ref
        assert PARTS[mpn]["source"]
    assert comps["L_P1"]["MPN"] == comps["L_M1"]["MPN"]
    assert PARTS[comps["L_P1"]["MPN"]]["dcr_ohm_max"] <= 0.5
    assert comps["RV_RAW1"]["MPN"] == "3362P-1-201LF"


def test_track_widths(board):
    assert board.segments, "no tracks"
    for seg in board.segments:
        assert seg["width"] >= 0.3 - 1e-6
    wide = {"VIN", "VINF", "P12", "+12S", "+24", "-12RAW", "M1_VIN", "M2_VIN"}
    power = wide | {"LC_P", "LC_M", "REG_P", "REG_M", "RAW+", "RAW-", "+9V", "V9IN"}
    names = {}
    for seg in board.segments:
        names.setdefault(board.net_of(seg), []).append(seg["width"])
    for net in wide:
        assert min(names[net]) >= 0.8 - 1e-6, net
    for net in power - wide:
        assert min(names[net]) >= 0.5 - 1e-6, net


def _gnd_zones(board):
    """Outline points and filled copper polygons of the GND zones on B.Cu."""
    zones = []
    for zone in board.zones:
        name = find(zone, "net_name") or find(zone, "net")
        if name[-1] != "GND":
            continue
        layers = find(zone, "layers") or find(zone, "layer")
        if "B.Cu" not in layers:
            continue
        poly = find(find(zone, "polygon"), "pts")
        outline = [(float(p[1]), float(p[2])) for p in find_all(poly, "xy")]
        filled = []
        for item in find_all(zone, "filled_polygon"):
            if find(item, "layer")[1] == "B.Cu":
                filled.append([(float(p[1]), float(p[2])) for p in find_all(find(item, "pts"), "xy")])
        zones.append((outline, filled))
    return zones


def _column_intervals(polygons, x):
    """Merged y intervals of filled polygons along the vertical line x (even-odd crossings)."""
    intervals = []
    for pts in polygons:
        crossings = []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
            if (x0 - x) * (x1 - x) < 0:
                crossings.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
        crossings.sort()
        intervals.extend(zip(crossings[0::2], crossings[1::2]))
    intervals.sort()
    merged = []
    for lo, hi in intervals:
        if merged and lo <= merged[-1][1] + 1e-6:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def ground_links(filled, segments, vias, x0, y0):
    """Every piece of GND copper joining the two halves across the slot, as y intervals from the rear edge.

    Filled pour along the slot centre, GND tracks of any layer that cross it, GND vias inside the slot.
    """
    centre = x0 + sum(SLOT) / 2
    links = [(lo - y0, hi - y0) for lo, hi in _column_intervals(filled, centre)]
    for seg in segments:
        if str(seg["net"]).lstrip("/") != "GND":
            continue
        (ax, ay), (bx, by) = seg["a"], seg["b"]
        if (ax - centre) * (bx - centre) <= 0 and ax != bx:
            y = ay + (by - ay) * (centre - ax) / (bx - ax) - y0
            links.append((y, y))
    for via in vias:
        if str(via["net"]).lstrip("/") == "GND" and x0 + SLOT[0] <= via["at"][0] <= x0 + SLOT[1]:
            links.append((via["at"][1] - y0, via["at"][1] - y0))
    return sorted(links)


def test_ground_pour_outline_has_a_single_neck(board):
    zones = _gnd_zones(board)
    assert len(zones) == 1, "exactly one GND pour on B.Cu"
    pts = zones[0][0]
    slot = SLOT_X + board.x0
    crossings = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if (x0 - slot) * (x1 - slot) < 0:
            crossings.append(y0 + (y1 - y0) * (slot - x0) / (x1 - x0))
    assert len(crossings) == 2, crossings
    width = abs(crossings[1] - crossings[0])
    assert 2.0 <= width <= 6.0, width


def test_filled_ground_links_the_halves_once(board):
    filled = _gnd_zones(board)[0][1]
    assert filled, "zone not filled"
    links = ground_links(filled, board.segments, board.vias, board.x0, board.y0)
    assert len(links) == 1, links
    lo, hi = links[0]
    assert NECK[0] - 0.5 <= lo < hi <= NECK[1] + 0.5, links


def test_ground_link_check_catches_a_second_bridge_and_a_cut_neck(board):
    filled = _gnd_zones(board)[0][1]
    extra = {"net": "GND", "a": (board.x0 + 50.0, board.y0 + 40.0), "b": (board.x0 + 58.0, board.y0 + 40.0),
             "width": 0.4, "layer": "F.Cu"}
    links = ground_links(filled, board.segments + [extra], board.vias, board.x0, board.y0)
    assert len(links) == 2, links
    via = {"net": "GND", "at": (board.x0 + 54.0, board.y0 + 60.0)}
    links = ground_links(filled, board.segments, board.vias + [via], board.x0, board.y0)
    assert len(links) == 2, links
    assert ground_links([], board.segments, board.vias, board.x0, board.y0) == [], "cut neck must leave no link"


def test_layout_separates_modules_and_lc_from_regulators(board):
    # Modules, chokes and their caps on the module half, regulators on the regulator half.
    for ref in ("M1", "M2", "L_P1", "L_M1", "C_LCP1", "C_IN1", "C_12S1"):
        for pads in board.footprints[ref]["pads"].values():
            assert board.rel(pads[0]["at"])[0] < SLOT_X, ref
    for ref in ("U_RAWP1", "U_9", "U_RAWM1", "C_LCM1", "C_TPSO1", "D_TVSP1", "D_TVSM1", "D_TVS9", "D_SP1", "D_SM1", "D_S9"):
        for pads in board.footprints[ref]["pads"].values():
            assert board.rel(pads[0]["at"])[0] > SLOT_X, ref


def _distance(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def test_tps_input_and_output_caps_are_local(board):
    pad_gnd = board.pad("U_RAWM1", "9")["at"]
    for ref, cap_gnd, cap_hot, pin in (("C_LCM1", "1", "2", "8"), ("C_TPSO1", "1", "2", "1")):
        assert _distance(board.pad(ref, cap_hot)["at"], board.pad("U_RAWM1", pin)["at"]) <= TI_MAX_DISTANCE, ref
        assert _distance(board.pad(ref, cap_gnd)["at"], pad_gnd) <= TI_MAX_DISTANCE, ref
        for pads in board.footprints[ref]["pads"].values():
            assert board.rel(pads[0]["at"])[0] > SLOT[1], f"{ref} must be on the regulator half"


def test_tps_capacitors_keep_enough_capacitance_under_bias():
    part = PARTS["C3225X7R1H106K250AC"]
    assert part["dielectric"] == "X7R"
    assert part["v_rated"] >= 50
    for key, volts in (("C_TPSO_EFF_MIN", 10.0), ("C_LC_M_EFF_MIN", 15.0)):
        assert VALUES[key] >= TI_MIN_CAP, key
        # the stored value follows the part's DC-bias table and its tolerances
        pts = sorted((float(k), v) for k, v in part["dc_bias_uf_typ"].items())
        typ = next(ca + (cb - ca) * (volts - a) / (b - a) for (a, ca), (b, cb) in zip(pts, pts[1:]) if a <= volts <= b)
        assert VALUES[key] == approx(typ * 1e-6 * (1 - part["tolerance_pct"] / 100) * (1 - part["tempco_pct"] / 100), rel=0.02), key


def test_ten_uf_caps_use_the_chosen_part(comps):
    for ref in ("C_12S1", "C_LCP1", "C_LCM1", "C_TPSO1", "C_9"):
        assert comps[ref]["MPN"] == "C3225X7R1H106K250AC", ref
        assert comps[ref]["footprint"] == PARTS["C3225X7R1H106K250AC"]["footprint"], ref


def _point_segment_distance(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy or 1e-12
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return _distance(p, (ax + t * dx, ay + t * dy))


def test_nr_node_is_short_on_top_copper_without_vias(board):
    nr = [s for s in board.segments if str(s["net"]).lstrip("/") == "NR_M"]
    assert nr, "no NR_M track"
    assert all(s["layer"] == "F.Cu" for s in nr), [s["layer"] for s in nr]
    length = sum(_distance(s["a"], s["b"]) for s in nr)
    assert length <= 3.0, length
    assert not [v for v in board.vias if str(v["net"]).lstrip("/") == "NR_M"], "via on NR_M"
    assert board.pad("U_RAWM1", "6")["net"] == "NR_M" and board.pad("C_NR1", "1")["net"] == "NR_M"
    assert _distance(board.pad("C_NR1", "1")["at"], board.pad("U_RAWM1", "6")["at"]) <= 3.0


def test_nr_capacitor_ground_is_local_to_the_regulator_half(board):
    assert board.pad("C_NR1", "2")["net"] == "GND"
    x, y = board.rel(board.pad("C_NR1", "2")["at"])
    assert x > SLOT[1]
    near = [v for v in board.vias if str(v["net"]) == "GND" and _distance(v["at"], board.pad("C_NR1", "2")["at"]) <= 2.0]
    assert near, "no ground via next to C_NR1"
    assert all(board.rel(v["at"])[0] > SLOT[1] for v in near)
    assert _distance(board.pad("C_NR1", "2")["at"], board.pad("U_RAWM1", "9")["at"]) <= 6.0


def test_lc_p_keeps_clear_of_the_nr_node(board):
    pad = board.pad("C_NR1", "1")
    assert pad["net"] == "NR_M"
    edge = 0.8  # pad radius of C_Disc_D5.0mm P5
    gap = min(_point_segment_distance(pad["at"], s["a"], s["b"]) - s["width"] / 2 - edge
              for s in board.segments if str(s["net"]).lstrip("/") == "LC_P")
    assert gap >= 0.5, gap


def test_silk_text_meets_the_jlc_minimum(board):
    rules = PRO["board"]["design_settings"]["rules"]
    assert rules["min_text_height"] >= 1.0 and rules["min_text_thickness"] >= 0.15
    for fp in find_all(board.root, "footprint"):
        for prop in find_all(fp, "property"):
            if prop[1] != "Reference" or find(prop, "layer")[1] != "F.SilkS":
                continue
            effects = find(prop, "effects")
            if effects is None or find(prop, "hide") or find(effects, "hide"):
                continue
            font = find(effects, "font")
            assert float(find(font, "size")[1]) >= 1.0, prop[2]
            assert float(find(font, "thickness")[1]) >= 0.15, prop[2]


def test_connector_pins_are_labelled_on_silk(board):
    want = {
        "J_12V1": {"1": "VIN", "2": "GND"},
        "J_POWER1": {"1": "P12", "2": "12S"},
        "J_RAW1": {"1": "RAW+", "2": "RAW-", "3": "GND"},
        "J_OP1": {"1": "RAW+", "2": "RAW-"},
        "J_9V1": {"1": "+9V", "2": "NC"},
    }
    silk = [t for t in board.texts if t["layer"] == "F.SilkS"]
    for ref, pins in want.items():
        for number, name in pins.items():
            px = board.rel(board.pad(ref, number)["at"])[0]
            assert any(t["text"] == name and abs(board.rel(t["at"])[0] - px) < 0.2 for t in silk), f"{ref}.{number} {name}"


def test_raw_ground_pin_lands_on_the_regulator_half(board):
    assert board.pad("J_RAW1", "3")["net"] == "GND"
    assert board.rel(board.pad("J_RAW1", "3")["at"])[0] > SLOT_X


def test_module_input_loops_are_local(board):
    """C_12S1 sits close to the input pins of both modules."""
    cap = [board.rel(p[0]["at"]) for p in board.footprints["C_12S1"]["pads"].values()]
    cap_x, cap_y = sum(p[0] for p in cap) / 2, sum(p[1] for p in cap) / 2
    for ref in ("M1", "M2"):
        for number in ("1", "2"):
            x, y = board.rel(board.pad(ref, number)["at"])
            assert ((x - cap_x) ** 2 + (y - cap_y) ** 2) ** 0.5 < 16.0, f"{ref}.{number}"


@pytest.mark.parametrize("module,fuse", [("M1", "F_M1"), ("M2", "F_M2")])
def test_module_input_fuse_nets(board, module, fuse):
    fp = board.footprints[fuse]
    assert fp["lib"] == "Fuse:Fuse_Littelfuse_372_D8.50mm"
    assert board.pad(fuse, "1")["net"] == "+12S"
    named = f"{module}_VIN"
    assert board.pad(fuse, "2")["net"] == named
    assert board.pad(module, "2")["net"] == named
    # the net is the fuse and the module pin alone; the module half keeps it clear of the regulators
    assert {(r, n) for r, f in board.footprints.items() for n, pads in f["pads"].items() if pads[0]["net"] == named} == {(fuse, "2"), (module, "2")}
    assert board.rel(fp["pads"]["1"][0]["at"])[0] < SLOT_X


def test_m1_negative_output_stays_ahead_of_the_fuse(board):
    assert board.pad("M1", "3")["net"] == "+12S"
    assert board.pad("M2", "3")["net"] == "-12RAW"


def test_c_9in_at_u9_pin3(board):
    assert board.footprints["C_9IN1"]["lib"] == "Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder"
    assert board.pad("C_9IN1", "1")["net"] == "V9IN" and board.pad("U_9", "3")["net"] == "V9IN"
    assert board.pad("C_9IN1", "2")["net"] == "GND"
    assert _distance(board.pad("C_9IN1", "1")["at"], board.pad("U_9", "3")["at"]) <= 5.0
    assert board.rel(board.pad("C_9IN1", "2")["at"])[0] > SLOT[1], "ground on the regulator half"
    near = [v for v in board.vias if str(v["net"]) == "GND" and _distance(v["at"], board.pad("C_9IN1", "2")["at"]) <= 2.0]
    assert near, "no ground via next to C_9IN1"


def _drc():
    out = pathlib.Path("/tmp") / f"sh101-power-drc-{PCB.stat().st_mtime_ns}.json"
    subprocess.run(
        [KICAD_CLI, "pcb", "drc", "--schematic-parity", "--severity-all", "--format", "json", "-o", str(out), str(PCB)],
        check=True, capture_output=True, text=True,
    )
    return json.loads(out.read_text())


def test_drc_clean():
    report = _drc()
    assert report["violations"] == [], json.dumps(report["violations"], indent=1)[:2000]
    assert report["unconnected_items"] == [], json.dumps(report["unconnected_items"], indent=1)[:2000]
    assert report["schematic_parity"] == [], json.dumps(report["schematic_parity"], indent=1)[:2000]
