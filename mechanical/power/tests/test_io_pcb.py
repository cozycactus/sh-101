"""1U jack and portamento board sh101-io-1u: outline and panel registration, control positions, bodies in the
window between the case bars, assembly depth, the driven guard ring round the 1 Mohm node, ground, DRC.

Board frame: mm from the outline's top-left corner, KiCad x right and y down, seen from the panel (F side).
panel = board + panel_offset, panel coordinates from the panel's top-left corner.
"""
import json
import math
import pathlib
import subprocess
import sys

import pytest
from pytest import approx

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "mechanical/power/tools"))
import netlist  # noqa: E402

PROJECT = ROOT / "sh101-io-1u"
PCB = PROJECT / "sh101-io-1u.kicad_pcb"
SCH = PROJECT / "sh101-io-1u.kicad_sch"
PANEL_MAP = PROJECT / "panel_map.json"
PARTS = json.loads((ROOT / "mechanical/power/parts.json").read_text())
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
PY = sys.executable

PANEL_W, PANEL_H = 279.06, 39.65
ROW_Y = 18.85
WINDOW = (7.6, 30.05)  # panel y, between the case bars
M3 = [(x, y) for x in (10.06, 139.53, 269.00) for y in (3.0, 36.65)]
BOARD_DEPTH = 13.5  # panel rear plane to board F side (jack seat: 13.0 body + 0.5 shoulder under the pins)
BOARD_T = 1.6
DEPTH_LIMIT = 35.0  # panel rear plane to the end of the wire exit (case depth_1u, controller ruling Task 5 fix 1)
BAR_DEPTH = 8.0
GAP_UNDER_BAR = BOARD_DEPTH - BAR_DEPTH
GUARD_NET = "CV_FOLLOW"
NODE = "PORT_C"
NODE_PADS = [("U1", "3"), ("RV_PORT1", "1"), ("C10", "1"), ("Q_TR1", "1")]
# Nets a node pad may share the ring with: the node, the guard, and the low-impedance input and gate of the JFET.
ALLOWED_INSIDE = {NODE, GUARD_NET, "CV_PORT", "PORT_GATE"}
BUS_CONNECTORS = ("J_J14", "J_J10", "J_J4", "J_J6", "J_J13", "J_OP1")

CONTROLS = {
    "S_POWER1": 20.0,
    "RV_VOL1": 46.0,
    "J_OUT1": 68.0,
    "RV_PORT1": 98.0,
    "S_PORT1": 122.0,
    "J_VCFIN1": 140.0,
    "J_CVIN1": 152.0,
    "J_GATEIN1": 174.0,
    "J_CLKIN1": 196.0,
    "J_HOLD1": 218.0,
    "J_CVOUT1": 240.0,
    "J_GATEOUT1": 262.0,
}
JACKS = [r for r in CONTROLS if r.startswith("J_")]

# Height above the board's F side in mm. Pots and switches: parts.json / panels/parts.json. Headers: Mini-PV
# housing on a straight 2.54 header, on the B side.
HEIGHTS = {
    "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal": 3.0,
    "sh-101:D_DO-35_SOD27_P10.16mm_Horizontal": 2.5,
    "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm": 9.0,
    "Capacitor_THT:CP_Radial_D6.3mm_P2.50mm": 12.0,
    "Package_TO_SOT_THT:TO-92_Inline": 5.3,
    "sh-101:TO-92_Inline_Wide": 5.3,
    "Package_DIP:DIP-14_W7.62mm": 5.1,
    "sh-101:DIP-14_W7.62mm_Guard": 5.1,
    "sh-101:SOT-23_Guard": 1.3,
    "Package_TO_SOT_SMD:SOT-23": 1.3,
    "sh-101:C_Rect_L7.2mm_W4.5mm_P5.00mm_Guard": 9.5,
}


def parse_sexpr(text):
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


