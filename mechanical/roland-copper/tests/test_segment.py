import pathlib
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import K, load_ref_gray, mm_to_px, px_to_mm  # noqa: E402
from rc.segment import segment  # noqa: E402


def mm(v):
    return int(round(v / K))


def components(mask):
    return cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)[0] - 1


def blank(w=20, h=10):
    return np.full((mm(h), mm(w)), 255, np.uint8)


def test_silk_over_copper_stays_continuous():
    img = blank()
    img[mm(4):mm(6), mm(2):mm(18)] = 150            # 2 mm grey bar
    img[mm(3):mm(7), mm(9.85):mm(9.85) + 5] = 0     # 0.3 mm black line across it, overshooting
    assert components(segment(img).copper) == 1


def test_halftone_specks_dropped():
    img = blank()
    for y in range(mm(1), mm(9), mm(0.8)):
        for x in range(mm(1), mm(19), mm(0.8)):
            cv2.circle(img, (x, y), mm(0.15), 150, -1)   # 0.3 mm dots
    assert segment(img).copper.sum() == 0


def test_silk_on_white_not_copper():
    img = blank()
    cv2.putText(img, "R12 100K", (mm(2), mm(6)), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 3)
    img[mm(8):mm(8) + 5, mm(2):mm(18)] = 0
    s = segment(img)
    assert s.silk.sum() > 0 and s.copper.sum() == 0


def test_dashed_line_is_jumper_text_is_not():
    img = blank()
    for x in range(mm(2), mm(18), mm(2.0)):
        img[mm(5):mm(5) + 5, x:x + mm(1.2)] = 0       # 1.2 mm dashes, 0.8 mm gaps
    assert segment(img).jumper.sum() > 0
    t = blank()
    cv2.putText(t, "R12 100K", (mm(2), mm(6)), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 3)
    assert segment(t).jumper.sum() == 0


def test_real_vr13_window_copper_fraction():
    g = load_ref_gray()
    x0, y0 = mm_to_px(243, 158)
    x1, y1 = mm_to_px(270, 214)
    crop = g[int(y0):int(y1), int(x0):int(x1)]
    assert 0.35 < segment(crop).copper.mean() < 0.75


def test_label_stroke_between_tracks_does_not_merge_them():
    img = blank()
    img[mm(2):mm(3.5), mm(2):mm(18)] = 150            # two 1.5 mm tracks, 1 mm white gap
    img[mm(4.5):mm(6), mm(2):mm(18)] = 150
    img[mm(3.2):mm(4.8), mm(9.85):mm(9.85) + 5] = 0   # 0.3 mm vertical stroke touching both
    assert components(segment(img).copper) == 2


def test_stroke_across_narrow_gap_does_not_join_tracks():
    img = blank()
    g0 = mm(4)
    img[mm(2):g0, mm(2):mm(18)] = 150                 # two 2 mm tracks, 5 px white gap
    img[g0 + 5:g0 + 5 + mm(2), mm(2):mm(18)] = 150
    img[mm(1):mm(7) + 5, mm(9.85):mm(9.85) + 4] = 0   # 4 px black stroke crossing both
    assert components(segment(img).copper) == 2


def test_resistor_zigzag_in_grey_is_not_copper(monkeypatch):
    import rc.segment as S
    img = blank()
    pts = [(mm(2), mm(5))]
    for i in range(4):
        pts.append((mm(3.0 + i * 1.2), mm(5 + (1.3 if i % 2 else -1.3))))
    pts.append((mm(8.0), mm(5)))
    cv2.polylines(img, [np.array(pts, np.int32)], False, 150, 5)
    assert segment(img).copper.sum() == 0
    monkeypatch.setattr(S, "_drop_zigzags", lambda c, h: c)    # the shape filter is what removes it
    assert segment(img).copper.sum() > 0


