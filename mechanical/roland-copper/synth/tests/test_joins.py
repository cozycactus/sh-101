"""Task 8: copper joins across ink (sc.joins).

Synthetic scans as in tests/test_mask.py: paper 250, copper 165, ink 45 (the measured peaks of the median-3 grey).
The mask is sc.mask.region_mask (Task 7) of the same image, so a stroke <= 4 px across a track is already copper;
the cases here are the ones Task 7 leaves: wide ink bodies (resistor zigzags, labels) and thin lines between
copper that does not continue as one track.
"""
import json
import pathlib

import cv2
import numpy as np
import pytest

from sc import geom, joins, mask

PAPER, CU, INK = 250, 165, 45
SYNTH = pathlib.Path(__file__).resolve().parents[1]
MM = 1 / geom.MM_PX                                      # px per mm


def px(v_mm):
    return int(round(v_mm * MM))


def _run(img, holes=(), curation=None, origin=(0, 0)):
    H, W = img.shape
    if origin != (0, 0):                                 # the same picture placed elsewhere on a larger page
        big = np.full((H + origin[1] + 10, W + origin[0] + 10), PAPER, np.uint8)
        big[origin[1]:origin[1] + H, origin[0]:origin[0] + W] = img
        img = big
    reg = mask.region((origin[0], origin[1], origin[0] + W, origin[1] + H), pad=0)
    return joins.region_joins(img, reg, holes=[(x + origin[0], y + origin[1], r) for x, y, r in holes],
                              curation=curation)


def _lab(r, xy):
    """Component of the joined copper at scan px xy (0 = none)."""
    _, lab = cv2.connectedComponents(r["joined"].astype(np.uint8), connectivity=8)
    ox, oy = r["origin"]
    return int(lab[xy[1] - oy, xy[0] - ox])


def _zigzag(img, cx, y0, y1, amp=4, step=4, thick=3):
    pts = [(cx + (amp if k % 2 else -amp), y) for k, y in enumerate(range(y0, y1 + 1, step))]
    cv2.polylines(img, [np.array(pts, np.int32)], False, INK, thick)


def _pad(img, x, y, r_mm=0.8, hole_px=2):
    cv2.circle(img, (x, y), px(r_mm), CU, -1)
    cv2.circle(img, (x, y), hole_px, PAPER, -1)
    return (x, y, float(hole_px))


# ---- step 1 of the plan: a track cut by a resistor zigzag is joined -----------------------------------------

def test_track_cut_by_resistor_zigzag_is_joined():
    img = np.full((120, 240), PAPER, np.uint8)
    w = px(0.6)                                          # 5 px
    img[58:58 + w, 10:230] = CU                          # horizontal track 0.6 mm
    cv2.line(img, (120, 10), (120, 40), INK, 3)          # the resistor's leads on paper
    cv2.line(img, (120, 80), (120, 110), INK, 3)
    _zigzag(img, 120, 40, 80)                            # zigzag body over the track (wider than 4 px of ink)
    r = _run(img)
    m = mask.region_mask(img, mask.region((0, 0, 240, 120), pad=0))
    _, lab0 = cv2.connectedComponents(m["copper"].astype(np.uint8), connectivity=8)
    assert lab0[60, 20] != lab0[60, 220]                 # Task 7 leaves it cut
    assert _lab(r, (20, 60)) == _lab(r, (220, 60)) != 0
    auto = [j for j in r["joins"] if j["kind"] == "auto"]
    # Task 12b: the crossing is a stitch (sc.stitch, read from the copper faces) and rc.join's joint over it is
    # superseded; either one joins it, never both
    st = r["stitches"]
    assert len(auto) + len(st) == 1
    if auto:
        assert auto[0]["target"] in ("end", "track")
        assert auto[0]["angle"] >= 150 and auto[0]["paper_px"] <= joins.PAPER_MAX_PX
        assert auto[0]["width_mm"] == pytest.approx(0.6, abs=0.15)
    else:
        assert st[0]["width_mm"] == pytest.approx(0.6, abs=0.15) and st[0]["paper_px"] <= 2
        assert len(r["superseded"]) == 1
    assert not r["review"]
    # the joint adds no paper: every added pixel is ink or copper-grey on the scan
    assert not (r["added"] & (r["gray"] > r["splits"][1])).any()


# ---- step 1: tracks on the two sides of a part outline are not joined -----------------------------------------

def test_tracks_on_both_sides_of_a_part_outline_are_not_joined():
    img = np.full((160, 260), PAPER, np.uint8)
    cv2.rectangle(img, (60, 50), (200, 130), INK, 3)     # part body outline, 3 px line (rows 49-51 at the top)
    img[45:49, 30:230] = CU                              # track A (0.5 mm) along the outline, outside, touching it
    img[52:56, 80:180] = CU                              # track B inside the body, along the same edge, touching it
    r = _run(img)
    a, b = _lab(r, (40, 46)), _lab(r, (100, 53))
    assert a != b and 0 not in (a, b)
    assert not r["joins"] and not r["review"]


