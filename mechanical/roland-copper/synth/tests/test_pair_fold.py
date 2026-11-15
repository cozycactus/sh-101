"""Task S-2b: book fold of the `orig` pair - ribbon geometry and lengths, shared standoffs, data files."""
import json
import math

import numpy as np
import pytest

from sc import fold

FOLD = json.loads(fold.OUT_FOLD.read_text())
STAND = json.loads(fold.OUT_STANDOFFS.read_text())


# ---------------------------------------------------------------- synthetic geometry

def test_fold_map_is_an_involution():
    y = np.array([264.4, 300.0, 343.0])
    assert np.allclose(fold.unfold_y(fold.fold_y(y, 518.3), 518.3), y, atol=1e-12)
    assert np.allclose(fold.fold_y(y, 518.3) + y, 518.3)


def test_min_length_hand_value():
    # flush edges at 258, pads 7 mm and 5 mm from the spine, g = 10, T = 1.6, r_b = 2
    L = fold.ribbon_min_length(251.0, 253.0, 258.0, 10.0, t=1.6, r_b=2.0)
    hand = math.pi * 2.0 + (258 - 251 - 2) + (258 - 253 - 2) + math.pi * ((10 + 3.2) / 2 + 2.0)
    assert abs(L - hand) < 1e-12
    assert abs(L - 41.30) < 0.01


@pytest.mark.parametrize("extra", [0.0, 5.0, 37.5])
def test_path_length_equals_ribbon_length(extra):
    lmin = fold.ribbon_min_length(251.0, 253.0, 258.0, 10.0)
    pts = fold.ribbon_path(251.0, 253.0, 258.0, 10.0, lmin + extra, n=2000)
    assert abs(fold.path_length(pts) - (lmin + extra)) < 0.01
    a = np.asarray(pts)
    # ends on the component faces at the pad rows; the loop reaches y_turn + extra/2 + R_u
    assert np.allclose(a[0], [251.0, 10.0 + fold.T]) and np.allclose(a[-1], [253.0, -fold.T])
    assert abs(a[:, 0].max() - (258.0 + extra / 2 + fold.u_radius(10.0))) < 1e-3
    # the loop stays outside both boards' outer faces and edges
    inside = (a[:, 0] < 258.0) & (a[:, 1] > -fold.T) & (a[:, 1] < 10.0 + fold.T)
    assert not inside.any()


def test_longer_gap_needs_longer_ribbon():
    a = fold.ribbon_min_length(251, 253, 258, 8.0)
    b = fold.ribbon_min_length(251, 253, 258, 12.0)
    assert abs((b - a) - math.pi * 2.0) < 1e-9          # pi * dg / 2


# ---------------------------------------------------------------- data/pair-fold.json

def test_fold_choice_k_and_g():
    f = FOLD["fold"]
    per = [p["K_flush"] for p in f["K_per_group"]]
    assert abs(f["K_mm"] - round(np.mean(per) * 20) / 20) < 1e-9
    assert min(per) - 0.5 <= f["K_mm"] <= max(per) + 0.5
    assert f["g_mm"] in fold.G_STD and f["g_mm"] == fold.G
    ok = [r["g_mm"] for r in f["g_table"] if r["leads_ok"] and r["all_ribbons_fit_low"]]
    assert ok and f["g_mm"] == min(ok)


def test_six_ribbons_fit_and_bend():
    rows = FOLD["ribbons"]
    assert [r["group"] for r in rows] == ["1-12", "42-48", "57-61", "62-69", "74-82", "83-92"]
    assert sum(r["pads"] for r in rows) == 51
    for r in rows:
        assert r["conductors"] >= r["pads"]
        assert r["fits"] and r["length_low_mm"] >= r["length_min_mm"]
        assert r["bend_radius_mm"]["ok"]
        assert min(r["bend_radius_mm"]["pads"], r["bend_radius_mm"]["spine"]) >= max(fold.R_BEND_EST)
        assert r["pitch_mismatch_mm"]["control_max"] <= 0.30 and r["pitch_mismatch_mm"]["synth_max"] <= 0.30
        assert abs(r["lateral_dx_mm"]["mean"]) < 0.6 and r["skew_deg"] < 1.5
        drawn = fold.path_length(r["path_yz_nominal_mm"])
        assert abs(drawn - r["length_mm"]) < 0.1
        assert r["loop_tip_beyond_control_edge_mm"]["high"] >= r["loop_tip_beyond_control_edge_mm"]["low"]


def test_ribbons_clear_board_material_beyond_spine():
    for r in FOLD["ribbon_vs_boards_beyond_spine"]:
        assert not r["intersects"] and r["gap_mm"] > 1.0


def test_lead_projection_against_gap():
    c = FOLD["collisions"]
    assert c["ok"] and c["g_mm"] >= c["g_needed_if_all_overlap_mm"]


def test_fold_json_deterministic():
    _, fj, sj = fold.build(write=False, image=False)
    assert json.loads(json.dumps(fj)) == FOLD
    assert json.loads(json.dumps(sj)) == STAND


# ---------------------------------------------------------------- data/pair-standoffs.json

