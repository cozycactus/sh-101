"""Coverage thresholds on small rasters and Task 14 read-back regressions."""
import math
from pathlib import Path
import sys

import numpy as np
import pytest

SYNTH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH / "tools"))
import cover_orig as cover  # noqa: E402

EXPORTS = SYNTH / "work/task-14/cover"
BUILDS = {
    "synth": SYNTH / "work/task-13b/v-10/orig.build.json",
    "control": SYNTH / "work/task-C4/build/pub-11/control-orig.build.json",
}


def raster_metrics(matching=100, extra=0, excluded=0):
    original = np.zeros((32, 64), dtype=bool)
    original[1:31:3, 1:31:3] = True
    new = np.zeros_like(original)
    locations = np.flatnonzero(original)
    new.flat[locations[:matching]] = True
    new.flat[(locations + 32)[:extra]] = True
    keep = np.ones_like(original)
    keep.flat[locations[:excluded]] = False
    return {
        "variants": cover.coverage_variants(original, new, {"no_pads_1mm": keep, "no_pads_no_adapt": keep}),
        "tiles_10mm": cover.tile_metrics(original & keep, new & keep, 32, lambda xy: [xy]),
    }


@pytest.mark.parametrize(("check", "matching", "extra", "status"), [
    ("overall_strict", 90, 0, 0),
    ("overall_strict", 89, 0, 1),
    ("overall_strict", 90, 10, 0),
    ("overall_strict", 90, 11, 1),
    ("overall_tol1", 95, 0, 0),
    ("overall_tol1", 94, 0, 1),
    ("overall_tol1", 95, 5, 0),
    ("overall_tol1", 95, 6, 1),
    ("tiles", 85, 0, 0),
    ("tiles", 84, 0, 1),
])
def test_coverage_and_tile_limits(check, matching, extra, status):
    assert cover.assess_checks(raster_metrics(matching, extra))[check]["status"] == status


@pytest.mark.parametrize(("excluded", "status"), [(5, 0), (6, 1)])
def test_exclusion_limit(excluded, status):
    check = cover.assess_checks(raster_metrics(excluded=excluded))["mask_share"]
    assert check["excluded_share_of_copper_area"] == excluded / 100
    assert check["status"] == status


def test_one_pixel_tolerance():
    original = np.zeros((32, 32), dtype=bool)
    original[10:20, 5:15] = True
    new = np.roll(original, 1, axis=1)
    keep = np.ones_like(original)
    variants = cover.coverage_variants(original, new, {"no_pads_1mm": keep})
    checks = cover.assess_checks({"variants": variants})
    assert checks["overall_strict"]["orig_covered"] == 0.9
    assert checks["overall_tol1"]["orig_covered"] == 1.0
    assert checks["overall_tol1"]["extra"] == 0.0


@pytest.mark.parametrize(("angle", "status"), [(0.0999, 0), (0.1001, 1)])
def test_kink_limit(angle, status):
    tip = [1000000, round(1000000 * math.tan(math.radians(angle)))]
    tracks = [
        {"id": "t0.0", "type": "seg", "start_nm": [-1000000, 0], "end_nm": [0, 0], "mid_nm": None},
        {"id": "t0.1", "type": "seg", "start_nm": [0, 0], "end_nm": tip, "mid_nm": None},
    ]
    metrics = raster_metrics()
    metrics["kinks"] = cover.measure_kinks(tracks, {"pads": [], "nodes": [], "chains": [{"id": 0, "ends": []}]})
    check = cover.assess_checks(metrics)["kinks"]
    assert check["joins"] == 1
    assert check["status"] == status


@pytest.mark.parametrize(("radius", "status"), [(1500000, 0), (1499000, 1)])
def test_arc_radius_limit(radius, status):
    track = {"type": "arc", "start_nm": [radius, 0], "mid_nm": [0, radius],
             "end_nm": [-radius, 0], "width_nm": 1000000}
    metrics = raster_metrics()
    metrics["arc_radius"] = cover.measure_arcs([track])
    check = cover.assess_checks(metrics)["arc_radius"]
    assert check["arcs"] == 1
    assert check["status"] == status


def test_accepted_decision_keeps_original_numbers():
    metrics = raster_metrics(matching=80)
    unaccepted = cover.assess_checks(metrics)["tiles"]
    accepted = cover.assess_checks(metrics, {"tiles": "R99: example"})["tiles"]
    assert unaccepted["status"] == 1
    assert accepted == {**unaccepted, "status": 0, "note": f"по решению R99: example; {unaccepted['note']}"}
    # a decision accepts a measured miss only: a row that is met stays as it is, a row that was not measured stays 2
    full = raster_metrics()
    met = cover.assess_checks(full, {"tiles": "R99: example"})["tiles"]
    assert met == cover.assess_checks(full)["tiles"] and met["status"] == 0
    assert "kinks" not in metrics                             # these small metrics carry no kink measurement
    assert cover.assess_checks(metrics, {"kinks": "R99: example"})["kinks"]["status"] == 2


@pytest.mark.parametrize("profile", cover.PROFILES)
def test_coverage_matches_reference(profile):
    copper = EXPORTS / f"{profile}.copper.json"
    reference = EXPORTS / f"cover-{profile}.json"
    paths = cover.PROFILES[profile]
    if not all(p.is_file() for p in (copper, reference, BUILDS[profile], *paths.values())):
        pytest.skip(f"Task 14 {profile} copper, scan exports or reference are missing from work/")
    result, image = cover.analyze_cover(
        profile, cover.read_json(copper), cover.read_json(BUILDS[profile]),
        cover.read_raster(paths["graph_npz"], "origin", "filled"),
        cover.read_raster(paths["mask_npz"], "ink", "restored"),
        cover.read_json(paths["graph_json"]), cover.register.Warp.load(),
        adaptation=cover.read_adaptation() if profile == "synth" else None,
        copper_path=copper.relative_to(SYNTH),
    )
    ref = cover.read_json(reference)
    assert {k: v for k, v in result.items() if k not in ("checks", "exit_code")} == ref
    assert {k: v["status"] for k, v in result["checks"].items()} == {
        "overall_strict": 0, "overall_tol1": 0, "tiles": 1, "mask_share": 1, "kinks": 1, "arc_radius": 0,
    }
    assert result["exit_code"] == 1
    assert image.shape == (2 * ref["shape_px"][0], 2 * ref["shape_px"][1], 3)