def test_track_ending_on_outline_with_body_paper_behind_is_not_joined_to_a_track_inside():
    img = np.full((160, 200), PAPER, np.uint8)
    cv2.rectangle(img, (40, 60), (160, 140), INK, 3)
    w = px(0.5)
    img[10:59, 98:98 + w] = CU                           # track ends on the outline from outside
    img[75:75 + w, 60:140] = CU                          # a track inside the body, 1.5 mm below the line: paper between
    r = _run(img)
    assert _lab(r, (99, 20)) != _lab(r, (100, 76))
    assert not r["joins"]


# ---- step 1 / brief: a branch to a pad is not lost ------------------------------------------------------------

def test_branch_to_a_pad_behind_an_outline_ring_is_kept():
    img = np.full((140, 260), PAPER, np.uint8)
    h1 = _pad(img, 30, 70)
    h2 = _pad(img, 200, 70)
    cv2.circle(img, (200, 70), px(1.4), INK, 6)          # thick outline ring around the pad (6 px: Task 7 leaves it)
    w = px(0.5)
    img[68:68 + w, 30:200 - px(1.4) - 3] = CU            # track from pad 1 ends on the ring
    img[68:68 + w, 200 - px(1.4) + 3:200] = CU           # its last bit inside the ring, on the pad
    img[30:68, 100:100 + w] = CU                         # a branch of the track up to a third pad
    h3 = _pad(img, 102, 30)
    r = _run(img, holes=[h1, h2, h3])
    ids = {_lab(r, (30, 70 + px(0.8) - 2)), _lab(r, (200, 70 - px(0.8) + 2)), _lab(r, (102, 30 - px(0.8) + 2))}
    assert len(ids) == 1 and 0 not in ids
    assert r["joined"][r["copper"]].all()                # nothing of the copper is lost
    assert len([j for j in r["joins"] if j["kind"] == "auto"]) == 1


# ---- brief: a join never bridges two different tracks (two tracks 0.5 mm, ink between) ------------------------

def test_join_does_not_bridge_two_tracks_with_ink_between():
    img = np.full((120, 260), PAPER, np.uint8)
    w = px(0.5)                                          # 4 px
    img[40:40 + w, 10:250] = CU
    img[40 + w:40 + w + 3, 30:230] = INK                 # ink fills the 3 px gap
    img[40 + w + 3:40 + 2 * w + 3, 10:250] = CU
    img[20:80, 126:136] = INK                            # a label stroke 10 px wide cuts both tracks
    r = _run(img)
    top_l, top_r = _lab(r, (15, 41)), _lab(r, (245, 41))
    bot_l, bot_r = _lab(r, (15, 40 + w + 4)), _lab(r, (245, 40 + w + 4))
    assert top_l == top_r and bot_l == bot_r             # each track joined to itself across the label
    assert top_l != bot_l and 0 not in (top_l, bot_l)    # and never to the other one
    assert len([j for j in r["joins"] if j["kind"] == "auto"]) == 2


# ---- competing candidates: the best match wins, a tie goes to review --------------------------------------------

def test_tie_goes_to_review_and_a_curated_join_resolves_it():
    img = np.full((140, 260), PAPER, np.uint8)
    t = np.tan(np.radians(25))
    cv2.line(img, (10, 70), (118, 70), CU, 4)            # end A, pointing right along y 70
    cv2.line(img, (137, 65), (250, int(round(65 - 113 * t))), CU, 4)    # B and C leave A's axis at +-25 deg,
    cv2.line(img, (137, 75), (250, int(round(75 + 113 * t))), CU, 4)    # mirrored: both face A equally well
    img[40:100, 120:137] = INK                           # a label body over the gap
    r = _run(img)
    assert not [j for j in r["joins"] if j["kind"] == "auto"]
    assert len(r["review"]) == 1 and r["review"][0]["why"] == "tie"
    rid = r["review"][0]["id"]
    cur = {"joins": [{"id": "t1", "a": [117, 70], "b": [139, 65], "w_px": 4, "resolves": rid,
                      "why": "test", "checked": "test"}]}
    r2 = _run(img, curation=cur)
    yb, yc = int(round(65 - 63 * t)), int(round(75 + 63 * t))
    assert _lab(r2, (20, 70)) == _lab(r2, (200, yb)) != _lab(r2, (200, yc))
    assert r2["stats"]["review_open"] == 0 and r2["stats"]["manual"] == 1


