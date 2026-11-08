"""Task 13: rc.report metrics on synthetic masks with a known answer."""
import pathlib
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.report import STEP_MM, metrics  # noqa: E402

REGION = (0.0, 0.0, 0.5, 0.5)          # 10 x 10 cells at 0.05 mm


def test_identical_masks_iou_1():
    m = np.zeros((10, 10), bool)
    m[2:8, 2:8] = True
    assert metrics(m, m, REGION)["iou"] == pytest.approx(1.0)


def test_tiny_masks_known_iou_covered_and_extra():
    orig = np.zeros((10, 10), bool)
    new = np.zeros((10, 10), bool)
    orig[2:6, 2:6] = True              # 16 cells
    new[4:8, 4:8] = True               # 16 cells, 2 x 2 = 4 cells overlap
    got = metrics(orig, new, REGION)
    assert got["iou"] == pytest.approx(4 / 28)
    assert got["orig_covered"] == pytest.approx(4 / 16)
    assert got["extra"] == pytest.approx(12 / 16)
    assert got["intersection_mm2"] == pytest.approx(4 * STEP_MM ** 2)
    assert got["orig_mm2"] == pytest.approx(16 * STEP_MM ** 2)


def test_wrong_mask_shape_is_an_error():
    with pytest.raises(ValueError):
        metrics(np.zeros((9, 10), bool), np.zeros((9, 10), bool), REGION)
