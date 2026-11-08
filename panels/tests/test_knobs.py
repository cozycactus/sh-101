"""Task 3: slider caps and knobs (panels/knobs.json), the panel stack at face 11.6 (Ruling P5 with the JLCPCB 1.6 mm panel) and the clearance of every
top-side part under the panel (panels/clearance.json)."""
import json
import math
from pathlib import Path

import pytest

import controls
import stack

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
KNOBS_PATH = ROOT / "panels" / "knobs.json"
CLEARANCE_PATH = ROOT / "panels" / "clearance.json"
MIN_GAP = 1.0                               # brief step 1: caps / knobs at least 1.0 mm apart
ENTRY_FIELDS = {"mpn", "maker", "distributor", "url", "stock", "date", "fits", "body_w", "body_l", "h", "insert_depth",
                "step"}


@pytest.fixture(scope="module")
def knobs():
    return json.loads(KNOBS_PATH.read_text())


@pytest.fixture(scope="module")
def ctl():
    return controls.read_controls(PCB, plan=controls.load_plan())


def _shapely():
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    return Point, Polygon, unary_union


def cap_of(c, knobs):
    return knobs["slider_cap_ptl"] if c.mpn.startswith("PTL") and knobs.get("slider_cap_ptl") else knobs["slider_cap"]


