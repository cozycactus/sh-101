"""Task 3: slider caps and knobs (panels/knobs.json), the panel stack at face 12 (Ruling P5) and the clearance of every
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


def test_knobs_json_entries(knobs):
    assert set(knobs) >= {"slider_cap", "slider_cap_ptl", "knob_rotary", "knob_tune"}
    for key in ("slider_cap", "slider_cap_ptl", "knob_rotary", "knob_tune"):
        e = knobs[key]
        assert ENTRY_FIELDS <= set(e), (key, ENTRY_FIELDS - set(e))
        assert e["distributor"] in ("Mouser", "DigiKey", "LCSC")
        assert isinstance(e["stock"], int) and e["stock"] > 0, key
        assert e["date"] == "2026-11-07"
        assert e["fits"]
        assert (ROOT / e["step"]).is_file(), e["step"]
        assert str(e["step"]).startswith("lib/3dmodels/sh101_made/knobs/")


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
    """Seat depth from the cap drawing and the lever datasheet; the cap hides its panel slot over the whole travel."""
    by_mpn = {c.mpn: c for c in ctl if c.kind == "slider"}
    pta = by_mpn["PTA3043-2015DPB104"].parts
    cap = knobs["slider_cap"]
    assert pta["lever_tip_w"] <= cap["slot_len"] <= pta["lever_w"] + 0.2 and cap["slot_w"] >= pta["lever_t"]
    # tapered DP blade: the cap stops where the blade is as wide as the slot, or at the slot bottom
    wedge = (cap["slot_len"] - pta["lever_tip_w"]) / (pta["lever_w"] - pta["lever_tip_w"]) * pta["lever_taper_len"]
    assert math.isclose(cap["insert_depth"], min(cap["slot_depth"], wedge), abs_tol=0.05)
    ptl = by_mpn["PTL30-15O0-105A2"].parts
    capp = knobs["slider_cap_ptl"]
    assert capp["slot_len"] >= ptl["lever_w"] - 0.1 and capp["slot_w"] >= ptl["lever_t"]
    assert capp["insert_depth"] == capp["slot_depth"]
    for c in ctl:
        if c.kind != "slider":
            continue
        e, k = c.parts, cap_of(c, knobs)
        slot_len, slot_w = e["travel"] + e["lever_w"] + 1.0, e["lever_t"] + 0.6       # Ruling P2
        assert e["travel"] / 2 + k["body_l"] / 2 >= slot_len / 2 + 1.0, c.ref         # slot end covered at both extremes
        assert k["body_w"] >= slot_w + 2.0, c.ref


def test_stack_at_face_12(ctl, knobs):
    st = stack.compute(ctl, knobs)
    assert st.standoff_h == 10.0 and st.face == 12.0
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
    assert sj["ok"] is True and sj["face"] == 12.0 and sj["standoff"]["h"] == 10.0
    assert sj["standoff"]["mpn"] == "970100321"
    assert sj["cap"]["slider_cap"]["mpn"] == knobs["slider_cap"]["mpn"]
    assert sj["controls"][0].get("board_mpn") is not None or sj["controls"][0]["ref"].startswith("D")


def test_every_top_side_part_clears_the_panel():
    """panels/clearance.json (panels/tools/clearance.py): every F-side part that does not pass through the panel stays
    >= 0.5 mm under the panel underside (10.0)."""
    cj = json.loads(CLEARANCE_PATH.read_text())
    assert cj["underside"] == 10.0 and cj["min_clearance"] == 0.5
    assert cj["collisions"] == [], cj["collisions"]
    refs = {p["ref"]: p for p in cj["parts"]}
    for r in ("C63", "C64"):
        assert refs[r]["source"].startswith("bom_plan"), r            # the planned 5 x 7 mm part, not the 5 x 11 model
    for p in cj["parts"]:
        if p["status"] == "checked":
            assert cj["underside"] - p["top"] >= cj["min_clearance"] - 1e-9, p
        else:
            assert p["status"] == "passes_panel" and p["why"], p
    text = PCB.read_text()
    f_side = {fp.ref for fp in controls.footprints(text) if fp.layer == "F.Cu"}
    assert f_side == set(refs), f_side ^ set(refs)


def test_models_match_their_drawings(knobs):
    """panels/knob_models.json (panels/tools/knob_models.py): every cap/knob STEP, read back from disk, matches the
    dimensions of its drawing within 0.05 mm, and the files stay small."""
    mj = json.loads((ROOT / "panels" / "knob_models.json").read_text())
    steps = {e["step"] for e in (knobs[k] for k in ("slider_cap", "slider_cap_ptl", "knob_rotary", "knob_tune"))}
    assert {m["step"] for m in mj["models"].values()} == steps
    for name, m in mj["models"].items():
        assert m["max_abs_diff"] <= 0.05, name
        assert all(r["diff"] is None or abs(r["diff"]) <= 0.05 for r in m["table"]), name
        assert (ROOT / m["step"]).stat().st_size < 5 * 1024 * 1024
