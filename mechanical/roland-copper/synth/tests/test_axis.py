"""Task 9b: axis and half-width from both copper edges (sc.fit, Roland mm), buses of parallel tracks, width set.

Synthetic "scans": copper polygons rendered anti-aliased (4 x 4 supersampling) on paper, grey noise, median-3 -- the
same kind of picture the pipeline reads (sc.geom: paper ~250, copper ~165, ink ~55).  1 px = sc.geom.MM_PX mm unless a
test passes its own px -> mm map.  Chains are given as skeleton-like pixel paths (true centre line rounded to whole px).
"""
import json
import math
import pathlib

import cv2
import numpy as np
import pytest
from skimage.measure import label

from sc import fit, geom

SYNTH = pathlib.Path(__file__).resolve().parents[1]
MMPX = geom.MM_PX
PAPER, COPPER, INK = 250.0, 165.0, 55.0
SS = 4


def to_mm(p):
    return np.asarray(p, float) * MMPX


def ribbon(c, half, eL=0.0, eR=0.0):
    """Polygon (mm) of a track with centre line c (M, 2) mm and half-width half (scalar or (M,)); eL / eR edge noise."""
    c = np.asarray(c, float)
    t = np.gradient(c, axis=0)
    t /= np.hypot(*t.T)[:, None]
    n = np.c_[-t[:, 1], t[:, 0]]
    h = np.broadcast_to(np.asarray(half, float), (len(c),))
    left = c + (h + eL)[:, None] * n
    right = c - (h + eR)[:, None] * n
    return np.r_[left, right[::-1]]


