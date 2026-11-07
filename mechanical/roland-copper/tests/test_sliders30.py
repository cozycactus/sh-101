"""Task 5d (spec Amendment 2, ruling R48): RV10-RV25 are 30 mm Bourns parts on the original lever axis.

Checked here:
  * the original axis / mid-point recorded in holes-curated "bodies" follows from the lug holes and the drawn
    outline (re-measured on the drawing when OpenCV is available);
  * the new library footprints match the datasheets (pads, lugs, body, 30 mm travel, mid-travel point);
  * on the board (T5D_PROJ, default sh101-control) every RV10-RV25 lever mid-travel point and axis is within
    0.2 mm of the original's, with the Amendment 2 part, footprint, value and MPN in schematic and PCB;
  * outside the RV10-RV25 blocks the PCB and the schematic are byte-identical to the copy before Task 5d
    (T5D_BEFORE, default before/task5d; skipped when missing), and the pads keep their nets;
  * candidates.json / bom.csv / bom.md carry the three MPNs with product-page stock of 2026-11-07.
"""
import csv
import json
import math
import os
import pathlib
import re
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from rc.axes import axis_line_err, kicad_rotate, slider_axis  # noqa: E402
from splice import blocks_by_ref  # noqa: E402

PROJ = pathlib.Path(os.environ.get("T5D_PROJ", REPO / "sh101-control"))
BEFORE = pathlib.Path(os.environ.get("T5D_BEFORE", ROOT / "before" / "task5d"))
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
    assert "PTA3043-2010CIB104.STEP" in text and (REPO / "lib/3dmodels/Potentiometer_THT.3dshapes/PTA3043-2010CIB104.STEP").exists()


def test_ptl30_footprint_matches_datasheet():
    text = (LIBFP / f"{PTL_FP}.kicad_mod").read_text()
    allp = pads(text, "\t")
    assert {(n, x, y) for n, x, y, *_ in allp if n} == {("2", 0, -2.5), ("1", 0, 0), ("3", 40, 0)}
    assert sorted((x, y) for n, x, y, *_ in allp if not n) == [(0, 2.5), (0, 5), (40, 5)]   # L, E, B: no net
    (x0, y0), (x1, y1), mid = travel_line(text, "\t")
    assert mid == pytest.approx((20.0, 1.25)) and y0 == y1
    assert '(start -2.5 -3.25)\n\t\t(end 42.5 5.75)' in text             # body 45 x 9
    assert "PTL30-15O0-105A2.STEP" in text


# ------------------------------------------------------------------------------- board placement
def test_placed_on_original_axis(pcb_blocks):
    for ref in REFS:
        blk = pcb_blocks[ref]
        mpn, fp, _ = PART[ref]
        assert blk.startswith(f'\n\t(footprint "sh-101:{fp}"'), ref
        at = fp_at(blk)
        a, b, mid = travel_line(blk, "\t\t")
        A, B, M = to_board(at, [a, b, mid])
        ax = slider_axis(ref, CURATED)
        assert math.dist(M, ax["centre"]) <= TOL, (ref, M, ax["centre"])
        assert axis_line_err(ax["centre"], ax["direction"], M, B - A) <= TOL, ref
        # pin 3 at the original pin-3 end (lever "up" = towards pin 3, as on the original)
        P = {n: to_board(at, [(x, y)])[0] for n, x, y, *_ in pads(blk, "\t\t") if n}
        orig3 = np.array(CURATED["parts"][ref][2])
        assert np.linalg.norm(P["3"] - orig3) < np.linalg.norm(P["1"] - orig3), ref


def test_fields_schematic_and_pcb(pcb_blocks):
    syms = sym_blocks((PROJ / SCH).read_text())
    for ref in REFS:
        mpn, fp, value = PART[ref]
        s, f = syms[ref], pcb_blocks[ref]
        assert prop(s, "Footprint") == f"sh-101:{fp}", ref
        assert prop(s, "MPN") == mpn and prop(f, "MPN") == mpn, ref
        assert prop(s, "Value") == value and prop(f, "Value") == value, ref
        assert prop(s, "Description") == prop(f, "Description") and "30 mm travel" in prop(s, "Description"), ref
        assert prop(s, "Datasheet") == prop(f, "Datasheet"), ref
        assert '(lib_id "Device:R_Potentiometer")' in s, ref


# ------------------------------------------------------------------------------- nothing else changed
needs_before = pytest.mark.skipif(not (BEFORE / PCB).exists(), reason=f"needs {BEFORE}")


@needs_before
def test_pcb_identical_outside_rv_blocks(pcb_blocks):
    old, new = (BEFORE / PCB).read_text(), (PROJ / PCB).read_text()
    ob = blocks_by_ref(old, set(REFS))
    for ref in REFS:
        assert old.count(ob[ref]) == 1 and new.count(pcb_blocks[ref]) == 1
        old, new = old.replace(ob[ref], f"<{ref}>"), new.replace(pcb_blocks[ref], f"<{ref}>")
    assert old == new


@needs_before
def test_pads_keep_their_nets(pcb_blocks):
    ob = blocks_by_ref((BEFORE / PCB).read_text(), set(REFS))
    for ref in REFS:
        before = {n: net for n, _, _, net, _ in pads(ob[ref], "\t\t") if n}
        after = pads(pcb_blocks[ref], "\t\t")
        assert {n: net for n, _, _, net, _ in after if n} == before, ref
        assert all(net is None for n, _, _, net, _ in after if not n), ref
        for key in ("path", "sheetfile"):
            want = re.search(r"\n\t\t\(" + key + r' "[^"]*"\)', ob[ref]).group(0)
            assert want in pcb_blocks[ref], (ref, key)
        assert re.search(r'\n\t\t\(uuid "[^"]*"\)', ob[ref]).group(0) in pcb_blocks[ref], ref


@needs_before
def test_schematic_changes_only_rv_fields():
    old, new = sym_blocks((BEFORE / SCH).read_text()), sym_blocks((PROJ / SCH).read_text())
    o_text, n_text = (BEFORE / SCH).read_text(), (PROJ / SCH).read_text()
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
