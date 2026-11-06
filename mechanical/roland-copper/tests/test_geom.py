import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from rc.geom import mm_to_px, px_to_mm  # noqa: E402


def test_center_maps_to_image_middle():
    assert mm_to_px(304.000001, 184.107373) == pytest.approx((4286.5, 648.0), abs=1e-6)


def test_roundtrip():
    assert px_to_mm(*mm_to_px(218.6, 194.9)) == pytest.approx((218.6, 194.9), abs=1e-9)


def test_known_part_lands_on_drawing():   # U17 bbox centre, measured 6 Nov 2026
    assert mm_to_px(316.79, 194.48) == pytest.approx((4507, 836), abs=15)
