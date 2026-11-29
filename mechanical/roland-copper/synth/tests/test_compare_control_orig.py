"""Exercise the control comparison against hand-built and publication inputs."""

import json
import math
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest


SYNTH = Path(__file__).resolve().parents[1]
TOOL = SYNTH / "tools" / "compare_control_orig.py"


def put_json(path, data):
    path.write_text(json.dumps(data))
    return path


def put_xml(path, values, nets):
    root = ET.Element("export")
    components = ET.SubElement(root, "components")
    for ref, value in values.items():
        ET.SubElement(ET.SubElement(components, "comp", ref=ref), "value").text = value
    net_list = ET.SubElement(root, "nets")
    for name, labels in nets.items():
        net = ET.SubElement(net_list, "net", name=name)
        for label in labels:
            ref, pin = label.split(".")
            ET.SubElement(net, "node", ref=ref, pin=pin)
    ET.ElementTree(root).write(path)
    return path


def island(number, net, *pads):
    return {"id": number, "net": net, "nets": [net],
            "pads": [[*label.split("."), number, i] for i, label in enumerate(pads)]}


@pytest.fixture
def sample(tmp_path):
    values = {"R1": "47k", "R2": "10k", **{f"P{i}": "P_wire" for i in range(1, 5)}}
    nets = {"GNDPWR": ["P1.1", "P2.1", "R2.1", "R2.2"],
            "/SIGNAL_A": ["P3.1", "R1.1"], "/SIGNAL_B": ["P4.1", "R1.2"]}
    netlist = put_xml(tmp_path / "netlist.xml", values, nets)
    islands = put_json(tmp_path / "islands.json", {"islands": [
        island(1, "GNDPWR", "P1.1", "R2.1"),
        island(2, "GNDPWR", "P2.1", "R2.2"),
        island(3, "/SIGNAL_A", "P3.1", "R1.1"),
        island(4, "/SIGNAL_B", "P4.1", "R1.2"),
    ]})
    return netlist, islands


def run_comparison(inputs, out, *args, tag="synthetic"):
    netlist, islands = inputs
    return subprocess.run([sys.executable, str(TOOL), "--netlist", str(netlist),
                           "--islands", str(islands), "--out", str(out), "--tag", tag, *args],
                          cwd=SYNTH, text=True, capture_output=True, timeout=120)


def output(out, category="results-compare", tag="synthetic"):
    return json.loads((out / f"{category}-control-{tag}.json").read_text())


def test_match_with_two_ground_islands(sample, tmp_path):
    run = run_comparison(sample, tmp_path)
    assert run.returncode == 0, run.stderr
    result = output(tmp_path)
    assert result["status"] == "match"
    assert result["mismatch_count"] == 0
    assert result["compared_pads"] == 8
    assert {"30pct", "70pct", "mixed"} <= set(result["states"])
    assert result["value_comparison"]["status"] == "skipped"


@pytest.mark.parametrize(("option", "pads"), [
    ("--split", "R1.1"),
    ("--merge", "R1.1,R1.2"),
])
def test_signal_fault_detected(sample, tmp_path, option, pads):
    run = run_comparison(sample, tmp_path, option, pads, "--state", "fault")
    assert run.returncode == 1, run.stderr
    result = output(tmp_path, tag="synthetic--fault")
    assert not (tmp_path / "results-compare-control-synthetic.json").exists()
    assert any(row["pad"] == "R1.1" and abs(row["delta_v"]) > 0.001
               for row in result["voltage_mismatches"])


def test_equal_potential_ground_merge_is_a_mutation_miss(sample, tmp_path):
    run = run_comparison(sample, tmp_path, "--mutations")
    assert run.returncode == 0, run.stderr
    result = output(tmp_path, "mutations")
    assert result["splits"]["total"] == 8
    assert result["merges"]["total"] == 2
    assert result["merges"]["detected"] == 1
    ground, = result["merges"]["misses"]
    assert ground["islands"] == [1, 2]
    assert ground["class"] == "equal potential in every state"
    assert all(value == 0 for points in ground["node_voltages_v"].values() for value in points.values())


