"""tools/check_replaced_nets.py: the replaced-part net gate (Task 9c, R49/R50).

For every original terminal hole of RV9-RV25, S2, S3, SW4, SW5, S6, S7 the copper net at the hole
(work/copper.json) is compared with the schematic net of the pin that hole belongs to (work/board.json).
Small synthetic data only; the real run is the CLI (work/replaced_nets.json)."""
import ast
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import check_replaced_nets as cr  # noqa: E402


# ---------------------------------------------------------------- hole -> pin maps

def test_slider_holes_follow_the_task5d_function_map():
    # hole 0 lower-left = wiper (pin 2), hole 1 lower-right = pin 1, hole 2 top = pin 3
    for ref in [f"RV{i}" for i in range(10, 26)]:
        assert cr.hole_pins(ref, 3) == {0: "2", 1: "1", 2: "3"}


def test_rv9_has_no_pin_map():
    # three low-confidence slots, probably support tabs (Task 5 report): only the part-level check
    assert cr.hole_pins("RV9", 3) == {0: None, 1: None, 2: None}


def test_switch_holes_follow_the_task5_func_map_and_unmapped_holes_are_none():
    sw4 = cr.hole_pins("SW4", 8)
    assert sw4 == {0: "1", 1: "1", 2: None, 3: None, 4: None, 5: None, 6: "4", 7: "4"}
    s2 = cr.hole_pins("S2", 15)                       # R53: positions counter-clockwise, pole A 11..8, pole C 7..4
    assert s2[13] == "1" and s2[14] == "10" and s2[11] == "2" and s2[8] == "5" and s2[7] == "6" and s2[4] == "9"
    assert [k for k, v in s2.items() if v is None] == [0, 1, 2, 3, 12]
    assert cr.hole_pins("S3", 15) == s2
    assert cr.hole_pins("S6", 6) == {0: "3", 1: "3", 2: "2", 3: "2", 4: "1", 5: "1"}
    assert cr.hole_pins("S7", 8) == {0: "2", 1: None, 2: None, 3: "4", 4: "6", 5: None, 6: None, 7: "8"}


def test_s2_s3_map_fits_the_grayhill_footprint():
    """Task 5g: S2/S3 are Grayhill 56DP30-01-2-AJN.  Its pinmap footprint puts position k (1-4, clockwise from the
    top, 1 = fully CCW) of pole 1 / pole 2 on terminals k / 6+k; the gate must send the original position-k holes
    (pole A: hole 7+k, pole C: hole 3+k) to the pins on those pads, and the commons 13 / 14 to C1 / C2."""
    import make_footprints as mf
    for ref in ("S2", "S3"):
        hp = cr.hole_pins(ref, 15)
        for k in range(1, 5):
            assert hp[7 + k] == mf.GH56_MAP[k] and hp[3 + k] == mf.GH56_MAP[6 + k], (ref, k)
        assert hp[13] == mf.GH56_MAP["C1"] and hp[14] == mf.GH56_MAP["C2"], ref
        assert not {p for p in hp.values() if p} - set(mf.GH56_MAP.values()), ref   # every mapped pin has a pad


