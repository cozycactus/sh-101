"""Task 8b: track ends cut apart by silkscreen on the drawing are re-joined (rc.join)."""
import pathlib
import sys

import cv2
import numpy as np
import pytest
from shapely.geometry import Point, Polygon

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import K  # noqa: E402
from rc.join import component_map, join_silk_cuts, match  # noqa: E402
from rc.register import Warp  # noqa: E402
from rc.segment import Masks  # noqa: E402
from rc.vectorize import vectorize  # noqa: E402


def mm(v):
    return int(round(v / K))


SRC = np.array([[0.0, 0.0], [1000.0, 0.0], [0.0, 1000.0], [1000.0, 1000.0]])
ident = Warp(SRC, SRC * K, np.zeros(4), model="affine")     # drawing pixels -> mm at the scale K


def canvas(w=30, h=20):
    return np.zeros((mm(h), mm(w)), bool)


def rect(c, x0, x1, y0, y1):
    c[mm(y0):mm(y1), mm(x0):mm(x1)] = True


def hbar(c, x0, x1, y, w):
    c[mm(y - w / 2):mm(y - w / 2) + mm(w), mm(x0):mm(x1)] = True


def vbar(c, x, y0, y1, w):
    c[mm(y0):mm(y1), mm(x - w / 2):mm(x - w / 2) + mm(w)] = True


