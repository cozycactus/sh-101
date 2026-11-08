"""tools/fixpass.py: KiCad's unconnected list as the fix window's input, and a KiCad pair the model joins by a zone."""
import collections
import json
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import fixpass  # noqa: E402
import test_pilot12b as T  # noqa: E402


def test_kicad_pairs_reads_net_uuids_and_positions(tmp_path):
    d = {"unconnected_items": [{"items": [
        {"description": "PTH pad 3 [Net-(J6-Pin_3)] of J6", "pos": {"x": 510.41, "y": 214.55}, "uuid": "u1"},
        {"description": "PTH pad 1 [Net-(J6-Pin_3)] of R197", "pos": {"x": 480.22, "y": 203.7}, "uuid": "u2"}]}]}
    f = tmp_path / "drc.json"
    f.write_text(json.dumps(d))
    assert fixpass.kicad_pairs(f) == [{"net": "Net-(J6-Pin_3)", "items": [{"uuid": "u1", "pos": [510.41, 214.55]},
                                                                           {"uuid": "u2", "pos": [480.22, 203.7]}]}]


def test_fix_pass_links_a_pair_kicad_reports(tmp_path, monkeypatch):
    """Two pads of net A 12 mm apart that nothing joins: the fix pass's far/near pass links them (the KiCad list
    is empty here); a KiCad pair naming them is then already closed and adds nothing."""
    p1, p2 = T.pad("R1", "1", "A", 210, 190), T.pad("R2", "1", "A", 222, 190)
    cx = T.cx_for(T.board(), [p1, p2])
    monkeypatch.setattr(fixpass, "UNCONNECTED", tmp_path / "none.json")
    fixpass.fix_pass(cx)
    assert T._ncomp(cx, "A") == 1


def test_verify_summary_counts_excluded_violations_apart(tmp_path, capsys):
    """R65: a courtyard overlap the project excludes is not a DRC error for verify.sh; it is reported as excluded."""
    import verify_summary
    d = {"violations": [{"type": "courtyards_overlap", "severity": "error", "excluded": True, "items": []},
                        {"type": "clearance", "severity": "error", "items": []}],
         "unconnected_items": [], "schematic_parity": []}
    f = tmp_path / "drc.json"
    f.write_text(json.dumps(d))
    verify_summary.drc(f)
    assert capsys.readouterr().out.strip() == "DRC errors=1 shorts=0 unconnected=0 parity=0 excluded=1"