def _literal(path, target):
    """Literal value of the module-level assignment of a tools/ file that has `target` among its targets
    (a name, or 'FUNC["S2"]'; chained targets such as FUNC["S2"] = FUNC["S3"] = {...} count)."""
    want = ast.unparse(ast.parse(target).body[0].value)          # FUNC["S2"] -> FUNC['S2']
    tree = ast.parse((ROOT / "tools" / path).read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and want in {ast.unparse(t) for t in node.targets}:
            return ast.literal_eval(node.value)
    raise KeyError(target)


def test_maps_agree_with_the_placement_tools():
    # the gate keeps its own copies (the placement tools import pcbnew); they must not drift
    orig = _literal("apply_sliders30.py", "ORIG_HOLE")                      # pin -> hole
    assert {h: p for p, h in orig.items()} == cr.POT_HOLE_PIN
    for ref in ("SW4", "SW5", "S6", "S7"):
        func = _literal("apply_footprints.py", f'FUNC["{ref}"]')
        assert {p: set(h) for p, h in cr.SWITCH_FUNC[ref].items()} == {p: set(h) for p, h in func.items()}, ref
    s23 = _literal("apply_footprints.py", "ORIG_HOLE_S23")          # R53: S2/S3 corrected from the copper
    for ref in ("S2", "S3"):
        assert {p: set(h) for p, h in cr.SWITCH_FUNC[ref].items()} == {p: set(h) for p, h in s23.items()}, ref
    task5 = _literal("apply_footprints.py", 'FUNC["S2"]')             # the Task 5 record is the mirror image
    assert {p: h for p, h in task5.items() if h == s23[p]} == {"1": {13}, "10": {14}, "4": {9}, "8": {5}}


# ---------------------------------------------------------------- copper at a hole

COPPER = {
    "tracks": [
        {"pts": [[0.0, 0.0], [5.0, 0.0]], "width": 0.6, "net": "A", "union": 1, "kind": "assigned"},
        {"pts": [[0.0, 1.5], [5.0, 1.5]], "width": 0.6, "net": None, "union": 2, "kind": "floating"},
    ],
    "zones": [{"polygon": [[10, -1], [12, -1], [12, 1], [10, 1]], "holes": [[[10.8, -0.2], [11.2, -0.2],
                                                                             [11.2, 0.2], [10.8, 0.2]]],
               "net": "GND", "union": 3, "kind": "assigned"}],
    "jumpers": [{"a": [20.0, 0.0], "b": [30.0, 0.0], "width": 1.0, "net": "B", "union": 4, "kind": "assigned"}],
}


def test_copper_hits_within_the_radius_nearest_first():
    ix = cr.CopperIndex(COPPER)
    hits = ix.hits((2.0, 0.4), 0.8)                  # 0.1 from track 1's edge, 0.8 from track 2's edge
    assert [(h["union"], h["net"]) for h in hits] == [(1, "A"), (2, None)]
    assert abs(hits[0]["d"] - 0.1) < 1e-6 and abs(hits[1]["d"] - 0.8) < 1e-6
    assert ix.hits((2.0, 0.0), 0.8)[0]["d"] == 0.0
    assert ix.hits((2.0, -1.2), 0.8) == []           # 0.9 from the copper edge
    z = ix.hits((11.0, 0.0), 0.8)                    # a drill hole in a zone: the zone is 0.2 mm away
    assert [(h["union"], h["net"]) for h in z] == [(3, "GND")]
    assert [h["union"] for h in ix.hits((30.3, 0.0), 0.8)] == [4]          # a jumper end


# ---------------------------------------------------------------- classification

def H(*nets):
    return [{"net": n, "union": k, "kind": "assigned" if n else "floating", "d": 0.1 * k} for k, n in enumerate(nets)]


def test_classify_pin_level():
    assert cr.classify(H("A"), "A", {"A", "B"})["status"] == "match"
    assert cr.classify(H(None, "A"), "A", {"A"})["status"] == "match"      # a floating neighbour is no evidence
    r = cr.classify(H("B"), "A", {"A", "B"})
    assert r["status"] == "mismatch" and r["copper_nets"] == ["B"]          # a pin-level check: B is another pin
    assert cr.classify(H("A", "B"), "A", {"A", "B"})["status"] == "mismatch"   # two nets at one hole


def test_classify_floating_and_no_copper():
    r = cr.classify([], "A", {"A"})
    assert r["status"] == "floating" and r["no_copper"] is True
    r = cr.classify(H(None, None), "A", {"A"})
    assert r["status"] == "floating" and r["no_copper"] is False


def test_classify_part_level_when_the_pin_is_unknown():
    assert cr.classify(H("B"), None, {"A", "B"}) == {"status": "match", "level": "part", "copper_nets": ["B"],
                                                     "no_copper": False, "reasons": []}
    assert cr.classify(H("C"), None, {"A", "B"})["status"] == "mismatch"


def test_classify_unconnected_pin_with_copper_is_a_mismatch():
    assert cr.classify(H("A"), "unconnected-(S3-NC_1-Pad2)", {"A"})["status"] == "mismatch"


# ---------------------------------------------------------------- whole check + CLI

PADS = [{"ref": "RV12", "num": "1", "net": "+5V"}, {"ref": "RV12", "num": "2", "net": "Net-(J2-Pin_3)"},
        {"ref": "RV12", "num": "3", "net": "Net-(RV12-Pad3)"}, {"ref": "RV12", "num": "", "net": ""},
        {"ref": "RV15", "num": "1", "net": "+5V"}, {"ref": "RV15", "num": "2", "net": "Net-(J4-Pin_4)"},
        {"ref": "RV15", "num": "3", "net": "Net-(RV15-Pad3)"}]
PARTS = {"RV12": [[0.0, 0.0], [10.0, 0.0], [10.0, -30.0]], "RV15": [[50.0, 0.0], [60.0, 0.0], [60.0, -30.0]]}


def _copper(rv12_wiper, rv15_pin1):
    t = []
    for k, (x, y, n) in enumerate(((0.0, 0.0, rv12_wiper), (10.0, 0.0, "+5V"), (60.0, 0.0, rv15_pin1))):
        t.append({"pts": [[x, y], [x, y + 3]], "width": 0.6, "net": n, "union": k, "kind": "assigned"})
    return {"tracks": t, "zones": [], "jumpers": []}


def test_check_counts_and_allowed_causes():
    allowed = {"RV15.1": {"cause": "drawing ≠ sheet (R51)", "copper": ["GNDPWR"], "evidence": "x"}}
    rows, summary = cr.check(PARTS, cr.CopperIndex(_copper("Net-(J2-Pin_3)", "GNDPWR")), PADS, allowed,
                             refs=["RV12", "RV15"])
    st = {(r["ref"], r["hole"]): r for r in rows}
    assert st[("RV12", 0)]["status"] == "match" and st[("RV12", 0)]["pin"] == "2"
    assert st[("RV12", 2)]["status"] == "floating"
    assert st[("RV15", 1)]["status"] == "mismatch" and st[("RV15", 1)]["cause"] == "drawing ≠ sheet (R51)"
    assert summary["match"] == 2 and summary["floating"] == 3 and summary["mismatch"] == 1
    assert summary["mismatch_unexplained"] == 0 and summary["allowed_unused"] == []

    rows, summary = cr.check(PARTS, cr.CopperIndex(_copper("Net-(J4-Pin_1)", "+5V")), PADS, allowed,
                             refs=["RV12", "RV15"])
    bad = [r for r in rows if r["status"] == "mismatch"]
    assert [(r["ref"], r["pin"], r["cause"]) for r in bad] == [("RV12", "2", None)]
    assert summary["mismatch_unexplained"] == 1
    assert summary["allowed_unused"] == ["RV15.1"]          # a stale allowance is reported, not failed


def test_check_converts_drawing_mm_to_board_mm():
    shift = lambda xy: (xy[0] + 5.0, xy[1])          # noqa: E731
    cu = {"tracks": [{"pts": [[5.0, 0.0], [5.0, 3.0]], "width": 0.6, "net": "Net-(J2-Pin_3)", "union": 1,
                      "kind": "assigned"}], "zones": [], "jumpers": []}
    rows, _ = cr.check({"RV12": PARTS["RV12"]}, cr.CopperIndex(cu), PADS, {}, refs=["RV12"], to_board=shift)
    r = rows[0]
    assert r["xy_drawing"] == [0.0, 0.0] and r["xy_board"] == [5.0, 0.0] and r["status"] == "match"


def test_cli_writes_json_and_exit_code(tmp_path):
    cur = {"parts": PARTS}
    board = {"pads": PADS}
    paths = {}
    for name, obj in (("cur", cur), ("board", board), ("good", _copper("Net-(J2-Pin_3)", "GNDPWR")),
                      ("bad", _copper("Net-(J4-Pin_1)", "GNDPWR"))):
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(obj))
    out = tmp_path / "out.json"
    args = ["--curated", str(paths["cur"]), "--board", str(paths["board"]), "--no-warp", "--refs", "RV12,RV15",
            "--out", str(out)]
    assert cr.main(args + ["--copper", str(paths["good"])]) == 0
    d = json.loads(out.read_text())
    assert d["summary"]["mismatch"] == 1 and d["summary"]["mismatch_unexplained"] == 0
    assert {t["key"] for t in d["terminals"] if t["status"] == "mismatch"} == {"RV15.1"}
    assert cr.main(args + ["--copper", str(paths["bad"])]) == 1
    assert cr.main(args + ["--copper", str(tmp_path / "missing.json")]) == 2


