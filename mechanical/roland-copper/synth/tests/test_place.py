"""Task 5b: placement of Rev-A footprints on Roland holes (sc.place) and the variant composition (sc.variants)."""
import json
import math
import pathlib
import re

import numpy as np
import pytest

from rc.deviation import _rotate, best_fit
from sc import place as pl

SYNTH = pathlib.Path(__file__).resolve().parents[1]
RNG = np.random.default_rng(5)

DIP8 = np.array([[0, 0], [0, 2.54], [0, 5.08], [0, 7.62], [7.62, 7.62], [7.62, 5.08], [7.62, 2.54], [7.62, 0]], float)


def make_fp(ref, local, kicad_rot=0.0, origin=(0.0, 0.0), nums=None):
    """A footprints.json record: local pads, Rev-A absolute pads at kicad_rot around origin."""
    rot_cw = (-kicad_rot) % 360
    A = _rotate(np.asarray(local, float), rot_cw) + origin
    nums = nums or [str(i + 1) for i in range(len(local))]
    pads = [{"num": n, "lx": float(l[0]), "ly": float(l[1]), "x": float(a[0]), "y": float(a[1])}
            for n, l, a in zip(nums, local, A)]
    return {"ref": ref, "value": "x", "fpid": "test:" + ref, "x": origin[0], "y": origin[1], "rot": kicad_rot,
            "side": "F", "pads": pads}


def pool_of(points, kind="hole"):
    pts = np.asarray(points, float).reshape(-1, 2)
    return pl.HolePool(pts, [kind] * len(pts), [f"h{i}" for i in range(len(pts))])


def distractors(n, centre, r_min, r_max):
    out = []
    while len(out) < n:
        q = np.asarray(centre) + RNG.uniform(-r_max, r_max, 2)
        if r_min <= np.hypot(*(q - centre)) <= r_max:
            out.append(q)
    return np.array(out)


IDENT = pl.Predictor(np.array([[1.0, 0, 0], [0, 1.0, 0]]))


# ------------------------------------------------------------------------------------------------ conventions

def test_rot_cw_is_rc_deviation_rotation():
    pts = RNG.normal(size=(7, 2))
    for deg in (0, 90, 180, 270, 33.0):
        assert np.allclose(pl.rot_cw(pts, deg), _rotate(pts, deg))


def test_roland_names():
    assert pl.roland_ref("RV3") == "VR3"
    assert pl.roland_ref("Q12") == "TR12"
    assert pl.roland_ref("U6") == "IC6"
    assert pl.roland_ref("R162") == "R162"


def test_kabsch_angle_sign_is_clockwise():
    src = pl.rot_cw(DIP8, 0) - DIP8.mean(axis=0)
    dst = pl.rot_cw(src, 1.5)                       # 1.5 deg clockwise on screen
    assert pl.kabsch_angle(src, dst) == pytest.approx(1.5, abs=1e-9)


# ------------------------------------------------------------------------------------------------ fit (synthetic)

@pytest.mark.parametrize("kicad_rot", [0, 90, 180, 270])
def test_known_holes_with_noise_give_centre_and_rotation(kicad_rot):
    """DIP-8 put by Roland at a known pose, holes with 0.04 mm noise and distractors; prediction 1.3 mm off."""
    true_origin = np.array([100.3, 200.7])
    rot_cw = (-kicad_rot) % 360
    holes = pl.rot_cw(DIP8, rot_cw) + true_origin + RNG.normal(0, 0.04, (8, 2))
    centre = holes.mean(axis=0)
    pool = pool_of(np.vstack([holes, distractors(40, centre, 7.0, 14.0)]))
    fp = make_fp("U1", DIP8, kicad_rot=kicad_rot, origin=(0.0, 0.0))
    p = pl.Part(fp)
    # Rev-A centre maps (identity) to 1.3 mm from the true centre
    p.reva_centre = centre + np.array([1.0, -0.83])
    pl.place_round([p], pool, IDENT, radius=2.5)
    assert p.best is not None and p.best["n"] == 8
    rec = pl.finish_part(p, pool, IDENT(p.reva_centre), 3.0, (0.0, 0.0))
    assert rec["status"] == "ok"
    assert rec["kicad_rot"] == kicad_rot % 360
    assert math.hypot(rec["x"] - true_origin[0], rec["y"] - true_origin[1]) <= 0.05
    assert rec["centre_err_mm"] <= pl.CENTRE_TOL
    assert abs(rec["rot_err_deg"]) <= pl.ROT_TOL
    # the pose is the one rc.deviation.best_fit gives on the same holes
    f = best_fit(DIP8, holes)
    assert f.kicad_rot % 180 == kicad_rot % 180          # DIP-8 is symmetric under 180 deg: the prior picks pin 1