def test_no_join_veto_drops_the_automatic_joint():
    img = np.full((120, 240), PAPER, np.uint8)
    img[58:63, 10:230] = CU
    img[40:80, 114:126] = INK
    r = _run(img)
    j = [j for j in r["joins"] if j["kind"] == "auto"] + r["stitches"]     # Task 12b: a stitch or a joint
    assert len(j) == 1
    mid = [(j[0]["a"][0] + j[0]["b"][0]) / 2, (j[0]["a"][1] + j[0]["b"][1]) / 2]
    r2 = _run(img, curation={"no_joins": [{"id": "v1", "at": mid, "why": "test", "checked": "test"}]})
    assert not [j for j in r2["joins"] if j["kind"] == "auto"] and not r2["stitches"]
    assert _lab(r2, (20, 60)) != _lab(r2, (220, 60))
    with pytest.raises(ValueError):
        _run(img, curation={"no_joins": [{"id": "v2", "at": [5, 5]}]})


# ---- Task 7 pieces: a thin line across a pour (copper edges continue on both sides) is copper ---------------------

def test_pour_crossed_by_outline_line_is_one_pour():
    img = np.full((160, 200), PAPER, np.uint8)
    img[30:130, 30:170] = CU                             # a pour 12 x 17 mm
    img[10:151, 99:102] = INK                            # a 3 px outline line across it, onto paper both ends
    r = _run(img)
    m = mask.region_mask(img, mask.region((0, 0, 200, 160), pad=0))
    assert any(p["rule"] == "pour" for p in m["pieces"])
    assert _lab(r, (50, 80)) == _lab(r, (150, 80)) != 0
    assert [p for p in r["pieces"] if p["rule"] == "pour" and p["decision"] == "copper"]


def test_line_between_two_pours_with_offset_edges_stays_ink_and_goes_to_review():
    img = np.full((160, 200), PAPER, np.uint8)
    img[30:130, 30:99] = CU                              # pour A
    img[60:150, 102:170] = CU                            # pour B: its edges do not continue A's (the line runs on
    img[10:156, 99:102] = INK                            # along A above B and along B below A: a boundary)
    holes = [(60, 80, 2.0), (140, 100, 2.0)]             # each pour carries a pad
    for x, y, _ in holes:
        cv2.circle(img, (x, y), 2, PAPER, -1)
    r = _run(img, holes=holes)
    assert _lab(r, (50, 80)) != _lab(r, (150, 80))
    p = [p for p in r["pieces"] if p["sides"] == 2]
    assert p and all(q["decision"] == "ink" for q in p)
    assert [q for q in r["review"] if q["why"] == "boundary"]
    # without pads the same line joins nothing that matters: accepted (no net can be shorted by it)
    r2 = _run(img)
    assert _lab(r2, (50, 80)) == _lab(r2, (150, 80))


# ---- J jumpers: a dashed line between two pads is a J with its ends on the pads; a dashed outline is not -------------

def test_dashed_line_between_two_pads_is_a_jumper():
    img = np.full((200, 300), PAPER, np.uint8)
    h1, h2 = _pad(img, 40, 50), _pad(img, 245, 50)
    for x in range(49, 230, 16):                                    # dashes 10 px long, 6 px apart, 3 px thick,
        img[49:52, x:x + 10] = INK                                  # from 2 px off pad 1 to 3 px off pad 2
    cv2.rectangle(img, (60, 110), (240, 180), PAPER, -1)          # a dashed part outline below
    for x in range(60, 230, 16):
        img[110:113, x:x + 10] = INK
        img[178:181, x:x + 10] = INK
    r = _run(img, holes=[h1, h2])
    js = [j for j in r["jumpers"] if j["class"] == "J"]
    assert len(js) == 1
    assert sorted([tuple(np.round(js[0]["a"])), tuple(np.round(js[0]["b"]))]) == [(40, 50), (245, 50)]
    assert {j["class"] for j in r["jumpers"] if j is not js[0]} <= {"outline", "other"}
    assert r["jlayer"].any() and not (r["jlayer"] & r["added"]).any()      # a separate layer, not copper


# ---- any region: scan px out, the same joins wherever the region sits ---------------------------------------------

def test_region_offset_gives_the_same_joins_in_scan_px():
    img = np.full((120, 240), PAPER, np.uint8)
    img[58:63, 10:230] = CU
    img[40:80, 114:126] = INK
    r0 = _run(img)
    r1 = _run(img, origin=(1000, 2000))
    c0, c1 = r0["joins"] + r0["stitches"], r1["joins"] + r1["stitches"]    # Task 12b: a stitch or a joint
    assert r1["frame"] == "scan_px" and len(c0) == len(c1) == 1
    a0, a1 = np.array(c0[0]["a"]), np.array(c1[0]["a"])
    assert np.allclose(a1 - a0, [1000, 2000])


def test_params_json_matches_joins():
    p = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in joins.PARAMS.items():
        assert p[k] == v, k
