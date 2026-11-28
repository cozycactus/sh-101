"""Task C-2: control board footprints (sh101-control) on their Roland places of page 8 (sc.place_control) and the
composition of control-orig (data/control/variants.json)."""
import json
import math
import pathlib

import numpy as np
import pytest

from rc.deviation import _rotate
from sc import place as pl
from sc import place_control as pc

SYNTH = pathlib.Path(__file__).resolve().parents[1]
RNG = np.random.default_rng(11)


def make_fp(ref, local, kicad_rot=0.0, origin=(0.0, 0.0), nums=None, fpid=None):
    rot_cw = (-kicad_rot) % 360
    A = _rotate(np.asarray(local, float), rot_cw) + origin
    nums = nums or [str(i + 1) for i in range(len(local))]
    pads = [{"num": n, "lx": float(l[0]), "ly": float(l[1]), "x": float(a[0]), "y": float(a[1]), "npth": False}
            for n, l, a in zip(nums, local, A)]
    return {"ref": ref, "value": "x", "fpid": fpid or ("test:" + ref), "x": origin[0], "y": origin[1],
            "rot": kicad_rot, "side": "F", "pads": pads}


# ------------------------------------------------------------------------------------------------ panel parts

@pytest.mark.parametrize("kicad_rot", [90.0, -148.5, 0.0])
def test_panel_pose_puts_actuator_on_the_roland_axis(kicad_rot):
    """The footprint's local actuator point lands on the Roland axis centre; orientation kept; kicad_rot is the
    angle for SetOrientationDegrees and rot_cw = (-kicad_rot) % 360 is rc.deviation's angle."""
    local = np.array([[0, 0], [0, 3.5], [43.5, 0]], float)
    centre_local = (21.75, 1.75)
    fp = make_fp("RV10", local, kicad_rot=kicad_rot, origin=(5.0, 7.0))
    pose = pc.panel_pose(fp, (100.0, 200.0), centre_local)
    assert pose["kicad_rot"] == pytest.approx(kicad_rot % 360)
    assert pose["rot_cw"] == pytest.approx((-kicad_rot) % 360)
    c = _rotate(np.array([centre_local]), pose["rot_cw"])[0] + (pose["x"], pose["y"])
    assert np.allclose(c, (100.0, 200.0), atol=1e-9)
    P = _rotate(local, pose["rot_cw"]) + (pose["x"], pose["y"])
    assert np.allclose(np.array(pose["pins_xy"]), P, atol=1e-9)


def test_affine_apply_and_direction():
    M = np.array([[1.0, 0.0, 2.0], [0.0, 1.0, -3.0]])
    assert np.allclose(pc.affine_apply(M, [[1, 1]]), [[3, -2]])
    # a pure rotation of 1 deg (y down, clockwise on screen) turns a direction by +1 deg
    t = math.radians(1.0)
    R = np.array([[math.cos(t), -math.sin(t), 0], [math.sin(t), math.cos(t), 0]])
    assert pc.affine_direction(R, -90.0) == pytest.approx(-89.0, abs=1e-9)


# ------------------------------------------------------------------------------------------------ pool

def test_pool_drops_wire_pads_mounting_rings_and_keeps_the_stronger_duplicate():
    holes = [
        {"id": "a", "class": "hole", "why": "dot in pad", "xy_mm": [10.0, 10.0]},
        {"id": "b", "class": "hole", "why": "dot in pad", "xy_mm": [20.0, 10.0]},      # on a wire pad
        {"id": "c", "class": "hole", "why": "mounting ring", "xy_mm": [30.0, 10.0]},
        {"id": "d", "class": "hole", "why": "dot in pad", "xy_mm": [40.0, 10.0]},
    ]
    extra = [("cur1", "curated", (10.1, 10.05)),          # duplicate of a: hole wins
             ("aut1", "auto", (40.1, 10.0)),              # duplicate of d
             ("aut2", "auto", (50.0, 10.0))]
    pool, dropped = pc.build_pool(holes, extra, wire_xy=[(20.2, 10.0)], mount_xy=[(30.0, 10.0)])
    assert sorted(pool.ids) == ["a", "aut2", "d"]
    why = {d["id"]: d["why"] for d in dropped}
    assert why["b"] == "wire pad" and why["c"] == "mounting ring"
    assert why["cur1"].startswith("duplicate") and why["aut1"].startswith("duplicate")