def rotate(x, y, ang, ox=0.0, oy=0.0):
    a = math.radians(-ang)
    return (ox + x * math.cos(a) - y * math.sin(a), oy + x * math.sin(a) + y * math.cos(a))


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
            ox, oy = float(at[1]), float(at[2])
            ang = float(at[3]) if len(at) > 3 else 0.0
            pads = {}
            for pad in find_all(fp, "pad"):
                pat = find(pad, "at")
                net = find(pad, "net")
                pads.setdefault(pad[1], []).append({
                    "at": rotate(float(pat[1]), float(pat[2]), ang, ox, oy),
                    "net": net[-1].lstrip("/") if net else "",
                    "kind": pad[2],
                    "size": tuple(float(v) for v in find(pad, "size")[1:3]),
                })
            court = []
            silk = []
            for item in fp:
                if isinstance(item, list) and item and item[0] in ("fp_line", "fp_rect", "fp_poly", "fp_circle", "fp_arc"):
                    layer = find(item, "layer")[1]
                    if layer.endswith("CrtYd"):
                        court.extend(self._item_points(item, ang, ox, oy))
                    if layer.endswith("SilkS"):
                        silk.append(self._item_points(item, ang, ox, oy))
            props = {p[1]: p for p in find_all(fp, "property")}
            self.footprints[ref] = {
                "lib": fp[1],
                "at": (ox, oy),
                "angle": ang,
                "layer": find(fp, "layer")[1],
                "pads": pads,
                "court": court,
                "silk": silk,
                "ref_at": None,
            }
            refprop = props.get("Reference")
            if refprop is not None:
                rat = find(refprop, "at")
                refrot = rotate(float(rat[1]), float(rat[2]), ang, ox, oy)
                self.footprints[ref]["ref_at"] = (refrot, find(refprop, "layer")[1])
        self.segments = [
            {"width": float(find(s, "width")[1]), "net": find(s, "net")[-1].lstrip("/"), "layer": find(s, "layer")[1],
             "a": (float(find(s, "start")[1]), float(find(s, "start")[2])),
             "b": (float(find(s, "end")[1]), float(find(s, "end")[2]))}
            for s in find_all(root, "segment")
        ]
        self.vias = [
            {"net": find(v, "net")[-1].lstrip("/"), "at": (float(find(v, "at")[1]), float(find(v, "at")[2]))}
            for v in find_all(root, "via")
        ]
        self.texts = [
            {"text": t[1], "layer": find(t, "layer")[1],
             "at": (float(find(t, "at")[1]), float(find(t, "at")[2]))}
            for t in find_all(root, "gr_text")
        ]
        self.zones = find_all(root, "zone")

    @staticmethod
    def _item_points(item, ang, ox, oy):
        pts = []
        tag = item[0]
        if tag in ("fp_line", "fp_rect", "fp_arc"):
            start, end = find(item, "start"), find(item, "end")
            if tag == "fp_rect":
                x0, y0, x1, y1 = float(start[1]), float(start[2]), float(end[1]), float(end[2])
                pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            else:
                pts = [(float(start[1]), float(start[2])), (float(end[1]), float(end[2]))]
                mid = find(item, "mid")
                if mid:
                    pts.append((float(mid[1]), float(mid[2])))
        elif tag == "fp_poly":
            pts = [(float(p[1]), float(p[2])) for p in find_all(find(item, "pts"), "xy")]
        elif tag == "fp_circle":
            c, e = find(item, "center"), find(item, "end")
            cx, cy, r = float(c[1]), float(c[2]), math.hypot(float(e[1]) - float(c[1]), float(e[2]) - float(c[2]))
            pts = [(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r)]
        return [rotate(px, py, ang, ox, oy) for px, py in pts]

    def rel(self, point):
        return point[0] - self.x0, point[1] - self.y0

    def pad(self, ref, number):
        return self.footprints[ref]["pads"][number][0]


@pytest.fixture(scope="module")
def board():
    if not PCB.exists():
        pytest.fail(f"{PCB} does not exist")
    return Board()


@pytest.fixture(scope="module")
def panel_map():
    if not PANEL_MAP.exists():
        pytest.fail(f"{PANEL_MAP} does not exist")
    return json.loads(PANEL_MAP.read_text())


@pytest.fixture(scope="module")
def offset(panel_map):
    return tuple(panel_map["panel_offset"])


@pytest.fixture(scope="module")
def comps():
    return netlist.components(SCH)


def to_panel(board, point, offset):
    bx, by = board.rel(point)
    return bx + offset[0], by + offset[1]


# ---- registration with the panel


def test_outline_not_wider_than_the_panel(board):
    assert board.x1 - board.x0 <= PANEL_W + 0.01
    assert board.y1 - board.y0 <= PANEL_H + 0.01


def test_outline_on_the_panel(board, offset):
    assert offset[0] >= -0.01
    assert offset[1] >= -0.01
    assert offset[0] + (board.x1 - board.x0) <= PANEL_W + 0.01
    assert offset[1] + (board.y1 - board.y0) <= PANEL_H + 0.01


def test_panel_map_lists_the_controls(panel_map, board, offset):
    assert panel_map["panel_size"] == approx([PANEL_W, PANEL_H])
    controls = panel_map["controls"]
    assert set(controls) == set(CONTROLS)
    for ref, x in CONTROLS.items():
        assert controls[ref]["x"] == approx(x, abs=0.05), ref
        assert controls[ref]["y"] == approx(ROW_Y, abs=0.05), ref
        px, py = to_panel(board, board.footprints[ref]["at"], offset)
        assert controls[ref]["x"] == approx(px, abs=0.001), ref
        assert controls[ref]["y"] == approx(py, abs=0.001), ref


