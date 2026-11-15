"""Task 1: biarcs and chains in Roland mm (G1 joins, tolerance, ends at pads)."""
import math

import numpy as np
import pytest

from sc import fit
from sc.geom import MM_PX


def deg(u, v):
    u, v = np.asarray(u, float), np.asarray(v, float)
    return math.degrees(math.acos(np.clip(u @ v / (np.hypot(*u) * np.hypot(*v)), -1, 1)))


def unit(x, y):
    v = np.array([x, y], float)
    return v / np.hypot(*v)


def joins(pieces):
    """Kink angles (deg) between consecutive pieces, from their exact end/start tangents."""
    return [deg(fit.piece_tangent(p, "end"), fit.piece_tangent(q, "start")) for p, q in zip(pieces[:-1], pieces[1:])]


def dense(pieces, k=60):
    return np.concatenate([fit.piece_points(p, k) for p in pieces])


@pytest.mark.parametrize("p1,t0,t1", [
    ((5.0, 2.0), (1, 0), (1, 1)),         # C-shape
    ((6.0, 0.0), (1, 0.6), (1, 0)),       # S-shape
    ((4.0, 3.0), (0, 1), (1, 0)),         # quarter turn
    ((5.0, 0.0), (1, 0), (1, 0)),         # parallel tangents
])
def test_biarc_join_is_g1(p1, t0, t1):
    p0 = np.zeros(2)
    ba = fit.biarc(p0, unit(*t0), np.array(p1, float), unit(*t1))
    assert ba is not None and len(ba) == 2
    (a0, ta, m0), (m1, tb, b1) = ba
    assert np.allclose(m0, m1) and np.allclose(a0, p0) and np.allclose(b1, p1)
    # exact construction: end tangent of arc 1 = start tangent of arc 2, ends keep the given tangents
    assert deg(fit.end_tangent(a0, ta, m0), tb) < 1e-6
    assert deg(ta, unit(*t0)) < 1e-6
    assert deg(fit.end_tangent(m1, tb, b1), unit(*t1)) < 1e-6
    # and after writing the pieces out (start / mid / end, as KiCad stores them)
    pcs = fit.pieces_out(ba)
    assert all(p["frame"] == "roland_mm" for p in pcs)
    assert max(joins(pcs), default=0.0) < 1e-6
    assert deg(fit.piece_tangent(pcs[0], "start"), unit(*t0)) < 1e-6
    assert deg(fit.piece_tangent(pcs[-1], "end"), unit(*t1)) < 1e-6


def sinusoid(step, quantise):
    x = np.linspace(0.0, 30.0, int(round(30.0 / step)) + 1)       # ends exactly at the ends of the true curve
    y = 1.5 * np.sin(2 * np.pi * x / 15.0)
    p = np.c_[x, y]
    if quantise:                          # a skeleton lives on the scan pixel grid
        p = np.round(p / MM_PX) * MM_PX
    return p


@pytest.mark.parametrize("quantise", [False, True])
def test_chain_on_sinusoid(quantise):
    pts = sinusoid(MM_PX, quantise)
    pcs = fit.fit_chain(pts, [pts[0], pts[-1]], width_mm=0.6, tol_mm=0.08)
    assert pcs and all(p["frame"] == "roland_mm" for p in pcs)
    assert {p["type"] for p in pcs} <= {"arc", "seg"}
    # continuous
    for p, q in zip(pcs[:-1], pcs[1:]):
        assert np.hypot(*(np.array(p["end"]) - q["start"])) < 1e-9
    # deviation from the true curve, both ways
    xt = np.linspace(0, 30, 6001)
    true = np.c_[xt, 1.5 * np.sin(2 * np.pi * xt / 15.0)]
    got = dense(pcs)
    d1 = max(np.min(np.hypot(*(true - q).T)) for q in got)
    d2 = max(np.min(np.hypot(*(got - q).T)) for q in true[::10])
    assert max(d1, d2) <= 0.08, (d1, d2)
    # no visible kinks
    assert max(joins(pcs), default=0.0) <= 0.1


def test_end_at_pad_does_not_turn_back():
    # a straight track along +x whose skeleton overshoots the pad centre and wobbles off to the side
    x = np.arange(0.0, 5.2, MM_PX)
    pts = np.c_[x, 0.05 * np.sin(x)]
    pad = {"xy": (4.55, 0.30), "kind": "pad", "reach": 0.6}
    pcs = fit.fit_chain(pts, [pts[0], pad], width_mm=0.5, tol_mm=0.08)
    assert np.hypot(*(np.array(pcs[-1]["end"]) - pad["xy"])) <= pad["reach"]
    # never turns back: every join and the arrival direction stay well under 90 degrees
    assert max(joins(pcs), default=0.0) < 90.0
    assert deg(fit.piece_tangent(pcs[-1], "end"), (1.0, 0.0)) < 90.0


def test_end_at_pad_behind_the_curve_end():
    # the pad centre lies behind the last skeleton point: the curve is cut back, no hairpin
    x = np.arange(0.0, 6.0, MM_PX)
    pts = np.c_[x, np.zeros_like(x)]
    pad = {"xy": (5.3, -0.2), "kind": "pad", "reach": 0.6}
    pcs = fit.fit_chain(pts, [pts[0], pad], width_mm=0.5, tol_mm=0.08)
    assert max(joins(pcs), default=0.0) < 90.0
    for p in pcs:
        assert deg(fit.piece_tangent(p, "start"), (1.0, 0.0)) < 90.0
        assert deg(fit.piece_tangent(p, "end"), (1.0, 0.0)) < 90.0
