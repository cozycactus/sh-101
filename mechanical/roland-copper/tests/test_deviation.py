import json
import pathlib
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rc.deviation import best_fit  # noqa: E402
from rc.holes import Hole  # noqa: E402
from rc.targets import BOM_REFS, apply_curation, load_curated, lugs_for, targets_for  # noqa: E402

BOARD = ROOT / "work" / "board.json"
P = np.array([[0, 0], [2.5, 0], [0, 7.5], [5.0, 5.0], [1.0, 12.0]])
M = np.array([[-4.0, 3.0], [9.0, 9.0]])


def pads_of(board, ref):
    return np.array([[p["x"], p["y"]] for p in board["pads"] if p["ref"] == ref])


def rot180(a):
    return -a


def test_identical_layout_zero():
    f = best_fit(P, P)
    assert f.max_dev == pytest.approx(0, abs=1e-9)


def test_rotated_and_shifted_found():
    f = best_fit(rot180(P) + (3.0, -1.5), P)
    assert f.rot == 180 and f.max_dev == pytest.approx(0, abs=1e-6)


def test_extra_mount_pads_reported():
    f = best_fit(np.vstack([P, M]), P)
    assert len(f.extra_pads) == len(M) and f.max_dev == pytest.approx(0, abs=1e-6)


def test_missing_targets_reported():
    f = best_fit(P, np.vstack([P, M]))
    assert len(f.missing_targets) == len(M)


def test_curation_remove_and_add():
    hs = [Hole(1.0, 1.0, .3, 1), Hole(5.0, 5.0, .3, 1)]
    out = apply_curation(hs, {"remove": [{"x": 1.2, "y": 1.0}, {"x": 9, "y": 9}],
                              "add": [{"x": 7, "y": 7}]})
    assert [(h.x, h.y) for h in out] == [(5.0, 5.0), (7, 7)]


def test_every_bom_part_curated():
    c = load_curated()
    assert all(r in c["parts"] and len(c["parts"][r]) >= 3 for r in BOM_REFS)


@pytest.mark.skipif(not BOARD.exists(), reason="work/board.json missing")
def test_current_pta3043_far_from_rv13_original():   # documents today's mismatch
    board = json.loads(BOARD.read_text())
    targets = targets_for(board, [])
    assert best_fit(pads_of(board, "RV13"), np.array(targets["RV13"])).max_dev > 2.0


def test_lugs_separate_from_pins():
    c = load_curated()
    assert len(c["parts"]["RV13"]) == 3 and len(lugs_for(c, "RV13")) == 2
    assert len(c["parts"]["S7"]) == 8 and len(lugs_for(c, "S7")) == 4
    assert "RV9" in c["slots"] and "RV9" in c["notes"] and "S3" in c["notes"]


def test_rotation_direction_conventions():
    """Asymmetric L of 3 pins; target = L rotated 90 deg clockwise on screen (y down)."""
    L = np.array([[0.0, 0.0], [2.0, 0.0], [0.0, 3.0]])
    target = np.array([[-y, x] for x, y in L])       # x'=-y, y'=x : (2,0)->(0,2)
    f = best_fit(L, target)
    assert f.rot == 90 and f.kicad_rot == 270
    assert f.max_dev == pytest.approx(0, abs=1e-9)
    f = best_fit(L, np.array([[y, -x] for x, y in L]))   # the opposite turn
    assert f.rot == 270 and f.kicad_rot == 90
