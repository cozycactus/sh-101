"""Task C4-a: the additive generalisations for the control orig run (one test per change)."""
import json
import pathlib

import pytest

from sc import board, nets

SYNTH = pathlib.Path(__file__).resolve().parents[1]


def test_pin_key_control_wire_pads():
    # control wire pads (data/control/wire_pads.json "control-wpad-N") are the connectors PN of control orig
    assert nets.pin_key("control-wpad-12") == "P12.1"
    assert nets.pin_key("control-wpad-83") == "P83.1"
    # synth keys as before
    assert nets.pin_key("wpad-7") == "P7.1"
    assert nets.pin_key("RV1.2#1") == "RV1.2"
    assert nets.pin_key("R12.2") == "R12.2"


def test_board_copper_cli_paths(monkeypatch, tmp_path):
    seen = []

    def fake(box=None, name="synth", graph_json=None, graph_npz=None, tracks_json=None, footprints=None, **kw):
        seen.append(dict(box=box, name=name, graph_json=graph_json, graph_npz=graph_npz, tracks_json=tracks_json,
                         footprints=footprints))
        return {"numbers": {"pads": 0}}
    monkeypatch.setattr(board, "region_copper", fake)
    monkeypatch.setattr(board, "WORK", tmp_path)
    # no new flags: the synth call and file as before
    board.main(["copper"])
    assert seen[-1] == dict(box=None, name="synth", graph_json=None, graph_npz=None, tracks_json=None, footprints=None)
    assert (tmp_path / "copper.json").exists()
    board.main(["copper", "--box", "1", "2", "3", "4"])
    assert seen[-1]["name"] == "box"
    # another region: paths passed through; without --out the synth copper.json is not overwritten
    (tmp_path / "copper.json").unlink()
    board.main(["copper", "--name", "control", "--graph-json", "g.json", "--graph-npz", "g.npz", "--tracks-json",
                "t.json", "--footprints", "f.json"])
    assert seen[-1] == dict(box=None, name="control", graph_json="g.json", graph_npz="g.npz", tracks_json="t.json",
                            footprints="f.json")
    assert (tmp_path / "copper-control.json").exists() and not (tmp_path / "copper.json").exists()
    out = tmp_path / "x" / "c.json"
    out.parent.mkdir()
    board.main(["copper", "--name", "control", "--out", str(out)])
    assert json.loads(out.read_text()) == {"numbers": {"pads": 0}}


def test_control_c4_nets_know_the_wire_pads():
    """After work/task-C4/rebuild.sh: no control wire pad is a pin unknown to the control orig netlist."""
    p = SYNTH / "work" / "control-c4" / "nets" / "conflicts-control.json"
    if not p.exists():
        pytest.skip("work/task-C4/rebuild.sh not run")
    d = json.loads(p.read_text())
    assert d["netlist"]["lock"] == "control_orig"
    assert not [k for k in d["missing_pins"] if "wpad" in k]
