"""Task 7: copper mask of a region (plan "Что проверить в первую очередь" items 1 and 8).

Synthetic scans: paper 250, copper 165, ink 45 (the measured peaks of the median-3 grey: 254 / 167 / 56).
Bridging over ink is pixel-exact here (no blur), so the 4 px limit is tested at its edge.
"""
import json
import pathlib

import cv2
import numpy as np
import pytest

from sc import geom, mask
from sc import holes as sc_holes

PAPER, CU, INK = 250, 165, 45
SYNTH = pathlib.Path(__file__).resolve().parents[1]


def _run(img, curation=None, **kw):
    H, W = img.shape
    return mask.region_mask(img, mask.region((0, 0, W, H), pad=0), curation=curation, **kw)


def _ncomp(m, pts):
    """Number of distinct copper components under the given (x, y) points (0 = no copper there counts as its own)."""
    _, lab = cv2.connectedComponents(m.astype(np.uint8), connectivity=8)
    return len({int(lab[y, x]) for x, y in pts}), {int(lab[y, x]) for x, y in pts}


# ---- item 1: ink over copper neither cuts a track nor shorts two ------------------------------------------

def test_track_06_with_ink_stroke_03_across_stays_one_piece():
    img = np.full((140, 120), PAPER, np.uint8)
    w = int(round(0.6 / geom.MM_PX))                    # 5 px
    img[10:130, 55:55 + w] = CU                          # vertical track 0.6 mm
    s = int(round(0.3 / geom.MM_PX))                     # 2 px; drawn 3 px to be on the safe side of the limit
    img[68:68 + s + 1, 35:85] = INK                      # stroke across, running on onto paper both sides
    r = _run(img)
    n, labs = _ncomp(r["copper"], [(57, 15), (57, 125)])
    assert n == 1 and 0 not in labs
    assert r["restored"][68:68 + s + 1, 55:55 + w].all()
    assert not r["restored"][:, :50].any() and not r["restored"][:, 65:].any()     # the stroke on paper stays ink


def test_two_tracks_05_with_ink_between_are_not_shorted():
    img = np.full((80, 200), PAPER, np.uint8)
    w = int(round(0.5 / geom.MM_PX))                    # 4 px
    img[30:30 + w, 10:190] = CU
    img[30 + w:30 + w + 3, 30:170] = INK                 # ink fills the 3 px gap over 140 px
    img[30 + w + 3:30 + 2 * w + 3, 10:190] = CU
    r = _run(img)
    n, labs = _ncomp(r["copper"], [(100, 31), (100, 30 + 2 * w + 2)])
    assert n == 2 and 0 not in labs
    assert not r["restored"].any()
    assert r["rejected"].any()                           # kept for Task 8 / review


def test_two_tracks_05_with_ink_line_in_a_paper_gap_are_not_shorted():
    img = np.full((80, 200), PAPER, np.uint8)
    img[30:34, 10:190] = CU
    img[38:41, 20:180] = INK                             # 0.3 mm line in the middle of a 0.85 mm paper gap
    img[45:49, 10:190] = CU
    r = _run(img)
    assert _ncomp(r["copper"], [(100, 31), (100, 46)])[0] == 2


def test_ink_line_across_a_bus_does_not_short_it():
    """An outline drawn across three parallel tracks: each track is bridged, none joins its neighbour."""
    img = np.full((120, 160), PAPER, np.uint8)
    ys = (30, 50, 70)
    for y in ys:
        img[y:y + 5, 10:150] = CU
    img[20:90, 78:81] = INK
    r = _run(img)
    for y in ys:
        assert _ncomp(r["copper"], [(20, y + 2), (140, y + 2)])[0] == 1
    assert _ncomp(r["copper"], [(20, y + 2) for y in ys])[0] == 3


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("n,joined", [(1, True), (4, True), (5, False)])
def test_bridge_only_over_ink_up_to_4px_axis(axis, n, joined):
    img = np.full((120, 120), PAPER, np.uint8)
    img[10:110, 57:63] = CU                              # vertical track, 6 px
    img[60:60 + n, 40:80] = INK                          # horizontal stroke n px thick across it
    if axis == "x":
        img = img.T.copy()
    pts = [(60, 15), (60, 105)] if axis == "y" else [(15, 60), (105, 60)]
    assert (_ncomp(_run(img)["copper"], pts)[0] == 1) is joined