def test_thin_smooth_arc_without_hole_survives(monkeypatch):
    import rc.segment as S
    img = blank(30, 12)
    # C-shaped arc, radius 2.6 mm, 0.6 mm wide, ~ 9 mm long (~ 4 mm2); hull fill < 0.45 like the real stub
    cv2.ellipse(img, (mm(10), mm(6)), (mm(2.6), mm(2.6)), 0, -20, 130, 150, mm(0.6))
    cop = segment(img).copper
    assert 3.0 < cop.sum() * K * K < 5.0
    monkeypatch.setattr(S, "ZIG_DEFECTS", 0)              # without the defect evidence the fill rule alone drops it
    assert segment(img).copper.sum() == 0


# ---------------------------------------------------------------- Task 6b: bridge only along one track
def tracks(img, ys, w, x0=2, x1=18, grey=150):
    """Horizontal grey tracks of width w mm centred at the given y (mm)."""
    for y in ys:
        img[mm(y - w / 2):mm(y - w / 2) + mm(w), mm(x0):mm(x1)] = grey
    return img


def test_letter_stroke_lying_in_gap_between_tracks_does_not_merge_them():
    img = tracks(blank(), (2.5, 3.8), 1.0)            # 1.0 mm tracks, 0.3 mm gap (y 3.0 - 3.3)
    img[mm(3.0) - 1:mm(3.3) + 1, mm(8):mm(10)] = 0    # glyph bar filling the gap, touching both (R13)
    assert components(segment(img, holes=[]).copper) == 2


def test_label_across_narrow_gap_between_parallel_tracks_keeps_two():
    img = tracks(blank(), (4.0, 5.3), 1.0)            # 0.3 mm gap (y 4.5 - 4.8), the stroke width
    (_, h), _ = cv2.getTextSize("R13", cv2.FONT_HERSHEY_SIMPLEX, 1.0, 6)
    cv2.putText(img, "R13", (mm(7), int(mm(4.65) + h / 2)), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 6)  # 1.6 mm high
    assert components(segment(img, holes=[]).copper) == 2


def test_track_cut_by_label_along_its_axis_stays_one():
    img = tracks(blank(), (5.0,), 0.7)
    img[mm(4.2):mm(5.8), mm(9.85):mm(9.85) + 5] = 0   # "I" stroke across the track
    img[mm(4.2):mm(5.8), mm(11.0):mm(11.0) + 5] = 0   # a second letter stroke
    assert components(segment(img, holes=[]).copper) == 1


def test_diagonal_track_cut_by_outline_stays_one():
    img = blank()
    cv2.line(img, (mm(3), mm(8)), (mm(17), mm(2)), 150, mm(0.7))
    img[mm(1):mm(9), mm(9.85):mm(9.85) + 5] = 0       # vertical outline line
    assert components(segment(img, holes=[]).copper) == 1


def test_staggered_track_ends_not_bridged_sideways():
    img = blank()
    img[mm(4.0):mm(4.7), mm(2):mm(10)] = 150          # 0.7 mm track ending at the stroke
    img[mm(4.6):mm(5.3), mm(10.3):mm(18)] = 150       # continues 0.6 mm lower (> half the width)
    img[mm(3):mm(6.5), mm(10):mm(10) + 5] = 0         # stroke between the ends
    assert components(segment(img, holes=[]).copper) == 2


def test_width_change_across_stroke_not_bridged():
    img = blank()
    img[mm(4.65):mm(5.35), mm(2):mm(10)] = 150        # 0.7 mm track ...
    img[mm(4.4):mm(5.6), mm(10.3):mm(18)] = 150       # ... and a 1.2 mm one beyond the stroke
    img[mm(3):mm(7), mm(10):mm(10) + 5] = 0
    assert components(segment(img, holes=[]).copper) == 2


def test_stroke_touching_three_pieces_not_bridged():
    img = tracks(blank(), (5.0,), 0.7)                # horizontal track ...
    img[mm(5):mm(9), mm(9.65):mm(10.35)] = 150        # ... with a branch down at x = 10
    cv2.circle(img, (mm(10), mm(5)), mm(0.45), 0, -1) # blob over the junction cuts all three
    assert components(segment(img, holes=[]).copper) == 3