@pytest.mark.parametrize("ref,x", sorted(CONTROLS.items()))
def test_control_centre(board, offset, ref, x):
    px, py = to_panel(board, board.footprints[ref]["at"], offset)
    assert px == approx(x, abs=0.05), ref
    assert py == approx(ROW_Y, abs=0.05), ref


# ---- bodies between the case bars


@pytest.mark.parametrize("ref", sorted(CONTROLS))
def test_control_body_inside_the_window(board, offset, ref):
    fp = board.footprints[ref]
    assert fp["court"], ref
    ys = [to_panel(board, p, offset)[1] for p in fp["court"]]
    assert min(ys) >= WINDOW[0] - 1e-6, (ref, min(ys))
    assert max(ys) <= WINDOW[1] + 1e-6, (ref, max(ys))


def test_three_position_switch_lies_along_the_row(board):
    # The L203 body is 23.9 long: it cannot stand across the 22.45 mm window.
    fp = board.footprints["S_PORT1"]
    xs = [p[0] for p in fp["court"]]
    ys = [p[1] for p in fp["court"]]
    assert max(xs) - min(xs) > max(ys) - min(ys)


def test_switches_clear_the_panel_face():
    """The actuator must reach beyond the panel front face (panel rear 13.0, front 14.6 above the board)."""
    panel_front = BOARD_DEPTH + 1.6
    panels = json.loads((ROOT / "panels/parts.json").read_text())
    comps = netlist.components(SCH)
    for ref in ("S_POWER1", "S_PORT1"):
        mpn = comps[ref]["MPN"]
        assert mpn in panels, (ref, mpn)
        assert panels[mpn]["act_top"] > panel_front + 1.0, (ref, mpn)


def test_jack_footprint_pin_map():
    """CLIFF drawing, PCB layout seen from the pins, re-read on the F side: tip +4.3 on the axis, ring -3.8."""
    pcb = Board()
    fp = pcb.footprints["J_CVIN1"]
    ox, oy = fp["at"]
    assert fp["angle"] == 0
    assert {n: (round(p[0]["at"][0] - ox, 2), round(p[0]["at"][1] - oy, 2)) for n, p in fp["pads"].items()} == {
        "1": (-0.6, -3.7),
        "2": (-3.8, 0.0),
        "3": (4.3, 0.0),
        "4": (-0.6, 3.5),
    }


def test_jack_footprint_is_slotted():
    text = (ROOT / "lib/footprints/sh-101.pretty/Jack_CLIFF_FC681375V.kicad_mod").read_text()
    assert text.count("(drill oval") == 4
    assert "FC681375V-VH.pdf" in text or "ISS.5" in text


# ---- depth


@pytest.mark.parametrize("ref", ["J_J14", "J_J10", "J_J4", "J_J6", "J_J13", "J_OP1", "J_POWER1"])
def test_connectors_on_the_back(board, ref):
    assert board.footprints[ref]["layer"] == "B.Cu", ref


def assembly_depth(pcb_thickness, rear_to_f, header_body, housing, wire_exit):
    return rear_to_f + pcb_thickness + header_body + housing + wire_exit


def depth_artifacts(board, panel_map):
    parts_1u = json.loads((ROOT / "panels/parts_1u.json").read_text())
    header = parts_1u["61300811121"]["body_h"]
    housing = parts_1u["65039-029LF"]["height"]
    wire = PARTS["MINI_PV_WIRE_EXIT"]["wire_exit_mm"]
    thickness = float(find(find(board.root, "general"), "thickness")[1])
    return thickness, panel_map["panel_rear_to_board_f"], header, housing, wire


def test_depth_with_connectors(board, panel_map):
    for ref, fp in board.footprints.items():
        if fp["layer"] == "B.Cu":
            assert ref.startswith("J_") or ref in ("C_U1P1", "C_U1M1"), f"{ref}: only connectors and the decoupling chips on the back"
    assert assembly_depth(*depth_artifacts(board, panel_map)) <= DEPTH_LIMIT + 1e-6


def test_depth_uses_the_real_stack(board, panel_map):
    thickness, rear, header, housing, wire = depth_artifacts(board, panel_map)
    assert thickness == approx(BOARD_T), "PCB thickness changed: depth budget and stack must be redone"
    assert rear == approx(BOARD_DEPTH)
    # negative case: a thicker board would break the budget
    assert assembly_depth(thickness + 2.0, rear, header, housing, wire) > DEPTH_LIMIT


def part_height(lib, mpn, ref):
    if ref in CONTROLS or ref.startswith("J_"):
        return None
    if mpn in PARTS and PARTS[mpn].get("height_mm") is not None:
        return PARTS[mpn]["height_mm"]
    return HEIGHTS.get(lib)


