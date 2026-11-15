"""Task 4: scan px -> Roland mm (sc.register), synthetic cases.

The synthetic board: 490 x 88 mm, axis-aligned packages (DIP-16, DIP-8, SIP rows) whose pin layout is known in mm;
the "scan" sees them through a smooth distortion (1.3 mm amplitude) and a small rotation.  Package geometry only
fixes the local scale and orientation: the warp has to integrate it into positions.
"""
import json

import numpy as np
import pytest

from sc import geom, register

MM = geom.MM_PX
P = 2.54


def _packages(seed=1, cols=16, rows=3, noise_mm=0.0):
    """Packages on a jittered grid over 490 x 88 mm.  Returns true_mm (n,2), layout L (n,2), groups (n,)."""
    rng = np.random.default_rng(seed)
    true, lay, grp = [], [], []
    gi = 0
    for i in range(cols):
        for j in range(rows):
            x0 = 8 + i * (474 / cols) + rng.uniform(0, 8)
            y0 = 6 + j * (76 / rows) + rng.uniform(0, 6)
            kind = (i + j) % 3
            if kind == 0:                                   # DIP-16, horizontal
                L = [(k * P, r * 7.62) for r in (0, 1) for k in range(8)]
            elif kind == 1:                                 # DIP-8, vertical
                L = [(r * 7.62, k * P) for r in (0, 1) for k in range(4)]
            else:                                           # SIP-9, horizontal
                L = [(k * P, 0.0) for k in range(9)]
            for lx, ly in L:
                true.append((x0 + lx, y0 + ly))
                lay.append((lx, ly))
                grp.append(f"g{gi}")
            gi += 1
    true = np.array(true) + rng.normal(0, noise_mm, (len(true), 2))
    return true, np.array(lay, float), np.array(grp)


def _sine(mm):
    """Smooth distortion of the drawing, mm -> mm: 1.3 mm amplitude along 490 mm, plus a little in y."""
    x, y = mm[:, 0], mm[:, 1]
    w = 2 * np.pi / 490.0
    dx = 1.3 * np.sin(w * x + 0.4) + 0.25 * np.sin(np.pi * y / 88.0)
    dy = 1.3 * np.sin(w * x) + 0.2 * np.cos(w * x * 2)
    return np.c_[dx, dy]


def _to_scan(mm, distort=None, rot_deg=0.15, origin_px=(450.0, 2160.0)):
    d = mm + (distort(mm) if distort else 0.0)
    a = np.radians(rot_deg)
    R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return (d - 245.0) @ R.T / MM + np.asarray(origin_px) + 245.0 / MM


def _gauge_free(err):
    """The warp is defined up to a translation (its gauge): compare after removing the mean offset."""
    return np.hypot(*(err - err.mean(0)).T)


def test_sinusoidal_distortion_is_removed():
    true, L, g = _packages()
    src = _to_scan(true, _sine)
    w = register.fit_roland(src, L, g, models=("tps",), smoothings=(1e-4,), cv=False)
    e = _gauge_free(w.apply(src) - true)
    assert e.max() < 0.05, e.max()
    # also between the packages: a grid of points inside the support
    from scipy.spatial import Delaunay
    gx, gy = np.meshgrid(np.linspace(20, 470, 40), np.linspace(8, 70, 8))
    grid = np.c_[gx.ravel(), gy.ravel()]
    grid = grid[Delaunay(true).find_simplex(grid) >= 0]
    assert len(grid) > 200
    eg = w.apply(_to_scan(grid, _sine)) - grid
    off = (w.apply(src) - true).mean(0)
    assert np.hypot(*(eg - off).T).max() < 0.05
    # and the rigid models cannot do it
    ws = register.fit_roland(src, L, g, models=("similarity",), cv=False)
    assert _gauge_free(ws.apply(src) - true).max() > 0.5


def test_tps_warp_is_the_rbf_interpolator_on_posed_pairs():
    """The joint solve (warp + package poses) equals scipy RBFInterpolator refitted on the posed pairs: that is
    what makes the warp restorable from data/roland_warp.json."""
    from scipy.interpolate import RBFInterpolator
    true, L, g = _packages(cols=6)
    src = _to_scan(true, _sine)
    w = register.fit_roland(src, L, g, models=("tps",), smoothings=(1e-3,), cv=False)
    rbf = RBFInterpolator(src / 1000.0, w.dst, kernel="thin_plate_spline", smoothing=1e-3, degree=1)
    q = src + np.array([7.0, -3.0])
    assert np.abs(rbf(q / 1000.0) - w.apply(q)).max() < 1e-6