def test_hidden_pins_leave_the_part_partial_but_placed():
    true_origin = np.array([50.0, 60.0])
    holes = DIP8 + true_origin + RNG.normal(0, 0.03, (8, 2))
    pool = pool_of(holes[[0, 1, 2, 4, 6]])                  # three pins under ink
    p = pl.Part(make_fp("U2", DIP8))
    p.reva_centre = holes.mean(axis=0) + [0.5, 0.4]
    pl.place_round([p], pool, IDENT, radius=2.0)
    rec = pl.finish_part(p, pool, IDENT(p.reva_centre), 3.0, (0.0, 0.0))
    assert rec["status"] == "partial" and rec["n_found"] == 5
    assert math.hypot(rec["x"] - true_origin[0], rec["y"] - true_origin[1]) <= 0.08
    assert rec["kicad_rot"] == 0


def test_two_pin_part_with_other_pitch_goes_to_other_pins():
    """Rev-A resistor 10.16 mm, Roland holes 7.50 mm apart: listed with the pitch and the centre at the midpoint."""
    local = np.array([[0, 0], [10.16, 0]])
    c = np.array([30.0, 40.0])
    holes = np.array([c - [3.75, 0], c + [3.75, 0]])
    pool = pool_of(np.vstack([holes, distractors(15, c, 9.0, 15.0)]))
    p = pl.Part(make_fp("R7", local))
    p.reva_centre = c + [0.6, 0.3]
    pl.place_round([p], pool, IDENT, radius=2.0)
    rec = pl.finish_part(p, pool, IDENT(p.reva_centre), 3.0, (0.0, 0.0))
    assert rec["status"] == "other_pins"
    assert "7.50" in rec["reason"] and "10.16" in rec["reason"]
    assert rec["value_mm"] == pytest.approx((10.16 - 7.5) / 2, abs=0.01)
    assert np.allclose(rec["centroid"], c, atol=1e-3)


def test_row_with_roland_pitch_250_goes_to_other_pins():
    """SIP-9 at 2.54 on a Roland row at 2.50: end pins 0.16 mm off -> other pins (size), not out of tolerance."""
    local = np.array([[2.54 * k, 0] for k in range(9)])
    holes = np.array([[2.50 * k, 0] for k in range(9)]) + [200.0, 100.0]
    pool = pool_of(holes)
    p = pl.Part(make_fp("U15", local))
    p.reva_centre = holes.mean(axis=0) + [0.4, 0.0]
    pl.place_round([p], pool, IDENT, radius=2.0)
    rec = pl.finish_part(p, pool, IDENT(p.reva_centre), 3.0, (0.0, 0.0))
    assert rec["status"] == "other_pins"
    assert "×0.98" in rec["reason"]
    assert rec["max_pin_dev_mm"] > pl.PIN_TOL


def test_neighbours_do_not_share_holes():
    """Two equal resistors 2.5 mm apart, predictions both 1 mm towards the other: each gets its own holes."""
    local = np.array([[0, 0], [10.16, 0]])
    a = np.array([[0, 0], [10.16, 0]]) + [10.0, 10.0]
    b = a + [0, 2.5]
    pool = pool_of(np.vstack([a, b]))
    p1, p2 = pl.Part(make_fp("R1", local)), pl.Part(make_fp("R2", local))
    p1.reva_centre = a.mean(axis=0) + [0, 1.0]
    p2.reva_centre = b.mean(axis=0) - [0, 1.0]
    pl.place_round([p1, p2], pool, IDENT, radius=2.0)
    h1 = {v[1] for v in p1.best["m"].values()}
    h2 = {v[1] for v in p2.best["m"].values()}
    assert len(h1) == 2 and len(h2) == 2 and not (h1 & h2)
    c1 = pl.rot_cw(local, p1.best["rot"]).mean(axis=0) + p1.best["s"]
    c2 = pl.rot_cw(local, p2.best["rot"]).mean(axis=0) + p2.best["s"]
    assert {round(c1[1], 2), round(c2[1], 2)} == {10.0, 12.5}


def test_one_found_pin_keeps_reva_orientation():
    """Only one hole of a 2-pin part is visible: the orientation is not guessed from it."""
    local = np.array([[0, 0], [5.0, 0]])
    pool = pool_of([[20.0, 20.0], [26.0, 33.0]])
    p = pl.Part(make_fp("C9", local, kicad_rot=0))
    p.reva_centre = np.array([21.0, 21.6])               # a 90 deg turn would put the centre nearer (1.0 vs 1.9)
    pl.place_round([p], pool, IDENT, radius=3.0)
    rec = pl.finish_part(p, pool, IDENT(p.reva_centre), 3.0, (0.0, 0.0))
    assert rec["kicad_rot"] == 0 and rec["n_found"] == 1