def test_jumper_dash_never_bridges_two_pieces():
    img = tracks(blank(20, 14), (7.0,), 0.7)
    for y in np.arange(0.4, 13.0, 2.0):               # J: 1.2 mm dashes, 0.8 mm gaps, one across the track
        img[mm(y):mm(y + 1.2), mm(9.85):mm(9.85) + 5] = 0
    s = segment(img, holes=[])
    assert s.jumper.sum() > 0
    assert components(s.copper) == 2                 # cut by the dash; Task 8b joins it (R32)


def test_jumper_dash_inside_one_piece_is_filled():
    img = blank(20, 14)
    img[mm(5):mm(10), mm(6):mm(14)] = 150             # a land / pour
    for y in np.arange(0.4, 13.0, 2.0):               # the dash at y 6.4 - 7.6 lies inside it
        img[mm(y):mm(y + 1.2), mm(9.85):mm(9.85) + 5] = 0
    s = segment(img, holes=[])
    assert s.jumper[mm(7.0), mm(9.85) + 2]
    assert s.copper[mm(7.0), mm(9.85) + 2] and components(s.copper) == 1


def test_pour_crossed_by_outline_stays_one():
    img = blank(20, 12)
    img[mm(2):mm(10), mm(2):mm(18)] = 150             # 8 x 16 mm pour
    img[mm(1):mm(11), mm(9.85):mm(9.85) + 5] = 0      # outline line right across it
    assert components(segment(img, holes=[]).copper) == 1


def test_bridge_stats_count_pieces_per_rule():
    img = tracks(blank(), (2.5, 3.8), 1.0)
    img[mm(3.0) - 1:mm(3.3) + 1, mm(8):mm(10)] = 0    # sideways: rejected
    img[mm(1.5):mm(3.0), mm(14):mm(14) + 5] = 0       # across the upper track: track rule
    st = {}
    segment(img, holes=[], stats=st)
    b = st["bridge"]
    assert b["accepted"]["track"] == 1 and b["rejected"]["sideways"] == 1
    assert b["pieces"] == sum(b["accepted"].values()) + sum(b["rejected"].values())


# Places on the real drawing (Task 6b inputs), as drawing pixels; board mm in the comments.
# BAD: the two (or more) copper pieces a sideways silk bridge fused -- they must stay apart.
REAL_BAD = {
    "R13 glyph bar": [(572, 753), (573, 769)],                 # (87.49,190.26) (87.55,191.19)
    "C162 + mark": [(2555, 460), (2555, 492)],                 # (203.13,173.19) (203.13,175.05)
    "R171 R glyph": [(964, 379), (978, 393)],                  # (110.36,168.48) (111.18,169.30)
    "R171 zigzag": [(1024, 347), (996, 389), (1023, 370), (1004, 360)],
    "J1 dash tip": [(1094, 328), (1107, 341)],                 # (117.94,165.51) (118.70,166.27)
    "J13 dash": [(4134, 886), (4117, 895)],                    # (295.18,197.99) (294.19,198.51)
    "R175 zigzag": [(2454, 1040), (2436, 1040)],               # (197.22,206.96) (196.17,206.96)
    "VR12 V": [(2634, 1016), (2623, 1036)],                    # (207.71,205.56) (207.07,206.73)
    "VR15 R": [(3959, 1035), (3986, 1050)],                    # (284.97,206.66) (286.55,207.54)
    "row 57 digit 7": [(3864, 1209), (3859, 1197)],            # (279.43,216.80) (279.13,216.10)
}
# ("row 62 digits" of the inputs is no sideways bridge: it is the P62 land turning into its track under
# the "2", restored by a curated accept below; the merge there came from the necks, cut below.)
# GOOD: one track / pour continuing across silk -- must stay one piece.
REAL_GOOD = {
    "track across undetected J1 dash": [(1107, 347), (1089, 351)],   # (118.70,166.62) (117.65,166.85)
    "track across outline": [(5865, 443), (5884, 444)],              # (396.13,172.19) (397.24,172.25)
    "track under label R16": [(882, 748), (881, 776)],               # (105.56,189.97) (105.51,191.60)
    "track under label 62": [(2568, 375), (2534, 390)],              # (203.89,168.24) (201.91,169.12)
    "track across row-57 bracket": [(3874, 1211), (3891, 1213)],     # (280.01,216.91) (281.00,217.03)
    "wide copper across outline": [(772, 793), (789, 792)],          # (99.15,192.59) (100.14,192.53)
    "pour across outline": [(5376, 410), (5393, 415)],               # (367.62,170.27) (368.61,170.56)
}
HALF_PX = 103   # ~6 mm around the place