def test_json_roundtrip(tmp_path):
    true, L, g = _packages(cols=6)
    src = _to_scan(true, _sine)
    for model in ("similarity", "affine", "pw", "tps"):
        w = register.fit_roland(src, L, g, models=(model,), cv=False)
        p = tmp_path / f"{model}.json"
        p.write_text(json.dumps(w.to_dict()))
        w2 = register.Warp.from_dict(json.loads(p.read_text()))
        q = src[::5] + 3.3
        assert w2.model == model
        assert np.abs(w2.apply(q) - w.apply(q)).max() < 1e-6, model


@pytest.mark.parametrize("model", ["similarity", "affine", "pw", "tps"])
def test_values_outside_the_hull_are_finite(model):
    true, L, g = _packages(cols=8)
    src = _to_scan(true, _sine)
    w = register.fit_roland(src, L, g, models=(model,), cv=False)
    lo, hi = src.min(0), src.max(0)
    far = np.array([[lo[0] - 3000, lo[1] - 3000], [hi[0] + 3000, hi[1] + 3000], [lo[0] - 200, hi[1] + 50],
                    [hi[0] + 100, lo[1] - 100], [-1e5, 1e5]])
    out = w.apply(far)
    assert np.isfinite(out).all()
    # near the hull (up to 300 px = 36 mm out) the warp stays close to its own affine part
    near = far[2:4]
    assert np.hypot(*(w.apply(near) - w.affine_apply(near)).T).max() < 3.0


def test_rigid_truth_selects_a_rigid_model():
    """Selection is by hold-out error (package / 20 x 20 mm block), not by residuals on the pairs: with an undistorted
    drawing and pad noise, the flexible models fit the pairs better but do not predict held-out packages better."""
    true, L, g = _packages(seed=3, cols=8, noise_mm=0.03)
    src = _to_scan(true, None, rot_deg=0.3)
    w = register.fit_roland(src, L, g, smoothings=(1e-5, 1e-3, 1e-1), drop=False)
    table = {(t["model"], t.get("smoothing")): t for t in w.comparison}
    assert w.model in ("similarity", "affine"), w.model
    tps_fit = min(t["fit_p95_mm"] for t in w.comparison if t["model"] == "tps")
    assert tps_fit < table[(w.model, None)]["fit_p95_mm"]          # TPS wins on the pairs ...
    assert w.residual_kind.startswith("hold-out")                   # ... the reported residuals are hold-out errors


def test_distorted_drawing_selects_a_flexible_model():
    true, L, g = _packages(seed=4, cols=10)
    src = _to_scan(true, _sine)
    w = register.fit_roland(src, L, g, smoothings=(1e-4, 1e-2), drop=False)
    assert w.model in ("tps", "pw"), w.model
    sim = [t for t in w.comparison if t["model"] == "similarity"][0]
    assert w.stats()["p95_mm"] < sim["cv_p95_mm"] / 3


def test_leave_package_out_catches_a_wrong_package():
    """A package drawn 4 % too long is absorbed by a flexible fit on the pairs, but its hold-out error shows it."""
    true, L, g = _packages(seed=5, cols=8)
    bad = g == "g4"
    c = true[bad].mean(0)
    true = true.copy()
    true[bad] = c + (true[bad] - c) * 1.04
    src = _to_scan(true, _sine)
    w = register.fit_roland(src, L, g, models=("tps",), smoothings=(1e-5,), drop=False)
    i = np.where(bad)[0]
    assert np.nanmax(w.residuals_group[i]) > 0.1
    assert w.fit_residuals[i].max() < np.nanmax(w.residuals_group[i]) / 3


def test_outlier_pair_is_dropped_with_reason():
    true, L, g = _packages(seed=6, cols=8)
    src = _to_scan(true, _sine)
    src[10] += (6.0, -5.0)                                  # a misread hole, 0.95 mm off
    w = register.fit_roland(src, L, g, models=("tps",), smoothings=(1e-3,))
    dropped = {d["index"] for d in w.dropped}
    assert 10 in dropped
    assert all(d["why"] for d in w.dropped)
    assert len(dropped) <= 3


def test_free_scale_group_only_fixes_orientation():
    """A row of unknown pitch (2.50 or 2.54) constrains orientation and straightness, not scale."""
    true, L, g = _packages(seed=7, cols=8)
    src = _to_scan(true, None, rot_deg=0.0)
    row = np.array([[100 + k * 2.50, 50.0] for k in range(8)])
    src2 = np.r_[src, _to_scan(row, None, rot_deg=0.0)]
    L2 = np.r_[L, np.c_[np.arange(8) * 2.54, np.zeros(8)]]           # nominal layout says 2.54
    g2 = np.r_[g, ["row"] * 8]
    w = register.fit_roland(src2, L2, g2, opts={"row": {"scale": "free"}}, models=("affine",), cv=False)
    e = _gauge_free(w.apply(src) - true)
    assert e.max() < 0.01
    assert abs(w.poses["row"]["scale"] - 2.50 / 2.54) < 1e-3