def test_front_side_parts_fit_under_the_panel(board, comps):
    for ref, fp in board.footprints.items():
        if fp["layer"] != "F.Cu" or ref.startswith("H"):
            continue
        height = part_height(fp["lib"], comps.get(ref, {}).get("MPN", ""), ref)
        if ref in CONTROLS:
            continue
        assert height is not None, f"{ref}: no seated height known for {fp['lib']}"
        assert height <= BOARD_DEPTH - 0.5, (ref, height)


def test_parts_under_the_bars_are_low(board, offset, comps):
    """A part whose body reaches past the window stands under a case bar: only low parts may do that."""
    for ref, fp in board.footprints.items():
        if fp["layer"] != "F.Cu" or not fp["court"] or ref in CONTROLS:
            continue
        ys = [to_panel(board, p, offset)[1] for p in fp["court"]]
        if min(ys) < WINDOW[0] - 1e-6 or max(ys) > WINDOW[1] + 1e-6:
            height = part_height(fp["lib"], comps.get(ref, {}).get("MPN", ""), ref)
            assert height is not None and height < GAP_UNDER_BAR, (ref, height)


# ---- panel screws


def test_clear_of_the_panel_screws(board, offset):
    """M3 holes in the panel: no board copper, hole or body within the head radius plus a margin."""
    limit = 3.5
    for ref, fp in board.footprints.items():
        for pads in fp["pads"].values():
            for pad in pads:
                px, py = to_panel(board, pad["at"], offset)
                for hx, hy in M3:
                    assert math.hypot(px - hx, py - hy) >= limit, (ref, hx, hy)
    for hx, hy in M3:
        bx0, by0 = offset
        bx1, by1 = bx0 + (board.x1 - board.x0), by0 + (board.y1 - board.y0)
        # Distance from the hole to the board's rectangle.
        dx = max(bx0 - hx, 0, hx - bx1)
        dy = max(by0 - hy, 0, hy - by1)
        assert math.hypot(dx, dy) >= limit, (hx, hy)


# ---- schematic bindings for the footprints chosen in this task


def test_all_parts_have_footprints():
    for ref, comp in netlist.components(SCH).items():
        assert comp["footprint"], ref


def test_c10_is_a_real_film_part():
    comp = netlist.components(SCH)["C10"]
    assert comp["MPN"] in PARTS, comp
    part = PARTS[comp["MPN"]]
    assert part["kind"] == "film capacitor"
    assert part["voltage_v"] >= 25
    assert part["capacitance_f"] == approx(0.68e-6, rel=0.01)
    assert "stock to be read in the BOM task" in part["source"]


def test_jacks_use_the_cliff_footprint():
    comps = netlist.components(SCH)
    for ref in JACKS:
        assert comps[ref]["MPN"] == "FC681375V", ref
        assert comps[ref]["footprint"] == "sh-101:Jack_CLIFF_FC681375V", ref


def test_custom_pin_numbers_kept(board):
    assert set(board.footprints["J_J6"]["pads"]) == {"110", "111"}
    assert set(board.footprints["J_J13"]["pads"]) == {str(i) for i in range(3, 13)}


def test_duplicate_switch_pads_joined(board):
    # Both pads named 3 are one net (TR5 base) and both pads named 2 are GND: joined by copper, verified by the
    # connectivity check of DRC (no unconnected items); here the nets are checked.
    pads = board.footprints["S_PORT1"]["pads"]
    assert len(pads["2"]) == 2 and len(pads["3"]) == 2
    assert pads["3"][0]["net"] == pads["3"][1]["net"] == "TR5_B"
    assert pads["2"][0]["net"] == pads["2"][1]["net"] == "GND"
    assert not any(p["net"] for p in pads.get("", []))


# ---- guard ring and the 1 Mohm node


def closed_loop(board, net, layer="F.Cu", min_width=0.5):
    """The closed loop of a net on a layer: segments at least min_width wide, each vertex of degree two."""
    segs = [s for s in board.segments if s["net"] == net and s["layer"] == layer and s["width"] >= min_width - 1e-6]
    key = lambda p: (round(p[0], 3), round(p[1], 3))
    adj = {}
    for s in segs:
        adj.setdefault(key(s["a"]), []).append(key(s["b"]))
        adj.setdefault(key(s["b"]), []).append(key(s["a"]))
    # Walk from every degree-two vertex; find the largest simple cycle.
    best = None
    for start in adj:
        if len(adj[start]) != 2:
            continue
        path = [start]
        seen = {start}
        prev = None
        cur = start
        while True:
            options = [n for n in adj[cur] if n != prev]
            if not options or len(adj[cur]) > 2:
                break
            nxt = options[0]
            if nxt == start:
                if best is None or len(path) > len(best):
                    best = list(path)
                break
            if nxt in seen:
                break
            path.append(nxt)
            seen.add(nxt)
            prev, cur = cur, nxt
    return best


