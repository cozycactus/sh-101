"""Task C4-e: S1 copper of control orig by placement.json restored.S1.copper_plan (data/control/curation.json "repairs",
"nets" hand J wire, data/control/build.json j_wire_detours) and the Roland courtyard rule of the control .kicad_dru."""
import json
import pathlib
import re
import sys

import pytest
from shapely.geometry import Point, box

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN)); sys.path.insert(0, str(SYN / "tools"))
from sc import origboard as O, repair as R, winboard as W  # noqa: E402

S1_WIN = box(56.5, 262.0, 76.0, 284.0)          # S1 body 57.2-68.0 x 265.3-284.4 and the bends east of it
CUR = json.loads((SYN / "data" / "control" / "curation.json").read_text())
REPS = [r for r in CUR.get("repairs", []) if r["id"].startswith("c4e-")]


@pytest.fixture(scope="module")
def items():
    p = O.profile("control")
    return W.load_items(paths=p["copper"], curation=p["curation"])[0]


def test_records_pass_the_limits_and_user_ok_only_on_s1():
    assert REPS
    for r in REPS:
        ok, why = R.check_limits(r)
        assert ok, (r["id"], why)
        if r["id"].startswith("c4e-s1-"):
            assert r.get("user_ok") is True and "R18 / R19" in r["why"], r["id"]
        else:                                    # the P5 ribbon bridge is a plain R23 bridge
            assert r["kind"] == "bridge" and not r.get("user_ok"), r["id"]
    # qC4-s1-01 answered A by the controller (24.11): the RV9 strip is dropped, covered by copper_plan step 6 + R44
    assert any(r["id"] == "c4e-s1-strip-rv9" and r["kind"] == "drop" for r in REPS)


def test_everything_named_lies_in_the_s1_window(items):
    el = {e["id"]: R.element_poly(e) for e in items["elements"]}
    zs = {z["id"]: R.zone_poly(z) for z in items["zones"] + items["tapers"]}
    pads = {p["id"]: Point(*p["xy"]) for p in items["pads"]}
    for r in REPS:
        if r["kind"] == "drop":
            for k in r["elements"]:
                g = el.get(k) or zs.get(k)
                assert g is not None, (r["id"], k)          # 9c renumbering would break the record: fail loudly
                assert S1_WIN.contains(g), (r["id"], k)
        elif r["kind"] == "pad_fix":
            assert r.get("drop") and S1_WIN.contains(pads[r["pad"]]), r["id"]
        elif r["id"].startswith("c4e-s1-"):
            assert S1_WIN.contains(Point(r["a"])) and S1_WIN.contains(Point(r["b"])), r["id"]


def test_apply_drops_all_named_and_the_p6_wire_joins(items):
    new, rows = R.apply(items, R.for_window(CUR))
    row = {r["id"]: r for r in rows}
    drop = [r for r in REPS if r["kind"] == "drop"]
    assert all(row[r["id"]]["changed"] == len(r["elements"]) for r in drop)
    assert not {p["id"] for p in new["pads"]} & {r["pad"] for r in REPS if r["kind"] == "pad_fix"}
    # Task C4-r72 (R72): the P6 F.Cu wire c4e-s1-p6-jwire, its bend and the bridge c4e-s1-9v_on-0 gave way to the B.Cu track
    # r67m-s1-p6-n-0..9 (0.3 mm, into_mm 0 at the joints) -- the track is laid, the wire is gone
    assert not [x for x in new["jumpers"] if x["id"] == "c4e-s1-p6-jwire"]
    assert "c4e-s1-p6-jwire" not in O.cfg_load(O.profile("control")["build"])["j_wire_detours"]
    trk = [e for e in new["elements"] if str(e.get("repair", "")).startswith("r67m-s1-p6-n-")]
    assert len(trk) == 10 and all(e["width_mm"] == 0.3 for e in trk)


def test_control_courtyard_rule_lists_roland_parts_only():
    import make_control_orig_sch as mc
    refs = mc.roland_refs()
    pl = json.loads((SYN / "data" / "control" / "placement.json").read_text())
    panel = {p["ref"] for p in pl["parts"] if p.get("kind") == "panel"}
    assert not set(refs) & (panel | {"S1", "C64"})
    assert {"R13", "R14", "R186", "R187", "Q38", "Q39", "R198", "Q40", "R171", "CMH1", "P1", "P92"} <= set(refs)
    dru = (mc.OUT / f"{mc.NAME}.kicad_dru").read_text()
    rule = dru[dru.index('(rule "RB Roland courtyards'):]
    assert set(re.findall(r"A\.Reference == '([^']+)'", rule)) == set(refs) == \
        set(re.findall(r"B\.Reference == '([^']+)'", rule))
    assert "(severity ignore)" in rule and "RBgap" not in dru
