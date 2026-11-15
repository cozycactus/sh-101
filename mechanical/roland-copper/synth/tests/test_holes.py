"""Task 3a: drill holes, DIP grids, outline (synthetic cases; the full-board run is checked by the task report).

Synthetic scan: paper 252, copper 190, ink 40, drill dot = paper disc r 2 px in a copper pad r 6.5 px, pitch 20.90 px.
"""
import cv2
import numpy as np
import pytest

from sc import geom, holes

PAPER, CU, INK = 252, 190, 40
P = 2.54 / geom.MM_PX              # 20.90 px
ROW = 7.62 / geom.MM_PX            # 62.70 px


def _pad(img, x, y, dot=True):
    cv2.circle(img, (int(round(x * 8)), int(round(y * 8))), 52, CU, -1, shift=3)
    if dot:
        cv2.circle(img, (int(round(x * 8)), int(round(y * 8))), 16, PAPER, -1, shift=3)


def _dip16(hidden):
    """DIP-16 at x0 = 60, rows y 60 and 60 + 7.62 mm; pins in `hidden` (row, k) get their dot covered by ink."""
    img = np.full((220, 320), PAPER, np.uint8)
    pins = {}
    for row, y in enumerate((60.0, 60.0 + ROW)):
        for k in range(8):
            x = 60.0 + k * P
            cv2.line(img, (int(x), int(y)), (int(x), int(y) + (-40 if row == 0 else 40)), CU, 5)   # a track per pin
            _pad(img, x, y)
            pins[(row, k)] = (x, y)
    # package outline in ink over the pads of row 1 (as Roland draws it), covering three drill dots
    for key in hidden:
        x, y = pins[key]
        cv2.circle(img, (int(round(x)), int(round(y))), 4, INK, -1)
    return img, pins


def test_dip16_row_with_three_holes_under_ink_is_completed():
    hidden = [(1, 5), (1, 6), (1, 7)]
    img, pins = _dip16(hidden)
    res = holes.analyse(img, origin=(0, 0))
    found = [c for c in res["candidates"] if c["class"] == "hole"]
    assert len(found) == 13
    for c in found:
        assert min(np.hypot(c["x"] - x, c["y"] - y) for x, y in pins.values()) < 1.0
    grid = res["grid_candidates"]
    assert len(grid) == 3, grid
    for key in hidden:
        x, y = pins[key]
        d = min(np.hypot(g["x"] - x, g["y"] - y) for g in grid)
        assert d < 1.0, (key, d)
    assert all(g["src"] == "dip-grid" and g["class"] == "grid-candidate" for g in grid)
    dips = res["dips"]
    assert len(dips) == 1 and dips[0]["n_per_row"] == 8 and dips[0]["row_mm"] == pytest.approx(7.62, abs=0.2)


def test_copper_spot_on_track_is_not_a_hole():
    img = np.full((160, 320), PAPER, np.uint8)
    # a row of four real holes on a track, pitch 2.54 mm ...
    cv2.line(img, (20, 60), (300, 60), CU, 5)
    xs = [40.0 + k * P for k in range(4)]
    for x in xs:
        _pad(img, x, 60.0)
    # ... and copper spots (pad-sized, no drill dot) on the same track: one on the next grid position, one off-grid,
    # one on a separate track
    spots = [(40.0 + 4 * P, 60.0), (40.0 + 7.4 * P, 60.0), (160.0, 120.0)]
    cv2.line(img, (20, 120), (300, 120), CU, 5)
    for x, y in spots:
        _pad(img, x, y, dot=False)
    # copper grain: a few 1-px light specks inside the spots (the halftone of the print)
    rng = np.random.default_rng(0)
    for x, y in spots:
        for _ in range(4):
            dx, dy = rng.integers(-4, 5, 2)
            img[int(y) + dy, int(x) + dx] = 226
    res = holes.analyse(img, origin=(0, 0))
    hs = [c for c in res["candidates"] if c["class"] == "hole"]
    assert len(hs) == 4
    for x, y in spots:
        assert all(np.hypot(c["x"] - x, c["y"] - y) > 4 for c in hs)
        assert all(np.hypot(g["x"] - x, g["y"] - y) > 4 for g in res["grid_candidates"])


def test_letter_counter_is_not_a_hole():
    img = np.full((80, 80), PAPER, np.uint8)
    cv2.rectangle(img, (10, 10), (70, 70), CU, -1)
    cv2.rectangle(img, (28, 26), (52, 54), PAPER, -1)        # white halo round a letter drawn over copper
    cv2.ellipse(img, (40, 40), (6, 9), 0, 0, 360, INK, 3)    # "O": the counter is a paper blob ringed by ink
    res = holes.analyse(img, origin=(0, 0))
    assert not [c for c in res["candidates"] if c["class"] == "hole"]


def test_every_candidate_has_a_class_and_frame():
    img, _ = _dip16([(1, 5)])
    res = holes.analyse(img, origin=(100, 2000))
    assert res["frame"] == "scan_px"
    assert all(c["class"] in holes.CLASSES for c in res["candidates"])
    assert all(c["x"] > 100 and c["y"] > 2000 for c in res["candidates"])     # global scan px


def test_smooth_outline_keeps_notch_and_tolerance():
    m = np.zeros((300, 600), np.uint8)
    cv2.rectangle(m, (20, 20), (580, 280), 1, -1)
    cv2.rectangle(m, (20, 20), (150, 120), 0, -1)       # notch (cut-out) in a corner
    cv2.rectangle(m, (300, 280), (420, 295), 1, -1)     # tab (protrusion)
    ol = holes.outline_from_mask(m, smooth_px=1.5, tol_px=1.0)
    poly = np.array(ol["polygon"])
    assert ol["max_dev_px"] <= 1.0
    # the notch corner region stays outside, the tab stays inside
    assert cv2.pointPolygonTest(poly.astype(np.float32), (60, 60), False) < 0
    assert cv2.pointPolygonTest(poly.astype(np.float32), (360, 290), False) > 0
