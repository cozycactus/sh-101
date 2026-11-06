import pathlib
import sys

import cv2
import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import K, load_ref_gray, mm_to_px  # noqa: E402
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
    cv2.ellipse(img, (mm(10), mm(6)), (mm(2.6), mm(2.6)), 0, -20, 150, 150, mm(0.6))
    cop = segment(img).copper
    assert 3.0 < cop.sum() * K * K < 5.0
    monkeypatch.setattr(S, "ZIG_DEFECTS", 0)              # without the defect evidence the fill rule alone drops it
    assert segment(img).copper.sum() == 0