@pytest.mark.parametrize("anti", [False, True])
@pytest.mark.parametrize("m,joined", [(6, True), (7, False)])
def test_bridge_only_over_ink_up_to_4px_diagonal(anti, m, joined):
    """Diagonal: the ink is walked as a staircase of x and y steps; m staircase px = m / sqrt(2) px across
    (6 -> 4.24 px, the nearest to 4; 7 -> 4.95 px)."""
    N = 140
    yy, xx = np.mgrid[0:N, 0:N]
    img = np.full((N, N), PAPER, np.uint8)
    img[(np.abs(xx - yy) <= 4) & (xx > 10) & (xx < N - 10)] = CU               # track along (1, 1), ~6.4 px wide
    s = 140
    img[(xx + yy >= s) & (xx + yy < s + m) & (np.abs(xx - yy) <= 12)] = INK      # stroke across it, m levels thick
    pts = [(30, 30), (110, 110)]
    if anti:
        img = img[:, ::-1].copy()
        pts = [(N - 1 - x, y) for x, y in pts]
    assert (_ncomp(_run(img)["copper"], pts)[0] == 1) is joined


def test_track_ending_on_a_stroke_is_not_joined_to_the_track_beyond():
    """A narrow track ends on an outline that a wide pour lies beyond: widths differ -> no bridge (Task 8)."""
    img = np.full((120, 160), PAPER, np.uint8)
    img[10:57, 77:82] = CU                               # 0.6 mm track coming down
    img[57:60, 20:140] = INK                             # outline
    img[60:110, 30:130] = CU                             # wide pour below it
    r = _run(img)
    assert _ncomp(r["copper"], [(79, 15), (79, 100)])[0] == 2


# ---- layers ------------------------------------------------------------------------------------------------

def test_restored_is_a_separate_layer_inside_copper_and_ink():
    img = np.full((140, 120), PAPER, np.uint8)
    img[10:130, 55:61] = CU
    img[68:71, 35:85] = INK
    r = _run(img)
    assert r["restored"].any()
    assert not (r["restored"] & ~r["copper"]).any()
    assert not (r["restored"] & ~r["ink"]).any()


def test_specks_under_03_mm2_are_dropped():
    img = np.full((100, 100), PAPER, np.uint8)
    img[20:24, 20:25] = CU                               # 4 x 5: 12 px after median-3 and the opening (0.18 mm2)
    img[60:66, 60:66] = CU                               # 6 x 6: 32 px (0.47 mm2); 0.3 mm2 = 20.3 px
    r = _run(img)
    assert not r["copper"][15:30, 15:30].any() and r["dropped"][15:30, 15:30].sum() >= 10
    assert r["copper"][60:66, 60:66].sum() >= 30 and not r["dropped"][55:70, 55:70].any()
    assert mask.SPECK_MM2 == 0.3


def test_dashed_line_is_the_jumper_layer():
    img = np.full((120, 220), PAPER, np.uint8)
    for k in range(5):                                    # dashes 12 x 3 px, 8 px apart (as measured on the scan)
        img[40:43, 20 + 20 * k:32 + 20 * k] = INK
    img[90:93, 150:162] = INK                             # a lone dash: not a dashed line
    img[85:99, 30:33] = INK                               # a letter stroke
    r = _run(img)
    assert r["jumper"][40:43, 20:112].sum() >= 0.85 * 5 * 36            # median-3 rounds the dash corners
    assert not r["jumper"][80:100].any()
    assert len(r["jumper_lines"]) == 1 and r["jumper_lines"][0]["dashes"] == 5


def test_region_origin_and_polygon_clip():
    img = np.full((300, 400), PAPER, np.uint8)
    img[100:200, 150:155] = CU                            # inside
    img[100:200, 300:305] = CU                            # outside the polygon
    reg = mask.region((120, 80, 360, 220), pad=10, polygon=[[120, 80], [250, 80], [250, 220], [120, 220]])
    r = mask.region_mask(img, reg)
    assert r["frame"] == "scan_px" and tuple(r["origin"]) == (110, 70)
    ox, oy = r["origin"]
    assert r["copper"][150 - oy, 152 - ox]
    assert not r["copper"][150 - oy, 302 - ox]


