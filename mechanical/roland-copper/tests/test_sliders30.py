"""Task 5d (spec Amendment 2, ruling R48): RV10-RV25 are 30 mm Bourns parts on the original lever axis.

Checked here:
  * the original axis / mid-point recorded in holes-curated "bodies" follows from the lug holes and the drawn
    outline (re-measured on the drawing when OpenCV is available);
  * the new library footprints match the datasheets (pads, lugs, body, 30 mm travel, mid-travel point);
  * the footprints' pads match the manufacturer STEP pin tips under a proper rotation (chirality);
  * on the board (T5D_PROJ, default sh101-control) every RV10-RV25 lever mid-travel point and axis is within
    0.2 mm of its target on the original axis (rc.axes.slider_axis: RV24 moved by its recorded R48 exception,
    rc.axes.SLIDER_SHIFT; since Task 5h / Amendment 3 every other slider at RV24's level),
    with the Amendment 2 part, footprint, value and MPN in schematic and PCB; RV24 clears H6;
  * outside the RV10-RV25 blocks the PCB and the schematic are byte-identical to the last commit before Task 5d
    (git BASE_REV), and the pads keep their nets;
  * candidates.json / bom.csv / bom.md carry the three MPNs with product-page stock of 2026-11-07.
"""
import csv
import json
import math
import os
import pathlib
import re
import subprocess
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from rc.axes import SLIDER_SHIFT, axis_line_err, kicad_rotate, slider_axis  # noqa: E402
from splice import blocks_by_ref  # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import r45_control  # noqa: E402

PROJ = pathlib.Path(os.environ.get("T5D_PROJ", REPO / "sh101-control"))
BASE_REV = "573bb85"              # last commit before Task 5d (plan amendment); its board is the 5d starting point
PCB, SCH = "sh-101_control_board.kicad_pcb", "sh-101_control_board.kicad_sch"
LIBFP = REPO / "lib" / "footprints" / "sh-101.pretty"
CURATED = json.loads((ROOT / "holes-curated.json").read_text())

REFS = [f"RV{i}" for i in range(10, 26)]
PTA_FP, PTL_FP = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5", "Potentiometer_Bourns_PTL30_Single_Slide_LED"
# Amendment 2 table; values as on the service-manual sheet
PART = {}
for _r in (12, 13, 14, 15, 16, 17, 18, 19, 21, 24):
    PART[f"RV{_r}"] = ("PTA3043-2015DPB104", PTA_FP, "100kB")
for _r in (10, 11, 20):
    PART[f"RV{_r}"] = ("PTA3043-2015DPA104", PTA_FP, "100kA")
for _r in (22, 23, 25):
    PART[f"RV{_r}"] = ("PTL30-15O0-105A2", PTL_FP, "1MA")
TOL = 0.2
PTA_RV = [r for r in REFS if PART[r][1] == PTA_FP]
# Task 5h (R59): RV10 and RV18 take the 2.2 mm lug-land variant of the PTA3043 footprint (tests/test_task5h.py)
LUG_FP = "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5_Lug2.2"
SMALL_LUG = {"RV10": 2.2, "RV18": 2.2}


def board_fp(ref):
    """The footprint the board / schematic carry today (Task 5h variant for RV10 / RV18)."""
    return LUG_FP if ref in SMALL_LUG else PART[ref][1]


# ------------------------------------------------------------------------------------- text helpers
def fp_at(block):
    m = re.search(r"\n\t\t\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", block)
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)


def fab_lines(text, ind):
    """[(x0, y0, x1, y1)] of the F.Fab fp_lines of a footprint (.kicad_mod ind='\\t', board block '\\t\\t')."""
    out = []
    pat = (r"\n" + ind + r"\(fp_line\n" + ind + r"\t\(start (-?[\d.]+) (-?[\d.]+)\)\n" + ind
           + r"\t\(end (-?[\d.]+) (-?[\d.]+)\)\n(?:" + ind + r"\t[^\n]*\n)*?" + ind + r"\t\(layer \"F\.Fab\"\)")
    for m in re.finditer(pat, text):
        out.append(tuple(float(v) for v in m.groups()))
    return out


