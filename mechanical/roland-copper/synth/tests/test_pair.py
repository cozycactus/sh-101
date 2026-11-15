"""Task S-1a: geometry of the fold, group grids, residuals and determinism of data/pair.json."""
import json
import math

import numpy as np
import pytest

from sc import pair

PAIR_JSON = pair.OUT_JSON


# ---------------------------------------------------------------- synthetic

def test_fold_roundtrip_and_reflection():
    f = pair.Fold(math.radians(0.3), [1.2, 516.0])
    p = np.array([[88.0, 264.4], [513.6, 266.1], [300.0, 330.0]])
    assert np.allclose(f.from_pair(f.to_pair(p)), p, atol=1e-12)
    f0 = pair.Fold(0.0, [0.5, 516.0])
    q = f0.to_pair(p)
    assert np.allclose(q[:, 0], p[:, 0] + 0.5)
    assert np.allclose(q[:, 1] + p[:, 1], 516.0)          # theta = 0: y_pair + y_synth = c
    assert abs(f0.c_at(100.0, 264.0) - 516.0) < 1e-9


def test_fit_fold_recovers_known_transform():
    rng = np.random.default_rng(1)
    Pc = np.c_[np.linspace(88, 514, 51), 251 + rng.normal(0, 0.05, 51)]
    true = pair.Fold(math.radians(0.29), [-1.1, 515.3])
    Ps = true.from_pair(Pc)
    f = pair.fit_fold(Pc, Ps, rotate=True)
    assert abs(math.degrees(f.theta) - 0.29) < 1e-9
    assert np.allclose(f.t, true.t, atol=1e-9)
    f0 = pair.fit_fold(Pc, pair.Fold(0.0, [0.2, 516.8]).from_pair(Pc), rotate=False)
    assert f0.theta == 0.0 and np.allclose(f0.t, [0.2, 516.8], atol=1e-9)


@pytest.mark.parametrize("pitch", [2.54, 2.50])
def test_fit_grid_exact_and_noisy(pitch):
    k = np.arange(12, dtype=float)
    phi = math.radians(0.2)
    u = np.array([math.cos(phi), math.sin(phi)])
    M = np.array([10.0, 250.0]) + np.outer(k, u) * pitch
    r = pair.fit_grid(M, k, pitch)
    assert np.allclose(r["Q"], M, atol=1e-9)
    assert abs(r["angle_deg"] - 0.2) < 1e-9
    # a 2.50 row fitted with 2.54: ends move by 5.5 * 0.04 = 0.22 mm, centre stays
    M50 = np.array([10.0, 250.0]) + np.outer(k, [1.0, 0.0]) * 2.50
    r = pair.fit_grid(M50, k, 2.54)
    d = np.hypot(*(r["Q"] - M50).T)
    assert abs(d.max() - 5.5 * 0.04) < 1e-9
    free = pair.fit_grid(M50, k, None)
    assert abs(free["pitch_mm"] - 2.50) < 1e-9


# ---------------------------------------------------------------- real data

@pytest.fixture(scope="module")
def solved():
    return pair.solve(with_room=False)


