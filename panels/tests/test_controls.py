"""Task 2: controls read from the control board, panel stack heights, standoff positions."""
import json
import math
from pathlib import Path

import pytest

import controls
import stack

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
PARTS = json.loads((ROOT / "panels" / "parts.json").read_text())

PANEL_REFS = ({f"RV{n}" for n in range(9, 26)} | {"S2", "S3", "SW4", "SW5", "S6", "S7"}
              | {"D36", "D37"})                      # D36, D37: the only LEDs on the control board


def fp_block(ref, fpid, at, mpn=None, extra=""):
    """One footprint block in the KiCad 10 text layout (tabs, one item per line)."""
    mpn_prop = f'\n\t\t(property "MPN" "{mpn}"\n\t\t\t(at 0 0 0)\n\t\t\t(layer "F.Fab")\n\t\t)' if mpn else ""
    return (f'\n\t(footprint "{fpid}"\n\t\t(layer "F.Cu")\n\t\t(uuid "00000000-0000-0000-0000-000000000000")'
            f'\n\t\t(at {at})\n\t\t(property "Reference" "{ref}"\n\t\t\t(at 0 0 0)\n\t\t\t(layer "F.SilkS")\n\t\t)'
            f'{mpn_prop}{extra}\n\t)')


def synthetic_pcb(tmp_path, blocks):
    p = tmp_path / "synthetic.kicad_pcb"
    p.write_text('(kicad_pcb\n\t(version 20260206)\n\t(generator "test")' + "".join(blocks) + "\n)\n")
    return p


def test_read_controls_finds_all_panel_parts():
    found = controls.read_controls(PCB)
    refs = [c.ref for c in found]
    assert len(refs) == len(set(refs))
    assert set(refs) == PANEL_REFS
    by = {c.ref: c for c in found}
    assert sum(1 for r in refs if r.startswith("RV")) == 17
    for c in found:
        assert c.parts is PARTS.get(c.mpn) or c.parts == PARTS[c.mpn]
        assert c.kind == c.parts["kind"]
    # RV10: mid-travel point and axis as placed by apply_sliders30 (work/t5d-apply-report.json axis_centre), moved
    # along its own axis to RV24's level by control-board Task 5h (y = 186.70199)
    rv10 = by["RV10"]
    assert rv10.kind == "slider"
    assert math.dist(rv10.mid, (95.841348, 186.70199)) < 1e-3
    assert math.dist(rv10.axis_dir, (0.0, -1.0)) < 1e-6
    # PTL30 (other centre_local), also at RV24's level after Task 5h
    assert math.dist(by["RV22"].mid, (497.122507, 186.70199)) < 1e-3
    # rotaries: shaft centre = footprint origin, no travel axis
    assert by["S3"].axis_dir is None and math.dist(by["S3"].mid, (182.220862, 185.184907)) < 1e-6
    # slide switches travel along the long body side (vertical on this board)
    assert math.dist(by["SW4"].axis_dir, (0.0, 1.0)) < 1e-6 or math.dist(by["SW4"].axis_dir, (0.0, -1.0)) < 1e-6
    # LED: lens centre between the two leads (footprint origin is pin 1); D36 is rotated 180 deg
    assert math.dist(by["D36"].mid, (107.34 - 1.27, 155.0)) < 1e-3
    assert by["D36"].mpn == "WP113IDT"


def test_unknown_control_raises(tmp_path):
    pcb = synthetic_pcb(tmp_path, [
        fp_block("S2", "sh-101:SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap", "100 100", "KC34A30.001NPS"),
        fp_block("S99", "sh-101:SW_Something", "120 100", "NOT-IN-PARTS-123"),
    ])
    with pytest.raises(KeyError, match="S99"):
        controls.read_controls(pcb)


def test_control_without_mpn_raises(tmp_path):
    pcb = synthetic_pcb(tmp_path, [fp_block("SW8", "sh-101:SW_Something", "120 100")])
    with pytest.raises(KeyError, match="SW8"):
        controls.read_controls(pcb)