def travel_line(text, ind):
    """The F.Fab lever travel line (30 mm long) and the mid-travel tick crossing it at its middle."""
    lines = fab_lines(text, ind)
    tr = [ln for ln in lines if abs(math.dist(ln[:2], ln[2:]) - 30.0) < 1e-6]
    assert len(tr) == 1, f"expected one 30 mm F.Fab travel line, got {len(tr)}"
    x0, y0, x1, y1 = tr[0]
    mid = ((x0 + x1) / 2, (y0 + y1) / 2)
    ticks = [ln for ln in lines if abs(math.dist(((ln[0] + ln[2]) / 2, (ln[1] + ln[3]) / 2), mid)) < 1e-6
             and ln is not tr[0] and abs(math.dist(ln[:2], ln[2:]) - 2.0) < 1e-6]
    assert len(ticks) == 1, "mid-travel tick missing"
    return (x0, y0), (x1, y1), mid


def pads(text, ind):
    """[(number, x, y, net or None, mechanical)] of a footprint's pads (local coordinates)."""
    out = []
    pat = r"\n" + ind + r"\(pad \"([^\"]*)\" (?:thru_hole|np_thru_hole|smd)[^\n]*\n((?:" + ind + r"\t[^\n]*\n)*?)" + ind + r"\)"
    for m in re.finditer(pat, text):
        body = m.group(2)
        at = re.search(r"\(at (-?[\d.]+) (-?[\d.]+)", body)
        net = re.search(r'\(net "([^"]*)"\)', body)
        out.append((m.group(1), float(at.group(1)), float(at.group(2)), net.group(1) if net else None,
                    "pad_prop_mechanical" in body))
    return out


def to_board(at, pts):
    x, y, r = at
    return kicad_rotate(np.asarray(pts, float), r) + (x, y)


def sym_blocks(text):
    out = {}
    for m in re.finditer(r"\n\t\(symbol\n", text):
        i = m.start()
        j = text.find("\n\t)", i + 1) + 3
        r = re.search(r'\n\t\t\(property "Reference" "([^"]*)"', text[i:j])
        if r:
            out[r.group(1)] = text[i:j]
    return out


def prop(block, name):
    m = re.search(r'\n\t\t\(property "' + re.escape(name) + r'" "((?:[^"\\]|\\.)*)"', block)
    return m.group(1) if m else None