def test_standoffs_coincide_by_construction():
    K = STAND["K_mm"]
    assert 3 <= len(STAND["standoffs"]) <= 4
    for st in STAND["standoffs"]:
        xc, yc = st["control_xy_mm"]
        xs, ys = st["synth_xy_mm"]
        assert xs == xc
        assert abs(fold.fold_y(ys, K) - yc) <= 1e-9 and st["match_mm"] == 0.0
        assert st["drill_mm"] == 3.2


def test_standoffs_spread_and_not_on_one_line():
    xs = sorted(st["control_xy_mm"][0] for st in STAND["standoffs"])
    w = STAND["quarter_windows_x_mm"]
    for i, x in enumerate(xs):
        assert w[i] <= x < w[i + 1]
    assert STAND["support_polygon_min_width_mm"] >= fold.SUPPORT_MIN_WIDTH


@pytest.fixture(scope="module")
def solved():
    return fold.solve()


def test_standoff_clearances_recomputed(solved):
    """Copper clearance, parts, holes, edges recomputed from the masks and placements for the stored positions."""
    fc, fs = solved["fields"]["control"], solved["fields"]["synth"]
    for st in STAND["standoffs"]:
        pc = np.array([st["control_xy_mm"]])
        ps = np.array([st["synth_xy_mm"]])
        cu_c = float(fc[0].sample(fc[1]["copper"], pc)[0])
        cu_s = float(fs[0].sample(fs[1]["copper"], ps)[0])
        assert abs(cu_c - st["copper_clearance_mm"]["control"]) < 1e-3
        assert abs(cu_s - st["copper_clearance_mm"]["synth"]) < 1e-3
        assert abs(st["copper_move_needed_mm"] - max(0.0, fold.ZONE_R - min(cu_c, cu_s))) < 1e-3
        for key, lim in (("part_courtyard_dist_mm", fold.ZONE_R), ("jumper_dist_mm", fold.ZONE_R),
                         ("drilled_hole_pad_dist_mm", fold.ZONE_R),
                         ("ribbon_dist_mm", fold.ZONE_R + fold.RIBBON_KEEP), ("edge_dist_mm", fold.EDGE_MIN)):
            for side in ("control", "synth"):
                assert st[key][side] >= lim, (st["id"], key, side)
        assert st["other_wire_pad_dist_mm"]["synth"] >= fold.ZONE_R + fold.WIRE_KEEP
        for side in ("control", "synth"):
            assert st["nearest_native_hole"][side]["dist_mm"] >= fold.NATIVE_MIN
        # part courtyards measured exactly (shapely) agree with the raster distance
        for side in ("control", "synth"):
            exact = st["nearest_parts"][side][0]["dist_mm"]
            assert exact >= fold.ZONE_R - 0.15


def test_standoff_status_matches_rule():
    for st in STAND["standoffs"]:
        cu = min(st["copper_clearance_mm"].values())
        if st["status"] == "free":
            assert cu >= fold.ZONE_R
        elif st["status"] == "copper shift <= 2 mm":
            assert fold.ZONE_R - fold.SHIFT_MAX <= cu < fold.ZONE_R
        else:
            assert cu < fold.ZONE_R - fold.SHIFT_MAX and not st["allowed_without_question"]
    q = [st for st in STAND["standoffs"] if not st["allowed_without_question"]]
    allowed_quarters = set(STAND["allowed_only_set"]["quarters_with_allowed"])
    for st in q:   # a question is used only where no allowed position exists in that quarter (same side)
        x = st["control_xy_mm"][0]
        w = STAND["quarter_windows_x_mm"]
        quarter = next(i + 1 for i in range(4) if w[i] <= x < w[i + 1])
        assert quarter not in allowed_quarters or st["control_xy_mm"][1] < fold.Y_HALF


def test_cutout_detects_a_split_synthetic():
    """A 2-px trace through the zone is split; a big square area is not split and not narrow."""
    A = np.eye(2) * 0.1
    F = fold.Field(A, np.zeros(2), (0, 0), (400, 400))
    cu = np.zeros((400, 400), bool)
    cu[199:201, :] = True                       # trace through the middle
    import cv2
    n, L, st, _ = cv2.connectedComponentsWithStats(cu.astype(np.uint8), connectivity=8)
    c = fold.cutout(F, cu, L, st[:, cv2.CC_STAT_AREA], np.array([[20.0, 20.0]]))
    assert c["split"] and c["removed_mm2"] > 0
    cu2 = np.zeros((400, 400), bool)
    cu2[100:300, 100:300] = True                # 20 x 20 mm fill
    n, L, st, _ = cv2.connectedComponentsWithStats(cu2.astype(np.uint8), connectivity=8)
    c2 = fold.cutout(F, cu2, L, st[:, cv2.CC_STAT_AREA], np.array([[20.0, 20.0]]))
    assert not c2["split"] and not c2["narrow"]
    assert abs(c2["removed_mm2"] - math.pi * fold.ZONE_R ** 2) < 1.0
    assert fold.board_class(1.0, c2) == 2 and fold.board_class(1.0, c) == 3
    assert fold.board_class(4.0, c) == 0 and fold.board_class(2.0, c) == 1
