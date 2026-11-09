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
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
HOLES = [(6, 6), (114, 6), (6, 74), (114, 74)]
CONNECTORS = ("J_12V1", "J_POWER1", "J_RAW1", "J_OP1", "J_9V1")
REAR_BAND = 8.0  # every connector pad within this distance of the rear edge
SLOT_X = 54.0  # centre of the gap between the module half and the regulator half of the ground pour

# Seated height above the board in mm: maximum of the body drawing, or of the mated cable housing.
HEIGHTS = {
    "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical": 15.0,
    "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical": 15.0,
    "Converter_DCDC:Converter_DCDC_Murata_MEE1SxxxxSC_THT": 10.0,
    "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm": 12.5,
    "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm": 9.0,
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
            {"width": float(find(s, "width")[1]), "net": find(s, "net")[1], "layer": find(s, "layer")[1]}
            for s in find_all(root, "segment")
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


def test_part_heights_within_25mm(board):
    for ref, fp in board.footprints.items():
        assert fp["lib"] in HEIGHTS, f"{ref}: no seated height known for {fp['lib']}"
        assert HEIGHTS[fp["lib"]] <= 25.0, ref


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
    wide = {"VIN", "VINF", "P12", "+12S", "+24", "-12RAW"}
    power = wide | {"LC_P", "LC_M", "REG_P", "REG_M", "RAW+", "RAW-", "+9V", "V9IN"}
    names = {}
    for seg in board.segments:
        names.setdefault(board.net_of(seg), []).append(seg["width"])
    for net in wide:
        assert min(names[net]) >= 0.8 - 1e-6, net
    for net in power - wide:
        assert min(names[net]) >= 0.5 - 1e-6, net


def _gnd_zones(board):
    zones = []
    for zone in board.zones:
        name = find(zone, "net_name") or find(zone, "net")
        if name[-1] != "GND":
            continue
        layers = find(zone, "layers") or find(zone, "layer")
        if "B.Cu" not in layers:
            continue
        poly = find(find(zone, "polygon"), "pts")
        zones.append([(float(p[1]), float(p[2])) for p in find_all(poly, "xy")])
    return zones


def test_ground_pour_has_a_single_neck_between_the_halves(board):
    zones = _gnd_zones(board)
    assert len(zones) == 1, "exactly one GND pour on B.Cu"
    pts = zones[0]
    slot = SLOT_X + board.x0
    crossings = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if (x0 - slot) * (x1 - slot) < 0:
            crossings.append(y0 + (y1 - y0) * (slot - x0) / (x1 - x0))
    assert len(crossings) == 2, crossings
    width = abs(crossings[1] - crossings[0])
    assert 2.0 <= width <= 6.0, width


def test_layout_separates_modules_and_lc_from_regulators(board):
    # Modules, chokes and their caps on the module half, regulators on the regulator half.
    for ref in ("M1", "M2", "L_P1", "L_M1", "C_LCP1", "C_LCM1", "C_IN1", "C_12S1"):
        for pads in board.footprints[ref]["pads"].values():
            assert board.rel(pads[0]["at"])[0] < SLOT_X, ref
    for ref in ("U_RAWP1", "U_9", "U_RAWM1", "D_TVSP1", "D_TVSM1", "D_TVS9", "D_SP1", "D_SM1", "D_S9"):
        for pads in board.footprints[ref]["pads"].values():
            assert board.rel(pads[0]["at"])[0] > SLOT_X, ref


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