def test_default_allowed_list_is_r51_only():
    assert set(cr.ALLOWED) == {"RV15.1", "RV18.1"}
    assert all(v["cause"].startswith("drawing ≠ sheet") for v in cr.ALLOWED.values())
    assert cr.ALLOWED["RV15.1"]["copper"] == ["GNDPWR"] and cr.ALLOWED["RV18.1"]["copper"] == ["+5V"]


# ---------------------------------------------------------------- fix round 1 (R52): conflict copper, unions, pins

def test_classify_conflict_copper_is_a_mismatch_not_floating():
    for kind in ("multi_net", "contact_unconnected"):
        r = cr.classify([{"net": None, "union": 7, "kind": kind, "d": 0.1}], "A", {"A"})
        assert r["status"] == "mismatch" and r["reasons"] == [f"{kind} copper (union 7)"]
    r = cr.classify([{"net": None, "union": 7, "kind": "floating", "d": 0.1}], "A", {"A"})
    assert r["status"] == "floating" and r["reasons"] == []


def _float_union(*xys):
    """One floating union (id 9) with a short track at each point."""
    return {"tracks": [{"pts": [[x, y], [x, y + 1.0]], "width": 0.6, "net": None, "union": 9, "kind": "floating"}
                       for x, y in xys], "zones": [], "jumpers": []}


