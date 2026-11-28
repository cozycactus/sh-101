"""Task C4-g: the panel plan R44 merged into data/control/curation.json (c4b-* records on the frozen chain) and the
two-footprint DRC exclusion CMH1 / S1 (R12; sc.origboard.pair_exclusions / pair_applied)."""
import json
import pathlib
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
from sc import origboard as O, repair as R  # noqa: E402

NIL = "00000000-0000-0000-0000-000000000000"
CUR = json.loads((SYN / "data" / "control" / "curation.json").read_text())
CFG = json.loads((SYN / "data" / "control" / "build.json").read_text())
PANEL = {p["ref"] for p in json.loads((SYN / "data" / "control" / "placement.json").read_text())["parts"]
         if p["kind"] == "panel"}


def _board():
    fp = ('\t(footprint "lib:{n}"\n\t\t(layer "F.Cu")\n\t\t(uuid "{u}")\n\t\t(at {x} {y})\n'
          '\t\t(property "Reference" "{n}"\n\t\t\t(at 0 -2 0)\n\t\t)\n\t)\n')
    return "(kicad_pcb\n" + fp.format(n="CMH1", u="u-cmh1", x=62.46863, y=287.4213) + \
        fp.format(n="S1", u="u-s1", x=62.639, y=274.802) + ")\n"


def test_pair_exclusion_key_and_ref_path_untouched(tmp_path):
    b = tmp_path / "b.kicad_pcb"
    b.write_text(_board())
    rec = {"id": "X", "type": "courtyards_overlap", "a": "fp:CMH1", "b": "fp:S1", "at_nm": [62095882, 283993983], "why": "w"}
    cfg = {"drc_exclusions": [{"ref": "S1", "type": "lib_footprint_mismatch", "why": "v"}, rec]}
    # the ref-keyed path skips the pair record (no KeyError on "ref") and is otherwise as before
    assert O.exclusions_for(b, cfg) == [[f"lib_footprint_mismatch|62639000|274802000|u-s1|{NIL}", "S1: v"]]
    ex, rows = O.pair_exclusions(b.read_text(), cfg)
    assert ex == [["courtyards_overlap|62095882|283993983|u-cmh1|u-s1", "X: w"]]
    assert rows[0]["uuids"] == ["u-cmh1", "u-s1"]
    ex, rows = O.pair_exclusions(b.read_text(), {"drc_exclusions": [dict(rec, b="fp:S9")]})
    assert ex == [] and rows[0]["missing"] == ["S9"]


def test_pair_applied_needs_the_excluded_pair_in_order():
    rows = [{"type": "courtyards_overlap", "uuids": ["a", "b"]}, {"type": "courtyards_overlap", "uuids": ["c", "d"]},
            {"type": "courtyards_overlap", "missing": ["S9"]}]
    doc = {"violations": [{"type": "courtyards_overlap", "excluded": True, "items": [{"uuid": "a"}, {"uuid": "b"}]},
                          {"type": "courtyards_overlap", "items": [{"uuid": "c"}, {"uuid": "d"}]}]}
    assert [r["applied"] for r in O.pair_applied(doc, rows)] == [True, False, False]


def test_control_has_only_the_cmh1_s1_pair_exclusion():
    """C4-g: CMH1 / S1 (R12); Task C4-n adds only the R51 slider pairs (X-R51-*, tests/test_c4n.py); Task C4-t only the
    hole_clearance pairs X-C4T-* (tests/test_c4t.py)."""
    ex = [e for e in CFG["drc_exclusions"] if not str(e.get("id", "")).startswith(("X-R51-", "X-C4T-", "X-R54-", "X-C4X-"))]   # C4-w: X-R54-C64-RV20 (tests/test_c4w.py); C4-x: X-C4X-5V-EDGE7 (tests/test_c4x.py)
    assert len(ex) == 1
    e = ex[0]
    assert (e["type"], e["a"], e["b"]) == ("courtyards_overlap", "fp:CMH1", "fp:S1") and "R12" in e["why"]
    assert all(isinstance(v, int) for v in e["at_nm"])


def test_plan_records_merged_with_r44():
    reps = [r for r in CUR["repairs"] if r["id"].startswith("c4b-")]
    wires = [r for r in CUR["nets"] if r["id"].startswith("c4b-")]
    assert len(reps) > 400 and wires
    for r in reps + wires:
        assert r["user_ok"] == "R44" and r["why"].startswith("R44"), r["id"]
    for r in reps:
        ok, why = R.check_limits(r)
        assert ok, (r["id"], why)
        assert r["window"].startswith("panel-") and r["window"][6:] in PANEL, r["id"]
        if r["kind"] == "cut":                       # plan cuts are by comp, never by named elements
            assert r["comps"] and not r.get("elements"), r["id"]
    assert all(r.get("ref") in PANEL for r in CUR.get("net_assign", []))
    det = CFG["j_wire_detours"]
    assert all(k in {w["id"] for w in wires} for k in det if k.startswith("c4b-"))
    # repairs apply in file order: the plan comes after the S1 / C4-c2 records it was planned on
    ids = [r["id"] for r in CUR["repairs"]]
    first_plan = next(i for i, x in enumerate(ids) if x.startswith("c4b-"))
    assert not any(x.startswith(("c4e-", "c4c2-")) for x in ids[first_plan:])


def test_plan_table_pieces_are_the_frozen_chain():
    """the layer-1 table plan.py reads carries the 9a pieces of the frozen chain (work/control-c4c), not work/control-c4"""
    t = SYN / "work" / "task-C4" / "panel" / "holes-to-pins-c4c.json"
    if not t.exists():
        pytest.skip("needs work/task-C4/panel/holes-to-pins-c4c.json (work/task-C4/g/table_c4c.py)")
    T = json.loads(t.read_text())
    N = json.loads((SYN / "work" / "control-c4c" / "nets" / "nets-control-c4c.json").read_text())
    rows = [r for r in T["rows"] if r["hole"] in N["pads"]]
    assert len(rows) == 144 and all(r["piece"] == N["pads"][r["hole"]]["piece"] for r in rows)
    assert CUR["frozen_chain"]["chain"] == "work/control-c4c"


def test_control_build_applies_the_pair_exclusion():
    res = SYN / "work" / "task-C4" / "build" / "control" / "result.json"
    if not res.exists():
        pytest.skip("needs the control build work/task-C4/build/control")
    d = json.loads(res.read_text())["drc"]
    rows = d.get("pair_exclusions") or []
    # Task C4-w: work/task-C4/build/control rebuilt after the schematic change (it was a pre-C4-n build): the R51 slider pairs
    # (C4-n) and the X-C4T hole_clearance pairs (C4-t) are there too, as in test_c4g exclusions above -- all applied
    own = [r for r in rows if not str(r["id"]).startswith(("X-R51-", "X-C4T-", "X-R54-"))]   # C4-w: + X-R54
    assert [r["id"] for r in own] == ["X-R12-CMH1-S1"] and all(r["applied"] for r in rows)
    assert d["excluded"] >= 1 and not d.get("S1", {}).get("error")
