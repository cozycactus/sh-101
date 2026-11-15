"""Task 1 acceptance: the VCO window through the package.

pilot mode (bias_mm=None, flat_deg=None) must reproduce pilot 1 (coverage 0.903 +- 0.005): the port is faithful.
default mode (spline bias limit, flattening angle guard) must not be worse than pilot 1.
"""
import numpy as np
import pytest

from sc import window


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("vco")
    pilot = window.run("vco", out_dir=out / "pilot", cache_dir=out / "cache", images=False, log=None,
                       params=window.PILOT_PARAMS, tag="-pilot")
    new = window.run("vco", out_dir=out / "new", cache_dir=out / "cache", images=False, log=None)
    return pilot, new


def test_port_reproduces_pilot(runs):
    m = runs[0]["metrics"]
    assert m["orig_covered"] == pytest.approx(0.903, abs=0.005)
    assert m["extra"] == pytest.approx(0.132, abs=0.01)


def test_default_is_not_worse_than_pilot(runs):
    p, n = runs[0]["metrics"], runs[1]["metrics"]
    assert n["orig_covered"] >= p["orig_covered"] - 0.002
    assert n["extra"] <= p["extra"] + 0.005
    assert n["kinks_over_2deg_visible"] <= p["kinks_over_2deg_visible"]


@pytest.mark.parametrize("which", [0, 1])
def test_geometry_is_in_roland_mm(runs, which):
    g = runs[which]["geom"]
    assert g["frame"] == "roland_mm"
    assert all(p["frame"] == "roland_mm" for t in g["tracks"] for p in t["pieces"])
    assert all(z["frame"] == "roland_mm" for z in g["zones"])
    # the window sits at scan px * MM_PX: VCO x 2650-3150 px -> ~322-383 mm
    xs = np.array([p["start"][0] for t in g["tracks"] for p in t["pieces"]])
    assert 315 < xs.min() and xs.max() < 390
    ids = [t["id"] for t in g["tracks"]] + [z["id"] for z in g["zones"]] + [p["id"] for p in g["pads"]]
    assert len(ids) == len(set(ids))