def test_curation_reject_and_cut():
    img = np.full((140, 120), PAPER, np.uint8)
    img[10:130, 55:61] = CU
    img[68:71, 35:85] = INK
    img[30:110, 80:85] = CU                               # second track to cut
    cur = {"bridge_reject": [{"id": "t-rej", "at": [58, 69]}],
           "cuts": [{"id": "t-cut", "a": [76, 50], "b": [90, 50], "w_px": 2}]}
    r = _run(img, curation=cur)
    assert _ncomp(r["copper"], [(57, 15), (57, 125)])[0] == 2
    assert _ncomp(r["copper"], [(82, 35), (82, 100)])[0] == 2
    assert r["curation_applied"] == {"bridge_accept": 0, "bridge_reject": 1, "cuts": 1}


def test_curation_point_must_name_one_piece():
    img = np.full((80, 80), PAPER, np.uint8)
    img[10:70, 30:36] = CU
    with pytest.raises(ValueError):
        _run(img, curation={"bridge_reject": [{"id": "nothing here", "at": [5, 5]}]})


# ---- thresholds --------------------------------------------------------------------------------------------

def test_params_json_matches_geom():
    p = json.loads((SYNTH / "data" / "params.json").read_text())
    assert {k: p[k] for k in ("ink_max", "cu_lo", "cu_hi", "paper_min")} == geom.MASK_LEVELS
    assert (p["mask_split_ink_cu"], p["mask_split_cu_paper"]) == geom.MASK_SPLITS
    L = geom.MASK_LEVELS
    assert L["ink_max"] < geom.MASK_SPLITS[0] < L["cu_lo"] and L["cu_hi"] < geom.MASK_SPLITS[1] < L["paper_min"]
    assert p["mask_bridge_px"] == mask.BRIDGE_PX and p["mask_speck_mm2"] == mask.SPECK_MM2
    assert p["mask_diag_stair_px"] == mask.DIAG_STAIR_PX and p["mask_pour_auto"] == mask.POUR_AUTO


@pytest.fixture(scope="module")
def vco():
    gray = geom.load_scan()
    w = geom.window("vco")
    reg = mask.region(w["box"], pad=w["pad"], name="vco")
    base = mask.region_mask(gray, reg)
    return gray, reg, base


@pytest.mark.parametrize("d_ink,d_paper", [(-10, 0), (10, 0), (0, -10), (0, 10)])
def test_plus_minus_10_levels_keep_vco_connectivity(vco, d_ink, d_paper):
    """Item 8: thresholds moved by +-10 grey levels do not change which pads the copper joins in the VCO window."""
    gray, reg, base = vco
    s1, s2 = geom.MASK_SPLITS
    alt = mask.region_mask(gray, reg, splits=(s1 + d_ink, s2 + d_paper))
    ox, oy = base["origin"]
    found = sc_holes.analyse(gray[oy:oy + base["gray"].shape[0], ox:ox + base["gray"].shape[1]], origin=(ox, oy))
    holes = [(c["x"] - ox, c["y"] - oy) for c in found["candidates"] if c["class"] == "hole"]   # Task 3a classes
    assert len(holes) > 60
    assert mask.pad_partition(alt["copper"], holes) == mask.pad_partition(base["copper"], holes)


def test_gaps_edge_to_edge_and_ink_share():
    c = np.zeros((40, 60), bool)
    c[10:30, 5:20] = True
    c[10:30, 23:30] = True                                # 3 px gap, filled with ink
    c[10:30, 32:40] = True                                # 2 px paper gap
    ink = np.zeros_like(c)
    ink[10:30, 20:23] = True
    g, _ = mask.gaps(c, ink, origin=(100, 200))
    assert [x["gap_px"] for x in g[:2]] == [2.0, 3.0]
    assert g[0]["ink_frac"] == 0.0 and g[1]["ink_frac"] == 1.0
    assert (g[0]["kind"], g[1]["kind"]) == ("paper", "ink")
    assert g[0]["gap_mm"] == pytest.approx(2 * geom.MM_PX, abs=1e-4) and g[0]["pa"][0] >= 100
