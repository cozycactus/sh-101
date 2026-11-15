"""Task 1: scan constants and windows."""
import hashlib

import pytest

from sc import geom


def test_constants():
    assert geom.MM_PX == pytest.approx(2.54 / 20.90)
    assert geom.INK_MAX == 105 and (geom.CU_LO, geom.CU_HI) == (118, 218)
    assert len(geom.SCAN_SHA256) == 64


def test_scan_hash_matches_file():
    assert hashlib.sha256(geom.SCAN.read_bytes()).hexdigest() == geom.SCAN_SHA256
    g = geom.load_scan()
    assert g.ndim == 2 and g.shape[0] > 1000


def test_window_vco():
    w = geom.window("vco")
    assert w["box"] == (2650, 2170, 3150, 2600)
    assert w["frame"] == "scan_px"
    with pytest.raises(KeyError):
        geom.window("nope")
