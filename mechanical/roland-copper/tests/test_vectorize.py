import json
import pathlib
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import K  # noqa: E402
from rc.register import Warp  # noqa: E402
from rc.vectorize import save, vectorize  # noqa: E402


def mm(v):
    return int(round(v / K))


def _warp(sx=K, sy=K):
    src = np.array([[0.0, 0.0], [1000.0, 0.0], [0.0, 1000.0], [1000.0, 1000.0]])
    return Warp(src, src * [sx, sy], np.zeros(4), model="affine")


ident = _warp()                      # drawing pixels -> mm at the drawing scale K


def canvas(w=30, h=20):
    return np.zeros((mm(h), mm(w)), bool)


def hbar(c, x0, x1, y, w):
    c[mm(y - w / 2):mm(y - w / 2) + mm(w), mm(x0):mm(x1)] = True


def vbar(c, x, y0, y1, w):
    c[mm(y0):mm(y1), mm(x - w / 2):mm(x - w / 2) + mm(w)] = True


def max_step(pts):
    p = np.asarray(pts)
    return float(np.hypot(*np.diff(p, axis=0).T).max())


def length(pts):
    p = np.asarray(pts)
    return float(np.hypot(*np.diff(p, axis=0).T).sum())


def endpoints_shared(tracks):
    """The tracks form one connected piece, joined only through exactly equal end points."""
    parent = list(range(len(tracks)))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i
    seen = {}
    for i, t in enumerate(tracks):
        for p in (tuple(t.pts[0]), tuple(t.pts[-1])):
            if p in seen:
                parent[find(i)] = find(seen[p])
            seen.setdefault(p, i)
    return len(tracks) > 0 and len({find(i) for i in range(len(tracks))}) == 1


def test_straight_bar_is_one_track():   # 1.5 mm wide, 20 mm long
    bar = canvas()
    hbar(bar, 5, 25, 10, 1.5)
    c = vectorize(bar, ident)
    assert len(c.tracks) == 1 and c.tracks[0].width == pytest.approx(1.5, abs=0.1)
    assert not c.zones
    assert length(c.tracks[0].pts) > 17.5                       # the centre-line spans the bar
    assert np.allclose(np.asarray(c.tracks[0].pts)[:, 1], 10, atol=0.1)   # and stays on its axis


def test_l_shape_two_segments_joined():
    lshape = canvas()
    hbar(lshape, 5, 20.75, 5, 1.5)
    vbar(lshape, 20, 5, 18, 1.5)
    c = vectorize(lshape, ident)
    assert endpoints_shared(c.tracks)
    pts = np.concatenate([t.pts for t in c.tracks])
    assert np.hypot(*(pts - [20, 5]).T).min() < 0.6             # the centre-line turns at the corner
    assert all(t.width == pytest.approx(1.5, abs=0.1) for t in c.tracks)


def test_t_junction_shares_one_exact_point():
    t = canvas()
    hbar(t, 5, 25, 5, 1.0)
    vbar(t, 15, 5, 17, 1.0)
    c = vectorize(t, ident)
    assert len(c.tracks) == 3
    ends = [tuple(p) for tr in c.tracks for p in (tr.pts[0], tr.pts[-1])]
    common = [p for p in set(ends) if ends.count(p) == 3]
    assert len(common) == 1 and np.hypot(common[0][0] - 15, common[0][1] - 5) < 0.6
    assert endpoints_shared(c.tracks)


def test_wide_blob_is_zone():   # 8 x 6 mm
    blob = canvas()
    blob[mm(5):mm(11), mm(5):mm(13)] = True
    c = vectorize(blob, ident)
    assert not c.tracks and len(c.zones) == 1
    from shapely.geometry import Polygon
    assert Polygon(c.zones[0].polygon).area == pytest.approx(48, rel=0.03)


def test_step_and_rounding():
    curve = np.zeros((mm(30), mm(30)), np.uint8)
    cv2.ellipse(curve, (mm(10), mm(5)), (mm(15), mm(15)), 0, 0, 120, 1, mm(0.7))   # inside the canvas
    c = vectorize(curve.astype(bool), ident)
    assert c.tracks
    for t in c.tracks:
        # round(w * 10) == w * 10 is false in floating point for e.g. 0.7, hence approx
        assert max_step(t.pts) <= 0.26 and t.width * 10 == pytest.approx(round(t.width * 10), abs=1e-9)
    assert sum(length(t.pts) for t in c.tracks) > 0.95 * 15 * np.radians(120)