def inside(point, polygon):
    x, y = point
    hit = False
    for i in range(len(polygon)):
        x0, y0 = polygon[i]
        x1, y1 = polygon[(i + 1) % len(polygon)]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            hit = not hit
    return hit


def test_guard_ring_is_closed_and_wide_enough(board):
    loop = closed_loop(board, GUARD_NET, "F.Cu", 0.5)
    assert loop, "no closed guard ring on F.Cu at least 0.5 mm wide"
    assert len(loop) >= 4


def test_guard_ring_is_the_follower_output(board):
    assert board.pad("U1", "1")["net"] == GUARD_NET
    assert board.pad("U1", "2")["net"] == GUARD_NET


def test_node_pads_inside_the_ring(board):
    loop = closed_loop(board, GUARD_NET)
    for ref, number in NODE_PADS:
        pad = board.pad(ref, number)
        assert pad["net"] == NODE, (ref, number)
        assert inside(pad["at"], loop), (ref, number)


def test_only_guarded_nets_inside_the_ring(board):
    loop = closed_loop(board, GUARD_NET)
    for ref, fp in board.footprints.items():
        for number, pads in fp["pads"].items():
            for pad in pads:
                if inside(pad["at"], loop):
                    assert pad["net"] in ALLOWED_INSIDE, (ref, number, pad["net"])


def test_node_tracks_stay_on_top_inside_the_ring(board):
    loop = closed_loop(board, GUARD_NET)
    for seg in board.segments:
        if seg["net"] == NODE:
            assert seg["layer"] == "F.Cu"
            assert inside(seg["a"], loop) and inside(seg["b"], loop)
    assert not [v for v in board.vias if v["net"] == NODE]


def filled_gnd_polygons(board, layer=None):
    polys = []
    for zone in board.zones:
        if find(zone, "net") and find(zone, "net")[-1].lstrip("/") == "GND":
            for fill in find_all(zone, "filled_polygon"):
                if layer is not None and find(fill, "layer")[1] != layer:
                    continue
                polys.append([(float(p[1]), float(p[2])) for p in find_all(find(fill, "pts"), "xy")])
    return polys


def sample_polygon(polygon, step=0.3):
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    points = []
    y = min(ys) + step / 2
    while y < max(ys):
        x = min(xs) + step / 2
        while x < max(xs):
            if inside((x, y), polygon):
                points.append((x, y))
            x += step
        y += step
    return points


def copper_area_inside(polygons, region):
    """Area (mm2) of the region covered by the polygons, sampled on a grid, keyhole outlines handled by point-in-polygon."""
    points = sample_polygon(region)
    hits = sum(1 for p in points if any(inside(p, poly) for poly in polygons))
    return hits * 0.3 * 0.3


@pytest.mark.parametrize("layer", ["F.Cu", "B.Cu"])
def test_ground_pour_kept_out_of_the_ring(board, layer):
    loop = closed_loop(board, GUARD_NET)
    assert copper_area_inside(filled_gnd_polygons(board, layer), loop) == 0.0


def test_ground_pour_check_sees_copper_over_the_ring(board):
    # Negative case: one solid polygon over the node must be caught, vertices inside the region or not.
    loop = closed_loop(board, GUARD_NET)
    xs = [p[0] for p in loop]
    ys = [p[1] for p in loop]
    pad = [(min(xs) - 20, min(ys) - 20), (max(xs) + 20, min(ys) - 20), (max(xs) + 20, max(ys) + 20), (min(xs) - 20, max(ys) + 20)]
    assert copper_area_inside([pad], loop) > 50.0


def _dist_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy or 1.0
    t0 = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(a[0] + t0 * dx - p[0], a[1] + t0 * dy - p[1])