def test_predictor_local_correction():
    G = np.array([[1.0, 0, 5.0], [0, 1.0, -2.0]])
    a = np.array([[x, y] for x in range(0, 40, 4) for y in (0, 4, 8)], float)
    b = a @ G[:, :2].T + G[:, 2]
    b[a[:, 0] < 15] += [1.0, 0.0]                       # Rev-A shifted this region by 1 mm
    pr = pl.Predictor(G, a, b)
    assert np.allclose(pr([6.0, 4.0]), np.array([6.0, 4.0]) + G[:, 2] + [1.0, 0], atol=0.15)
    assert np.allclose(pr([200.0, 4.0]), np.array([200.0, 4.0]) + G[:, 2], atol=1e-6)
    assert np.median(pr.loo()) < 0.2


def test_scan_peak_needs_a_closed_copper_ring():
    img = np.full((80, 80), 185, np.uint8)
    img[:, 60:] = 250                                   # paper on the right
    yy, xx = np.mgrid[0:80, 0:80]
    img[np.hypot(xx - 30, yy - 40) <= 1.5] = 245        # drill dot in copper
    img[np.hypot(xx - 58, yy - 40) <= 1.5] = 245        # bright spot on the copper / paper edge
    k = 0.12

    def m2p(q):
        return np.asarray(q, float).reshape(-1, 2) / k
    assert pl.scan_peak_search(img, m2p, k, [30 * k, 40 * k])["ok"]
    assert not pl.scan_peak_search(img, m2p, k, [57 * k, 40 * k])["ok"]
    assert not pl.scan_peak_search(img, m2p, k, [20 * k, 20 * k])["ok"]     # plain copper


# ------------------------------------------------------------------------------------------------ results (real data)

PLACEMENT = SYNTH / "data" / "placement.json"
VARIANTS = SYNTH / "data" / "variants.json"
REVA = SYNTH / "work" / "reva.json"


@pytest.mark.skipif(not PLACEMENT.exists() or not REVA.exists(), reason="run tools/place.py first")
def test_placement_accounts_every_reva_part_once():
    pl_ = json.loads(PLACEMENT.read_text())
    reva = json.loads(REVA.read_text())
    refs = [p["ref"] for p in pl_["parts"]] + [r["ref"] for v in pl_["no_twin"].values() for r in v]
    assert sorted(refs) == sorted(p["ref"] for p in reva["parts"])
    assert len(refs) == 334
    nt = {r["ref"] for v in pl_["no_twin"].values() for r in v}
    assert {f"J{k}" for k in range(1, 16)} | {f"H{k}" for k in range(1, 8)} | {"JP1"} <= nt
    assert pl_["frame"] == "roland_mm"
    # a Roland hole serves one part
    used = [r["hole"] for p in pl_["parts"] for r in p["pins"] if r.get("hole") and "hole_owner" not in r]
    assert len(used) == len(set(used))
    # every other-pins part has a reason and a value
    for o in pl_["other_pins"]:
        assert o["reason"] and o["value_mm"] is not None


@pytest.mark.skipif(not VARIANTS.exists(), reason="run tools/place.py first")
def test_variants_composition():
    v = json.loads(VARIANTS.read_text())
    orig, euro = v["variants"]["orig"], v["variants"]["euro"]
    assert orig["counts"]["connectors_J"] == 0 and orig["counts"]["holes_H"] == 0 and orig["counts"]["breadboard"] == 0
    assert not [r for r in orig["parts"] if re.fullmatch(r"(J|H)\d+", r)]
    assert len(euro["interboard_connectors"]) == 6 and len(euro["holes_H"]) == 7
    assert {c["ref"] for c in euro["interboard_connectors"]} == {"J15", "J11", "J5", "J3", "J2", "J1"}
    # since Task 6b-2 / audit 6c: orig = Rev-A parts (R162, JP1 back by D2/D6) + the power block (not placed yet)
    power = set(orig["power_6b2"]["refs"])
    assert {"R162", "JP1"} <= set(orig["parts"]) and set(orig["parts"]) - power <= set(euro["parts"])
    assert orig["n_parts"] == len(orig["parts"]) == orig["counts"]["parts"]
    assert {c["ref"] for c in euro["other_connectors"]} == {"J4", "J6", "J7", "J8", "J9", "J10", "J12", "J13", "J14"}
    assert euro["bus_reserve"]["rects"] and "power_variant_notes" in v
    assert {q["id"] for q in v["questions_5c"]} >= {"Q1", "Q2"}
    for q in v["questions_5c"]:
        for o in q.get("options", []):
            assert o["consequences"]
