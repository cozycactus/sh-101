"""Pair LVS regressions and checks against the Task 14 exports, when present."""
import json
from pathlib import Path
import sys

import pytest

SYNTH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH / "tools"))
import check_pair_orig as pair  # noqa: E402

WORK = SYNTH / "work"
ISLANDS = {b: WORK / f"task-14/pair/{b}-islands.json" for b in pair.BOARDS}
NETLISTS = {
    "synth": WORK / "task-13b/v-10/orig-netlist.xml",
    "control": WORK / "task-C4/build/pub-11/control-orig-netlist.xml",
}
REFERENCE = WORK / "task-14/pair-check.json"
exported = pytest.mark.skipif(not all(p.is_file() for p in (*ISLANDS.values(), *NETLISTS.values(), REFERENCE)),
                             reason="Task 14 pair exports or reference are missing from work/")


def islands(*groups):
    return {"islands": [{"id": i, "pads": [[*pin, 0.0, 0.0] for pin in pins]} for i, pins in enumerate(groups)]}


def test_matching_pair_with_a_wire():
    p1, s, c = ("P1", "1"), ("R1", "1"), ("R2", "1")
    membership, _ = pair.index_pads(islands([p1, s]), islands([p1, c]))
    result = pair.check_lvs(membership, {p1: "S", s: "S"}, {p1: "C", c: "C"}, (1,))
    assert (result["status"], result["opens"], result["merges"]) == (0, 0, 0)


def test_open_in_pair_conductor():
    p1, s, c = ("P1", "1"), ("R1", "1"), ("R2", "1")
    membership, _ = pair.index_pads(islands([p1, s]), islands([p1], [c]))
    result = pair.check_lvs(membership, {p1: "S", s: "S"}, {p1: "C", c: "C"}, (1,))
    assert (result["status"], result["opens"], result["merges"]) == (1, 1, 0)


def test_merge_in_pair_conductor():
    p1, s, c = ("P1", "1"), ("R1", "1"), ("R2", "1")
    membership, _ = pair.index_pads(islands([p1, s]), islands([p1, c]))
    result = pair.check_lvs(membership, {p1: "S", s: "S"}, {p1: "C", c: "Other"}, (1,))
    assert (result["status"], result["opens"], result["merges"]) == (1, 0, 1)


def test_pin_named_bus_is_an_expected_schematic_conductor():
    p1, p2, c = ("P1", "1"), ("P2", "1"), ("J6", "7")
    membership, _ = pair.index_pads(islands([p1, p2]), islands([p1], [p2, c]))
    result = pair.check_lvs(membership, {p1: "+5V", p2: "+5V"},
                            {p1: "+5V", p2: "Net-(J6-Pin_7)", c: "Net-(J6-Pin_7)"}, (1, 2))
    assert (result["status"], result["opens"], result["merges"]) == (0, 0, 0)
    assert result["schematic_conductors_with_multiple_local_nets"] == [
        {"board": "control", "nets": ["+5V", "Net-(J6-Pin_7)"]},
    ]


def test_parts_off_the_board_have_no_copper(tmp_path):
    """D207 on the legs of C39, (on_board no): not a pin of the copper, so not an open; every other pin stays."""
    xml = tmp_path / "n.xml"
    xml.write_text('<export><components><comp ref="C39"/><comp ref="D207"><property name="exclude_from_board"/></comp>'
                   '</components><nets><net name="GNDPWR"><node ref="C39" pin="1"/><node ref="D207" pin="1"/></net>'
                   '<net name="-5V"><node ref="C39" pin="2"/><node ref="D207" pin="2"/></net></nets></export>')
    assert pair.read_netlist(xml) == {("C39", "1"): "GNDPWR", ("C39", "2"): "-5V"}


@pytest.mark.parametrize("coupled", [False, True])
def test_unconnected_pins_are_separate_even_with_a_shared_name(coupled):
    a, b = ("U1", "1"), ("U1", "2")
    groups = ([a, b],) if coupled else ([a], [b])
    membership, _ = pair.index_pads(islands(*groups), islands())
    result = pair.check_lvs(membership, dict.fromkeys((a, b), "unconnected-(U1)"), {}, ())
    assert (result["status"], result["opens"], result["merges"]) == (int(coupled), 0, int(coupled))