def _control(ref, mpn, **over):
    parts = dict(PARTS[mpn], **over)
    return controls.Control(ref=ref, mpn=mpn, kind=parts["kind"], x=0.0, y=0.0, rot=0.0,
                            axis_dir=(0.0, -1.0) if parts["kind"] in ("slider", "slide_switch") else None,
                            mid=(0.0, 0.0), parts=parts)


def test_stack_gap_in_range():
    # pinned lever tops (the unit under test is compute, not parts.json) and the Task 3 two-cap layout
    ctl = [_control("RVa", "PTA3043-2015DPB104", lever_top=21.0), _control("RVb", "PTL30-15O0-105A2", lever_top=22.0),
           _control("Sa", "KC34A30.001NPS", body_top=10.0)]
    st = stack.compute(ctl, {"slider_cap": {"insert_depth": 5.0}, "slider_cap_ptl": {"insert_depth": 6.0}})
    assert st.standoff_h in stack.STANDOFF_SERIES
    face = st.standoff_h + stack.PANEL_T
    for ref in ("RVa", "RVb"):
        gap = st.cap_gap[ref]
        assert stack.GAP[0] <= gap <= stack.GAP[1], (ref, gap)
        assert math.isclose(st.protrusion[ref], ctl[0 if ref == "RVa" else 1].parts["lever_top"] - face)
    assert st.ok


def test_standoff_clears_tallest_body():
    """A body that cannot pass through its panel hole (KC34 face) sets the minimum standoff."""
    ctl = [_control("RVa", "PTA3043-2015DPB104"), _control("Sa", "KC34A30.001NPS", body_top=14.1)]
    st = stack.compute(ctl, {"insert_depth": 7.0})
    assert st.standoff_h >= 14.1
    assert st.floor_ref == "Sa"
    assert not st.ok                            # the 7 mm cap cannot keep 0.5-1.5 mm at that height
    assert any(d["ref"] == "RVa" and d["issue"] == "cap_gap" for d in st.decisions)


def test_controls_below_panel_listed():
    ctl = [_control("RVa", "PTA3043-2015DPB104"), _control("RVb", "PTL30-15O0-105A2"),
           _control("SWx", "L203011MS02Q", act_top=9.0), _control("Dx", "WP113IDT")]
    st = stack.compute(ctl, {"insert_depth": 6.0})
    below = {d["ref"] for d in st.decisions if d["issue"] == "below_panel"}
    assert {"SWx", "Dx"} <= below
    assert all(st.protrusion[r] < 0 for r in below)
    assert "RVa" not in below and "RVb" not in below


def test_standoffs_json_rules():
    """panels/standoffs.json (written by panels/tools/stack.py) keeps the Task 2 rules."""
    so = json.loads((ROOT / "panels" / "standoffs.json").read_text())
    assert 6 <= len(so) <= 8
    x0, y0, x1, y1 = 39.4, 132.4, 562.4, 234.58                 # control board Edge.Cuts
    for s in so:
        assert {"id", "x", "y", "d", "why"} <= set(s) and s["d"] == 3.2 and s["why"]
        assert x0 + stack.R_HEX <= s["x"] <= x1 - stack.R_HEX and y0 + stack.R_HEX <= s["y"] <= y1 - stack.R_HEX
        assert all(d >= stack.HJ_CLEAR for _, d in s["nearest_H_edge_to_edge"])
        assert all(d >= stack.HJ_CLEAR for _, d in s["nearest_J_courtyard"])
        assert all(d >= stack.OPEN_CLEAR for _, d in s["nearest_opening"])
        assert all(d >= min(stack.R_HEX, stack.R_HEAD) + stack.CY_MARGIN - 1e-9 for _, d in s["nearest_courtyards"])
        assert s["needs_copper_fitting"] == (s["copper_clearance"] < stack.CU_CLEAR)
