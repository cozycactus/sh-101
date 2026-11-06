"""Task 10: jumpers from dashed lines (rc.jumpers), R34: ends link copper components."""
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import K  # noqa: E402
from rc.holes import Hole  # noqa: E402
from rc.jumpers import find  # noqa: E402
from rc.register import Warp  # noqa: E402

SRC = np.array([[0.0, 0.0], [1000.0, 0.0], [0.0, 1000.0], [1000.0, 1000.0]])
ident = Warp(SRC, SRC * K, np.zeros(4), model="affine")


def px(v):
    return int(round(v / K))


def dashes(p, q, on=1.5, off=0.8, w=0.25, shape=(px(40), px(30))):
    """Dashed line p->q (mm) on a mask of the drawing's scale (axis-aligned lines only)."""
    m = np.zeros((shape[1], shape[0]), bool)
    n = np.hypot(q[0] - p[0], q[1] - p[1])
    s = 0.0
    while s < n:
        e = min(s + on, n)
        x0, y0 = p[0] + (q[0] - p[0]) * s / n, p[1] + (q[1] - p[1]) * s / n
        x1, y1 = p[0] + (q[0] - p[0]) * e / n, p[1] + (q[1] - p[1]) * e / n
        m[px(min(y0, y1) + 10 - w / 2):px(max(y0, y1) + 10 + w / 2) + 1,
          px(min(x0, x1) + 5):px(max(x0, x1) + 5) + 1] = True
        s += on + off
    return m


def shift(pt):                      # mask coordinates are offset by (5, 10) mm; return board mm
    return (pt[0] + 5, pt[1] + 10)


def holes_at(*pts):
    return [Hole(*shift(p), 0.3, 1.0) for p in pts]


def track(p, q, comp, w=1.0):
    return {"pts": [list(shift(p)), list(shift(q))], "width": w, "component": comp}


def test_dashed_line_between_two_copper_pieces():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0), (10, 0)), cu)
    assert len(j) == 1
    assert {j[0]["comp_a"], j[0]["comp_b"]} == {1, 2}
    assert j[0]["flag_a"] is None and j[0]["flag_b"] is None
    assert abs(j[0]["length"] - 10) < 0.2


def test_ambiguous_end():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0.4), (0, -0.5), (10, 0)), cu)
    assert len(j) == 1
    assert "ambiguous" in (j[0]["flag_a"], j[0]["flag_b"])


def test_dash_crossing_track_without_holes_is_no_jumper():
    cu = {"tracks": [track((5, -3), (5, 3), 7)], "zones": []}
    assert find(dashes((2, 0), (8, 0)), ident, holes_at((5, 3)), cu) == []


def test_partial_line_extended_to_hole():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    # only the first 7.3 mm of the 10 mm jumper are detected; the end hole lies 2.7 mm beyond
    j = find(dashes((0, 0), (7.3, 0)), ident, holes_at((0, 0), (10, 0)), cu)
    assert len(j) == 1
    assert "extended" in (j[0]["flag_a"], j[0]["flag_b"])
    assert {j[0]["comp_a"], j[0]["comp_b"]} == {1, 2}
    assert abs(j[0]["length"] - 10) < 0.05


def test_no_copper_flag():
    cu = {"tracks": [track((0, 0), (0, 4), 1)], "zones": []}
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0), (10, 0)), cu)
    assert j[0]["comp_b"] is None and "no_copper" in (j[0]["flag_a"] or j[0]["flag_b"])


def test_long_holeless_line_on_copper_is_kept_and_short_one_is_not():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    j = find(dashes((0, 0), (10, 0)), ident, [], cu)
    assert len(j) == 1 and j[0]["flag_a"] == "no_hole" and {j[0]["comp_a"], j[0]["comp_b"]} == {1, 2}
    assert find(dashes((0, 0), (3, 0)), ident, [], cu) == []
