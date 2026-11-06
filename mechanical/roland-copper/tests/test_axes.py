"""rc/axes.py: actuator axes of the panel parts and placement with the axis fixed (ruling R17)."""
import math
import pathlib
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.axes import axis_for, circle_fit, kicad_rotate, lug_axis, place_on_axis  # noqa: E402
from rc.deviation import best_fit  # noqa: E402

PADS = np.array([[0.0, 0.0], [0.0, 3.5], [33.5, 0.0]])          # PTA-like, asymmetric
CENTRE_LOCAL = (16.75, 1.75)


def test_circle_fit_recovers_centre_and_radius():
    t = np.radians(np.arange(15, 360, 30))
    pts = np.c_[100 + 9.6 * np.cos(t), 50 + 9.6 * np.sin(t)]
    cx, cy, r, rms = circle_fit(pts)
    assert (cx, cy, r) == pytest.approx((100, 50, 9.6), abs=1e-9) and rms < 1e-9


def test_lug_axis_midpoint_and_direction():
    c, ang = lug_axis([(10.0, 20.0), (10.0, 42.0)])
    assert c == pytest.approx((10.0, 31.0)) and (ang % 180) == pytest.approx(90.0)


def test_kicad_rotate_matches_best_fit_convention():
    tgt = kicad_rotate(PADS, 90) + (200.0, 100.0)
    f = best_fit(PADS, tgt)
    assert f.kicad_rot == 90 and (f.dx, f.dy) == pytest.approx((200.0, 100.0), abs=1e-6)


def test_place_on_axis_exact():
    pos = np.array([200.0, 100.0])
    tgt = kicad_rotate(PADS, 90) + pos
    centre = kicad_rotate(np.array([CENTRE_LOCAL]), 90)[0] + pos
    f = place_on_axis(PADS, tgt, CENTRE_LOCAL, {"kind": "shaft", "centre": tuple(centre)})
    assert f.kicad_rot == 90 and f.max_dev == pytest.approx(0, abs=1e-9)
    assert (f.dx, f.dy) == pytest.approx(tuple(pos)) and f.axis_err == pytest.approx(0, abs=1e-9)


def test_lever_axis_limits_rotations():
    """A vertical lug line only allows rotations that put the lever (local +x) vertical."""
    pos = np.array([200.0, 100.0])
    tgt = kicad_rotate(PADS, 0) + pos                       # horizontal pins: best without the axis
    lever = {"kind": "lever", "centre": (210.0, 120.0), "direction": 90.0}
    f = place_on_axis(PADS, tgt, CENTRE_LOCAL, lever, lever_local=(1.0, 0.0))
    assert f.kicad_rot in (90, 270)


def test_place_on_axis_respects_function():
    pos = np.array([0.0, 0.0])
    sym = np.array([[-1.0, 0.0], [1.0, 0.0]])                 # symmetric: 0 and 180 tie
    f = place_on_axis(sym, sym + pos, (0, 0), {"kind": "actuator", "centre": (0.0, 0.0)},
                      func={0: {1}})                          # pad 0 must land on target 1
    assert f.kicad_rot == 180


def test_axis_for_kinds():
    cur = {"lugs": {"RV10": [[95.87, 175.01], [95.82, 197.27]],
                    "SW4": [[224.5, 173.1], [233.1, 173.1], [224.4, 197.3], [232.9, 197.2]]},
           "axes": {"RV9": [65.065, 185.509]}}
    t = np.radians(np.arange(15, 360, 30))
    ring = np.c_[123 + 9.6 * np.cos(t), 185 + 9.6 * np.sin(t)].tolist()
    targets = {"S2": ring + [[124, 178], [118, 188], [129, 189]]}
    assert axis_for("RV10", cur, targets)["kind"] == "lever"
    assert axis_for("RV9", cur, targets)["centre"] == (65.065, 185.509)
    assert axis_for("S2", cur, targets)["centre"] == pytest.approx((123, 185), abs=1e-9)
    assert axis_for("SW4", cur, targets)["centre"] == pytest.approx((228.725, 185.175))