def test_blender_numbers_reproduced(solved):
    data = solved[0]
    Pc, Ps = data["Pc"], data["Ps"]
    c = float(np.mean(Pc[:, 1] + Ps[:, 1]))
    f = pair.Fold(0.0, [0.0, c])
    r = np.sort(np.hypot(*(f.to_pair(Ps) - Pc).T))
    bl = json.loads(pair.BLENDER_NUMBERS.read_text())
    assert abs(c - bl["fold_constant_c_mm"]) < 1e-6
    assert abs(r[len(r) // 2] - bl["radial_mm"]["median"]) < 1e-6
    assert abs(r[int(0.95 * (len(r) - 1))] - bl["radial_mm"]["p95"]) < 1e-6
    assert abs(r[-1] - bl["radial_mm"]["max"]) < 1e-6


def test_variants_residuals(solved):
    data, folds, res, _ = solved
    assert len(data["no"]) == 51
    assert sorted(set(pair.gname(pair.group_of(int(n))) for n in data["no"])) == sorted(pair.gname(g) for g in pair.GROUPS)
    th = math.degrees(folds["b"].theta)
    assert 0.25 < th < 0.33                                  # Blender: ~0.29 deg
    ra = res["a"]["2.54"]["eval"]["residual_between_boards_mm"]
    rb = res["b"]["2.54"]["eval"]["residual_between_boards_mm"]
    assert ra["max"] > 1.4 and rb["max"] < 0.7 and rb["p95"] < 0.5
    # symmetric split: each board takes about half of the residual (plus the grid error)
    eb = res["b"]["2.54"]["eval"]
    assert eb["control_shift_mm"]["max"] <= 0.5 and eb["synth_shift_mm"]["max"] <= 0.5
    # variant c puts the whole residual on one board
    ec = res["c"]["2.54"]["control_fixed"]["eval"]
    assert ec["synth_shift_mm"]["max"] > 1.4 and ec["control_shift_mm"]["max"] < 0.3


def test_shift_identity(solved):
    """|control shift| + |synth shift| >= residual between the boards, for every contact and variant."""
    data, folds, res, _ = solved
    for v in ("a", "b"):
        e = res[v]["2.54"]["eval"]
        resid = np.hypot(*(folds[v].to_pair(data["Ps"]) - data["Pc"]).T)
        assert np.all(e["_scn"] + e["_ssn"] >= resid - 1e-9)


# ---------------------------------------------------------------- pair.json

def _strip(d):
    d = json.loads(json.dumps(d))
    d.pop("room", None)
    d.pop("room_by_group", None)
    d["inputs"].pop("mask_task7", None)
    for c in d["contacts"]:
        c.pop("room_control_mm", None)
        c.pop("room_synth_mm", None)
    return d


@pytest.fixture(scope="module")
def built():
    return pair.build(write=False, images=False, log=lambda *a: None)


def test_pair_json_deterministic(built):
    again = pair.build(write=False, images=False, log=lambda *a: None)
    assert json.dumps(built, sort_keys=True) == json.dumps(again, sort_keys=True)
    on_disk = json.loads(PAIR_JSON.read_text())
    assert json.dumps(_strip(on_disk), sort_keys=True) == json.dumps(_strip(built), sort_keys=True)


def test_pair_json_contacts_coincide_after_fold(built):
    d = built
    assert d["frame"] == "pair_mm" and len(d["contacts"]) == 51
    rec = d["recommended"]
    fd = rec["fold"]
    f = pair.Fold(math.radians(fd["theta_deg"]), fd["t_mm"])
    for c in d["contacts"]:
        assert c["control_xy_mm"] == c["pair_xy_mm"]
        q = f.to_pair(c["synth_xy_mm"])[0]
        assert np.hypot(*(q - c["pair_xy_mm"])) <= 0.001          # criterion (a): <= 0.001 mm after the reflection
        sc_ = np.subtract(c["control_xy_mm"], c["control_measured_mm"])
        assert np.allclose(sc_, c["control_shift_mm"], atol=2e-4)
        ss = np.subtract(c["synth_xy_mm"], c["synth_measured_mm"])
        assert np.allclose(ss, c["synth_shift_mm"], atol=2e-4)
    # group grids: one pitch per group, consecutive pads exactly one pitch apart
    by = {}
    for c in d["contacts"]:
        by.setdefault(c["group"], []).append(c)
    for g in d["groups"]:
        cs = sorted(by[g["group"]], key=lambda c: c["k"])
        assert len(cs) == g["n"] == g["last"] - g["first"] + 1
        steps = np.hypot(*np.diff(np.array([c["pair_xy_mm"] for c in cs]), axis=0).T)
        assert np.allclose(steps, float(rec["pitch"]), atol=2e-4)


def test_outline_overlap_consistent(built):
    for v in ("a", "b"):
        o = built["options"][v]["outline_overlap"]
        assert o["intersection_area_mm2"] <= min(o["synth_area_mm2"], o["control_area_mm2"])
        s_only = sum(p["area_mm2"] for p in o["synth_only"])
        assert abs(o["intersection_area_mm2"] + s_only - o["synth_area_mm2"]) < 0.02 * o["synth_area_mm2"]
        assert any(p["side"].startswith("top") for p in o["synth_only"])      # synth sticks out above control
        assert any(p["side"].startswith("bottom") for p in o["control_only"])  # the S1 tongue of control