def real_labels(pts):
    g = _ref_gray()
    cx, cy = np.mean(pts, axis=0).astype(int)
    x0, y0 = max(cx - HALF_PX, 0), max(cy - HALF_PX, 0)
    crop = g[y0:min(cy + HALF_PX, g.shape[0]), x0:min(cx + HALF_PX, g.shape[1])]
    lab = cv2.connectedComponents(segment(crop, holes=[]).copper.astype(np.uint8), connectivity=8)[1]
    return [int(lab[y - y0, x - x0]) for x, y in pts]


_GRAY = []


def _ref_gray():
    if not _GRAY:
        _GRAY.append(load_ref_gray())
    return _GRAY[0]


@pytest.mark.parametrize("name", sorted(REAL_BAD))
def test_real_sideways_bridges_not_made(name):
    labs = real_labels(REAL_BAD[name])
    assert all(labs) and len(set(labs)) == len(labs), labs


@pytest.mark.parametrize("name", sorted(REAL_GOOD))
def test_real_one_track_crossings_still_bridged(name):
    a, b = real_labels(REAL_GOOD[name])
    assert a and a == b, (a, b)


# Curated cuts and accepts (holes-curated.json, drawing mm) on the real drawing (fix round 1, R40/R41)
from rc.targets import load_curated  # noqa: E402

J2_ROW_TRACKS = [((3990, 1212), (3990, 1231)),     # middle / low track left of the necks  (288.1, 217.0 / 218.1)
                 ((4180, 1219), (4180, 1239))]     # and right of them                      (299.2, 217.4 / 218.6)


def real_labels_curated(pts, curated):
    g = _ref_gray()
    cx, cy = np.mean(pts, axis=0).astype(int)
    x0, y0 = max(cx - 2 * HALF_PX, 0), max(cy - HALF_PX, 0)
    crop = g[y0:min(cy + HALF_PX, g.shape[0]), x0:min(cx + 2 * HALF_PX, g.shape[1])]
    m = segment(crop, holes=[], curated=curated, origin=(x0, y0))
    lab = cv2.connectedComponents(m.copper.astype(np.uint8), connectivity=8)[1]
    return [int(lab[y - y0, x - x0]) for x, y in pts]


def test_real_neck_cuts_separate_the_j2_row_tracks():
    pts = [p for pair in J2_ROW_TRACKS for p in pair]
    m1, l1, m2, l2 = real_labels_curated(pts, {})
    assert all((m1, l1, m2, l2)) and m1 == l1 and m2 == l2  # the seam necks fuse the two tracks ...
    m1, l1, m2, l2 = real_labels_curated(pts, {"cuts": load_curated()["cuts"]})
    assert all((m1, l1)) and m1 != l1                       # ... the cuts part them, and then each track
    assert m1 == m2 and l1 == l2                            # crosses the bracket line by the track rule



def _px(*xy):
    return tuple(int(round(v)) for v in mm_to_px(*xy))


