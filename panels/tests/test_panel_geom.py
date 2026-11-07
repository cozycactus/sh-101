"""Task 4: panel outline, Eurorack rail holes, control openings, standoff holes, the KiCad writer and the alignment
check (panels/tools/panel_geom.py, make_panel.py, check_panel.py)."""
import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

import check_panel
import controls
import make_panel
import panel_geom

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
STANDOFFS = ROOT / "panels" / "standoffs.json"
TOL = 0.01
HP_MM = 5.08


@pytest.fixture(scope="module")
def ctl():
    return controls.read_controls(PCB, plan=controls.load_plan())


@pytest.fixture(scope="module")
def outline():
    return panel_geom.outline(PCB)


@pytest.fixture(scope="module")
def opens(ctl):
    return {o.ref: o for o in panel_geom.openings(ctl, controls.load_parts())}


def _board_edge_centre():
    """Centre of the control board's Edge.Cuts, read here independently of panel_geom (a gr_rect on this board)."""
    import re
    text = PCB.read_text()
    m = re.search(r'\n\t\(gr_rect\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n\t\t\(end ([-\d.]+) ([-\d.]+)\)'
                  r'(?:(?!\n\t\)).)*?\(layer "Edge.Cuts"\)', text, re.S)
    x0, y0, x1, y1 = map(float, m.groups())
    return (x0 + x1) / 2, (y0 + y1) / 2


def _write(tmp_path, outline, ctl, shift=None):
    """Panel without graphics in tmp_path; shift = {ref: (dx, dy)} moves those openings."""
    ops = panel_geom.openings(ctl, controls.load_parts())
    if shift:
        ops = [replace(o, cx=o.cx + shift[o.ref][0], cy=o.cy + shift[o.ref][1]) if o.ref in shift else o for o in ops]
    holes = ([(x, y, panel_geom.RAIL_D, f"RAIL{i + 1}") for i, (x, y) in enumerate(panel_geom.rail_holes(outline, ops))]
             + [(x, y, d, s) for (x, y, d), s in zip(panel_geom.standoff_holes(STANDOFFS),
                                                      [s["id"] for s in json.loads(STANDOFFS.read_text())])])
    out = tmp_path / "panel" / "panel.kicad_pcb"
    make_panel.write(out, outline, holes, ops)
    return out


# ------------------------------------------------------------------------------------------------- outline
def test_outline_size(outline):
    x0, y0, x1, y1 = outline
    assert abs((x1 - x0) - 528.0) <= TOL
    assert abs((y1 - y0) - 128.5) <= TOL
    cx, cy = _board_edge_centre()
    assert math.isclose(cx, 300.9, abs_tol=TOL) and math.isclose(cy, 183.49, abs_tol=TOL)     # plan, measured
    assert abs((x0 + x1) / 2 - cx) <= TOL and abs((y0 + y1) / 2 - cy) <= TOL


# ------------------------------------------------------------------------------------------------- rail holes
def test_rail_holes(outline):
    x0, y0, x1, y1 = outline
    holes = panel_geom.rail_holes(outline)
    top = sorted(x for x, y in holes if abs(y - (y0 + 3.0)) <= 1e-6)
    bottom = sorted(x for x, y in holes if abs(y - (y1 - 3.0)) <= 1e-6)
    assert len(top) + len(bottom) == len(holes)                    # every hole 3.0 from the top or bottom edge
    assert top == bottom                                           # pairs
    ns = []
    for x in top:
        n = (x - x0 - 7.5) / HP_MM
        assert abs(n - round(n)) * HP_MM <= 1e-6, x                # 7.5 + n * 5.08 from the left edge
        ns.append(round(n))
    assert ns[0] == 0 and ns[-1] == 104 - 3                        # pairs at both ends (Doepfer: (HP - 3) x 5.08)
    assert ns == [0, 20, 40, 60, 80, 101]                          # and every 20HP between them
    assert all(b - a <= 21 for a, b in zip(ns, ns[1:]))
    assert x1 - top[-1] >= 7.0                                     # right-end hole 7.42 from the right edge