def render(polys_mm, shape, noise=3.0, seed=0, ink_polys_mm=(), mm_to_px=None):
    """Median-3 grey image (uint8 -> float) of copper polygons; ink polygons painted on top.
    Returns (gray, ink_mask, copper) -- copper is the drawn copper (coverage >= 0.5), also under ink (as the mask
    restores it)."""
    H, W = shape
    m2p = mm_to_px or (lambda q: np.asarray(q, float) / MMPX)

    def raster(polys):
        big = np.zeros((H * SS, W * SS), np.uint8)
        for P in polys:
            q = (m2p(P) + 0.5) * SS - 0.5
            cv2.fillPoly(big, [np.round(q * 16).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=4)
        return big.reshape(H, SS, W, SS).mean(axis=(1, 3))

    cov = raster(polys_mm)
    g = PAPER - (PAPER - COPPER) * cov
    ink = np.zeros((H, W), bool)
    if ink_polys_mm:
        ci = raster(ink_polys_mm)
        g = g * (1 - ci) + INK * ci
        ink = ci > 0.5
    rng = np.random.default_rng(seed)
    g = np.clip(g + rng.normal(0, noise, g.shape), 0, 255).astype(np.uint8)
    return cv2.medianBlur(g, 3).astype(float), ink, cov >= 0.5


def skel_px(c_mm, mm_to_px=None):
    """Skeleton-like path: the centre line every 0.5 px, rounded to whole px, consecutive duplicates removed."""
    m2p = mm_to_px or (lambda q: np.asarray(q, float) / MMPX)
    q = m2p(np.asarray(c_mm, float))
    L = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
    t = np.arange(0, L[-1], 0.5)
    p = np.round(np.c_[np.interp(t, L, q[:, 0]), np.interp(t, L, q[:, 1])])
    keep = np.r_[True, np.any(np.diff(p, axis=0) != 0, axis=1)]
    return p[keep]


def chain(cid, c_mm, width_mm, comp, ends=("tip", "tip"), mm_to_px=None, role="track"):
    sk = skel_px(c_mm, mm_to_px)
    return {"id": cid, "role": role, "px": sk, "width_mm": width_mm, "comp": comp,
            "ends": [{"kind": ends[0], "xy_px": sk[0]}, {"kind": ends[1], "xy_px": sk[-1]}], "internal": []}


def line(a, b, step=0.05):
    a, b = np.asarray(a, float), np.asarray(b, float)
    n = int(np.ceil(np.hypot(*(b - a)) / step)) + 1
    return a + np.linspace(0, 1, n)[:, None] * (b - a)


def run_scene(scene, chains, to=to_mm, params=None, sigma_mm=None):
    gray, ink, cu = scene
    comp = label(cu, connectivity=2)
    e = fit.copper_edges(gray, cu, ink, comp=comp)
    for c in chains:                       # chain comp = the label under its skeleton
        q = np.round(c["px"]).astype(int)
        lab = comp[np.clip(q[:, 1], 0, comp.shape[0] - 1), np.clip(q[:, 0], 0, comp.shape[1] - 1)]
        lab = lab[lab > 0]
        c["comp"] = int(np.bincount(lab).argmax()) if len(lab) else 0
    return fit.fit_axes(e, chains, to, params=params, sigma_mm=sigma_mm), e


def dist_to_poly(p, q):
    """Distance from points p to the polyline q."""
    a, b = q[:-1], q[1:]
    ab = b - a
    t = np.clip(np.einsum("kij,ij->ki", p[:, None, :] - a[None], ab) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    foot = a[None] + t[..., None] * ab[None]
    return np.min(np.hypot(*(p[:, None, :] - foot).transpose(2, 0, 1)), axis=1)


# ---------------------------------------------------------------------------------------------- width set

def test_width_set_is_the_kicad_rule():
    assert fit.WIDTH_SET_MM == (0.4, 0.5, 0.6, 0.8, 1.0, 1.27, 1.5, 2.0)
    dru = (SYNTH.parents[2] / "sh101-synth-rb-orig" / "sh101-synth-rb-orig.kicad_dru").read_text()
    for w in fit.WIDTH_SET_MM:
        assert f"A.Width == {w:g}mm" in dru


@pytest.mark.parametrize("meas,want", [(0.31, 0.4), (0.46, 0.5), (0.56, 0.6), (0.83, 0.8), (0.97, 1.0), (1.2, 1.27),
                                       (1.41, 1.5), (1.9, 2.0), (2.6, 2.0)])
def test_snap_width_only_set_values(meas, want):
    assert fit.snap_width(meas) == want


# ---------------------------------------------------------------------------------------------- edges

def test_edges_at_half_tone_and_zero_weight_under_ink():
    c = line((1.0, 3.0), (11.0, 3.0))
    ink = [np.array([[5.0, 2.2], [5.6, 2.2], [5.6, 3.8], [5.0, 3.8]])]       # stroke across the track
    gray, inkm, cu = render([ribbon(c, 0.4)], (50, 100), ink_polys_mm=ink)
    e = fit.copper_edges(gray, cu, inkm)
    xy = to_mm(e["px"])
    near = (xy[:, 0] > 4.8) & (xy[:, 0] < 5.8)
    assert near.any() and np.all(e["w"][near] == 0)
    far = (xy[:, 0] > 2) & (xy[:, 0] < 4) | (xy[:, 0] > 7) & (xy[:, 0] < 10)
    yy = xy[far & (e["w"] > 0), 1]
    assert np.all(np.abs(np.abs(yy - 3.0) - 0.4) < 0.04)          # 50 % tone = the drawn edge


# ---------------------------------------------------------------------------------------------- axis from both edges

def test_axis_on_noisy_edges_recovers_centre_and_width():
    rng = np.random.default_rng(3)
    s = np.linspace(0, 1, 400)
    c = np.c_[1.5 + 14 * s, 3.0 + 0.8 * np.sin(2 * np.pi * s)]                   # gentle S, 14 mm
    k = 9                                                                         # edge noise <= 0.1 mm, along-track
    eL = np.convolve(rng.uniform(-0.1, 0.1, len(s) + k), np.ones(k) / k, "valid")[:len(s)] * 1.6
    eR = np.convolve(rng.uniform(-0.1, 0.1, len(s) + k), np.ones(k) / k, "valid")[:len(s)] * 1.6
    assert np.abs(eL).max() <= 0.1 and np.abs(eR).max() <= 0.1
    scene = render([ribbon(c, 0.3, eL, eR)], (60, 150))
    res, _ = run_scene(scene, [chain(0, c, 0.6, 1)])
    r = res["chains"][0]
    assert r["source"] == "edges" and r["status"] == "auto"
    assert r["width_mm"] == 0.6 and abs(r["width_meas_mm"] - 0.6) < 0.04
    ax = r["axis"][(r["s"] > 1.0) & (r["s"] < r["s"][-1] - 1.0)]
    assert np.max(dist_to_poly(ax, c)) < 0.05
    assert 0.005 < r["sigma_mm"] < 0.1


def test_edges_and_skeleton_go_to_roland_mm_before_the_fit():
    """Anisotropic px -> mm map: the width is measured in mm (after the map), not in px times a scale."""
    A = np.array([[1.04, 0.02], [-0.02, 0.95]]) * MMPX
    Ai = np.linalg.inv(A)
    to = lambda p: np.asarray(p, float) @ A.T                                     # noqa: E731
    m2p = lambda q: np.asarray(q, float) @ Ai.T                                   # noqa: E731
    c = line((1.5, 1.5), (9.5, 9.5))                                             # 45 deg in mm
    scene = render([ribbon(c, 0.5)], (110, 110), mm_to_px=m2p)
    res, _ = run_scene(scene, [chain(0, c, 1.0, 1, mm_to_px=m2p)], to=to)
    r = res["chains"][0]
    assert abs(r["width_meas_mm"] - 1.0) < 0.03
    assert r["width_mm"] == 1.0
    ax = r["axis"][(r["s"] > 1) & (r["s"] < r["s"][-1] - 1)]
    assert np.max(dist_to_poly(ax, c)) < 0.04


def test_under_ink_observations_have_weight_zero():
    """Under an ink blob over the edge the mask says 'copper' out to a bump; with weight 0 the bump does not pull the
    axis.  The same edges with all weights forced to 1 do pull it (the test can fail)."""
    c = line((1.0, 3.0), (13.0, 3.0))
    bump = np.array([[6.0, 3.2], [8.0, 3.2], [8.0, 3.6], [6.0, 3.6]])             # copper under the ink, 0.2 mm out
    ink = [np.array([[5.8, 3.25], [8.2, 3.25], [8.2, 3.9], [5.8, 3.9]])]
    scene = render([ribbon(c, 0.4), bump], (55, 120), ink_polys_mm=ink)
    res, e = run_scene(scene, [chain(0, c, 0.8, 1)])
    r = res["chains"][0]
    sel = (r["s"] > 5.0) & (r["s"] < 9.0)
    assert np.max(np.abs(r["axis"][sel, 1] - 3.0)) < 0.03
    e1 = dict(e, w=np.ones_like(e["w"]))
    ch = chain(0, c, 0.8, r["comp"])
    r1 = fit.fit_axes(e1, [ch], to_mm, params={"axis_robust_k": 1e9})["chains"][0]
    assert np.max(np.abs(r1["axis"][sel, 1] - 3.0)) > 0.05


# ---------------------------------------------------------------------------------------------- width steps

def test_width_step_is_one_taper_of_1_to_2_mm_not_two_caps():
    c = line((1.0, 3.0), (21.0, 3.0))
    half = np.where(c[:, 0] < 11.0, 0.3, 0.5)                                     # 0.6 -> 1.0 mm, abrupt
    scene = render([ribbon(c, half)], (55, 185))
    res, _ = run_scene(scene, [chain(0, c, 0.8, 1)])
    r = res["chains"][0]
    assert [sg["width_mm"] for sg in r["segments"]] == [0.6, 1.0]
    assert len(r["steps"]) == 1
    st = r["steps"][0]
    assert 1.0 <= st["taper_mm"] <= 2.0 and abs(st["xy"][0] - 11.0) < 0.3
    assert (st["from_mm"], st["to_mm"]) == (0.6, 1.0)
    # one axis through the step, no gap, no cap: the set half-width never dips below the narrow side
    d = np.hypot(*np.diff(r["axis"], axis=0).T)
    assert d.max() < 0.15
    hs = r["half_set_mm"]
    assert hs.min() >= 0.3 - 1e-9
    zone = (r["s"] > r["s"][np.argmin(np.abs(r["axis"][:, 0] - 11))] - 1.2) & \
           (r["s"] < r["s"][np.argmin(np.abs(r["axis"][:, 0] - 11))] + 1.2)
    assert np.all(np.diff(hs[zone]) >= -1e-9)                                     # monotone taper
    ramp = r["s"][(hs > 0.3 + 1e-6) & (hs < 0.5 - 1e-6)]
    assert 0.8 <= ramp.max() - ramp.min() <= 2.1                                 # interior samples, 0.1 mm apart
    assert np.max(np.abs(r["axis"][(r["s"] > 2) & (r["s"] < 18), 1] - 3.0)) < 0.03


def test_width_noise_makes_no_step():
    rng = np.random.default_rng(7)
    c = line((1.0, 3.0), (21.0, 3.0))
    k = 15
    wob = np.convolve(rng.uniform(-0.06, 0.06, len(c) + k), np.ones(k) / k, "valid")[:len(c)] * 2.5
    scene = render([ribbon(c, 0.3, wob, wob)], (55, 185))
    res, _ = run_scene(scene, [chain(0, c, 0.6, 1)])
    r = res["chains"][0]
    assert r["steps"] == [] and len(r["segments"]) == 1 and r["width_mm"] == 0.6


# ---------------------------------------------------------------------------------------------- buses

def test_bus_of_six_tracks_keeps_pitch_1_5_mm():
    R, pitch, n = 70.0, 1.5, 6
    ang = np.linspace(-0.22, 0.22, 600)                                           # ~31 mm of a gentle arc
    rng = np.random.default_rng(11)
    polys, cl = [], []
    for k in range(n):
        rk = R + (k - (n - 1) / 2) * pitch
        ck = np.c_[18 + rk * np.sin(ang), 8 + R - rk * np.cos(ang)]
        e = np.convolve(rng.uniform(-0.08, 0.08, len(ang) + 9), np.ones(9) / 9, "valid")[:len(ang)] * 2
        polys.append(ribbon(ck, 0.3, e, -e[::-1]))
        cl.append(ck)
    scene = render(polys, (int(20 / MMPX), int(37 / MMPX)), seed=5)
    chains = [chain(k, cl[k], 0.6, k + 1) for k in range(n)]
    res, _ = run_scene(scene, chains)
    buses = res["buses"]
    assert len(buses) == 1 and sorted(buses[0]["members"]) == list(range(n))
    assert abs(buses[0]["pitch_mm"] - pitch) < 0.05
    for r in res["chains"]:
        assert r["status"] == "bus" and r["bus"] == buses[0]["id"]
    by = {r["chain"]: r for r in res["chains"]}
    for k in range(n - 1):
        a, b = by[k], by[k + 1]
        sa = a["axis"][(a["s"] > 3) & (a["s"] < a["s"][-1] - 3)]
        dd = dist_to_poly(sa, b["axis"])
        assert np.all(np.abs(dd - pitch) <= 0.05), (k, dd.min(), dd.max())


def test_two_tracks_that_diverge_are_not_a_bus():
    a = line((1.0, 3.0), (25.0, 3.0))
    b = np.c_[a[:, 0], 4.5 + 0.12 * (a[:, 0] - 1.0)]                             # 1.5 -> 4.4 mm apart
    scene = render([ribbon(a, 0.3), ribbon(b, 0.3)], (80, 215))
    res, _ = run_scene(scene, [chain(0, a, 0.6, 1), chain(1, b, 0.6, 2)])
    assert res["buses"] == []


# ---------------------------------------------------------------------------------------------- manual review, clearance

def test_rough_edges_go_to_manual_review():
    rng = np.random.default_rng(2)
    c = line((1.0, 4.0), (15.0, 4.0), step=0.12)
    # rough on the scale the 1-px raster keeps (0.6 mm); iid noise per 0.12 mm is averaged away by the raster
    k = 5
    eL = np.clip(np.convolve(rng.normal(0, 0.5, len(c) + k), np.ones(k) / np.sqrt(k), "valid")[:len(c)], -0.55, 0.55)
    eR = np.clip(np.convolve(rng.normal(0, 0.5, len(c) + k), np.ones(k) / np.sqrt(k), "valid")[:len(c)], -0.55, 0.55)
    scene = render([ribbon(c, 0.6, eL, eR)], (70, 135))
    res, _ = run_scene(scene, [chain(0, c, 1.2, 1)])
    r = res["chains"][0]
    assert r["sigma_px"] > 1.2 and r["status"] == "manual" and "sigma" in " ".join(r["reasons"])
    assert any(m["chain"] == 0 for m in res["manual"])


def test_clearance_one_side_shifts_the_axis_within_0_1_mm():
    c = line((1.0, 4.0), (15.0, 4.0))
    other = np.array([[0.5, 4.66], [15.5, 4.66], [15.5, 6.0], [0.5, 6.0]])         # gap 0.17 mm to a 0.98 mm track
    scene = render([ribbon(c, 0.49), other], (70, 135))
    res, _ = run_scene(scene, [chain(0, c, 1.0, 1)])
    r = res["chains"][0]
    assert r["width_mm"] == 1.0
    assert r["clear_min_mm"] >= 0.2 - 1e-3
    assert np.max(np.abs(r["shift_mm"])) <= 0.10 + 1e-9


def test_clearance_both_sides_narrows_to_the_next_set_width():
    c = line((1.0, 4.0), (15.0, 4.0))
    up = np.array([[0.5, 4.66], [15.5, 4.66], [15.5, 6.0], [0.5, 6.0]])
    dn = np.array([[0.5, 3.34], [15.5, 3.34], [15.5, 2.0], [0.5, 2.0]])
    scene = render([ribbon(c, 0.49), up, dn], (70, 135))
    res, _ = run_scene(scene, [chain(0, c, 1.0, 1)])
    r = res["chains"][0]
    assert r["width_mm"] == 0.8 and r["clear_min_mm"] >= 0.2 - 1e-3
    assert any(j["chain"] == 0 and j["from_mm"] == 1.0 and j["to_mm"] == 0.8 for j in res["narrowed"])


# ---------------------------------------------------------------------------------------------- pads

def test_pad_stub_is_a_pad_shape_not_a_track():
    pc = np.array([5.0, 4.0])
    ang = np.linspace(0, 2 * np.pi, 80, endpoint=False)
    disc = pc + 0.8 * np.c_[np.cos(ang), np.sin(ang)]
    finger = np.array([[5.0, 3.75], [6.3, 3.75], [6.3, 4.25], [5.0, 4.25]])        # 0.5 mm wide, to x 6.3
    scene = render([disc, finger], (70, 90))
    st = line(pc + [0.85, 0], (6.15, 4.0))
    ch = chain(0, st, 0.5, 1, ends=("pad", "tip"), role="pad_stub")
    ch["ends"][0].update(xy_px=pc / MMPX, r_pad_mm=0.8, r_cap_mm=0.95, pad="P1")
    res, _ = run_scene(scene, [ch])
    r = res["chains"][0]
    assert r["status"] == "pad" and "axis" not in r
    sh = r["pad_shape"]
    assert sh["pad"] == "P1" and abs(sh["finger_w_mm"] - 0.5) < 0.08
    assert abs(sh["reach_mm"] - 1.3) < 0.1


def test_params_json_mirrors_axis_params():
    d = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in fit.AXIS_PARAMS.items():
        assert d[k] == (list(v) if isinstance(v, tuple) else v), k


# ---- added after the first board run (see the report): lanes, buses never jump a gap ------------------------------

def test_bus_lane_of_two_chains_one_after_another():
    """A long track A; parallel to it, 1.5 mm away, B then C on one line with a 1 mm break: one bus, lanes [A], [B, C]."""
    a = line((1.0, 3.0), (29.0, 3.0))
    b = line((1.0, 4.5), (14.0, 4.5))
    c = line((15.0, 4.5), (29.0, 4.5))
    scene = render([ribbon(a, 0.3), ribbon(b, 0.3), ribbon(c, 0.3)], (70, 250))
    res, _ = run_scene(scene, [chain(0, a, 0.6, 1), chain(1, b, 0.6, 2), chain(2, c, 0.6, 3)])
    assert len(res["buses"]) == 1
    bus = res["buses"][0]
    assert sorted(map(sorted, bus["lanes"])) == [[0], [1, 2]] and abs(bus["pitch_mm"] - 1.5) < 0.05


def test_far_parallel_pairs_are_separate_buses():
    """Two pairs of parallel tracks 9 mm apart (nothing between them is parallel): two buses, never one with a 9 mm
    'pitch'."""
    ls = [line((1.0, y), (25.0, y)) for y in (3.0, 4.5, 13.5, 15.0)]
    scene = render([ribbon(q, 0.3) for q in ls], (150, 215))
    res, _ = run_scene(scene, [chain(k, q, 0.6, k + 1) for k, q in enumerate(ls)])
    assert sorted(sorted(b["members"]) for b in res["buses"]) == [[0, 1], [2, 3]]
    assert all(abs(b["pitch_mm"] - 1.5) < 0.05 for b in res["buses"])