def base(name):
    """The working project file at BASE_REV (git show), or None without git / the commit."""
    try:
        return subprocess.run(["git", "show", f"{BASE_REV}:sh101-control/{name}"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def crtyd(block, ind):
    """F.CrtYd shapes of a footprint: [('rect', x0, y0, x1, y1) | ('circle', cx, cy, r)] (local)."""
    out = []
    for m in re.finditer(r"\n" + ind + r"\(fp_(rect|circle)\n" + ind + r"\t\((?:start|center) (-?[\d.]+) (-?[\d.]+)\)\n"
                         + ind + r"\t\(end (-?[\d.]+) (-?[\d.]+)\)\n((?:" + ind + r"\t[^\n]*\n)*?)" + ind + r"\)", block):
        if '(layer "F.CrtYd")' not in m.group(6):
            continue
        a, b, c, d = (float(m.group(k)) for k in (2, 3, 4, 5))
        out.append(("rect", a, b, c, d) if m.group(1) == "rect" else ("circle", a, b, math.dist((a, b), (c, d))))
    return out


@pytest.fixture(scope="module")
def pcb_blocks():
    return blocks_by_ref((PROJ / PCB).read_text(), set(REFS))


# ------------------------------------------------------------------------------- original axes
def test_bodies_on_lug_line_and_part_constant():
    b = CURATED["bodies"]
    T = b["along_mm"]
    assert 0.5 < T < 1.6                          # body centre towards pin 3 from the lug midpoint
    for ref in REFS:
        p = b["parts"][ref]
        (x0, y0), (x1, y1) = sorted(CURATED["lugs"][ref], key=lambda q: -q[1])
        u = np.array([x1 - x0, y1 - y0]) / math.dist((x0, y0), (x1, y1))
        assert p["direction_deg"] == pytest.approx(math.degrees(math.atan2(u[1], u[0])), abs=0.002), ref
        mid = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
        assert np.allclose(p["centre"], mid + T * u, atol=0.003), ref
        # pin 3 of the original is on the far side of the mid-point, pins 1/2 on the near side
        pins = np.array(CURATED["parts"][ref])
        assert np.dot(pins[2] - p["centre"], u) > 15 and np.dot(pins[:2].mean(0) - p["centre"], u) < -15, ref


def test_bodies_follow_the_drawing():
    """Re-measure the drawn outlines and the silk shift: the recorded mid-point is the shifted outline centre
    within the drawing scatter (along the axis 0.4 mm, across it 0.5 mm), outlines are ~38 x 7 mm."""
    pytest.importorskip("cv2")
    sys.path.insert(0, str(ROOT / "tools"))
    import slider_bodies
    m = slider_bodies.measure()
    b = CURATED["bodies"]
    assert m["shift"] == pytest.approx(b["silk_shift_mm"], abs=0.002)
    assert m["along"] == pytest.approx(b["along_mm"], abs=0.002)
    assert 0.15 < b["silk_shift_mm"][0] < 0.5 and 0.3 < b["silk_shift_mm"][1] < 0.8
    for ref in REFS:
        p, rec = m["parts"][ref], b["parts"][ref]
        L, W = p["rect_size"]
        assert 37.4 < L < 38.6 and 6.0 < W < 7.5, (ref, L, W)
        assert abs(p["rect_along"] - b["along_mm"]) < 0.4, (ref, p["rect_along"])
        assert abs(p["rect_lateral"]) < 0.5, (ref, p["rect_lateral"])
        assert abs(p["pinpair_lateral"]) < 0.25, ref
        assert np.allclose(p["centre"], rec["centre"], atol=0.003), ref


def test_centre_near_pin_span_midpoint(pcb_blocks):
    """Independent of the silk outline: the original mid-point and the placed mid-travel point (less the
    recorded R48 exception shift) are within 0.4 mm, along the axis, of the original pin-span midpoint
    (pin 1/2 pair centre .. pin 3)."""
    for ref in REFS:
        pins = np.array(CURATED["parts"][ref])
        span_mid = (pins[:2].mean(0) + pins[2]) / 2
        ax = slider_axis(ref, CURATED)
        u = np.array([math.cos(math.radians(ax["direction"])), math.sin(math.radians(ax["direction"]))])
        assert abs(np.dot(np.array(ax["centre"]) - span_mid, u)) <= 0.4, ref
        a, b, mid = travel_line(pcb_blocks[ref], "\t\t")
        M = to_board(fp_at(pcb_blocks[ref]), [mid])[0] - ax["shift"] * u
        assert abs(np.dot(M - span_mid, u)) <= 0.4, ref


# ------------------------------------------------------------------------------- library footprints
def test_pta3043_footprint_matches_datasheet():
    text = (LIBFP / f"{PTA_FP}.kicad_mod").read_text()
    p = {(n, x, y) for n, x, y, _, mech in pads(text, "\t") if not mech}
    assert p == {("1", 0, 0), ("2", 0, 3.5), ("3", 43.5, 0)}
    lugs = sorted((x, y) for n, x, y, _, mech in pads(text, "\t") if mech and n == "")
    assert lugs == sorted([(5.35, -2.5), (38.15, -2.5), (4.15, 6.0), (39.35, 6.0)])   # C 32.8 / D 35.2, rows 8.5
    assert all(n == "" for n, *_r, mech in pads(text, "\t") if mech)
    (x0, y0), (x1, y1), mid = travel_line(text, "\t")
    assert mid == pytest.approx((21.75, 1.75)) and y0 == y1
    assert '(start -0.75 -2.75)\n\t\t(end 44.25 6.25)' in text           # body 45 x 9 on the F.Fab rect
    # Task 5e: the model is the homemade 15 mm DP-lever STEP in the footprint frame (tests/test_footprints_5e.py)
    assert "sh101_made/PTA3043-2015DP.step" in text and (REPO / "lib/3dmodels/sh101_made/PTA3043-2015DP.step").exists()


def test_ptl30_footprint_matches_datasheet():
    text = (LIBFP / f"{PTL_FP}.kicad_mod").read_text()
    allp = pads(text, "\t")
    assert {(n, x, y) for n, x, y, *_ in allp if n} == {("2", 0, -2.5), ("1", 0, 0), ("3", 40, 0)}
    assert sorted((x, y) for n, x, y, *_ in allp if not n) == [(0, 2.5), (0, 5), (40, 5)]   # L, E, B: no net
    (x0, y0), (x1, y1), mid = travel_line(text, "\t")
    assert mid == pytest.approx((20.0, 1.25)) and y0 == y1
    assert '(start -2.5 -3.25)\n\t\t(end 42.5 5.75)' in text             # body 45 x 9
    assert "PTL30-15O0-105A2.STEP" in text


# Pin tips of the manufacturer STEP models in lib/3dmodels/Potentiometer_THT.3dshapes, model frame (x along the
# body, z across it; y = up, pins point to -y).  Measured by listing the CARTESIAN_POINTs at the pin-tip levels
# (PTL y = -4.0 / -3.85) and taking each pin's (x, z) box centre.  Task 5e: the PTA3043 footprint now carries the
# homemade STEP sh101_made/PTA3043-2015DP.step (built from Bourns' PTA3043-2010CIB104 STEP, whose chirality was
# checked here in Task 5d) in the footprint's own frame; its pins vs pads: tests/test_footprints_5e.py.
STEP_TIPS = {
    PTL_FP: ("PTL30-15O0-105A2.STEP", -3.85,
             [(-20.0, -3.75), (-20.0, -1.25), (-20.0, 1.25), (-20.0, 3.75), (20.0, -1.25), (20.0, 3.75)], []),
}


@pytest.mark.parametrize("fp", [PTL_FP])
def test_footprint_chirality_matches_step(fp):
    """The model offset/rotate of the footprint (rotate -90 about x: model y -> board up, model z -> board +y,
    a proper rotation, checked in the Task 5d renders) puts the STEP pin tips on the pads; the mirror image does
    not.  The hard-coded tips are re-checked against the STEP points."""
    step, ytip, tips, tabs = STEP_TIPS[fp]
    pts = np.array([[float(v) for v in m.group(1).split(",")] for m in
                    re.finditer(r"CARTESIAN_POINT \( 'NONE',\s*\(([^)]*)\)",
                                (REPO / "lib/3dmodels/Potentiometer_THT.3dshapes" / step).read_text(errors="ignore"))])
    low = pts[pts[:, 1] < -1.0]
    for x, z in tips + tabs:
        near = low[(np.abs(low[:, 0] - x) <= 0.3) & (np.abs(low[:, 2] - z) <= 0.45)]
        assert len(near) >= 2 and near[:, 1].min() <= (ytip if (x, z) in tips else -2.5) + 1e-6, (step, x, z)
    text = (LIBFP / f"{fp}.kicad_mod").read_text()
    m = re.search(r"\(offset\n\t\t\t\(xyz (-?[\d.]+) (-?[\d.]+) (-?[\d.]+)\)", text)
    assert "(rotate\n\t\t\t(xyz -90 0 0)" in text
    ox, oy = float(m.group(1)), -float(m.group(2))          # KiCad model offset y is "up" = -footprint y
    holes = sorted((round(x, 3), round(y, 3)) for n, x, y, _, mech in pads(text, "\t") if n or not mech)
    lugs = sorted((round(x, 3), round(y, 3)) for n, x, y, _, mech in pads(text, "\t") if mech)
    proper = sorted((round(ox + x, 3), round(oy + z, 3)) for x, z in tips)
    mirror = sorted((round(ox + x, 3), round(oy - z, 3)) for x, z in tips)
    assert proper == holes and mirror != holes
    assert sorted((round(ox + x, 3), round(oy + z, 3)) for x, z in tabs) == lugs


# ------------------------------------------------------------------------------- board placement
def test_placed_on_original_axis(pcb_blocks):
    for ref in REFS:
        blk = pcb_blocks[ref]
        mpn, fp, _ = PART[ref]
        assert blk.startswith(f'\n\t(footprint "sh-101:{board_fp(ref)}"'), ref
        at = fp_at(blk)
        a, b, mid = travel_line(blk, "\t\t")
        A, B, M = to_board(at, [a, b, mid])
        ax = slider_axis(ref, CURATED)
        assert math.dist(M, ax["target"]) <= TOL, (ref, M, ax["target"])
        assert axis_line_err(ax["centre"], ax["direction"], M, B - A) <= TOL, ref
        # pin 3 at the original pin-3 end (lever "up" = towards pin 3, as on the original)
        P = {n: to_board(at, [(x, y)])[0] for n, x, y, *_ in pads(blk, "\t\t") if n}
        orig3 = np.array(CURATED["parts"][ref][2])
        assert np.linalg.norm(P["3"] - orig3) < np.linalg.norm(P["1"] - orig3), ref
        # pin 1 / wiper order: original pin 1 lower-RIGHT, wiper lower-LEFT (copper evidence, ORIG_HOLE in
        # tools/apply_sliders30.py); the PTA3043 is the mirror image (crossing), the PTL30 keeps the order
        if fp == PTA_FP:
            assert P["1"][0] < P["2"][0], ref
        else:
            assert P["2"][0] < P["1"][0], ref


def test_r48_exception_is_rv24_only():
    """User decision 2026-11-07: RV24 1.14 mm towards pin 1 (clears H6), the one typed shift.  Since Task 5h
    (Amendment 3) every other slider sits at RV24's level, its shift computed from it (tests/test_task5h.py)."""
    assert SLIDER_SHIFT == {"RV24": -1.14}
    ax = slider_axis("RV24", CURATED)
    pins = np.array(CURATED["parts"]["RV24"])
    to3 = np.dot(np.array(ax["target"]) - ax["centre"], pins[2] - pins[:2].mean(0))
    assert math.dist(ax["target"], ax["centre"]) == pytest.approx(1.14, abs=1e-9) and to3 < 0


def test_rv_courtyards_clear_mounting_holes(pcb_blocks):
    """No RV10-RV25 courtyard overlaps a courtyard of the fixed mounting holes H1-H7 (RV24 vs H6 in particular)."""
    text = (PROJ / PCB).read_text()
    holes = blocks_by_ref(text, {f"H{i}" for i in range(1, 8)})
    circles = []
    for h, blk in holes.items():
        hx, hy, _ = fp_at(blk)
        for kind, cx, cy, r in crtyd(blk, "\t\t"):
            circles.append((h, hx + cx, hy + cy, r))
    assert any(h == "H6" for h, *_ in circles)
    for ref in REFS:
        at = fp_at(pcb_blocks[ref])
        (kind, *rect), = crtyd(pcb_blocks[ref], "\t\t")
        corners = to_board(at, [(rect[0], rect[1]), (rect[2], rect[3])])
        x0, y0 = corners.min(0)
        x1, y1 = corners.max(0)
        for h, cx, cy, r in circles:
            d = math.hypot(max(x0 - cx, 0, cx - x1), max(y0 - cy, 0, cy - y1))
            assert d > r, (ref, h, d, r)


def test_lug_lands_clear_resistor_pads(pcb_blocks):
    """PTA3043 lug land 2.5 mm (0.4 mm ring on 1.7): >= 0.4 mm from the R184 / R185 / R190 pads (Task 5d fix 1);
    Task 5h: RV10 / RV18 2.2 mm (0.25 mm ring), R14 joins the list (RV10's lug)."""
    text = (PROJ / PCB).read_text()
    res = blocks_by_ref(text, {"R184", "R185", "R190", "R14"})
    rpads = []
    for r, blk in res.items():
        at = fp_at(blk)
        for n, x, y, *_ in pads(blk, "\t\t"):
            assert '(size 1.6 1.6)' in blk
            rpads.append(to_board(at, [(x, y)])[0])
    for ref in PTA_RV:
        blk = pcb_blocks[ref]
        land = SMALL_LUG.get(ref, 2.5)
        assert blk.count(f"(size {land:g} {land:g})\n\t\t\t(drill 1.7)") == 4 and "(size 2.7 2.7)" not in blk, ref
        at = fp_at(blk)
        for n, x, y, _, mech in pads(blk, "\t\t"):
            if mech:
                q = to_board(at, [(x, y)])[0]
                gap = min(np.linalg.norm(q - rp) for rp in rpads) - land / 2 - 0.8
                assert gap >= 0.4, (ref, gap)


def test_fields_schematic_and_pcb(pcb_blocks):
    syms = sym_blocks((PROJ / SCH).read_text())
    for ref in REFS:
        mpn, fp, value = PART[ref]
        s, f = syms[ref], pcb_blocks[ref]
        assert prop(s, "Footprint") == f"sh-101:{board_fp(ref)}", ref
        assert prop(s, "MPN") == mpn and prop(f, "MPN") == mpn, ref
        assert prop(s, "Value") == value and prop(f, "Value") == value, ref
        assert prop(s, "Description") == prop(f, "Description") and "30 mm travel" in prop(s, "Description"), ref
        assert prop(s, "Datasheet") == prop(f, "Datasheet"), ref
        assert '(lib_id "Device:R_Potentiometer")' in s, ref


# ------------------------------------------------------------------------------- nothing else changed
needs_base = pytest.mark.skipif(base(PCB) is None, reason=f"needs git and commit {BASE_REV}")


# replaced after Task 5d: S2/S3 by Task 9c fix round 2 (R55, tools/apply_s23.py) and Task 5e (KC34 per G510460);
# RV9, S6, S7, SW4, SW5 by Task 5e (3D model entries only; the RV10-RV25 blocks are compared as a whole anyway);
# Task 5f: those five again plus C63 / C64 (model, descr and fields; tests/test_task5f.py); Task 5g: S2 / S3 Grayhill
LATER_BLOCKS = ("S2", "S3", "RV9", "S6", "S7", "SW4", "SW5", "C63", "C64", "C61",
                "R185")                         # Task 5h: R185 along its axis (RV18's lug, R59)


@needs_base
def test_pcb_identical_outside_rv_blocks(pcb_blocks):
    import apply_5h                             # Task 5h: J7 / J8 / J20 deleted - taken out of the base as well
    # Task 13 replaced the copper of the working PCB, so this reads Task 5h's own board (same as R71)
    new = subprocess.run(["git", "show", f"6b9c8f2:sh101-control/{PCB}"], cwd=ROOT, check=True, capture_output=True,
                         text=True).stdout
    old = apply_5h.remove_pcb(base(PCB))[0]
    ob = blocks_by_ref(old, set(REFS) | set(LATER_BLOCKS))
    nb = blocks_by_ref(new, set(REFS) | set(LATER_BLOCKS))
    for ref in tuple(REFS) + LATER_BLOCKS:
        assert old.count(ob[ref]) == 1 and new.count(nb[ref]) == 1
        old, new = old.replace(ob[ref], f"<{ref}>"), new.replace(nb[ref], f"<{ref}>")
    assert old == new


@needs_base
def test_pads_keep_their_nets(pcb_blocks):
    ob = blocks_by_ref(base(PCB), set(REFS))
    for ref in REFS:
        before = {n: net for n, _, _, net, _ in pads(ob[ref], "\t\t") if n}
        if (ref, "1") in r45_control.NETS:                                # R45, 16 December 2026
            was, now = r45_control.NETS[ref, "1"]
            assert before["1"] == was, ref
            before["1"] = now
        after = pads(pcb_blocks[ref], "\t\t")
        assert {n: net for n, _, _, net, _ in after if n} == before, ref
        assert all(net is None for n, _, _, net, _ in after if not n), ref
        for key in ("path", "sheetfile"):
            want = re.search(r"\n\t\t\(" + key + r' "[^"]*"\)', ob[ref]).group(0)
            assert want in pcb_blocks[ref], (ref, key)
        assert re.search(r'\n\t\t\(uuid "[^"]*"\)', ob[ref]).group(0) in pcb_blocks[ref], ref


# fields changed after Task 5d by Task 5f: MPN of RV9, S6, S7, SW4, SW5; MPN, Description and Datasheet of C63, C64
# (tests/test_task5f.py); Task 5g: Footprint, MPN, Description, Datasheet of S2 / S3 (tests/test_task5g.py)
LATER_SYMBOLS = ("RV9", "S6", "S7", "SW4", "SW5", "C63", "C64", "C61", "S2", "S3")    # + C61 lying (C2)


@needs_base
def test_schematic_changes_only_rv_fields():
    import apply_5h                             # Task 5h: J7 / J8 / J20, labels, note - taken out of the base as well
    o_text, n_text = apply_5h.remove_sch(base(SCH))[0], r45_control.undo_sch((PROJ / SCH).read_text())
    old, new = sym_blocks(o_text), sym_blocks(n_text)
    for ref in LATER_SYMBOLS:
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
    for ref in REFS:
        o_text, n_text = o_text.replace(old[ref], f"<{ref}>"), n_text.replace(new[ref], f"<{ref}>")
        blank = lambda t: re.sub(r'(\n\t\t\(property "(?:Footprint|Value|Description|Datasheet|MPN)" )"[^"]*"',  # noqa: E731
                                 r'\1""', t)
        assert blank(old[ref]) == blank(new[ref]), ref
    assert o_text == n_text


# ------------------------------------------------------------------------------- BOM
def test_bom_carries_the_three_parts():
    cands = [c for c in json.loads((ROOT / "candidates.json").read_text()) if c["group"] == "RV10-25"]
    for ref in REFS:
        mpn = PART[ref][0]
        for rank in ("main", "alt"):
            hit = [c for c in cands if ref in c["refs"] and c["rank"] == rank]
            assert len(hit) == 1 and hit[0]["mpn"] == mpn, (ref, rank)
    for c in cands:
        assert c["checked"] == "2026-11-07" and int(c["stock"]) > 0 and c["travel_mm"] == 30, c["mpn"]
        assert "product page" in c["stock_source"] and c["distributor"] in ("Mouser", "DigiKey"), c["mpn"]
        assert "/ProductDetail/" in c["url"] or "/products/detail/" in c["url"], c["mpn"]
    with (ROOT / "bom.csv").open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["group"] == "RV10-25"]
    assert {(r["mpn"], r["rank"], r["stock"]) for r in rows} == {(c["mpn"], c["rank"], str(c["stock"])) for c in cands}
    md = (ROOT / "bom.md").read_text()
    for c in cands:
        assert c["mpn"] in md and f"{c['stock']:,}".replace(",", " ") in md, c["mpn"]