def test_pad_with_hole_is_a_track_end_not_a_ring():
    c0 = canvas()
    hbar(c0, 5, 16, 10, 0.6)
    pad = c0.astype(np.uint8)
    cv2.circle(pad, (mm(16), mm(10)), mm(1.1), 1, -1)
    cv2.circle(pad, (mm(16), mm(10)), mm(0.35), 0, -1)                    # the drill hole
    c = vectorize(pad.astype(bool), ident)
    assert len(c.tracks) == 1
    p = np.asarray(c.tracks[0].pts)
    assert not np.allclose(p[0], p[-1])                                   # not a closed loop
    end = p[np.argmax(p[:, 0])]
    assert np.hypot(end[0] - 16, end[1] - 10) < 0.3                      # it ends at the pad centre
    assert c.tracks[0].width == pytest.approx(0.6, abs=0.1)              # width of the track, not the pad


def test_rim_noise_spurs_pruned():
    bar = canvas()
    hbar(bar, 5, 25, 10, 1.0)
    rng = np.random.default_rng(0)
    for x in rng.uniform(6, 24, 12):                                      # 2-3 px bumps on both edges
        y = 10 + rng.choice([-1, 1]) * 0.5
        bar[mm(y) - 2:mm(y) + 2, mm(x):mm(x) + 3] = True
    c = vectorize(bar, ident)
    assert len(c.tracks) == 1 and c.tracks[0].width == pytest.approx(1.0, abs=0.1)


def test_zone_keeps_hole():
    blob = canvas()
    blob[mm(5):mm(15), mm(5):mm(17)] = True
    blob[mm(9):mm(11), mm(10):mm(12)] = False                             # 2 x 2 mm hole
    c = vectorize(blob, ident)
    assert not c.tracks and len(c.zones) == 1
    z = c.zones[0]
    assert len(z.holes) == 1
    from shapely.geometry import Polygon
    assert Polygon(z.holes[0]).area == pytest.approx(4, rel=0.1)
    assert Polygon(z.polygon, z.holes).area == pytest.approx(116, rel=0.03)


def test_width_uses_local_scale_of_warp():
    bars = canvas()
    hbar(bars, 3, 12, 5, 1.5)        # horizontal: its width runs along y
    vbar(bars, 20, 3, 15, 1.5)       # vertical: its width runs along x
    c = vectorize(bars, _warp(K, 1.2 * K))
    w = sorted((abs(np.ptp(np.asarray(t.pts)[:, 0])) > 5, t.width) for t in c.tracks)
    assert len(w) == 2
    assert w[0][1] == pytest.approx(1.5, abs=0.1)     # vertical bar, x scale K
    assert w[1][1] == pytest.approx(1.8, abs=0.1)     # horizontal bar, y scale 1.2 K


def test_components_and_mixed_component(tmp_path):
    m = canvas(40, 20)
    hbar(m, 3, 15, 5, 0.8)                              # component A: a track
    m[mm(8):mm(16), mm(20):mm(30)] = True               # component B: pour ...
    hbar(m, 29, 38, 12, 0.8)                            # ... with a track joined to it
    c = vectorize(m, ident)
    assert len(c.tracks) == 1 and len(c.zones) == 1
    assert c.tracks[0].component != c.zones[0].component
    from shapely.geometry import Polygon
    assert Polygon(c.zones[0].polygon).bounds[2] > 37   # the joined track is inside the zone
    p = tmp_path / "g.json"
    save(c, p)
    d = json.loads(p.read_text())
    assert set(d) >= {"tracks", "zones"}
    assert d["tracks"][0]["width"] == c.tracks[0].width and d["tracks"][0]["component"] == c.tracks[0].component
    assert len(d["tracks"][0]["pts"][0]) == 2 and "holes" in d["zones"][0] and "polygon" in d["zones"][0]


def test_width_step_splits_the_polyline():
    m = canvas()
    hbar(m, 3, 10, 10, 1.6)
    hbar(m, 9.5, 24, 10, 0.6)                           # one conductor, 1.6 mm then 0.6 mm
    c = vectorize(m, ident)
    assert sorted(t.width for t in c.tracks) == pytest.approx([0.6, 1.6], abs=0.1)
    assert endpoints_shared(c.tracks)


def test_tapered_tip_cap_stays_on_copper():
    m = canvas().astype(np.uint8)
    hbar_ = np.zeros_like(m, bool)
    hbar(hbar_, 3, 14, 10, 1.5)
    m[hbar_] = 1
    tri = np.array([[mm(14), mm(10 - 0.75)], [mm(14), mm(10 + 0.75)], [mm(18), mm(10)]], np.int32)
    cv2.fillPoly(m, [tri], 1)                           # the 1.5 mm bar tapers to a point over 4 mm
    c = vectorize(m.astype(bool), ident)
    dt = cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    for t in c.tracks:
        for x, y in (t.pts[0], t.pts[-1]):              # the round cap (radius w/2) fits in the copper
            assert dt[int(round(y / K)), int(round(x / K))] * K >= t.width / 2 - 0.1


