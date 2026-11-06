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


def zone(cx, cy, half, comp):
    x, y = shift((cx, cy))
    return {"polygon": [[x - half, y - half], [x + half, y - half], [x + half, y + half], [x - half, y + half]],
            "holes": [], "component": comp}


def both(j):
    return {j["comp_a"], j["comp_b"]}


def test_dashed_line_between_two_copper_pieces():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0), (10, 0)), cu)
    assert len(j) == 1 and both(j[0]) == {1, 2}
    assert j[0]["flag_a"] == "hole" and j[0]["flag_b"] == "hole" and not j[0]["suspect"]


def test_ambiguous_end():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0.4), (0, -0.5), (10, 0)), cu)
    assert len(j) == 1 and (j[0]["ambiguous_a"] or j[0]["ambiguous_b"])


def test_dash_crossing_track_without_ends_is_no_jumper():
    cu = {"tracks": [track((5, -3), (5, 3), 7)], "zones": []}
    assert find(dashes((2, 0), (8, 0)), ident, holes_at((5, 3)), cu) == []
    assert find(dashes((0, 0), (10, 0)), ident, [], cu) == []      # long line, ends on bare paper


def test_partial_line_extended_to_hole():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2)], "zones": []}
    j = find(dashes((0, 0), (7.3, 0)), ident, holes_at((0, 0), (10, 0)), cu)
    assert len(j) == 1 and "extended" in (j[0]["flag_a"], j[0]["flag_b"])
    assert both(j[0]) == {1, 2} and abs(j[0]["length"] - 10) < 0.05 and not j[0]["suspect"]


def test_ends_on_pads_without_holes():
    cu = {"tracks": [], "zones": [zone(0, 0, 1.5, 1), zone(10, 0, 1.5, 2)]}
    j = find(dashes((0, 0), (10, 0)), ident, [], cu)
    assert len(j) == 1 and both(j[0]) == {1, 2}
    assert j[0]["flag_a"] == "dash_on_pad" and j[0]["flag_b"] == "dash_on_pad"


def test_j01_pattern_truncated_line_resolves_to_pad_not_crossed_track():
    # line cut short (6.5 mm of 10) just past a track it crosses; the real pad lies at 10 mm
    cu = {"tracks": [track((5.5, -3), (5.5, 3), 99, w=1.0), track((0, 0), (0, 3), 1)],
          "zones": [zone(10, 0, 1.5, 2)]}
    j = find(dashes((0, 0), (6.5, 0)), ident, holes_at((0, 0)), cu)
    assert len(j) == 1 and both(j[0]) == {1, 2}
    assert 99 not in both(j[0]) and j[0]["flag_b"] == "extended" and abs(j[0]["length"] - 9.3) < 0.8


def test_two_dash_line_over_crossing_tracks_with_lands_is_kept():
    # rej00 pattern: only 3 dashes survive between tracks; lands at both ends 10 mm apart
    cu = {"tracks": [track((4, -3), (4, 3), 91), track((6, -3), (6, 3), 92)],
          "zones": [zone(0, 0, 1.5, 1), zone(10, 0, 1.5, 2)]}
    j = find(dashes((2, 0), (8, 0), on=1.5, off=1.0), ident, [], cu)
    assert len(j) == 1 and both(j[0]) == {1, 2}


def test_curated_override_wins():
    cu = {"tracks": [track((0, 0), (0, 4), 1), track((10, 0), (10, 4), 2), track((10.4, 0), (10.4, 4), 3)],
          "zones": []}
    cur = [{"id": "x", "a": list(shift((0, 0))), "b": list(shift((10, 0))), "comp_b": 3}]
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0), (10, 0)), cu, curated=cur)
    assert len(j) == 1 and j[0]["comp_b"] == 3 and j[0]["flag_a"] == "curated" == j[0]["flag_b"]
    cur2 = [{"id": "y", "a": [50.0, 50.0], "b": [60.0, 50.0], "comp_a": 8, "comp_b": 9}]
    j = find(dashes((0, 0), (10, 0)), ident, holes_at((0, 0), (10, 0)), cu, curated=cur2)
    assert len(j) == 2 and any(r["comp_a"] == 8 for r in j)
