"""tools/window_drc.py: which DRC items count for a window (Task 12b acceptance).

A violation counts when its location is inside; an item whose location is outside but one of whose items has an end
inside is an edge item; unconnected pairs are inside when both ends are inside, edge when one is.
"""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import window_drc as W  # noqa: E402

WIN = (200.0, 150.0, 300.0, 222.0)


def test_window_class():
    assert W.window_class((250, 200), [], WIN) == "inside"
    assert W.window_class((300.0, 222.0), [], WIN) == "inside"              # edges belong to the window
    assert W.window_class((301, 200), [(299, 200), (305, 200)], WIN) == "edge"
    assert W.window_class((301, 200), [(305, 200)], WIN) is None


def test_unconnected_class():
    assert W.unconnected_class([(210, 200), (220, 210)], WIN) == "inside"
    assert W.unconnected_class([(210, 200), (320, 210)], WIN) == "edge"
    assert W.unconnected_class([(110, 200), (320, 210)], WIN) is None


def test_item_ends():
    gi = {"t": {"start": [1, 2], "end": [3, 4]}, "v": {"at": [5, 6]}, "z": {"outline": [], "at": None}}
    assert W.item_ends(gi, {"uuid": "t"}) == [(1, 2), (3, 4)]
    assert W.item_ends(gi, {"uuid": "v"}) == [(5, 6)]
    assert W.item_ends(gi, {"uuid": "z"}) == []
    assert W.item_ends(gi, {"uuid": "x", "pos": {"x": 7, "y": 8}}) == [(7, 8)]


def test_refuses_protected_outdir(tmp_path):
    with pytest.raises(SystemExit):
        W._safe(ROOT / "candidate" / "x")
    assert W._safe(tmp_path) == tmp_path.resolve()


def test_items_of_parts_removed_in_5h_are_counted_apart():
    v5 = {"type": "clearance", "severity": "error", "items": [{"description": "PTH pad 53 [/SWB_J7_53] of J7"},
                                                              {"description": "Track [Net-(J2-Pin_4)] on B.Cu"}]}
    v = {"type": "clearance", "severity": "error", "items": [{"description": "PTH pad 1 [+5V] of RV12"},
                                                             {"description": "Track [Net-(J2-Pin_4)] on B.Cu"}]}
    u5 = {"items": [{"description": "PTH pad 1 [/SWB_J7_49] of J20"}, {"description": "PTH pad 49 of J7"}]}
    s = W.summary({"inside": [v5, v], "edge": [], "unconnected_inside": [u5], "unconnected_edge": []})
    assert s["inside"]["errors"] == 1 and s["inside_5h"]["errors"] == 1
    assert s["unconnected_inside"] == 0 and s["unconnected_inside_5h"] == 1