def test_rail_hole_moves_off_an_opening_or_drops(outline):
    x0, y0, x1, y1 = outline
    x20, ytop = x0 + 7.5 + 20 * HP_MM, y0 + 3.0
    small = panel_geom.Opening(ref="X1", shape="circle", cx=x20, cy=ytop, d=3.0)
    log = []
    holes = panel_geom.rail_holes(outline, [small], log)
    assert (x20, ytop) not in holes and len(holes) == 12
    moved = [e for e in log if e["action"] == "moved"]
    assert len(moved) == 1 and moved[0]["n"] == 20 and abs(moved[0]["to_n"] - 20) == 1
    g = panel_geom.opening_geometry(small)
    for x, y in holes:
        assert g.distance(panel_geom.Point(x, y)) - panel_geom.RAIL_D / 2 >= panel_geom.OPEN_CLEAR - 1e-9
    wide = panel_geom.Opening(ref="X2", shape="slot", cx=x20, cy=ytop, length=60.0, width=4.0, angle=0.0, r=0.5)
    log = []
    holes = panel_geom.rail_holes(outline, [wide], log)
    assert len(holes) == 11 and [e["n"] for e in log if e["action"] == "dropped"] == [20]


# ------------------------------------------------------------------------------------------------- openings
def test_slider_slot_dims(ctl, opens):
    for c in ctl:
        if c.kind != "slider":
            continue
        o, e = opens[c.ref], c.parts
        assert o.shape == "slot"
        # Ruling P2 (+1.0 along, +0.6 across), at least the JLCPCB aluminium minimum slot 1.6 across, and only as much
        # longer as the r 0.8 corner arcs need for 0.3 mm around the lever corner at the travel end
        assert o.length >= 30.0 + e["lever_w"] + 1.0 - 1e-9                       # along the travel
        assert math.isclose(o.width, max(e["lever_t"] + 0.6, 1.6), abs_tol=1e-9)   # across the travel
        swept = check_panel._rect(c.mid, c.axis_dir, 30.0 + e["lever_w"], e["lever_t"])
        g = panel_geom.opening_geometry(o, quad_segs=256)
        assert check_panel._clearance(swept, g) >= 0.3 - 1e-3, c.ref
        if o.length > 30.0 + e["lever_w"] + 1.0 + 0.011:                           # lengthened: not by more than needed
            g2 = panel_geom.opening_geometry(replace(o, length=o.length - 0.02), quad_segs=256)
            assert check_panel._clearance(swept, g2) < 0.3, c.ref
        a = math.radians(o.angle)
        assert abs(abs(math.cos(a) * c.axis_dir[0] + math.sin(a) * c.axis_dir[1]) - 1.0) < 1e-9   # along the axis
        assert math.dist((o.cx, o.cy), c.mid) < 1e-9
        assert o.r == panel_geom.ROUTER_R
    # by hand: PTA lever 4.0 x 0.9 at 15 from mid -> corner (17.0, 0.45); slot half-width 0.8 = r, so the end arc is
    # centred 0.8 inside the end: (17.0 - c)^2 + 0.45^2 <= 0.5^2 -> c >= 16.782, half-length >= 17.582 -> 35.17 (0.01 up)
    assert math.isclose(opens["RV10"].length, 35.17) and math.isclose(opens["RV10"].width, 1.6)    # PTA DP (was 35.0 x 1.5)
    # PTL lever 6.0 x 2.05 in a 2.65 slot: 0.3 across exactly, so the arcs must start beyond the lever end: 18 + 0.8
    assert math.isclose(opens["RV22"].length, 37.6) and math.isclose(opens["RV22"].width, 2.65)    # PTL30 (was 37.0)


def test_other_opening_dims(ctl, opens):
    by = {c.ref: c for c in ctl}
    for ref in ("SW4", "SW5", "S6", "S7"):
        o, e = opens[ref], by[ref].parts
        assert o.shape == "slot"
        # 0.3 across exactly -> the r 0.8 corner arcs start beyond the actuator end: + 2 r along (0.01 rounding up)
        assert e["travel"] + e["act_w"] + 2 * panel_geom.ROUTER_R - 1e-9 <= o.length <= \
            e["travel"] + e["act_w"] + 2 * panel_geom.ROUTER_R + 0.01
        assert math.isclose(o.width, max(e["act_t"] + 0.6, panel_geom.MIN_SLOT_W), abs_tol=1e-9)
    assert math.isclose(opens["S2"].d, 6.35 + 0.4) and math.isclose(opens["S3"].d, 6.35 + 0.4)      # 1/4-28 bushing
    assert math.isclose(opens["RV9"].d, 6.0 + 0.4)                                                  # PTV09 shaft
    assert math.isclose(opens["D36"].d, 2.92) and math.isclose(opens["D37"].d, 2.92)               # PLP2-125 hole
    assert {o.shape for o in opens.values()} == {"slot", "circle"}
    assert set(opens) == {c.ref for c in ctl}