def test_preclaimed_holes_are_not_taken_by_other_parts():
    """Holes of panel parts and Roland jumpers are claimed first; a resistor next to them uses its own pair."""
    own = np.array([[0.0, 0.0], [10.16, 0.0]])
    foreign = own + (0.0, 1.0)                              # a jumper pair 1 mm away, closer to the prediction
    pool = pl.HolePool(np.vstack([own, foreign]), ["hole"] * 4, ["o1", "o2", "j1", "j2"])
    pool.claim([2, 3], "JUMPER")
    p = pl.Part(make_fp("R1", own))
    pred = pl.Predictor(np.array([[1.0, 0, 0], [0, 1.0, 0.9]]))   # predicted 0.9 mm low, nearer the jumper
    pl.place_round([p], pool, pred, radius=2.0)
    assert p.best is not None and p.best["n"] == 2
    assert sorted(pool.ids[v[1]] for v in p.best["m"].values()) == ["o1", "o2"]


# ------------------------------------------------------------------------------------------------ S1

def test_s1_row_found_in_the_tab():
    xs = 65.4 + RNG.normal(0, 0.04, 8)
    ys = 267.35 + 2.03 * np.arange(8) + RNG.normal(0, 0.04, 8)
    holes = [{"id": f"s{i}", "class": "hole", "why": "dot in pad", "xy_mm": [float(x), float(y)]}
             for i, (x, y) in enumerate(zip(xs, ys))]
    holes += [{"id": "d1", "class": "hole", "why": "dot in pad", "xy_mm": [61.3, 263.3]},
              {"id": "far", "class": "hole", "why": "dot in pad", "xy_mm": [120.0, 230.0]}]
    s1 = pc.find_s1(holes, box=(55.0, 265.0, 85.0, 295.0))
    assert s1["n_holes"] == 8
    assert s1["pitch_mm"] == pytest.approx(2.03, abs=0.03)
    assert abs(s1["row_angle_deg"] - 90.0) < 1.5
    assert [h["id"] for h in s1["holes"]] == [f"s{i}" for i in range(8)]


# ------------------------------------------------------------------------------------------------ variants

def test_wire_pads_are_the_measured_roland_positions():
    contacts = [{"roland_no": n, "group": g, "ctrl_pad_mm": [80.0 + 2.5 * k, 250.0 + 0.01 * k],
                 "ctrl_pad_status": "scan (drill dot)"}
                for k, (n, g) in enumerate([(1, "control_1_12"), (2, "control_1_12"), (42, "control_42_48")])]
    wp = [{"roland_no": n, "id": f"control-wpad-{n}", "control_pin": pin, "d_mm": 1.75, "drill_mm": 0.43,
           "coordinate_status": "scan", "shape": "round"} for n, pin in ((1, "J1.1"), (2, "J1.2"), (42, "J11.1"))]
    pads = pc.wire_pads_orig(contacts, wp)
    assert [p["ref"] for p in pads] == ["P1", "P2", "P42"]
    for p, c in zip(pads, contacts):
        assert p["xy_roland"] == c["ctrl_pad_mm"]
    assert pads[2]["replaces"] == "J11.1"


# ------------------------------------------------------------------------------------------------ C-2b

def test_slider_line_is_the_midrange_of_the_drawn_axes(monkeypatch):
    ys = {r: 223.3 + 0.1 * i for i, r in enumerate(pc.SLIDERS)}
    monkeypatch.setattr(pc, "panel_axis", lambda ref, cur, M: {"centre": [50.0, ys[ref]]})
    line = pc.slider_line(None, None)
    assert line["y"] == pytest.approx((min(ys.values()) + max(ys.values())) / 2)
    assert max(abs(line["y"] - v) for v in ys.values()) == pytest.approx((max(ys.values()) - min(ys.values())) / 2)


def test_moved_part_gets_the_anchor_offset_and_keeps_its_rotation():
    slider = make_fp("RV21", [[0, 0], [0, 3.5], [43.5, 0]], kicad_rot=90.0, origin=(420.0, 208.0),
                     fpid="Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5")
    cap = make_fp("C64", [[0, 0], [2.0, 0]], kicad_rot=270.0, origin=(430.0, 175.0))
    cl = pc.CENTRE_LOCAL["Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5"]
    act_board = _rotate(np.array([cl]), (-90.0) % 360)[0] + (420.0, 208.0)
    rolo = act_board + (-2.0, 37.0)
    rec = pc.place_moved(cap, slider, {"ref": "RV21", "actuator": {"centre": rolo.tolist()}}, None)
    assert (rec["x"], rec["y"]) == pytest.approx((428.0, 212.0), abs=1e-3)
    assert rec["kicad_rot"] == 270.0 and rec["rot_cw"] == pytest.approx(90.0)
    assert rec["status"] == "moved" and rec["kind"] == "moved" and rec["n_found"] == 0
    assert all(r["hole"] is None for r in rec["pins"])
    d = np.hypot(rec["pins"][1]["x"] - rec["pins"][0]["x"], rec["pins"][1]["y"] - rec["pins"][0]["y"])
    assert d == pytest.approx(2.0, abs=1e-3)