def test_splitting_one_of_two_lands_leaves_the_pin_connected(sample, tmp_path):
    _, islands = sample
    copper = json.loads(islands.read_text())
    copper["islands"][2]["pads"].append(["R1", "1", 3, 2])
    put_json(islands, copper)
    run = run_comparison(sample, tmp_path, "--mutations")
    assert run.returncode == 0, run.stderr
    result = output(tmp_path, "mutations")["splits"]
    assert result["total"] == 9
    misses = [row for row in result["misses"] if row["pad"] == "R1.1"]
    assert [row["xy_mm"] for row in misses] == [[3, 1], [3, 2]]
    assert all(row["class"] == "pin has a second pad on the same island" for row in misses)
    assert all("node_voltages_v" not in row for row in misses)


@pytest.mark.parametrize(("duplicate", "message"), [(False, "Missing pad"), (True, "on two islands")])
def test_invalid_pad_ownership_is_exit_two(sample, tmp_path, duplicate, message):
    _, islands = sample
    copper = json.loads(islands.read_text())
    if duplicate:
        copper["islands"][2]["pads"].append(copper["islands"][3]["pads"][1])
    else:
        copper["islands"][3]["pads"].pop()
    put_json(islands, copper)
    run = run_comparison(sample, tmp_path)
    assert run.returncode == 2, run.stdout
    assert message in run.stderr and "R1.2" in run.stderr
    assert not (tmp_path / "results-compare-control-synthetic.json").exists()


def test_value_strings_are_compared_exactly(sample, tmp_path):
    netlist, _ = sample
    reference = tmp_path / "reference.xml"
    reference.write_text(netlist.read_text().replace(">47k<", ">47000<"))
    run = run_comparison(sample, tmp_path, "--netlist-ref", str(reference))
    assert run.returncode == 1, run.stderr
    result = output(tmp_path)
    assert result["voltage_mismatches"] == []
    assert result["value_comparison"]["mismatches"] == [
        {"ref": "R1", "value": "47k", "reference_value": "47000"}]


def test_incompatible_hard_rails_produce_a_copper_failure_log(tmp_path):
    netlist = put_xml(tmp_path / "netlist.xml", {"P1": "P_wire", "P2": "P_wire"},
                      {"GNDPWR": ["P1.1"], "+5V": ["P2.1"]})
    islands = put_json(tmp_path / "islands.json", {"islands": [
        island(1, "GNDPWR", "P1.1"), island(2, "+5V", "P2.1")]})
    run = run_comparison((netlist, islands), tmp_path, "--merge", "P1.1,P2.1", "--state", "short")
    assert run.returncode == 1, run.stderr
    result = output(tmp_path, tag="synthetic--short")
    log = tmp_path / result["solver_failure"]["log"]
    assert log.is_file() and log.read_text()


def test_supply_copper_uses_arc_length_and_parallel_resistance(tmp_path):
    net = "/POWER_9V_IN"
    netlist = put_xml(tmp_path / "netlist.xml", {"S1": "switch", "P1": "P_wire", "P2": "P_wire"},
                      {net: ["P1.1", "S1.1"], "/SIGNAL": ["P2.1", "S1.2"]})
    islands = put_json(tmp_path / "islands.json", {"islands": [
        island(1, net, "P1.1", "S1.1"), island(2, "/SIGNAL", "P2.1", "S1.2")]})
    track = {"net": net, "start": [0, 0], "end": [10, 0], "layer": "B.Cu"}
    doc = put_json(tmp_path / "doc.json", {
        "tracks": [
            {**track, "id": "straight", "type": "seg", "width_mm": 2},
            {**track, "id": "arc", "type": "arc", "mid": [5, 5], "width_mm": 1},
        ],
        "zones": [],
        "footprints": [
            {"ref": "P1", "pads": [{"net": net, "num": "1", "xy": [0, 0], "d": 1}]},
            {"ref": "S1", "pads": [{"net": net, "num": "1", "xy": [10, 0], "d": 1}]},
        ],
    })
    run = run_comparison((netlist, islands), tmp_path, "--doc", str(doc))
    assert run.returncode == 0, run.stderr
    route, = output(tmp_path, "copper-r")["nets"][net]["paths"]
    assert route["status"] == "modelled"
    assert route["narrowest_track"]["id"] == "straight"
    expected = 0.000491 / (1 / 5 + 1 / (math.pi * 5))
    assert route["resistance_ohm"] == pytest.approx(expected)
    assert [load["current_a"] for load in route["loads"]] == [0.11, 0.2, 1.0]
    for load in route["loads"]:
        amps = load["current_a"]
        assert load["drop_v"] == pytest.approx(amps * expected)
        assert load["power_w"] == pytest.approx(amps ** 2 * expected)