def test_real_task9c_57_cut_parts_the_rv12_wiper_track_from_tune():
    # drawing mm: line 4 (RV12 wiper) and line 5 (TUNE) left of the "57" label, line 5 right of it
    pts = [_px(276.0, 216.0), _px(276.0, 216.9), _px(279.2, 216.95)]
    old = [c for c in load_curated()["cuts"] if not c["id"].startswith("Task 9c")]
    a, b, c = real_labels_curated(pts, {"cuts": old})
    assert a and a == b == c                    # the neck under the "5" fuses them (diag12 cause (d))
    a, b, c = real_labels_curated(pts, {"cuts": load_curated()["cuts"]})
    assert a and b and a != b and b == c        # cut: two tracks, TUNE still one piece past the label


def test_real_task9c_vr15_outline_cuts_part_lanes_l2_l3_l4():
    # drawing mm, left of VR15's right outline / right of it / far left (L3 above, L4 below the "1" of "100KB")
    left = [_px(288.3, 192.4), _px(288.3, 194.0), _px(288.3, 195.35)]
    right = [_px(291.5, 194.6), _px(292.0, 196.6), _px(291.5, 197.9)]
    far = [_px(284.5, 193.3), _px(284.5, 194.5)]
    old = [c for c in load_curated()["cuts"] if not c["id"].startswith("Task 9c")]
    l2, l3, l4, r2, r3, r4, f3, f4 = real_labels_curated(left + right + far, {"cuts": old})
    assert l2 == l3 == l4 and f3 == f4          # the outline's grey halo fuses the lanes (diag12 F1-F3)
    l2, l3, l4, r2, r3, r4, f3, f4 = real_labels_curated(left + right + far, {"cuts": load_curated()["cuts"]})
    assert all((l2, l3, l4)) and len({l2, l3, l4}) == 3
    assert (l2, l3, l4) == (r2, r3, r4)         # each lane crosses the outline by the track rule
    assert (f3, f4) == (l3, l4)                 # and the "1" glyph between L3 and L4 is no bridge any more

@pytest.mark.parametrize("name, land, track", [
    ("P62", (4538, 1152), (4500, 1218)),           # land (318.7, 213.5), track left of the "2" (316.5, 217.3)
    ("P59", (3963, 1154), (3925, 1194)),           # land (285.2, 213.6), track under the bracket (283.0, 215.95)
])
def test_real_curated_accept_restores_a_land_turning_under_silk(name, land, track):
    a, b = real_labels_curated([land, track], {})
    assert a and b and a != b                               # an L-turn: no rule bridges it
    acc = [e for e in load_curated()["bridge_accept"] if e["id"].startswith(name)]
    assert len(acc) == 1
    a, b = real_labels_curated([land, track], {"bridge_accept": acc})
    assert a and a == b


def test_curated_accept_needs_exactly_one_rejected_piece():
    img = tracks(blank(), (2.5, 3.8), 1.0)
    img[mm(3.0) - 1:mm(3.3) + 1, mm(8):mm(10)] = 0    # sideways bar: rejected
    at = list(px_to_mm(mm(9), mm(3.15)))
    st = {}
    m = segment(img, holes=[], stats=st, curated={"bridge_accept": [{"id": "bar", "at": at}]},
                origin=(0, 0))
    assert components(m.copper) == 1 and st["bridge"]["accepted"]["curated"] == 1
    assert st["bridge"]["rejected"]["sideways"] == 0
    with pytest.raises(ValueError, match="0 rejected bridge pieces"):
        segment(img, holes=[], curated={"bridge_accept": [{"id": "off", "at": list(px_to_mm(mm(15), mm(7)))}]})
    two = tracks(blank(), (2.5, 3.8), 1.0)
    two[mm(3.0) - 1:mm(3.3) + 1, mm(8):mm(9)] = 0      # two sideways bars 4 px apart
    two[mm(3.0) - 1:mm(3.3) + 1, mm(9) + 4:mm(10)] = 0
    with pytest.raises(ValueError, match="2 rejected bridge pieces"):
        segment(two, holes=[], curated={"bridge_accept": [{"id": "two", "at": list(px_to_mm(mm(9) + 2, mm(3.15)))}]})