def test_zone_holes_split_by_a_1px_line_stay_holes():
    blob = canvas()
    blob[mm(4):mm(16), mm(4):mm(20)] = True
    blob[mm(8):mm(12), mm(8):mm(16)] = False
    blob[mm(8):mm(12), mm(12)] = True                     # two 4 x 4 mm holes split by a 1 px copper line
    c = vectorize(blob, ident)
    assert not c.tracks and len(c.zones) == 1
    from shapely.geometry import Point, Polygon
    z = Polygon(c.zones[0].polygon, c.zones[0].holes)
    assert not z.contains(Point(10, 10)) and not z.contains(Point(14, 10))
    assert z.area == pytest.approx(16 * 12 - 32, rel=0.03)


def test_zone_joined_by_a_diagonal_pixel_is_one_zone():
    blob = canvas()
    blob[mm(3):mm(9), mm(3):mm(9)] = True
    blob[mm(9):mm(15), mm(9):mm(15)] = True               # 6 x 6 mm squares touching corner to corner
    blob[mm(9), mm(9) - 1] = False                         # only the diagonal pixel pair links them
    c = vectorize(blob, ident)
    assert not c.tracks and len(c.zones) == 1


def caps_on_copper(c, mask, tol=0.1):
    dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    return all(dt[int(round(y / K)), int(round(x / K))] * K >= t.width / 2 - tol
               for t in c.tracks for x, y in (t.pts[0], t.pts[-1]))


def test_wide_stem_tee_cap_stays_on_copper():
    m = canvas()
    hbar(m, 4, 26, 6, 0.6)
    vbar(m, 15, 6, 17, 2.0)                             # a 2 mm stem tees into a 0.6 mm track
    c = vectorize(m, ident)
    assert caps_on_copper(c, m)
    assert endpoints_shared(c.tracks)
    assert max(t.width for t in c.tracks) == pytest.approx(2.0, abs=0.1)


@pytest.mark.parametrize("spur_x", [12.2, 12.6])
def test_junction_at_a_width_step_cap_stays_on_copper(spur_x):
    m = canvas()
    hbar(m, 4, 12, 10, 0.8)
    hbar(m, 12, 26, 10.6, 2.0)                          # 0.8 mm steps up to 2.0 mm ...
    vbar(m, spur_x, 3, 10, 0.6)                         # ... where a 0.6 mm branch leaves
    c = vectorize(m, ident)
    assert caps_on_copper(c, m)
    assert endpoints_shared(c.tracks)
    assert max(t.width for t in c.tracks) == pytest.approx(2.0, abs=0.1)


def test_closed_ring_is_one_closed_track():
    m = np.zeros((mm(20), mm(20)), np.uint8)
    cv2.circle(m, (mm(10), mm(10)), mm(6), 1, mm(0.6))   # a 0.6 mm ring around a 113 mm2 hole (not filled)
    c = vectorize(m.astype(bool), ident)
    assert len(c.tracks) == 1 and c.tracks[0].pts[0] == c.tracks[0].pts[-1]
    assert c.tracks[0].width == pytest.approx(0.6, abs=0.1)
    assert length(c.tracks[0].pts) == pytest.approx(2 * np.pi * 6, rel=0.03)


@pytest.fixture(scope="module")
def real():
    from rc.geom import IMG_H, IMG_W, load_ref_gray
    from rc.segment import segment
    from rc.vectorize import _fill_small_holes
    cu = segment(load_ref_gray()).copper
    w = Warp.load()
    c = vectorize(cu, w)
    gx, gy = np.meshgrid(np.linspace(0, IMG_W, 40), np.linspace(0, IMG_H, 10))
    px = np.c_[gx.ravel(), gy.ravel()]
    inv = np.linalg.lstsq(np.c_[w.apply(px), np.ones(len(px))], px, rcond=None)[0]     # mm -> px
    lab = cv2.connectedComponents(cu.astype(np.uint8), connectivity=8)[1]
    return c, cu, _fill_small_holes(cu, lab) > 0, inv


def test_real_centre_lines_and_caps_on_copper(real):
    c, cu, filled, inv = real
    far = cv2.distanceTransform((~filled).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    dt = cv2.distanceTransform(filled.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)

    def at(img, p):
        q = np.round(np.c_[np.asarray(p, float), np.ones(len(p))] @ inv).astype(int)
        return img[q[:, 1], q[:, 0]] * K
    assert len(c.tracks) > 300 and len(c.zones) > 10
    assert max(at(far, t.pts).max() for t in c.tracks) <= 0.12               # centre-lines stay on copper
    assert all((at(dt, [t.pts[0], t.pts[-1]]) >= t.width / 2 - 0.1).all() for t in c.tracks)   # caps fit
    assert all(max_step(t.pts) <= 0.26 for t in c.tracks if len(t.pts) > 1)


def test_real_gap_between_parallel_conductors_is_not_filled(real):
    from shapely.geometry import Point, Polygon
    c = real[0]
    gap = Point(116.5, 166.2)      # ~0.3 mm gap inside component 31 (S2 window): a hole of its zone
    assert not any(Polygon(z.polygon, z.holes).contains(gap) for z in c.zones)