@pytest.mark.parametrize(("branch_layer", "with_via"), [("B.Cu", False), ("F.Cu", True), ("F.Cu", False)])
def test_copper_t_junction_splits_receiving_track(tmp_path, branch_layer, with_via):
    net = "/POWER_9V_ON"
    netlist = put_xml(tmp_path / "netlist.xml", {"S1": "switch", "P1": "P_wire"},
                      {net: ["P1.1", "S1.1", "S1.2"]})
    islands = put_json(tmp_path / "islands.json", {"islands": [
        island(1, net, "P1.1", "S1.1", "S1.2")]})
    doc = put_json(tmp_path / "doc.json", {
        "tracks": [
            {"id": "trunk", "net": net, "layer": "B.Cu", "width_mm": 1,
             "start": [0, 0], "end": [10, 0]},
            {"id": "branch", "net": net, "layer": branch_layer, "width_mm": 0.25,
             "start": [4, 0.4], "end": [4, 5]},
        ],
        "vias": [{"net": net, "xy": [4, 0.15], "d": 0.6}] if with_via else [],
        "zones": [],
        "footprints": [
            {"ref": "P1", "pads": [{"net": net, "num": "1", "xy": [1, -0.25], "d": 0.8}]},
            {"ref": "S1", "pads": [
                {"net": net, "num": "1", "xy": [4, 5], "d": 0.8},
                {"net": net, "num": "2", "xy": [10, 0], "d": 0.8},
            ]},
        ],
    })
    run = run_comparison((netlist, islands), tmp_path, "--doc", str(doc))
    assert run.returncode == 0, run.stderr
    network = output(tmp_path, "copper-r")["nets"][net]
    branch, straight = network["paths"]
    assert straight["resistance_ohm"] == pytest.approx(0.000491 * 9)
    if branch_layer == "B.Cu" or with_via:
        assert branch["resistance_ohm"] == pytest.approx(0.000491 * (3 + 4.6 / 0.25))
        assert branch["narrowest_track"]["id"] == "branch"
    else:
        assert branch["status"] == "not modelled"
        assert len(network["copper_components"]) == 2
        report = (tmp_path / "report-control-synthetic.md").read_text()
        assert "`branch` start F.Cu (4.000000, 0.400000)" in report


def test_pub12_comparison(tmp_path):
    publication = SYNTH / "work/task-C4/build/pub-12"
    inputs = (publication / "control-orig-netlist.xml",
              SYNTH / "work/task-13b/pair/control-islands-r72-11.json")
    doc = publication / "control-orig.doc.json"
    if not all(path.is_file() for path in (*inputs, doc)):
        pytest.skip("pub-12 XML, islands or geometry not available")
    run = run_comparison(inputs, tmp_path, "--doc", str(doc), tag="pub12")
    assert run.returncode == 0, run.stderr
    result = output(tmp_path, tag="pub12")
    assert result["mismatch_count"] == 0
    assert result["compared_pads"] > 250
    assert len(result["states"]) >= 3
    assert set(result["rail_ribbon_pads"]["+5V"]) == {"P61.1", "P77.1"}
    assert result["rails_v"]["/POWER_9V_IN"] == 9
    assert "/POWER_9V_ON" not in result["rails_v"]
    assert "P6" in result["ribbon_drives_v"]
    copper = output(tmp_path, "copper-r", tag="pub12")
    assert {name for name, network in copper["nets"].items() if network["s1_path"]} == {
        "/POWER_9V_IN", "/POWER_9V_ON"}
    route, = copper["nets"]["/POWER_9V_ON"]["paths"]
    assert (route["from"], route["to"]) == ("P6.1", "S1.6")
    assert 0.04 < route["resistance_ohm"] < 0.07
    assert route["narrowest_track"]["width_mm"] == 0.3
    fault = run_comparison(inputs, tmp_path, "--merge", "P6.1,P5.1", "--state", "short", tag="pub12")
    assert fault.returncode == 1, fault.stderr
    result = output(tmp_path, tag="pub12--short")
    assert any(row["pad"] == "S1.6" for row in result["voltage_mismatches"])