# ------------------------------------------------------------------------------------------------ real data

PLACEMENT = SYNTH / "data" / "control" / "placement.json"
VARIANTS = SYNTH / "data" / "control" / "variants.json"
FOOTPRINTS = SYNTH / "work" / "place" / "control_footprints.json"


@pytest.mark.skipif(not (PLACEMENT.exists() and FOOTPRINTS.exists()), reason="run tools/place_control.py first")
def test_placement_accounts_every_control_footprint_once_and_holes_serve_one_part():
    out = json.loads(PLACEMENT.read_text())
    fps = json.loads(FOOTPRINTS.read_text())["footprints"]
    assert out["frame"] == "roland_mm"
    placed = [p["ref"] for p in out["parts"]]
    no_twin = [r["ref"] for v in out["no_twin"].values() for r in v]
    assert sorted(placed + no_twin) == sorted(f["ref"] for f in fps)
    assert len(set(placed)) == len(placed)
    owners = {}
    for p in out["parts"]:
        for r in p["pins"]:
            if r.get("own_hole") and r.get("hole"):
                assert owners.setdefault(r["hole"], p["ref"]) == p["ref"], r["hole"]


@pytest.mark.skipif(not (PLACEMENT.exists() and FOOTPRINTS.exists()), reason="run tools/place_control.py first")
def test_placement_pins_follow_the_kicad_rotation_rule():
    out = json.loads(PLACEMENT.read_text())
    fps = {f["ref"]: f for f in json.loads(FOOTPRINTS.read_text())["footprints"]}
    for p in out["parts"]:
        assert p["rot_cw"] == pytest.approx((-p["kicad_rot"]) % 360, abs=1e-6)
        local = np.array([[q["lx"], q["ly"]] for q in fps[p["ref"]]["pads"] if not q.get("npth")])
        if p["ref"] == "C64" and p.get("kind") == "roland":     # Task C4-w (R54 Q2-A): leads bent 2.0 -> 2.5 mm (P2.50)
            local = local * 2.5 / 2.0
        P = _rotate(local, p["rot_cw"]) + (p["x"], p["y"])
        got = np.array([[r["x"], r["y"]] for r in p["pins"]])
        assert np.allclose(P, got, atol=2e-3), p["ref"]


@pytest.mark.skipif(not VARIANTS.exists(), reason="run tools/place_control.py first")
def test_control_orig_composition():
    v = json.loads(VARIANTS.read_text())
    co = v["variants"]["control-orig"]
    assert "control-euro" not in v["variants"]
    parts = set(co["parts"])
    for ref in ("J1", "J2", "J4", "J5", "J6", "J11", "H1", "H7", "SO1", "SO8"):
        assert ref not in parts
    assert "S1" in co["restored"]
    pads = co["wire_pads"]["pads"]
    assert len(pads) == 51 and len({p["ref"] for p in pads}) == 51
    pair = json.loads((SYNTH / "data" / "control" / "pair_mm.json").read_text())
    want = {c["roland_no"]: c["ctrl_pad_mm"] for c in pair["contacts"]}
    for p in pads:
        assert p["xy_roland"] == want[p["roland_no"]]
    assert [m["id"] for m in co["mounting"]] == [f"CMH{i}" for i in range(1, 19)]
    assert co["counts"]["connectors_J"] == 0 and co["counts"]["holes_H"] == 0 and co["counts"]["standoffs_SO"] == 0


@pytest.mark.skipif(not PLACEMENT.exists(), reason="run tools/place_control.py first")
def test_sliders_on_one_line_with_recorded_shifts():
    out = json.loads(PLACEMENT.read_text())
    P = {p["ref"]: p for p in out["parts"]}
    ys = {r: P[r]["actuator"]["centre"][1] for r in pc.SLIDERS}
    assert max(ys.values()) - min(ys.values()) < 1e-6
    for r in pc.SLIDERS:
        a = P[r]["align"]
        assert a["y_line"] == pytest.approx(ys[r], abs=1e-3)
        assert a["shift_mm"] == pytest.approx(a["y_line"] - a["drawn_y"], abs=2e-4)
        assert abs(a["shift_mm"]) <= 0.45
    drawn = [P[r]["align"]["drawn_y"] for r in pc.SLIDERS]
    assert max(drawn) - min(drawn) > 0.8            # the drawing's own scatter (0.88 mm) is what was removed
    for r in ("RV9", "S2", "S3", "S6", "S7", "SW4", "SW5"):
        assert P[r].get("align") is None            # only the sliders are aligned