def guard_coverage(board, ref, number, layer, segments=None):
    """Fraction of rays from the pad that meet the guard before any other copper (real copper on that layer)."""
    pad = board.pad(ref, number)
    origin = pad["at"]
    half = max(pad["size"]) / 2
    segs = [s for s in (segments if segments is not None else board.segments) if s["layer"] == layer]
    near = [s for s in segs if min(_dist_seg(origin, s["a"], s["b"]), 99) <= 7.0]
    pads = []
    for other_ref, fp in board.footprints.items():
        for pads_ in fp["pads"].values():
            for p in pads_:
                if p["kind"] == "smd" and fp["layer"] != layer:
                    continue
                if math.hypot(p["at"][0] - origin[0], p["at"][1] - origin[1]) < 7.0:
                    pads.append(p)
    fills = filled_gnd_polygons(board, layer)
    guard = 0
    other = 0
    for k in range(36):
        angle = math.radians(k * 10.0)
        hit = None
        t0 = half + 0.1
        while t0 < 6.0 and hit is None:
            point = (origin[0] + t0 * math.cos(angle), origin[1] + t0 * math.sin(angle))
            for s in near:
                if _dist_seg(point, s["a"], s["b"]) <= s["width"] / 2 and s["net"] != NODE:
                    hit = s["net"]
                    break
            if hit is None:
                for p in pads:
                    if p is pad:
                        continue
                    if math.hypot(point[0] - p["at"][0], point[1] - p["at"][1]) <= max(p["size"]) / 2 and p["net"] and p["net"] != NODE:
                        hit = p["net"]
                        break
            if hit is None and any(inside(point, poly) for poly in fills):
                hit = "GND"
            t0 += 0.2
        if hit is None or hit in ("CV_PORT", "PORT_GATE"):
            continue
        if hit == GUARD_NET:
            guard += 1
        else:
            other += 1
    return guard, other


@pytest.mark.parametrize("ref,number", [("U1", "3"), ("C10", "1"), ("RV_PORT1", "1")])
@pytest.mark.parametrize("layer", ["F.Cu", "B.Cu"])
def test_guard_copper_shields_node_pads_on_both_layers(board, ref, number, layer):
    guard, other = guard_coverage(board, ref, number, layer)
    assert guard > 0 and guard >= 3 * other, (ref, number, layer, guard, other)


def test_b_guard_negative_case(board):
    """With the B.Cu guard removed from a copy of the copper the coverage check fails: fewer guard hits, and none at C10.1."""
    kept = [s for s in board.segments if not (s["layer"] == "B.Cu" and s["net"] == GUARD_NET)]
    for ref, number in (("U1", "3"), ("C10", "1")):
        present_guard, _ = guard_coverage(board, ref, number, "B.Cu")
        removed_guard, _ = guard_coverage(board, ref, number, "B.Cu", segments=kept)
        assert removed_guard < present_guard, (ref, number)
    assert guard_coverage(board, "C10", "1", "B.Cu", segments=kept)[0] == 0


def test_b_guard_passes_between_u1_3_and_u1_4(board):
    a = board.pad("U1", "3")["at"]
    b = board.pad("U1", "4")["at"]
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    segs = [s for s in board.segments if s["net"] == GUARD_NET and s["layer"] == "B.Cu" and s["width"] >= 0.5 - 1e-6]
    assert min(_dist_seg(mid, s["a"], s["b"]) for s in segs) < 0.3


def test_jfet_gate_keeps_clear_of_the_node_pads(board):
    for ref, number in (("C10", "1"), ("RV_PORT1", "1")):
        pad = board.pad(ref, number)
        half = max(pad["size"]) / 2
        for seg in board.segments:
            if seg["net"] == "PORT_GATE":
                dist = _dist_seg(pad["at"], seg["a"], seg["b"]) - half - seg["width"] / 2
                assert dist >= 1.5 - 1e-3, (ref, number, dist)
        for via in board.vias:
            if via["net"] == "PORT_GATE":
                dist = math.hypot(pad["at"][0] - via["at"][0], pad["at"][1] - via["at"][1]) - half - 0.3
                assert dist >= 1.5 - 1e-3, (ref, number, dist)


def test_no_silk_within_1mm_of_node_pads(board):
    for ref, number in NODE_PADS:
        pad = board.pad(ref, number)
        px, py = pad["at"]
        half = max(pad["size"]) / 2
        for other in board.footprints.values():
            for item in other["silk"]:
                for i, (ax, ay) in enumerate(item):
                    if i == 0:
                        continue
                    bx, by = item[i - 1]
                    # distance from the pad centre to the segment
                    dx, dy = bx - ax, by - ay
                    length2 = dx * dx + dy * dy or 1.0
                    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
                    dist = math.hypot(ax + t * dx - px, ay + t * dy - py)
                    assert dist - half >= 1.0 - 1e-3, (ref, number, other["lib"])
        for text in board.texts:
            if text["layer"].endswith("SilkS"):
                assert math.hypot(text["at"][0] - px, text["at"][1] - py) >= 2.0, text
        for other_ref, other in board.footprints.items():
            if other["ref_at"] is not None and other["ref_at"][1].endswith("SilkS"):
                rx, ry = other["ref_at"][0]
                assert math.hypot(rx - px, ry - py) >= 2.0, (ref, number, other_ref)