def test_curated_cut_is_paper():
    img = tracks(blank(), (5.0,), 1.0)
    cut = {"id": "c", "a": list(px_to_mm(mm(10), mm(4))), "b": list(px_to_mm(mm(10), mm(6))), "w": 0.2}
    assert components(segment(img, holes=[]).copper) == 1
    assert components(segment(img, holes=[], curated={"cuts": [cut]}).copper) == 2


# ---------------------------------------------------------------- Task 9c fix round 1 (R54): curated fill boxes
def _fill(box_mm):
    (x0, y0), (x1, y1) = px_to_mm(mm(box_mm[0]), mm(box_mm[1])), px_to_mm(mm(box_mm[2]), mm(box_mm[3]))
    return {"fill": [{"id": "box", "box": [x0, y0, x1, y1]}]}


def test_curated_fill_closes_letter_holes_in_one_pour():
    img = blank()
    img[mm(1.5):mm(8.5), mm(2):mm(18)] = 150                  # a pour
    img[mm(4):mm(6), mm(6):mm(8)] = 0                          # a 2 mm solid glyph: wider than any bridge
    img[mm(4):mm(6), mm(11):mm(11.6)] = 0                      # a 0.6 mm stroke
    st = {}
    plain = segment(img, holes=[])
    assert not plain.copper[mm(5), mm(7)]                      # the glyph is a hole in the pour
    m = segment(img, holes=[], curated=_fill((4, 3, 14, 7)), stats=st)
    assert m.copper[mm(5), mm(7)] and m.copper[mm(5), mm(11.3)] and components(m.copper) == 1
    assert st["fill"]["regions"] >= 1
    assert not m.copper[mm(0.5), mm(10)]                       # paper outside the pour is untouched


def test_curated_fill_absorbs_a_letter_counter():
    img = blank()
    img[mm(1.5):mm(8.5), mm(2):mm(18)] = 150                  # a pour
    img[mm(3.5):mm(6.5), mm(8):mm(11)] = 0                     # an "O": a solid glyph ring ...
    img[mm(4.3):mm(5.7), mm(8.9):mm(10.1)] = 150               # ... with its grey counter (an island of copper)
    m0 = segment(img, holes=[])
    assert components(m0.copper) == 2                          # pour + counter
    m = segment(img, holes=[], curated=_fill((4, 3, 15, 7)))
    assert components(m.copper) == 1 and m.copper[mm(3.8), mm(9.5)]


def test_curated_fill_never_joins_a_larger_island():
    img = blank()
    img[mm(1):mm(9), mm(2):mm(18)] = 150                       # outer pour ...
    img[mm(3):mm(7), mm(6):mm(14)] = 255                       # ... a paper ring ...
    img[mm(4):mm(6), mm(8):mm(12)] = 150                       # ... around an 8 mm^2 island: a separate pour
    m0 = segment(img, holes=[])
    assert components(m0.copper) == 2
    m = segment(img, holes=[], curated=_fill((4, 2, 16, 8)))
    assert components(m.copper) == 2 and not m.copper[mm(3.5), mm(10)]


def test_curated_fill_never_joins_a_pad_in_its_clearance_ring():
    from rc.holes import Hole
    img = blank()
    img[mm(1.5):mm(8.5), mm(2):mm(18)] = 150
    img[mm(3.5):mm(6.5), mm(8.5):mm(11.5)] = 255               # clearance ring ...
    img[mm(4.3):mm(5.7), mm(9.3):mm(10.7)] = 150               # ... around a small land ...
    img[mm(4.85):mm(5.15), mm(9.85):mm(10.15)] = 255           # ... with its drill hole
    hx, hy = px_to_mm(mm(10), mm(5))
    m = segment(img, holes=[Hole(hx, hy, 0.2, 0.0)], curated=_fill((4, 3, 15, 7)))
    assert components(m.copper) == 2 and not m.copper[mm(3.8), mm(10)]


