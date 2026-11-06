"""tools/verify_summary.py merge: control + 1U tile netlists joined through the ribbon (Task 5a)."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_summary import merge_netlists  # noqa: E402

CTL = {"parts": {"J20": {"value": "c", "fp": "f"}, "J7": {}, "J1": {}, "R1": {}},
       "nets": {"/SWB_J7_49": ["J20.1", "J7.49"], "/SWB_J8_5": ["J20.2", "J8.5"], "GNDPWR": ["J1.3", "R1.1"]}}
TILE = {"parts": {"J1": {}, "D40": {}, "SW8": {}, "SW9": {}},
        "nets": {"/SWB_J7_49": ["D40.2", "J1.1"], "/SWB_J8_5": ["J1.2", "SW8.2", "SW9.2"], "/X": ["SW8.1", "SW9.1"]}}


def test_merge_joins_pin_k_with_pin_k_and_drops_the_connectors():
    m = merge_netlists(CTL, TILE)
    assert set(m["parts"]) == {"J7", "J1", "R1", "D40", "SW8", "SW9"}      # control J1 stays, tile J1 goes
    assert m["nets"]["/SWB_J7_49"] == ["D40.2", "J7.49"]
    assert m["nets"]["/SWB_J8_5"] == ["J8.5", "SW8.2", "SW9.2"]
    assert m["nets"]["GNDPWR"] == ["J1.3", "R1.1"]                         # control J1 untouched
    assert m["nets"]["sw1u:/X"] == ["SW8.1", "SW9.1"]                      # tile-only net, prefixed
    assert not any(p.startswith("J20.") for ps in m["nets"].values() for p in ps)


def test_merge_requires_the_same_pins_on_both_connectors():
    tile = {"parts": TILE["parts"], "nets": {"/SWB_J7_49": ["D40.2", "J1.1"]}}
    with pytest.raises(ValueError, match="pins"):
        merge_netlists(CTL, tile)


def test_merge_refuses_duplicate_references():
    tile = {"parts": {**TILE["parts"], "R1": {}}, "nets": TILE["nets"]}
    with pytest.raises(ValueError, match="R1"):
        merge_netlists(CTL, tile)


def test_merge_joins_nets_that_meet_through_two_pins():
    tile = {"parts": TILE["parts"], "nets": {"/A": ["D40.2", "J1.1", "J1.2"]}}
    m = merge_netlists(CTL, tile)
    assert m["nets"]["/SWB_J7_49"] == ["D40.2", "J7.49", "J8.5"]
    assert "/SWB_J8_5" not in m["nets"]