def test_opamp_and_node_far_from_the_bus_connectors(board):
    for ref, number in NODE_PADS + [("U1", "4"), ("U1", "11")]:
        px, py = board.pad(ref, number)["at"]
        for bus in BUS_CONNECTORS:
            for pads in board.footprints[bus]["pads"].values():
                for pad in pads:
                    assert math.hypot(pad["at"][0] - px, pad["at"][1] - py) >= 15.0, (ref, number, bus)


# ---- left-end standoff


def test_standoff_hole(board, offset, panel_map):
    fp = board.footprints["H1"]
    px, py = to_panel(board, fp["at"], offset)
    assert px == approx(35.0, abs=0.01) and py == approx(ROW_Y, abs=0.01)
    assert panel_map["standoff"]["x"] == approx(35.0)
    pad = next(iter(fp["pads"].values()))[0]
    assert pad["net"] == ""


def test_standoff_is_a_real_part():
    part = PARTS["970130321"]
    assert part["length"] == approx(13.0)
    assert "stock to be read in the BOM task" in part["source"]


def test_no_copper_round_the_standoff_screw(board, offset):
    fp = board.footprints["H1"]
    hx, hy = fp["at"]
    limit = 3.6
    for seg in board.segments:
        assert _dist_seg((hx, hy), seg["a"], seg["b"]) - seg["width"] / 2 >= limit - 1e-3, seg
    for via in board.vias:
        assert math.hypot(hx - via["at"][0], hy - via["at"][1]) - 0.3 >= limit - 1e-3, via
    for other_ref, other in board.footprints.items():
        if other_ref == "H1":
            continue
        for pads in other["pads"].values():
            for pad in pads:
                assert math.hypot(hx - pad["at"][0], hy - pad["at"][1]) - max(pad["size"]) / 2 >= limit - 1e-3, other_ref
    for poly in filled_gnd_polygons(board):
        for point in poly:
            assert math.hypot(point[0] - hx, point[1] - hy) >= limit - 0.05 - 1e-3


# ---- decoupling at the op-amp pins


@pytest.mark.parametrize("cap,pin", [("C_U1P1", "4"), ("C_U1M1", "11")])
def test_decoupling_at_the_supply_pins(board, comps, cap, pin):
    fp = board.footprints[cap]
    assert fp["layer"] == "B.Cu"
    assert comps[cap]["MPN"] in PARTS and PARTS[comps[cap]["MPN"]]["capacitance_f"] == approx(100e-9, rel=0.01)
    u_pin = board.pad("U1", pin)
    supply = next(p[0] for p in fp["pads"].values() if p[0]["net"] == u_pin["net"])
    gap = math.hypot(supply["at"][0] - u_pin["at"][0], supply["at"][1] - u_pin["at"][1])
    assert gap <= 3.0, (cap, gap)
    ground = next(p[0] for p in fp["pads"].values() if p[0]["net"] == "GND")
    assert math.hypot(ground["at"][0] - u_pin["at"][0], ground["at"][1] - u_pin["at"][1]) <= 6.0, cap


# ---- jack seat, pot shafts


def test_jack_seat_and_panel_stack(panel_map):
    assert PARTS["FC681375V"]["height_from_pcb"] == approx(13.5)
    assert panel_map["panel_rear_to_board_f"] == approx(13.5)
    assert panel_map["panel_face_from_board_f"] == approx(15.1)


@pytest.mark.parametrize("ref,mpn,height", [
    ("RV_VOL1", "PTV09A-4030F-A104", 30.0),
    ("RV_PORT1", "PTV09A-4025F-A105", 25.0),
])
def test_pot_shaft_heights(ref, mpn, height):
    assert netlist.components(SCH)[ref]["MPN"] == mpn
    assert PARTS[mpn]["shaft_top"] == approx(height)
    if ref == "RV_PORT1":
        assert height - 15.1 == approx(9.9)


def test_knob_height_window():
    comps = netlist.components(SCH)
    knobs=json.loads((ROOT/'panels/knobs.json').read_text())
    bore=knobs['knob_tune']['bore_depth']
    for ref,expected,seat in [('RV_VOL1',(1.95,5.9),2.0),('RV_PORT1',(0.5,0.9),0.7)]:
        top=PARTS[comps[ref]['MPN']]['shaft_top']-15.1
        lower=max(0.5,top-bore); upper=top-9.0
        assert (lower,upper)==approx(expected)
        assert lower <= seat <= upper
        if ref=='RV_VOL1':
            assert top-0.7 > bore  # 0.7 mm seat bottoms out before reaching the target.


def test_selected_electrolytic_heights():
    for mpn,height in [('50YXM10MEFR5X11',12.5),('EEU-FC1H2R2',12.0)]:
        assert PARTS[mpn]['height_mm']==approx(height)
        assert PARTS[mpn]['height_mm'] <= 13.0  # board F-side housing limit


