import pathlib
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import K, load_ref_gray  # noqa: E402
from rc.holes import find_holes  # noqa: E402


def ref_gray():
    return load_ref_gray()


def holes_in(holes, x0, y0, x1, y1):
    return [h for h in holes if x0 <= h.x <= x1 and y0 <= h.y <= y1]


def pitch_mm(holes):
    pts = np.array([(h.x, h.y) for h in holes])
    d = np.hypot(*(pts[:, None, :] - pts[None, :, :]).transpose(2, 0, 1))
    np.fill_diagonal(d, np.inf)
    return float(np.median(d.min(axis=1)))


def test_synthetic_pad():   # grey disc r=1.0 mm with white hole r=0.4 mm at (100 px, 100 px)
    img = np.full((200, 200), 255, np.uint8)
    cv2.circle(img, (100, 100), round(1.0 / K), 128, -1)
    cv2.circle(img, (100, 100), round(0.4 / K), 255, -1)
    h = find_holes(img)
    assert len(h) == 1 and h[0].r == pytest.approx(0.4, abs=0.06)


def test_ic17_window_has_14_holes():   # U17 DIP-14 pins x 312.98/320.60, y 186.86..202.10 mm
    hs = holes_in(find_holes(ref_gray()), 311, 185, 323, 204)
    assert len(hs) == 14
    assert pitch_mm(hs) == pytest.approx(2.54, abs=0.15)


def test_r177_window_has_2_holes():   # R177 pads x 237.2 / 247.6, y 177.1 mm; R178 at y 180.8
    assert len(holes_in(find_holes(ref_gray()), 234, 175.5, 249, 179)) == 2