def test_panel_not_mirrored(tmp_path, outline, ctl, opens):
    # S3 opening over S3 (shaft centre on the board, test_controls), S2 left of S3, RV10 left of RV25
    assert math.dist((opens["S3"].cx, opens["S3"].cy), (182.220862, 185.184907)) < TOL
    assert opens["S2"].cx < opens["S3"].cx
    assert opens["RV10"].cx < opens["RV25"].cx
    # RV24: R48 original mid-travel point (mechanical/roland-copper/work/t5d-apply-report.json axis_centre), moved
    # -1.14 mm along its axis (USER 2026-11-07, rc.axes.SLIDER_SHIFT); the opening follows the part
    rv24 = next(c for c in ctl if c.ref == "RV24")
    r48 = (527.294, 185.562)
    want = (r48[0] - 1.14 * rv24.axis_dir[0], r48[1] - 1.14 * rv24.axis_dir[1])
    assert math.dist((opens["RV24"].cx, opens["RV24"].cy), want) < TOL
    # control-board Task 5h moved every slider to RV24's level, so RV24 and RV25 are now level (Task 8,
    # test_slider_alignment.py); this test still checks that the openings follow the parts, not a mirrored panel
    assert abs(opens["RV24"].cy - opens["RV25"].cy) <= TOL
    # and the written file keeps them there (no flip in the writer)
    pnl = check_panel.read_panel(_write(tmp_path, outline, ctl))
    circles = [h for h in pnl.holes]
    assert any(math.dist((h.cx, h.cy), (opens["S3"].cx, opens["S3"].cy)) < 1e-4 and abs(2 * h.r - 6.75) < 1e-4
               for h in circles)
    rv24_cut = [c for c in pnl.cutouts if c.poly.contains(panel_geom.Point(want))]
    assert len(rv24_cut) == 1


# ------------------------------------------------------------------------------------------------- writer + check
def test_generated_panel_passes_check(tmp_path, outline, ctl):
    assert check_panel.run(PCB, _write(tmp_path, outline, ctl)) == []


def test_check_flags_misaligned(tmp_path, outline, ctl):
    msgs = check_panel.run(PCB, _write(tmp_path, outline, ctl, shift={"RV10": (0.5, 0.0)}))
    assert msgs and any("RV10" in m for m in msgs)
    msgs = check_panel.run(PCB, _write(tmp_path, outline, ctl, shift={"S3": (0.0, 0.5)}))
    assert msgs and any("S3" in m for m in msgs)
    msgs = check_panel.run(PCB, _write(tmp_path, outline, ctl, shift={"SW4": (0.0, 0.5)}))     # along its travel
    assert msgs and any("SW4" in m for m in msgs)


def test_openings_clear_holes_and_edge(outline, opens):
    x0, y0, x1, y1 = outline
    edge = panel_geom.box(x0, y0, x1, y1).exterior
    holes = [(x, y, panel_geom.RAIL_D) for x, y in panel_geom.rail_holes(outline, list(opens.values()))] \
        + panel_geom.standoff_holes(STANDOFFS)
    for o in opens.values():
        g = panel_geom.opening_geometry(o)
        assert edge.distance(g) >= 1.5, o.ref
        for x, y, d in holes:
            assert g.distance(panel_geom.Point(x, y)) - d / 2 >= 1.5, (o.ref, x, y)


def test_writer_cuts(tmp_path, outline, ctl, opens):
    """Round holes up to 6.3 mm are drilled NPTH pads, larger ones Edge.Cuts circles (JLCPCB routes > 6.3); slots are
    closed Edge.Cuts outlines with router-radius (0.8) corners; 1.6 mm board (JLCPCB aluminium, USER 2026-11-07)."""
    pnl = check_panel.read_panel(_write(tmp_path, outline, ctl))
    assert math.isclose(pnl.thickness, 1.6) and panel_geom.MAX_DRILL == 6.3 and panel_geom.ROUTER_R == 0.8
    for h in pnl.holes:
        assert (h.src == "npth") == (2 * h.r <= panel_geom.MAX_DRILL + 1e-9), h
    npth = sorted(round(2 * h.r, 3) for h in pnl.holes if h.src == "npth")
    assert npth.count(3.2) == 12 + 8 and npth.count(2.92) == 2
    assert sorted(round(2 * h.r, 3) for h in pnl.holes if h.src == "edge") == [6.4, 6.75, 6.75]
    slots = [o for o in opens.values() if o.shape == "slot"]
    assert len(pnl.cutouts) == len(slots) == 20
    for c in pnl.cutouts:
        assert c.arcs and all(abs(r - panel_geom.ROUTER_R) < 1e-4 for r in c.arcs) and not c.sharp_corners