def cap_rect(c, cap, s):
    """Cap outline on the panel with the lever s mm from mid-travel (cap length along the travel axis)."""
    _, Polygon, _ = _shapely()
    ax = c.axis_dir
    n = (-ax[1], ax[0])
    cx, cy = c.mid[0] + s * ax[0], c.mid[1] + s * ax[1]
    hl, hw = cap["body_l"] / 2, cap["body_w"] / 2
    return Polygon([(cx + a * hl * ax[0] + b * hw * n[0], cy + a * hl * ax[1] + b * hw * n[1])
                    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def cap_sweep(c, cap):
    """Area the cap covers over the full travel (both extreme positions and everything between)."""
    t = c.parts["travel"] / 2
    return cap_rect(c, cap, -t).union(cap_rect(c, cap, t)).convex_hull


def _bought(key, e):
    assert ENTRY_FIELDS <= set(e), (key, ENTRY_FIELDS - set(e))
    assert e["distributor"] in ("Mouser", "DigiKey", "LCSC")
    assert isinstance(e["stock"], int) and e["stock"] > 0, key
    assert e["date"] == "2026-11-07"
    assert e["fits"]
    assert (ROOT / e["step"]).is_file(), e["step"]
    assert str(e["step"]).startswith("lib/3dmodels/sh101_made/knobs/")


def test_knobs_json_entries(knobs):
    """Knobs from Mouser / DigiKey / LCSC; the slider caps are printed at JLC3DP (spec Amendment 2, the one exception
    in CLAUDE.md), with the Davies caps kept as their recorded fallback."""
    assert set(knobs) >= {"slider_cap", "slider_cap_ptl", "knob_rotary", "knob_tune"}
    for key in ("knob_rotary", "knob_tune"):
        _bought(key, knobs[key])
    for key in ("slider_cap", "slider_cap_ptl"):
        e = knobs[key]
        assert ENTRY_FIELDS <= set(e), (key, ENTRY_FIELDS - set(e))
        assert e["maker"].startswith("printed") and e["distributor"] == "JLC3DP" and e["stock"] == "made to order"
        assert e["date"] == "2026-11-07" and e["fits"]
        assert (ROOT / e["step"]).is_file() and str(e["step"]).startswith("lib/3dmodels/sh101_made/knobs/")
        _bought(key + ".fallback", e["fallback"])


def test_caps_do_not_collide(ctl, knobs):
    """Neighbouring caps keep >= 1.0 mm over the full travel (any combination of positions, both extremes)."""
    sliders = [c for c in ctl if c.kind == "slider"]
    assert len(sliders) == 16
    sweeps = {c.ref: cap_sweep(c, cap_of(c, knobs)) for c in sliders}
    worst = min((sweeps[a.ref].distance(sweeps[b.ref]), a.ref, b.ref)
                for i, a in enumerate(sliders) for b in sliders[i + 1:])
    assert worst[0] >= MIN_GAP, worst
    # the brief's wording: the gap across the travel axis at the pitch, at both extremes of the travel
    xs = sorted(sliders, key=lambda c: c.mid[0])
    for a, b in zip(xs, xs[1:]):
        t = a.parts["travel"] / 2
        for sa in (-t, t):
            for sb in (-t, t):
                d = cap_rect(a, cap_of(a, knobs), sa).distance(cap_rect(b, cap_of(b, knobs), sb))
                assert d >= MIN_GAP, (a.ref, b.ref, sa, sb, d)


def test_knobs_clear_neighbours(ctl, knobs):
    """S2, S3 (knob_rotary) and RV9 (knob_tune) clear every cap sweep, every slide-switch actuator path and each other."""
    Point, Polygon, unary_union = _shapely()
    sliders = [c for c in ctl if c.kind == "slider"]
    caps = unary_union([cap_sweep(c, cap_of(c, knobs)) for c in sliders])
    acts = []
    for c in ctl:
        if c.kind == "slide_switch":
            e, ax = c.parts, c.axis_dir
            ln, wd = e["travel"] + e["act_w"], e["act_t"]
            n = (-ax[1], ax[0])
            acts.append(Polygon([(c.mid[0] + a * ax[0] * ln / 2 + b * n[0] * wd / 2, c.mid[1] + a * ax[1] * ln / 2
                                  + b * n[1] * wd / 2) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]))
    acts = unary_union(acts)
    knob = {c.ref: Point(c.mid).buffer(knobs["knob_tune" if c.kind == "pot_rotary" else "knob_rotary"]["body_w"] / 2, 64)
            for c in ctl if c.kind in ("rotary", "pot_rotary")}
    assert set(knob) == {"S2", "S3", "RV9"}
    for ref, k in knob.items():
        assert k.distance(caps) >= MIN_GAP, (ref, k.distance(caps))
        assert k.distance(acts) >= MIN_GAP, (ref, k.distance(acts))
        for other, k2 in knob.items():
            if other != ref:
                assert k.distance(k2) >= MIN_GAP, (ref, other)


def test_caps_fit_their_levers(ctl, knobs):
    """Printed caps (Task 7): the lever tip bottoms in the bore (seat = bore depth), the bore clears the lever across
    and along the travel by the print tolerance (crush ribs grip; test_printed_caps.py has the details); the Davies
    fallback keeps its drawing-based seat; every cap hides its panel slot over the whole travel."""
    by_mpn = {c.mpn: c for c in ctl if c.kind == "slider"}
    for key, mpn in (("slider_cap", "PTA3043-2015DPB104"), ("slider_cap_ptl", "PTL30-15O0-105A2")):
        e, cap = by_mpn[mpn].parts, knobs[key]
        assert cap["insert_depth"] == cap["slot_depth"]
        assert cap["slot_w"] >= e["lever_t"] + 2 * 0.3 and cap["slot_len"] >= e["lever_w"] - 0.2 + 2 * 0.3
    pta = by_mpn["PTA3043-2015DPB104"].parts
    fb = knobs["slider_cap"]["fallback"]
    assert pta["lever_tip_w"] <= fb["slot_len"] <= pta["lever_w"] + 0.2 and fb["slot_w"] >= pta["lever_t"]
    # tapered DP blade: the Davies 1300-F stops where the blade is as wide as the slot, or at the slot bottom
    wedge = (fb["slot_len"] - pta["lever_tip_w"]) / (pta["lever_w"] - pta["lever_tip_w"]) * pta["lever_taper_len"]
    assert math.isclose(fb["insert_depth"], min(fb["slot_depth"], wedge), abs_tol=0.05)
    for c in ctl:
        if c.kind != "slider":
            continue
        e, k = c.parts, cap_of(c, knobs)
        slot_len, slot_w = e["travel"] + e["lever_w"] + 1.0, e["lever_t"] + 0.6       # Ruling P2
        assert e["travel"] / 2 + k["body_l"] / 2 >= slot_len / 2 + 1.0, c.ref         # slot end covered at both extremes
        assert k["body_w"] >= slot_w + 2.0, c.ref


def test_stack_at_face_11_6(ctl, knobs):
    """JLCPCB aluminium 1.6 mm (USER 2026-11-07): face 10.0 + 1.6 = 11.6 (was 12.0 with PCBWay 2.0 mm)."""
    st = stack.compute(ctl, knobs)
    assert stack.PANEL_T == 1.6
    assert st.standoff_h == 10.0 and st.face == pytest.approx(11.6)
    assert st.ok, [d for d in st.decisions]
    for c in ctl:
        if c.kind == "slider":
            assert stack.GAP[0] <= st.cap_gap[c.ref] <= stack.GAP[1], c.ref
        else:
            assert st.protrusion[c.ref] > 0, c.ref                  # everything stands above the face
    assert st.protrusion["D36"] == pytest.approx(0.8) and st.protrusion["D37"] == pytest.approx(0.8)
    assert set(st.knob_seat) == {"S2", "S3", "RV9"}
    for ref, s in st.knob_seat.items():
        assert s["range"][0] <= s["h"] <= s["range"][1], ref
    assert stack.standoff_mpn(10.0) == "970100321"


def test_stack_json_written(ctl, knobs):
    sj = json.loads((ROOT / "panels" / "stack.json").read_text())
    assert sj["ok"] is True and sj["face"] == pytest.approx(11.6) and sj["standoff"]["h"] == 10.0
    assert sj["panel_t"] == 1.6 and all(g == pytest.approx(1.0) for g in sj["cap_gap"].values())   # P10
    assert sj["standoff"]["mpn"] == "970100321"
    assert sj["cap"]["slider_cap"]["mpn"] == knobs["slider_cap"]["mpn"]
    assert sj["controls"][0].get("board_mpn") is not None or sj["controls"][0]["ref"].startswith("D")


def test_every_top_side_part_clears_the_panel():
    """panels/clearance.json (panels/tools/clearance.py): every F-side part, at the seated height of its BOM part
    (datasheet / product page), stays >= 0.5 mm under the panel underside (10.0); parts that pass through the panel
    are exempt; C61 (ECE-A1HN100U, 6.3 x 11.2) is checked lying on its side (Ruling C2), with the standing collision
    kept as its history."""
    cj = json.loads(CLEARANCE_PATH.read_text())
    assert cj["underside"] == 10.0 and cj["min_clearance"] == 0.5
    assert cj["collisions"] == [], cj["collisions"]
    refs = {p["ref"]: p for p in cj["parts"]}
    c61 = refs["C61"]
    assert c61["mpn"] == "ECE-A1HN100U" and c61["fpid"] == "C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying"
    assert c61["status"] == "checked" and c61["top"] == 6.8 and "Ruling C2" in c61["source"]
    assert c61["history"]["top"] == 11.2 and c61["history"]["clearance"] < 0              # standing it would hit the panel
    assert refs["C63"]["mpn"] == "EEA-GA1H2R2" and refs["C64"]["mpn"] == "ESS105M050AB2AA"   # 4 x 7 mm (bom.md)
    plan = controls.load_plan()
    for ref in plan["mpn"]:                                   # nothing planned that the board already carries
        assert refs[ref]["mpn"] == plan["mpn"][ref]
    for p in cj["parts"]:
        assert p["status"] in ("checked", "passes_panel", "planned_replacement"), p             # no model-only heights
        assert not p["source"].startswith("3D model"), p
        if p["status"] == "passes_panel":
            assert p["why"], p
        else:
            assert cj["underside"] - p["top"] >= cj["min_clearance"] - 1e-9, p
    text = PCB.read_text()
    so = {f"SO{i}" for i in range(1, 9)}                      # SO1-SO8: bare mounting holes (Task 13), no body height
    f_side = {fp.ref for fp in controls.footprints(text) if fp.layer == "F.Cu"} - so
    assert f_side == set(refs), f_side ^ set(refs)


def _synthetic_fps(tmp_path, blocks):
    p = tmp_path / "syn.kicad_pcb"
    p.write_text('(kicad_pcb\n\t(version 20260206)' + "".join(
        f'\n\t(footprint "{fpid}"\n\t\t(layer "F.Cu")\n\t\t(at {x} 100)\n\t\t(property "Reference" "{ref}"'
        f'\n\t\t\t(at 0 0 0)\n\t\t)\n\t)' for ref, fpid, x in blocks) + "\n)\n")
    return controls.footprints(p.read_text())


def test_clearance_uses_bom_height_not_model(tmp_path):
    """Synthetic: a part whose BOM (datasheet) height exceeds its 3D model height is caught; a part without a datasheet
    height falls back to its model and is marked; a part with neither is a collision."""
    import clearance
    fps = _synthetic_fps(tmp_path, [("C99", "Capacitor_THT:C_Radial_D6.3mm_H7.0mm_P2.50mm", 10),
                                    ("C98", "Capacitor_THT:C_Radial_D6.3mm_H7.0mm_P2.50mm", 20),
                                    ("R99", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal", 30),
                                    ("X99", "Misc:Thing", 40)])
    parts = controls.load_parts()
    bom = {"C99": "ECE-A1HN100U", "C98": "NO-DATASHEET-PART", "R99": "MFR-25FBF52-10K"}
    model = {"C99": 7.0, "C98": 7.0, "R99": 2.5}
    rows, collisions, planned, lower = clearance.assess_rows(
        fps, ctl={}, plan_comp={}, board_mpns={}, bom=bom, parts=parts,
        model_fn=lambda fp: (model.get(fp.ref), "fake.step" if fp.ref in model else None), underside=10.0)
    by = {r["ref"]: r for r in rows}
    assert by["C99"]["top"] == 11.2 and by["C99"]["model_top"] == 7.0 and by["C99"]["status"] == "checked"
    assert any(c.startswith("C99") for c in collisions)                  # 11.2 > 10.0 - 0.5, although the model is 7.0
    assert any(s.startswith("C99") for s in lower)
    assert by["C98"]["status"] == "model_only" and "MARKED" in by["C98"]["why"] and by["C98"]["top"] == 7.0
    assert by["R99"]["top"] == 2.4 and by["R99"]["source"].startswith("parts.json MFR-25FBF52")   # family entry
    assert by["X99"]["status"] == "unknown" and any(c.startswith("X99") for c in collisions)
    # a planned replacement is checked at its planned height and reports the part it replaces
    parts_p = dict(parts, **{"PLANNED-LOW-X": {"kind": "component", "h": 9.0, "planned": True, "source": "test"}})
    rows, collisions, planned, _ = clearance.assess_rows(
        fps[:1], ctl={}, plan_comp={"C99": "PLANNED-LOW-X"}, board_mpns={}, bom=bom, parts=parts_p,
        model_fn=lambda fp: (7.0, "fake.step"), underside=10.0)
    assert rows[0]["status"] == "planned_replacement" and rows[0]["replaces"]["mpn"] == "ECE-A1HN100U"
    assert collisions == [] and planned and planned[0].startswith("C99")
    # an MPN@footprint entry (the mounting sets the height) wins for that footprint and keeps the plain height as history
    lying = _synthetic_fps(tmp_path, [("C97", "sh-101:C_Radial_D6.3mm_L11.2mm_P2.50mm_Lying", 50)])
    rows, collisions, _, _ = clearance.assess_rows(
        lying, ctl={}, plan_comp={}, board_mpns={"C97": "ECE-A1HN100U"}, bom={}, parts=parts,
        model_fn=lambda fp: (6.3, "fake.step"), underside=10.0)
    assert rows[0]["top"] == 6.8 and rows[0]["mpn_source"] == "board" and collisions == []
    assert rows[0]["history"]["top"] == 11.2 and rows[0]["history"]["clearance"] == pytest.approx(-1.2)


def test_models_match_their_drawings(knobs):
    """panels/knob_models.json (panels/tools/knob_models.py): every cap/knob STEP, read back from disk, matches the
    dimensions of its drawing within 0.05 mm, and the files stay small."""
    mj = json.loads((ROOT / "panels" / "knob_models.json").read_text())
    steps = {e["step"] for e in (knobs["slider_cap"]["fallback"], knobs["slider_cap_ptl"]["fallback"],
                                 knobs["knob_rotary"], knobs["knob_tune"])}     # the printed caps: test_printed_caps.py
    assert {m["step"] for m in mj["models"].values()} == steps
    for name, m in mj["models"].items():
        assert m["max_abs_diff"] <= 0.05, name
        assert all(r["diff"] is None or abs(r["diff"]) <= 0.05 for r in m["table"]), name
        assert (ROOT / m["step"]).stat().st_size < 5 * 1024 * 1024