def masks(track, silk, holes=None, jumper=None):
    """The drawing as rc.segment leaves it: silk plus its 1 px anti-aliased rim is cut out of the copper."""
    rim = cv2.dilate(silk.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    z = np.zeros_like(track)
    return Masks(track & ~rim, silk, z if holes is None else holes, z if jumper is None else jumper)


def run(m):
    cu = vectorize(m.copper, ident)
    out, joins = join_silk_cuts(cu, m, ident)
    return cu, out, joins


def comp_at(c, x, y, tol=0.6):
    """Component of the track whose centre-line passes within tol mm of (x, y)."""
    from shapely.geometry import LineString
    p = Point(x, y)
    ids = {t.component for t in c.tracks if len(t.pts) > 1 and LineString(t.pts).distance(p) < tol}
    assert len(ids) == 1, ids
    return ids.pop()


def test_cut_pair_is_joined():
    tr, sk = canvas(), canvas()
    hbar(tr, 5, 25, 10, 0.8)
    rect(sk, 14.7, 15.3, 8, 12)              # a black stroke across the track
    cu, out, joins = run(masks(tr, sk))
    assert len({t.component for t in cu.tracks}) == 2       # cut on the drawing
    assert len(joins) == 1
    j = joins[0]
    assert 0.6 < j["gap"] <= 3.0 and j["silk"] >= 0.6 and j["angle"] >= 150
    assert j["width"] == pytest.approx(0.8, abs=0.1)
    assert sorted(j["components"]) == sorted({t.component for t in cu.tracks})
    assert len({t.component for t in out.tracks}) == 1      # one piece again
    # the joint is a track from end to end, sharing both end points exactly
    ends = {tuple(p) for t in cu.tracks for p in (t.pts[0], t.pts[-1])}
    joint = [t for t in out.tracks if {tuple(t.pts[0]), tuple(t.pts[-1])} == {tuple(j["a"]), tuple(j["b"])}]
    assert len(joint) == 1 and {tuple(j["a"]), tuple(j["b"])} <= ends
    assert joint[0].width == j["width"]


def test_join_across_solid_silk_is_weak():
    # a 2 mm solid silk body between collinear ends: joined, but the silk test says little
    tr, sk = canvas(), canvas()
    hbar(tr, 5, 25, 10, 0.6)
    rect(sk, 14, 16, 7, 13)
    cu, out, joins = run(masks(tr, sk))
    assert len(joins) == 1 and joins[0]["weak"] is True and joins[0]["fill"] > 0.9


@pytest.mark.parametrize("kind", ["track", "zone"])
def test_side_join_needs_copper_at_the_entry_point(kind):
    # a free end faces a solid silk blob; ~2.5 mm beyond it lies copper offset sideways, so the
    # continued track would only graze its edge (no copper across the track's width at the entry):
    # silk is 1.0 whatever lies behind the blob, so this must not be joined
    tr, sk = canvas(), canvas()
    hbar(tr, 3, 11, 10, 0.6)
    rect(sk, 10.4, 12.4, 7.5, 12.5)
    if kind == "track":                      # an L whose corner is the near end (no free end there)
        hbar(tr, 12.6, 25, 10.5, 1.2)
        vbar(tr, 13.2, 10.5, 17, 1.2)
    else:                                    # a pour whose top edge only grazes the track's line
        rect(tr, 12.6, 20, 9.9, 16)
    cu, out, joins = run(masks(tr, sk))
    assert len({t.component for t in cu.tracks} | {z.component for z in cu.zones}) == 2
    assert not joins


def test_parallel_neighbour_buses_not_joined():
    # two buses 0.6 mm apart, both cut by one stroke: each bus is re-joined to itself only
    tr, sk = canvas(), canvas()
    hbar(tr, 3, 27, 9.0, 0.6)
    hbar(tr, 3, 27, 10.2, 0.6)
    rect(sk, 14.75, 15.25, 8, 11.2)
    cu, out, joins = run(masks(tr, sk))
    assert len({t.component for t in cu.tracks}) == 4
    assert len(joins) == 2
    a, b = comp_at(out, 6, 9.0), comp_at(out, 6, 10.2)
    assert a != b and comp_at(out, 24, 9.0) == a and comp_at(out, 24, 10.2) == b


def test_staggered_neighbour_bus_ends_facing_across_silk_not_joined():
    # bus A ends at x=15, the neighbouring bus B starts at x=16, 1.2 mm aside; the ends face each
    # other across a silk block, but they are on different buses (lateral offset >> half width)
    tr, sk = canvas(), canvas()
    hbar(tr, 3, 15, 9.0, 0.6)
    hbar(tr, 16, 27, 10.2, 0.6)
    rect(sk, 15.1, 15.9, 8.5, 10.7)
    cu, out, joins = run(masks(tr, sk))
    assert not joins
    assert comp_at(out, 6, 9.0) != comp_at(out, 24, 10.2)


def test_ends_without_silk_between_not_joined():
    tr, sk = canvas(), canvas()
    hbar(tr, 5, 14.5, 10, 0.8)
    hbar(tr, 15.5, 25, 10, 0.8)              # 1 mm of bare paper between the ends
    cu, out, joins = run(masks(tr, sk))
    assert not joins and len({t.component for t in out.tracks}) == 2


def test_jumper_dash_across_track_is_joined():
    tr, sk = canvas(), canvas()
    hbar(tr, 5, 25, 10, 0.6)
    for y0, y1 in ((6.8, 8.4), (9.1, 10.9), (11.6, 13.2)):     # dashed J line across the track
        vbar(sk, 15, y0, y1, 0.25)
    cu, out, joins = run(masks(tr, sk, jumper=sk.copy()))
    assert len({t.component for t in cu.tracks}) == 2
    assert len(joins) == 1 and len({t.component for t in out.tracks}) == 1
    assert joins[0]["weak"] is False and joins[0]["fill"] < 0.9    # a thin stroke and its rims


def test_end_joined_to_zone_edge():
    # a label stroke cuts a track just before it enters a pour
    tr, sk = canvas(), canvas()
    hbar(tr, 2, 13, 10, 0.6)
    rect(tr, 12, 22, 6, 14)
    rect(sk, 11.4, 11.8, 8.5, 11.5)
    cu, out, joins = run(masks(tr, sk))
    assert len(cu.zones) == 1 and cu.zones[0].component != cu.tracks[0].component
    assert len(joins) == 1 and joins[0]["target"] == "zone"
    assert len({t.component for t in out.tracks} | {z.component for z in out.zones}) == 1
    z = out.zones[0]
    assert Polygon(z.polygon, z.holes).contains(Point(joins[0]["b"]))      # the joint ends inside the pour


def test_end_joined_to_middle_of_a_track():
    # T: a track cut by silk just before it meets the side of another track
    tr, sk = canvas(), canvas()
    vbar(tr, 15, 3, 17, 0.8)
    hbar(tr, 3, 15, 10, 0.6)
    rect(sk, 13.9, 14.3, 8.8, 11.2)
    cu, out, joins = run(masks(tr, sk))
    assert len({t.component for t in cu.tracks}) == 2
    assert len(joins) == 1 and joins[0]["target"] == "track"
    assert len({t.component for t in out.tracks}) == 1
    # the target track is split at the joint's far end: the junction is an exact shared point
    b = tuple(joins[0]["b"])
    assert sum(b in (tuple(t.pts[0]), tuple(t.pts[-1])) for t in out.tracks) == 3
    assert abs(b[0] - 15) < 0.15 and abs(b[1] - 10) < 0.3


def test_pad_ends_not_joined():
    # two pads 2.5 mm apart with tracks leaving outward and silk between: pad terminations, not a cut
    tr, sk, ho = canvas(), canvas(), canvas()
    for x in (13.75, 16.25):
        cv2.circle(tr.view(np.uint8), (mm(x), mm(10)), mm(0.8), 1, -1)
        cv2.circle(ho.view(np.uint8), (mm(x), mm(10)), mm(0.4), 1, -1)
    hbar(tr, 4, 13.75, 10, 0.6)
    hbar(tr, 16.25, 26, 10, 0.6)
    tr &= ~ho
    rect(sk, 14.6, 15.4, 8.5, 11.5)
    cu, out, joins = run(masks(tr, sk, holes=ho))
    assert not joins


def test_ends_across_a_third_track_not_joined():
    # the cut ends face each other across silk, but another track crosses the gap (at 35 deg, so it
    # is no side target either): the joint would short it
    tr, sk, th = canvas(), canvas(), canvas()
    hbar(tr, 5, 14, 10, 0.6)
    hbar(tr, 16, 25, 10, 0.6)
    u = np.array([np.cos(np.radians(35)), np.sin(np.radians(35))])
    a, b = np.array([15.0, 10.0]) - 4 * u, np.array([15.0, 10.0]) + 4 * u
    cv2.line(th.view(np.uint8), (mm(a[0]), mm(a[1])), (mm(b[0]), mm(b[1])), 1, mm(0.4))
    rect(sk, 14, 16, 9.0, 11.0)
    sk &= ~cv2.dilate(th.view(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    m = masks(tr | th, sk)
    cu = vectorize(m.copper, ident)
    st = {}
    out, joins = join_silk_cuts(cu, m, ident, st)
    assert len({t.component for t in cu.tracks}) == 3
    assert not joins and st["end_end_rejected"].get("crosses") == 1


def test_match_is_global_not_greedy():
    # greedy would take the best pair (a, b) and leave c, d unmatched
    cands = [{"a": "a", "b": "b", "score": 10.0}, {"a": "a", "b": "c", "score": 9.0},
             {"a": "b", "b": "d", "score": 9.0}]
    got = match(cands)
    assert sorted((c["a"], c["b"]) for c in got) == [("a", "c"), ("b", "d")]


def test_component_map_merges_to_smallest_id():
    joins = [{"components": [7, 3]}, {"components": [9, 7]}, {"components": [12, 15]}]
    assert component_map(joins) == {7: 3, 9: 3, 15: 12}


def test_joined_copper_is_refused():
    # component ids must be the labels of masks.copper; already joined copper (ids merged) is refused
    tr, sk = canvas(), canvas()
    hbar(tr, 5, 25, 10, 0.8)
    rect(sk, 14.7, 15.3, 8, 12)
    m = masks(tr, sk)
    out, joins = join_silk_cuts(vectorize(m.copper, ident), m, ident)
    assert len(joins) == 1
    with pytest.raises(ValueError):
        join_silk_cuts(out, m, ident)


# ---------------------------------------------------------------- Task 6b: curated joins
from rc.join import CURATED_TOL_MM, curated_joins  # noqa: E402


def label_gap():
    """A track cut by a 5 mm solid label: too long a gap for the automatic joins (GAP_MAX_MM)."""
    tr, sk = canvas(), canvas()
    hbar(tr, 3, 25, 10, 0.7)
    rect(sk, 11.5, 16.5, 9, 11)
    return masks(tr, sk)


def end_near(c, x, y, tol=0.6):
    pts = [p for t in c.tracks for p in (t.pts[0], t.pts[-1]) if np.hypot(p[0] - x, p[1] - y) < tol]
    assert pts, (x, y)
    return pts[0]


def near(p, d=0.1):
    return [p[0] + d, p[1] - d]          # a hand-picked point ~0.14 mm off the end


def test_curated_join_connects_the_nearest_free_ends():
    m = label_gap()
    cu = vectorize(m.copper, ident)
    _, auto = join_silk_cuts(cu, m, ident)
    assert not auto and len({t.component for t in cu.tracks}) == 2
    a, b = end_near(cu, 11.5, 10), end_near(cu, 16.5, 10)
    out, joins = join_silk_cuts(cu, m, ident, curated=[{"id": "label", "a": near(a), "b": near(b)}])
    assert len({t.component for t in out.tracks}) == 1
    j, = joins
    assert j["curated"] is True and j["id"] == "label" and j["target"] == "end" and j["weak"] is False
    assert 4.0 < j["gap"] < 6.0 and j["width"] == pytest.approx(0.7, abs=0.1)
    assert sorted(j["components"]) == sorted({t.component for t in cu.tracks})
    assert {tuple(j["a"]), tuple(j["b"])} == {tuple(a), tuple(b)}
    joint = [t for t in out.tracks if {tuple(t.pts[0]), tuple(t.pts[-1])} == {tuple(a), tuple(b)}]
    assert len(joint) == 1 and joint[0].width == j["width"]


def test_curated_join_after_automatic_joins_merges_components_and_keeps_original_ids():
    tr, sk = canvas(40, 20), canvas(40, 20)
    hbar(tr, 3, 37, 10, 0.7)
    rect(sk, 9.7, 10.3, 8, 12)              # thin stroke: an automatic join
    rect(sk, 20, 25, 9, 11)                 # 5 mm label: curated
    m = masks(tr, sk)
    cu = vectorize(m.copper, ident)
    assert len({t.component for t in cu.tracks}) == 3
    a, b = end_near(cu, 20, 10), end_near(cu, 25, 10)
    out, joins = join_silk_cuts(cu, m, ident, curated=[{"id": "x", "a": near(a), "b": near(b)}])
    assert [j.get("curated", False) for j in joins] == [False, True]
    assert len({t.component for t in out.tracks}) == 1
    # original ids: the curated joint names the pre-join components of its end tracks, not the merged id
    assert joins[1]["components"] == [comp_at(cu, 15, 10), comp_at(cu, 30, 10)]


def test_curated_join_without_a_free_end_nearby_fails():
    m = label_gap()
    cu = vectorize(m.copper, ident)
    with pytest.raises(ValueError, match="no free track end"):
        join_silk_cuts(cu, m, ident, curated=[{"id": "far", "a": near(end_near(cu, 11.5, 10)), "b": [14.0, 10.0]}])


class _Drawing0:
    """Stand-in for rc.join._Drawing in the unit tests of curated_joins (silk is not under test)."""
    def silk_frac(self, p, q, w, own):
        return 1.0, 1, 0, 1.0

    def label_at(self, p):
        return 0


def T(pts, comp, w=0.6):
    from rc.vectorize import Track
    return Track([list(map(float, p)) for p in pts], w, comp)


def test_curated_join_ambiguous_end_fails():
    from rc.vectorize import Copper
    cu = Copper([T([(0, 0), (5, 0)], 1), T([(5.15, 0.1), (5.15, 3)], 2), T([(10, 0), (15, 0)], 3)], [])
    assert CURATED_TOL_MM == 0.3
    with pytest.raises(ValueError, match="ambiguous"):          # ends of comps 1 and 2 both within 0.3 mm
        curated_joins(cu, [{"id": "amb", "a": [5.05, 0.0], "b": [10.0, 0.0]}], _Drawing0())
    out, joins, cmap = curated_joins(cu, [{"id": "ok", "a": [4.8, 0.0], "b": [10.0, 0.0]}], _Drawing0())
    assert joins[0]["components"] == [1, 3] and cmap == {3: 1}


def test_curated_join_both_ends_on_one_component_fails():
    from rc.vectorize import Copper
    cu = Copper([T([(0, 0), (5, 0)], 1), T([(8, 0), (12, 0)], 1)], [])     # one component, two pieces
    with pytest.raises(ValueError, match="both ends are on component 1"):
        curated_joins(cu, [{"id": "same", "a": [5.0, 0.0], "b": [8.0, 0.0]}], _Drawing0())


def test_curated_joins_apply_one_after_the_other():
    from rc.vectorize import Copper
    cu = Copper([T([(0, 0), (5, 0)], 1), T([(8, 0), (12, 0)], 2), T([(15, 0), (20, 0)], 3)], [])
    out, joins, cmap = curated_joins(cu, [{"id": "1-2", "a": [5, 0], "b": [8, 0]},
                                          {"id": "2-3", "a": [12, 0], "b": [15, 0]}], _Drawing0(), orig=[11, 12, 13])
    assert [j["components"] for j in joins] == [[11, 12], [12, 13]]     # original ids, as the automatic joins
    assert {t.component for t in out.tracks} == {1} and cmap == {2: 1, 3: 1}
    with pytest.raises(ValueError, match="no free track end"):         # an end used by an earlier spec
        curated_joins(cu, [{"id": "1-2", "a": [5, 0], "b": [8, 0]}, {"id": "again", "a": [8, 0], "b": [15, 0]}],
                      _Drawing0())
    with pytest.raises(ValueError, match="both ends are on component 1"):   # 1 and 2 are one by then
        curated_joins(cu, [{"id": "1-2", "a": [5, 0], "b": [8, 0]}, {"id": "1-2 again", "a": [0, 0], "b": [12, 0]}],
                      _Drawing0())


# ---------------------------------------------------------------- Task 9c fix round 1 (R52): curated no_joins
from rc.join import NO_JOIN_TOL_MM  # noqa: E402


def two_cuts():
    """One track cut twice by thin strokes: two automatic joins, midpoints near x 10 and x 20."""
    tr, sk = canvas(30, 20), canvas(30, 20)
    hbar(tr, 3, 27, 10, 0.7)
    rect(sk, 9.7, 10.3, 8, 12)
    rect(sk, 19.7, 20.3, 8, 12)
    return masks(tr, sk)


def test_no_join_drops_the_automatic_joint_at_its_point():
    m = two_cuts()
    cu = vectorize(m.copper, ident)
    _, auto = join_silk_cuts(cu, m, ident)
    assert len(auto) == 2
    st = {}
    out, joins = join_silk_cuts(cu, m, ident, stats=st, no_joins=[{"id": "x20", "at": [20.2, 10.1]}])
    mids = [(np.asarray(j["a"]) + np.asarray(j["b"])) / 2 for j in joins]
    assert len(joins) == 1 and abs(mids[0][0] - 10) < 0.5            # the joint at x 10 stays
    assert len({t.component for t in out.tracks}) == 2                # the piece right of x 20 stays apart
    assert st["no_joins"] == 1
    assert st["dropped"] == [{"id": "x20", "a": auto[1]["a"], "b": auto[1]["b"], "components": auto[1]["components"]}]


def test_no_join_that_matches_nothing_fails():
    m = two_cuts()
    cu = vectorize(m.copper, ident)
    with pytest.raises(ValueError, match="no_joins 'nowhere'"):
        join_silk_cuts(cu, m, ident, no_joins=[{"id": "nowhere", "at": [15.0, 10.0]}])
    assert NO_JOIN_TOL_MM == 0.5


def test_no_join_matching_two_joints_fails():
    tr, sk = canvas(30, 20), canvas(30, 20)
    hbar(tr, 3, 27, 10.0, 0.4)
    hbar(tr, 3, 27, 10.7, 0.4)                 # a parallel neighbour 0.7 mm away, cut by the same stroke
    rect(sk, 9.8, 10.2, 8, 12.5)
    m = masks(tr, sk)
    cu = vectorize(m.copper, ident)
    _, auto = join_silk_cuts(cu, m, ident)
    mids = [(np.asarray(j["a"]) + np.asarray(j["b"])) / 2 for j in auto]
    assert len(auto) == 2 and np.hypot(*(mids[0] - mids[1])) < 2 * NO_JOIN_TOL_MM
    at = ((mids[0] + mids[1]) / 2).tolist()
    with pytest.raises(ValueError, match="2 automatic joints"):
        join_silk_cuts(cu, m, ident, no_joins=[{"id": "both", "at": at}])