@pytest.mark.skipif(not PLACEMENT.exists(), reason="run tools/place_control.py first")
def test_c64_is_moved_next_to_rv21_like_on_the_current_board():
    """R16 (C-2b) as tools/place_control.py places it; Task C4-w (R54 Q2-A, user) cancels R16 in data/control/placement.json
    (C64 on the Roland place, tests/test_c4w.py) -- checked here on the placer's own output."""
    out = json.loads(PLACEMENT.read_text())
    if {p["ref"]: p for p in out["parts"]}["C64"].get("kind") == "roland":
        pytest.skip("R16 cancelled by R54 Q2-A (Task C4-w): C64 on the Roland place")
    P = {p["ref"]: p for p in out["parts"]}
    c, rv = P["C64"], P["RV21"]
    assert c["status"] == "moved" and c["kind"] == "moved"
    # same relative place to RV21's actuator as on the current board (430.5, 175.5) vs (422.69, 186.70)
    dx = c["x"] - rv["actuator"]["centre"][0]
    dy = c["y"] - rv["actuator"]["centre"][1]
    assert (dx, dy) == pytest.approx((430.5 - 422.6929, 175.5 - 186.702), abs=2e-3)
    assert c["kicad_rot"] == c["board_kicad_rot"]
    assert c["moved"]["old_roland_place_rc_mm"] == [415.5, 177.9]
    assert out["summary"]["moved"] == ["C64"]


@pytest.mark.skipif(not VARIANTS.exists(), reason="run tools/place_control.py first")
def test_bom_options_section_for_the_panel_parts():
    v = json.loads(VARIANTS.read_text())
    bo = v["bom_options"]
    assert "колпачки" in bo["condition"]
    refs = " ".join(i["refs"] for i in bo["items"])
    for r in ("RV10", "RV21", "RV22", "RV25", "LP1", "SO8"):
        assert r in refs
    direct = [i for i in bo["items"] if i["applies"] == "direct"]
    assert {i["group"] for i in direct} == {"CAP", "CAP fallback"}


# ------------------------------------------------------------------------------------------------ C-3b: S1 = C&K L202

def test_s1_outline_is_found_on_a_drawn_rectangle():
    """sc.s1_control.roland_outline: the darkest line per side around the hole row (synthetic scan, 10 px / mm)."""
    from sc import s1_control as s1c
    gray = np.full((400, 300), 230, np.uint8)
    x0, x1, y0, y1 = 58.0, 67.3, 266.6, 283.0                     # mm; image origin at (40, 250) mm
    to_px = lambda q: (np.asarray(q, float).reshape(-1, 2) - (40.0, 250.0)) * 10.0   # noqa: E731
    for x in (x0, x1):
        gray[int(round((y0 - 250) * 10)):int(round((y1 - 250) * 10)) + 1, int(round((x - 40) * 10))] = 30
    for y in (y0, y1):
        gray[int(round((y - 250) * 10)), int(round((x0 - 40) * 10)):int(round((x1 - 40) * 10)) + 1] = 30
    row = {"centre": [65.38, 274.43], "holes": [{"xy_mm": [65.38, 267.35 + 2.026 * k]} for k in range(8)]}
    o = s1c.roland_outline(gray, to_px, row)
    assert o["centre"] == pytest.approx([(x0 + x1) / 2, (y0 + y1) / 2], abs=0.06)
    assert o["size_mm"] == pytest.approx([x1 - x0, y1 - y0], abs=0.12)


def test_s1_footprint_pads_follow_the_data_sheet():
    from sc import s1_control as s1c
    pads = s1c.fp_pads()
    assert sorted(pads) == ["1", "2", "3", "4", "5", "6"]
    xs = sorted({round(p["xy"][0], 4) for p in pads.values()})
    ys = sorted({round(p["xy"][1], 4) for p in pads.values()})
    assert xs == [-2.8575, 2.8575] and ys == [-4.5974, 0.0, 4.5974]      # .225 columns, .181 rows (L202 MS 02)
    assert all(p["drill"] == 1.651 and p["size"] == 2.4 for p in pads.values())
    assert s1c.PIN_NET == {"1": None, "2": "P1", "3": "P2", "4": None, "5": "P5", "6": "P6"}
    assert pads["3"]["xy"][1] < pads["2"]["xy"][1] < pads["1"]["xy"][1]  # ON throw 3 (and 6) at -y