# ---- ground


def test_ground_only_from_the_j13_pin(board):
    """No other connector pin is on GND."""
    for ref in ("J_J14", "J_J10", "J_J4", "J_J6", "J_OP1", "J_POWER1"):
        for number, pads in board.footprints[ref]["pads"].items():
            for pad in pads:
                assert pad["net"] != "GND", (ref, number)
    assert board.pad("J_J13", "10")["net"] == "GND"


def test_ground_spine_is_wide(board):
    """A track at least 1.0 mm wide leaves J13.10 and reaches the op-amp decoupling region."""
    wide = [s for s in board.segments if s["net"] == "GND" and s["width"] >= 1.0 - 1e-6]
    assert wide, "no wide ground track"
    j = board.pad("J_J13", "10")["at"]
    assert any(math.hypot(s["a"][0] - j[0], s["a"][1] - j[1]) < 2.0 or math.hypot(s["b"][0] - j[0], s["b"][1] - j[1]) < 2.0 for s in wide)
    for cap in ("C_U1M1", "C_U1P1"):
        fp = board.footprints[cap]
        gnd = next(p[0] for p in fp["pads"].values() if p[0]["net"] == "GND")
        distance = min(_point_seg(gnd["at"], s["a"], s["b"]) for s in wide)
        assert distance < 8.0, (cap, distance)


def _point_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy or 1.0
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


def test_ground_pour_present_and_filled(board):
    zones = [z for z in board.zones if find(z, "net") and find(z, "net")[-1].lstrip("/") == "GND"]
    assert zones
    assert any(find(z, "filled_polygon") or find_all(z, "filled_polygon") for z in zones)


def test_ref_designators_end_in_digit(board):
    for ref in board.footprints:
        assert ref[-1].isdigit(), ref


# ---- finished board


def test_pin_labels_on_the_back_silk(board):
    text = " ".join(t["text"] for t in board.texts if t["layer"] == "B.SilkS")
    for label in ("GND", "RAW+", "RAW-", "CV", "9V"):
        assert label in text, label


def _walk(node):
    if isinstance(node, list):
        yield node
        for child in node:
            yield from _walk(child)


SILK_STROKE_ITEMS = {"fp_line", "fp_rect", "fp_arc", "fp_circle", "fp_poly", "gr_line", "gr_rect", "gr_arc", "gr_circle", "gr_poly"}


def test_every_silk_stroke_on_the_board_is_at_least_015(board):
    thin = []
    for node in _walk(board.root):
        if node and isinstance(node[0], str) and node[0] in SILK_STROKE_ITEMS:
            layer = find(node, "layer")
            if layer is None or not layer[1].endswith("SilkS"):
                continue
            stroke = find(node, "stroke")
            width = float(find(stroke, "width")[1]) if stroke else float(find(node, "width")[1])
            if width < 0.15 - 1e-6:
                thin.append((node[0], width))
        if node and node[0] in ("fp_text", "gr_text", "property") and find(node, "layer") and find(node, "layer")[1].endswith("SilkS"):
            effects = find(node, "effects")
            font = find(effects, "font") if effects else None
            thickness = find(font, "thickness") if font else None
            hidden = find(node, "hide") or find(effects, "hide") if effects else None
            if thickness and not (hidden and hidden[1] == "yes") and float(thickness[1]) < 0.15 - 1e-6:
                thin.append((node[0], float(thickness[1])))
    assert not thin, thin[:10]


def test_silk_meets_the_jlc_minimum():
    pro = json.loads((PROJECT / "sh101-io-1u.kicad_pro").read_text())
    rules = pro["board"]["design_settings"]["rules"]
    assert rules["min_text_height"] >= 1.0
    assert rules["min_text_thickness"] >= 0.15


def test_drc(tmp_path):
    out = tmp_path / "drc.json"
    run = subprocess.run(
        [KICAD_CLI, "pcb", "drc", "--schematic-parity", "--severity-all", "--format", "json", "-o", str(out), str(PCB)],
        capture_output=True, text=True, cwd=PROJECT,
    )
    assert run.returncode == 0, run.stderr
    report = json.loads(out.read_text())
    assert report.get("violations", []) == []
    assert report.get("unconnected_items", []) == []
    assert report.get("schematic_parity", []) == []


def test_erc(tmp_path):
    out = tmp_path / "erc.json"
    run = subprocess.run(
        [KICAD_CLI, "sch", "erc", "--severity-all", "--format", "json", "-o", str(out), str(SCH)],
        capture_output=True, text=True,
    )
    assert run.returncode == 0, run.stderr
    report = json.loads(out.read_text())
    violations = [v for sheet in report.get("sheets", []) for v in sheet.get("violations", [])]
    assert violations == []