def test_floating_union_tying_pins_of_different_nets_is_a_mismatch():
    # RV12 hole 0 (wiper, J2-Pin_3) and hole 1 (pin 1, +5V) on one floating union: each hole alone is "floating"
    rows, summary = cr.check({"RV12": PARTS["RV12"]}, cr.CopperIndex(_float_union((0.0, 0.0), (10.0, 0.0))), PADS,
                             {}, refs=["RV12"])
    st = {r["key"]: r for r in rows}
    for key in ("RV12.2", "RV12.1"):
        assert st[key]["status"] == "mismatch" and st[key]["cause"] is None
        assert any(x.startswith("floating union 9 ties") for x in st[key]["reasons"])
    assert st["RV12.3"]["status"] == "floating" and summary["mismatch_unexplained"] == 2
    assert summary["mismatch_by_reason"] == {"union": 2}


def test_floating_union_tying_equal_nets_or_an_unmapped_hole_stays_floating():
    pads = PADS + [{"ref": "RV13", "num": "1", "net": "+5V"}, {"ref": "RV13", "num": "2", "net": "W13"},
                   {"ref": "RV13", "num": "3", "net": "T13"}]
    parts = {"RV12": PARTS["RV12"], "RV13": [[30.0, 0.0], [40.0, 0.0], [40.0, -30.0]]}
    # RV12.1 and RV13.1 are both +5V: no conflict
    rows, summary = cr.check(parts, cr.CopperIndex(_float_union((10.0, 0.0), (40.0, 0.0))), pads, {},
                             refs=["RV12", "RV13"])
    assert summary["mismatch"] == 0 and summary["floating"] == 6


def test_an_allowance_holds_only_for_its_pinned_copper_net():
    allowed = {"RV15.1": {"cause": "drawing ≠ sheet (R51)", "copper": ["GNDPWR"], "evidence": "x"}}
    rows, summary = cr.check(PARTS, cr.CopperIndex(_copper("Net-(J2-Pin_3)", "+14V")), PADS, allowed,
                             refs=["RV12", "RV15"])
    bad = {r["key"]: r for r in rows if r["status"] == "mismatch"}
    assert set(bad) == {"RV15.1"} and bad["RV15.1"]["cause"] is None
    assert summary["mismatch_unexplained"] == 1 and summary["allowed_unused"] == ["RV15.1"]


@pytest.mark.parametrize("ref,n", [("RV10", 3), ("S2", 15), ("SW5", 8), ("S6", 6), ("S7", 8), ("RV9", 3)])
def test_every_hole_of_a_part_gets_an_entry(ref, n):
    assert sorted(cr.hole_pins(ref, n)) == list(range(n))


WORK = ROOT / "work"


@pytest.mark.skipif(not ((WORK / "copper.json").exists() and (WORK / "board.json").exists()
                         and (WORK / "registration.json").exists()), reason="needs work/copper.json, board.json")
def test_real_gate_passes_with_only_the_allowed_list(tmp_path):
    out = tmp_path / "replaced_nets.json"
    assert cr.main(["--out", str(out)]) == 0
    d = json.loads(out.read_text())
    assert {t["key"] for t in d["terminals"] if t["status"] == "mismatch"} == {"RV15.1", "RV18.1"}
    st = {t["key"]: t for t in d["terminals"] if t["level"] == "pin"}
    assert st["RV12.2"]["copper_nets"] == ["Net-(J2-Pin_3)"]       # Task 9c: the two pipeline errors fixed
    assert st["RV13.2"]["copper_nets"] == ["Net-(J4-Pin_6)"]
    assert st["RV14.2"]["copper_nets"] == ["Net-(J4-Pin_5)"]