@pytest.mark.skipif(not PLACEMENT.exists(), reason="run tools/place_control.py first")
def test_s1_is_placed_on_the_roland_outline_with_its_actuator():
    from sc import s1_control as s1c
    out = json.loads(PLACEMENT.read_text())
    s1 = out["restored"]["S1"]
    assert s1["status"] == "placed" and s1["fpid"] == "sh101-rb:SW_CK_L202" and s1["value"] == "L202011MS02Q"
    assert s1["kicad_rot"] == 0.0 and s1["rot_cw"] == 0.0
    o = s1["outline_roland"]
    assert 8.8 <= o["size_mm"][0] <= 9.8 and 15.8 <= o["size_mm"][1] <= 17.0          # long side along y (travel)
    assert (s1["x"], s1["y"]) == pytest.approx(tuple(o["centre"]), abs=1e-3)           # actuator on the outline centre
    pads = s1c.fp_pads()
    for r in s1["pins"]:
        assert (r["x"], r["y"]) == pytest.approx((s1["x"] + pads[r["num"]]["xy"][0], s1["y"] + pads[r["num"]]["xy"][1]),
                                                 abs=2e-4)
    # the right column lands on the Roland hole row; the D37 axis is the actuator axis
    assert abs(s1["vs_roland"]["right_column_minus_row_x_mm"]) < 0.3
    mech = s1["copper_plan"]["mechanical"]
    assert abs(mech["d37_axis_x_minus_s1_x_mm"]) < 0.3 and mech["d37_pin_row_to_body_top_mm"] > 1.0
    assert mech["body_inside_edge"] and mech["pads_to_edge_mm"] > 1.0
    assert sorted(s1["claimed_holes"]) == sorted(h["id"] for h in s1["row"]["holes"]) and s1["row"]["n_holes"] == 8


@pytest.mark.skipif(not PLACEMENT.exists(), reason="run tools/place_control.py first")
def test_s1_copper_plan():
    out = json.loads(PLACEMENT.read_text())
    plan = out["restored"]["S1"]["copper_plan"]
    assert [h["net"] for h in plan["roland_holes"]] == ["P2", "P1", None, None, "P5", "P6", "P6", "P5"]
    assert {n["net"]: n["pin"] for n in plan["nets"]} == {"P1": "2", "P2": "3", "P5": "5", "P6": "6"}
    st = {s["net"]: s for s in plan["steps"] if s["net"]}
    assert set(st) == {"P1", "P2", "P5", "P6"} and st["P6"]["via"] and st["P6"]["fcu_waypoints"]
    pins = {r["num"]: r for r in out["restored"]["S1"]["pins"]}
    for n, s in st.items():                                       # every route ends on its pin
        end = (s["fcu_waypoints"] if n == "P6" else s["waypoints"])[-1]
        pin = next(r for r in pins.values() if r["net"] == n)
        assert end == pytest.approx([pin["x"], pin["y"]], abs=1e-3)
    chk = plan["sketch_check"]
    assert chk["layers"]["B"]["min_mm"] >= chk["rule_mm"] and chk["layers"]["F"]["min_mm"] >= chk["rule_mm"]
    for k, v in chk["b_cu_vs_other_roland_copper"].items():
        assert v["min_mm"] >= chk["rule_mm"] or v["kind"].startswith("faint"), (k, v)
    foreign = [c for c in plan["pad_conflicts"] if c["piece_is"].startswith("foreign")]
    assert {c["pin"] for c in foreign} <= {"4", "5", "6"} and all("RV9" in c["piece_is"] for c in foreign)
    assert max(c["needs_mm"] for c in foreign) < 1.0                  # the wide west track gives < 1 mm


@pytest.mark.skipif(not VARIANTS.exists(), reason="run tools/place_control.py first")
def test_s1_in_variants():
    v = json.loads(VARIANTS.read_text())
    s1 = v["variants"]["control-orig"]["restored"]["S1"]
    assert s1["status"] == "placed" and s1["fpid"] == "sh101-rb:SW_CK_L202" and len(s1["pins"]) == 6
    q1 = next(q for q in v["questions"] if q["id"] == "Q1")
    assert q1["status"].startswith("решено")
