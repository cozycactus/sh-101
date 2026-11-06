import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import rc.register as R  # noqa: E402
from rc.register import Warp, fit_warp, real_pairs  # noqa: E402


def _true(px):
    x, y = px[:, 0], px[:, 1]
    mm = np.c_[0.05 * x + 10.0, 0.05 * y + 100.0]
    mm[:, 0] += 1.3 * np.sin(2 * np.pi * mm[:, 0] / 500.0) * np.cos(np.pi * mm[:, 1] / 150.0)
    mm[:, 1] += 0.9 * np.sin(2 * np.pi * mm[:, 0] / 400.0)
    return mm


def _synth(seed=0):
    rng = np.random.default_rng(seed)
    gx, gy = np.meshgrid(np.linspace(0, 10000, 40), np.linspace(0, 1500, 5))   # jittered 40 x 5 grid
    px = np.c_[gx.ravel(), gy.ravel()] + rng.uniform(-60, 60, (200, 2))
    return px, _true(px)


def test_recovers_synthetic_warp():   # sinusoidal ~1.3 mm warp over 500 x 75 mm, 200 pairs
    px, mm = _synth()
    w = fit_warp(px, mm)
    rng = np.random.default_rng(1)
    test_px = np.c_[rng.uniform(1000, 9000, 500), rng.uniform(150, 1350, 500)]
    inside = np.all(np.isfinite(w.apply(test_px)), axis=1)
    # keep only points inside the pair hull (the warp proper); outside is the affine fallback
    from scipy.spatial import Delaunay
    inh = Delaunay(w.src).find_simplex(test_px) >= 0   # compare inside the pair hull only
    assert inh.sum() > 300 and inside.all()
    assert np.max(np.abs(w.apply(test_px[inh]) - _true(test_px[inh]))) < 0.05


def test_outside_hull_uses_affine():
    from rc.register import _affine_apply, _affine_fit
    px, mm = _synth()
    w = fit_warp(px, mm)
    assert w.model == "tps" and w.smoothing < 1.0       # a real (non-degenerate) spline
    far = np.array([[-5000.0, -300.0], [20000.0, 3000.0], [5000.0, 9000.0], [11500.0, 750.0],
                    [-1500.0, 750.0], [11500.0, 2900.0], [-1500.0, -1500.0]])   # >= 1400 px outside
    out = w.apply(far)
    assert np.all(np.isfinite(out))
    aff = _affine_apply(_affine_fit(px, mm), far)
    assert np.max(np.hypot(*(out - aff).T)) < 1.0   # within 1 mm of the global affine fitted to the same pairs


def test_degenerate_tps_is_labelled_affine():
    rng = np.random.default_rng(3)
    px = np.c_[rng.uniform(0, 10000, 60), rng.uniform(0, 1500, 60)]
    mm = np.c_[0.05 * px[:, 0] + 10, 0.05 * px[:, 1] + 100] + rng.normal(0, 0.1, (60, 2))
    assert fit_warp(px, mm).model == "affine"


def test_outliers_dropped_and_roundtrip(tmp_path):
    px, mm = _synth()
    mm = mm.copy()
    mm[7] += [3.0, -2.0]
    w = fit_warp(px, mm)
    assert len(w.dropped) >= 1 and any(np.allclose(d[0], px[7]) for d in w.dropped)
    p = tmp_path / "r.json"
    w.save(p)
    w2 = Warp.load(p)
    q = px[:20] + 3.0
    assert np.allclose(w.apply(q), w2.apply(q), atol=1e-9)
    assert len(w2.dropped) == len(w.dropped)


def test_real_residuals():
    w = fit_warp(*real_pairs())   # residuals are leave-one-out residuals of the kept pairs (R27)
    r = w.residuals
    assert np.median(r) < 0.3 and np.percentile(r, 95) < 0.6


def test_loo_prediction_equals_shipped_warp():
    from scipy.spatial import ConvexHull
    from rc.register import _predict_model
    px, mm = _synth()
    w = fit_warp(px, mm)
    assert w.model == "tps"
    i = int(ConvexHull(w.src).vertices[0])            # hull vertex: outside the hull of the rest
    m = np.arange(len(w.src)) != i
    loo = _predict_model("tps", w.smoothing, w.src[m], w.dst[m], w.src[i:i + 1])
    shipped = Warp(w.src[m], w.dst[m], np.zeros(m.sum()), model="tps", smoothing=w.smoothing)
    assert np.allclose(loo, shipped.apply(w.src[i:i + 1]), atol=1e-12)
    assert np.isclose(np.hypot(*(loo[0] - w.dst[i])), R._loo(w.src, w.dst, "tps", w.smoothing)[i])


def test_fast_pw_equals_skimage():
    from rc.register import make_predictor
    px, mm = _synth()
    q = np.c_[np.random.default_rng(5).uniform(0, 10000, 300), np.random.default_rng(6).uniform(0, 1500, 300)]
    a = make_predictor("pw", 0.0, px, mm)(q)
    b = make_predictor("pw", 0.0, px, mm, fast_pw=True)(q)
    assert np.allclose(a, b, atol=1e-6)