@pytest.fixture
def pair_inputs():
    return {
        "islands": {b: pair.read_json(path) for b, path in ISLANDS.items()},
        "netlists": {b: pair.read_netlist(path) for b, path in NETLISTS.items()},
        "scan": {b: pair.read_json(path) for b, path in pair.SCAN_PATHS.items()},
        "warp": pair.register.Warp.load(),
        "fold_doc": pair.read_json(pair.fold.OUT_FOLD),
        "outlines": {b: pair.read_json(path) for b, path in pair.OUTLINE_PATHS.items()},
    }


def control_island(doc, ref):
    return next(i for i in doc["islands"] if any(p[:2] == [ref, "1"] for p in i["pads"]))


@exported
def test_missing_control_p44(pair_inputs):
    doc = pair_inputs["islands"]["control"]
    island = control_island(doc, "P44")
    island["pads"] = [p for p in island["pads"] if p[:2] != ["P44", "1"]]
    result = pair.check_pair(**pair_inputs)["checks"]["numbers"]
    assert result["status"] == 1
    assert result["missing"]["control"] == ["P44"]
    assert result["common_numbers"] == 50


@exported
def test_extra_control_p13(pair_inputs):
    doc = pair_inputs["islands"]["control"]
    control_island(doc, "P12")["pads"].append(["P13", "1", 0.0, 0.0])
    result = pair.check_pair(**pair_inputs)["checks"]["numbers"]
    assert result["status"] == 1
    assert result["extra"]["control"] == ["P13"]
    assert result["common_numbers"] == 52


@exported
def test_control_p5_connected_to_another_island(pair_inputs):
    doc = pair_inputs["islands"]["control"]
    source, target = control_island(doc, "P5"), control_island(doc, "P3")
    assert source["nets"] != target["nets"]
    pad = next(p for p in source["pads"] if p[:2] == ["P5", "1"])
    source["pads"].remove(pad)
    target["pads"].append(pad)
    result = pair.check_pair(**pair_inputs)["checks"]["pair_lvs"]
    assert result["status"] == 1
    assert result["opens"] > 0 and result["merges"] > 0


@exported
def test_shift_control_first_group_by_0_3_mm(pair_inputs):
    doc = pair_inputs["islands"]["control"]
    refs = {f"P{n}" for n in range(1, 13)}
    for island in doc["islands"]:
        for pad in island["pads"]:
            if pad[0] in refs:
                pad[2] += 0.3
    result = pair.check_pair(**pair_inputs)["checks"]["pads_vs_scan"]
    assert result["status"] == 1
    assert result["control_wire_pads_vs_scan_point"]["ring_center"]["max"] > pair.MAX_LIMIT_MM


@exported
def test_pair_matches_reference(pair_inputs):
    ref = json.loads(REFERENCE.read_text())
    result = pair.check_pair(**pair_inputs)
    checks = result["checks"]
    assert result["exit_code"] == 0
    assert all(c["status"] == 0 for c in checks.values())
    assert checks["numbers"]["common_numbers"] == ref["common_numbers"] == 51
    assert checks["pair_lvs"]["schematic_conductors_with_multiple_local_nets"] == ref["merges_through_ribbons"]
    rows = checks["rows"]
    assert rows["base_1_92_mm"] == ref["base_1_92_mm"] == {"synth": 425.77, "control": 425.58}
    assert [{k: v for k, v in g.items() if k != "pad_counts"} for g in rows["groups"]] == ref["groups"]
    scan = checks["pads_vs_scan"]
    for b in pair.BOARDS:
        key = f"{b}_wire_pads_vs_scan_point"
        assert scan[key] == ref[key]
        assert checks["mounting"]["counts"][b] == ref[f"{b}_mounting_holes_vs_scan"]["on_board"]
    assert scan["synth_by_coordinate_status"]["scan"] == {"n": 47, "median": 0.020, "p95": 0.065, "max": 0.085}
    assert scan["synth_by_coordinate_status"]["ambiguous"]["min"] == 0.0
    assert len(checks["ribbons"]["groups"]) == 6
    assert checks["ribbons"]["minimum_spare_mm"] == pytest.approx(2.261, abs=0.0005)