def test_curated_fill_leaves_the_gap_between_two_pours():
    img = blank()
    img[mm(1.5):mm(8.5), mm(2):mm(9.6)] = 150
    img[mm(1.5):mm(8.5), mm(10.4):mm(18)] = 150
    img[mm(4):mm(6), mm(5):mm(7)] = 0                          # a glyph in the left pour (to be filled)
    m0 = segment(img, holes=[])
    m = segment(img, holes=[], curated=_fill((4, 3, 16, 7)))
    assert components(m0.copper) == components(m.copper) == 2 and m.copper[mm(5), mm(6)]
    assert not m.copper[mm(5), mm(10)]                         # the paper gap stays


def test_curated_fill_leaves_regions_touching_the_box_and_drill_holes():
    from rc.holes import Hole
    img = blank()
    img[mm(1.5):mm(8.5), mm(2):mm(18)] = 150
    img[mm(4.6):mm(5.4), mm(6.6):mm(7.4)] = 255                # a drill hole in the pour
    img[mm(4):mm(6), mm(12):mm(16.5)] = 0                      # a glyph cut by the box edge at x 15
    hx, hy = px_to_mm(mm(7), mm(5))
    m = segment(img, holes=[Hole(hx, hy, 0.4, 0.0)], curated=_fill((4, 3, 15, 7)))
    assert not m.copper[mm(5), mm(7)] and not m.copper[mm(5), mm(14)]


def test_curated_fill_closes_a_glyph_touching_the_pour_edge_but_not_one_beside_a_track():
    img = blank()
    img[mm(3):mm(8.5), mm(2):mm(12)] = 150                     # a pour whose top edge is at y 3 ...
    img[mm(3.4):mm(5.5), mm(5):mm(7.5)] = 0                    # ... with a glyph whose top stroke
    img[mm(2.9):mm(3.4), mm(6):mm(6.4)] = 0                    # ... just touches that edge (paper above)
    img[mm(1.5):mm(2.1), mm(12.5):mm(18)] = 150                # a track on paper ...
    img[mm(2.1):mm(4.5), mm(14):mm(16)] = 0                    # ... with a glyph below it, on paper
    m0 = segment(img, holes=[])
    assert not m0.copper[mm(4), mm(6)]
    st = {}
    m = segment(img, holes=[], curated=_fill((3, 1, 17, 7.5)), stats=st)
    assert m.copper[mm(4), mm(6)] and not m.copper[mm(2.5), mm(6)]          # glyph filled, paper above stays
    assert not m.copper[mm(3.5), mm(15)] and components(m.copper) == components(m0.copper)


def test_curated_fill_never_absorbs_a_track_piece_between_letters():
    img = blank()
    img[mm(1):mm(4), mm(2):mm(18)] = 150                       # a pour above ...
    img[mm(6):mm(6.6), mm(2):mm(18)] = 150                     # ... a track below, paper between
    for x in (7, 11):                                          # two letters bridging pour, paper and track
        img[mm(3.4):mm(7.2), mm(x):mm(x + 0.6)] = 0
    img[mm(3.4):mm(3.9), mm(7):mm(11.6)] = 0                   # joined at the top ...
    img[mm(6.7):mm(7.2), mm(7):mm(11.6)] = 0                   # ... and at the bottom: the track piece between
    m0 = segment(img, holes=[])                                #     them is enclosed by the letters
    m = segment(img, holes=[], curated=_fill((4, 2, 16, 8)))
    assert not m.copper[mm(5), mm(9)]                          # the paper between pour and track stays
    lab = cv2.connectedComponents(m.copper.astype(np.uint8), connectivity=8)[1]
    assert lab[mm(2), mm(9)] != lab[mm(6.3), mm(3)]            # the track is not joined to the pour
    assert components(m.copper) >= components(m0.copper) - 1
