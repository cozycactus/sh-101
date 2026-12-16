"""Task C4-w part 1 (decision R54-Q1, user 25 Nov 2026): the control orig schematic follows the Roland drawing at R196 / R197
/ S6.3 (J6-Pin_3 = {P85, R190.1, RV19.3, R197.2}, Net-(R196-Pad2) = {R196.2, R197.1, S6.3}); C64 footprint P2.50 (Q2-A, one
lock change).  The schematic itself: tests/test_control_orig_schematic.py (R54 tests).  Here: the lock, the net names in the
control data and in the plan's input, compare_orig, the plan records outside window c-01, the build w-1."""
import hashlib
import math
import json
import pathlib
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
REPO = SYN.parents[2]
sys.path.insert(0, str(SYN / "tools"))
sys.path.insert(0, str(REPO / "mechanical" / "service-manual-check" / "cmp"))
import make_control_orig_sch as mc  # noqa: E402
import compare_orig as co  # noqa: E402

LOCK = json.loads((SYN / "data" / "netlists.lock").read_text())
SCH = REPO / "sh101-control-orig" / "sh101-control-orig.kicad_sch"
NETLIST_SHA = "64ca3b1f3d19ba2539a6c11f9031740c915464a444fd68177fb7f1a057b8fd8b"
OLD, NEW = "Net-(R197-Pad2)", "Net-(R196-Pad2)"
C01 = ("RV19", "RV20", "RV22", "S6")                  # panel parts of window c-01 (the plan has records only for panel parts)
W = SYN / "work" / "task-C4" / "w"
BUILD = SYN / "work" / "task-C4" / "build" / "w-1"
BUILD2 = SYN / "work" / "task-C4" / "build" / "w-2"
P2_WIN = ("RV13", "RV21")                       # part 2: plan / c4k windows changed as consequences (report § 2.4)


def test_lock_block_control_orig():
    c = LOCK["control_orig"]
    assert c["schematic_sha256"] == hashlib.sha256(SCH.read_bytes()).hexdigest()
    assert c["netlist_sha256"] == NETLIST_SHA and (c["nets"], c["parts"]) == (97, 143)
    assert "Task C4-w" in c["added"] and "R54-Q1" in c["added"] and "P2.50mm" in c["added"]
    assert LOCK["orig"]["netlist_sha256"] == "ea952f1edd145eed660af84eb3129724475688cc58bce4ea37de575f8ebaefe9"   # synth: R204 / R211 for raw + 20.3 V, 16 Dec 2026


def test_generator_r54_records():
    assert len(mc.R54_Q1_WIRES) == 6 and mc.R54_Q1_JUNCTION == (681.99, 275.59)
    assert mc.R54_Q2_FP == ("C64", "Capacitor_THT:CP_Radial_D5.0mm_P2.00mm", "Capacitor_THT:CP_Radial_D5.0mm_P2.50mm")
    for old, new in mc.R54_Q1_WIRES.values():                 # each wire keeps one end, or moves along its own line
        assert len({old[0][0], old[1][0], new[0][0], new[1][0]}) == 1 or len({old[0][1], old[1][1]}) == 1


def test_compare_orig_decision_r54():
    assert co.R54_Q1["id"] == "R54-Q1" and [m["pin"] for m in co.R54_Q1["move"]] == ["R196", "R196"]
    d = json.loads((REPO / "mechanical/service-manual-check/cmp/diff-orig.json").read_text())
    assert [x["id"] for x in d["decisions"]] == ["R18", "R45", "R54-Q1"]
    assert len(d["split"]) == 2 and d["merged"] == [] and d["unmatched_scan"] == [] and d["kicad_pins_not_in_scan"] == []
    n = json.loads((REPO / "mechanical/service-manual-check/cmp/control-orig.json").read_text())
    assert sorted(n["nets"]["Net-(J6-Pin_3)"]) == ["P85.1", "R190.1", "R197.2", "RV19.3"]
    assert sorted(n["nets"][NEW]) == ["R196.2", "R197.1", "S6.3"] and OLD not in n["nets"]
    # the R54-Q1 move on a region text: R196 leaves ENV (region_C: into the S6.ENV net; region_B: out)
    scan = REPO / "mechanical/service-manual-check/scan"
    moves = co.R54_Q1["move"]
    c = json.loads(co.merged_transcript(scan / "region_C.json", {}, moves))
    b = json.loads(co.merged_transcript(scan / "region_B.json", {}, moves))
    assert not [x for x in c["nets"] + b["nets"] if x.get("name") == "ENV" and "R196" in x["pins"]]
    assert [sorted(x["pins"]) for x in c["nets"] if "S6.ENV" in x["pins"]] == [["R196", "R197", "S6.ENV"]]


def test_no_old_net_name_in_control_data():
    for p in ("curation.json", "build.json", "placement.json", "variants.json"):
        assert OLD not in (SYN / "data" / "control" / p).read_text(), p
    cur = json.loads((SYN / "data" / "control" / "curation.json").read_text())
    s6 = [a for a in cur["net_assign"] if a.get("ref") == "S6" and a["comp"] == 146]
    assert [a["net"] for a in s6] in ([NEW], [])   # Task C4-x: the bridge E joins piece 146 to R196.2's copper -- no seed needed
    t = json.loads((SYN / "work/task-C4/panel/holes-to-pins-c4c.json").read_text())
    assert {(r["k"], r["pin_net"]) for r in t["rows"] if r["ref"] == "S6" and r["k"] in (0, 1)} == {(0, None), (1, NEW)}
    assert OLD not in json.dumps(t)


def test_frozen_chain_nets_on_the_new_netlist():
    """Stage 11 of the frozen chain (sc.nets) again with the new netlist (work/task-C4/w/nets_refresh.py): the drawing pads of
    R196.2 / R197.1 take Net-(R196-Pad2), R197.2 J6-Pin_3 (the build reads the pad nets from this file); pieces 156 (R196.2 +
    R197.1) and 146 (S6.3 hole) are Net-(R196-Pad2), piece 73 (R197.2 + P85) J6-Pin_3 (was a conflict); nothing else changes."""
    n = json.loads((SYN / "work/control-c4c/nets/nets-control-c4c.json").read_text())
    assert n["netlist"]["sha256"] == NETLIST_SHA
    pads = n["pads"]
    assert [pads[h]["nets"] for h in ("k3744_1965", "k3933_1990", "k4015_1989")] == [[NEW], [NEW], ["Net-(J6-Pin_3)"]]
    piece = {p["id"]: p for p in n["pieces"]}
    assert (piece[156]["net"], piece[146]["net"], piece[73]["net"], piece[73]["status"]) == (NEW, NEW, "Net-(J6-Pin_3)", "net")
    assert n["counts"]["conflicts"] == 1 and OLD not in json.dumps(n)
    old = W / "before" / "chain" / "nets" / "nets-control-c4c.json"
    if old.exists():
        o = json.loads(old.read_text())
        assert o["jumpers"] == n["jumpers"] and o["groups"].__len__() == len(n["groups"])
        assert {h for h in o["pads"] if o["pads"][h] != pads[h]} == {"k3690_1807", "k3724_1808", "k3744_1965", "k3933_1990",
                                                                       "k4015_1989", "k4085_2068"}
        assert {q["id"] for q in o["pieces"] if q != piece[q["id"]]} == {73, 146, 156}
    cur = json.loads((SYN / "data/control/curation.json").read_text())
    assert cur["frozen_chain"]["sha256"]["nets"] == hashlib.sha256(
        (SYN / "work/control-c4c/nets/nets-control-c4c.json").read_bytes()).hexdigest()


def _records(d):
    return {p.name: json.loads(p.read_text()) for p in sorted(d.glob("*.json")) if not p.name.startswith("_")}


def test_plan_records_change_only_in_window_c01():
    before = W / "before" / "plan-records"
    if not before.is_dir():
        pytest.skip("no copy of the plan records before C4-w")
    a, b = _records(before), _records(SYN / "work/task-C4/panel/plan-records")
    assert set(a) == set(b)
    changed = {n[:-5] for n in a if a[n] != b[n]}
    assert changed <= set(C01) | set(P2_WIN) | {"S2"}, changed      # part 2: RV13 (the J-2043-1981 via), RV21 (C64 off R16); C4-z (R60): S2 re-planned (pin 10 first)
    assert OLD not in json.dumps(b) and NEW in json.dumps(b["S6.json"])
    for sub in ("k-records", "t-records", "v-records"):               # c4k / c4t / c4v records: as before, but RV13 / RV21
        new = {"k-records": "work/task-C4/k/records", "t-records": "work/task-C4/t/records", "v-records": "work/task-C4/v/records"}[sub]
        ra, rb = _records(W / "before" / sub), _records(SYN / new)
        assert set(ra) == set(rb) and {n[:-5] for n in ra if ra[n] != rb[n]} <= set(P2_WIN) | {"s2s"}, sub   # C4-z: the c4t S2 jumper re-routed


def test_planner_holds_the_rv22_cut_for_c4x():
    """C4-w held the cut at RV22.2 for stage C4-x; Task C4-x (R54-Q1) took the entry out of C4W_HOLD: the plan makes the cut
    c4b-rv22-cut-2-4 and its detour c4b-rv22-detour-73-* itself (the proposal C4-w kept in work/task-C4/w/proposed/)."""
    sys.path.insert(0, str(SYN / "work/task-C4/panel"))
    import plan as PLN
    assert PLN.C4W_HOLD == {} and set(PLN.C4W_HOLD_C4W) == {("RV22", "Net-(J6-Pin_3)")}
    d = json.loads((SYN / "work/task-C4/panel/plan-records/RV22.json").read_text())
    assert not [x for x in d["held"] if x["id"] == "c4b-rv22-cut-2-4-held-73"]
    ids = {r["id"] for r in d["repairs"]}
    assert {"c4b-rv22-cut-2-4", "c4b-rv22-detour-73-0-0", "c4b-rv22-detour-73-0-1"} <= ids
    cur = (SYN / "data/control/curation.json").read_text()
    assert "c4b-rv22-cut-2-4" in cur and "c4b-rv22-detour-73-" in cur

def test_build_w1():
    r_p = BUILD / "result.json"
    if not r_p.exists():
        pytest.skip("no C4-w build w-1")
    r = json.loads(r_p.read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (22, 25, 0, 8)
    assert all(p["applied"] for p in d["pair_exclusions"])
    assert r["netlist_sha256"] == NETLIST_SHA
    assert [c["nets"] for c in r["conflicts"]] == [["+14V", "Net-(J5-Pin_6)"]]        # the c-01 conflict is gone (C64 stays)
    assert r["build"]["net_check"]["touches"] == 4 and r["build"]["net_check"]["mismatches"] == 2
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    assert OLD not in json.dumps(doc) and NEW in doc["nets"]
    pads = {(f["ref"], p["num"]): p.get("net") for f in doc["footprints"] if f.get("ref") in ("R196", "R197", "S6", "C64")
            for p in f["pads"] if p.get("num")}
    assert (pads[("R196", "2")], pads[("R197", "1")], pads[("R197", "2")], pads[("S6", "3")]) == (NEW, NEW, "Net-(J6-Pin_3)", NEW)
    c64 = next(f for f in doc["footprints"] if f.get("ref") == "C64")
    assert c64["fpid"].endswith("CP_Radial_D5.0mm_P2.50mm")          # part 1: pads still at the R16 place (part 2 moves it)
    # DRC t-4 -> w-1: every changed row is a row of window c-01 (work/task-C4/w/drcwin.py)
    t4 = SYN / "work/task-C4/build/t-4"
    if t4.is_dir():
        sys.path.insert(0, str(SYN / "work/task-C4/w"))
        import drcwin as DW
        A, B = DW.D.load(t4), DW.D.load(BUILD)
        for ex in (False, True):
            gone, new, _ = DW.D.diff(DW.D.rows(A, ex), DW.D.rows(B, ex), 0.01)
            assert all(DW.in_c01(x) for x in gone + new), [x for x in gone + new if not DW.in_c01(x)]
        live = [x for x in DW.D.rows(B, False) if set(x.get("nets") or []) & {"Net-(J6-Pin_3)", NEW}]
        assert not [x for x in live if x["type"] == "shorting_items" and NEW in x["nets"]]
        assert len([x for x in live if x["type"] == "unconnected_items"]) == 2           # L / MOD and E: wait for C4-x


# ---------------------------------------------------------------- part 2 (R54 Q2-A, Q3-A, Q7-A, Q11 p. 1) -- at build level


def test_part2_records_and_keys():
    cur = json.loads((SYN / "data/control/curation.json").read_text())
    cfg = json.loads((SYN / "data/control/build.json").read_text())
    ids = [r["id"] for r in cur["repairs"]]
    w = [i for i in ids if i.startswith("c4w-")]
    ids = [i for i in ids if not (i.startswith("c4x-") and not i.startswith("c4x-q1-")) and not i.startswith(("c4y-", "c4z-", "c4z2-", "r67-", "r67m-", "c4r67-", "c4r72-"))]   # Task C4-x: its POST group comes after c4w; C4-y / C4-z / C4-r72 after it
    assert w == ["c4w-d37-cut-stitch", "c4w-rv13-tongue-0", "c4w-rv13-tongue-1", "c4w-rv13-tongue-2"] and ids[-4:] == w   # last
    assert all(r["user_ok"] == "R54" for r in cur["repairs"] if r["id"].startswith("c4w-"))
    j = [x for x in cur["joins"] if x["id"] == "c4c-j-D37A-3"]
    assert len(j) == 1 and "c4w-d37-cut-stitch" in j[0]["superseded_by"]         # chain input kept, superseded at build level
    assert {k: v for k, v in cfg["pin_holes"].items() if not k.startswith("_")} == {
        "C64.1": "k3398_1784", "C64.2": None, "D37.1": "k0523_2168", "D37.2": "k0503_2167"}
    assert cfg["pin_pad_d"]["R184.2"]["d_mm"] == 1.6 and cfg["lug_npth"]["RV17"][0]["xy"] == [357.9318, 241.3445]
    e = cfg["j_wire_end"]["J-2043-1981"]
    assert e["end"] == "a" and abs(math.dist(e["at"], e["to"]) - 0.7) < 1e-3
    x = [r for r in cfg["drc_exclusions"] if r["id"] == "X-R54-C64-RV20"]
    assert len(x) == 1 and x[0]["type"] == "courtyards_overlap" and (x[0]["a"], x[0]["b"]) == ("fp:C64", "fp:RV20")
    assert not cfg["footprint_override"]
    pl = {p["ref"]: p for p in json.loads((SYN / "data/control/placement.json").read_text())["parts"]}
    assert pl["D37"]["kicad_rot"] == 180 and [(q["num"], q["hole"]) for q in pl["D37"]["pins"]] == [("1", "k0523_2168"), ("2", "k0503_2167")]
    assert pl["C64"]["kind"] == "roland" and pl["C64"]["kicad_rot"] == 90.0 and pl["C64"]["pins"][0]["hole"] == "k3398_1784"
    assert not [p for p in pl.values() if p.get("kind") == "moved"]                                  # R16 cancelled
    chain = json.loads((SYN / "work/task-C4/panel/placement-p1.json").read_text())
    assert {p["ref"]: p for p in chain["parts"]}["C64"]["kind"] == "moved"     # the frozen chain's input is not changed


def test_origboard_pin_holes_and_j_wire_end():
    from sc import origboard as O
    items = {"pads": [{"id": "h1", "xy": [0, 0], "d": 1, "keys": ["A.1"], "pin_nets": ["N1"], "status": "hole/paper"},
                      {"id": "h2", "xy": [5, 0], "d": 1, "keys": ["A.2"], "pin_nets": ["N2"], "status": "hole/paper"},
                      {"id": "B.1", "xy": [9, 0], "d": 1, "keys": ["B.1"], "pin_nets": ["N3"], "status": "predicted/unmatched"},
                      {"id": "h3", "xy": [12, 0], "d": 1, "keys": [], "pin_nets": [], "status": "hole/paper"}]}
    cfg = {"_p2n": {"A.1": "N1", "A.2": "N2", "B.1": "N3"}, "pin_holes": {"_why": "x", "A.1": "h2", "A.2": "h1", "B.1": "h3"}}
    O.prepare_items(items, cfg)
    by = {p["id"]: p for p in items["pads"]}
    assert (by["h1"]["keys"], by["h1"]["pin_nets"], by["h2"]["keys"], by["h2"]["pin_nets"]) == (["A.2"], ["N2"], ["A.1"], ["N1"])
    assert "B.1" not in by and by["h3"]["keys"] == ["B.1"] and by["h3"]["pin_nets"] == ["N3"]   # predicted pad left out
    it = {"jumpers": [{"id": "J-1", "a": [0.0, 0.0], "b": [10.0, 0.0]}]}
    rows = O.j_wire_end_moves(it, {"j_wire_end": {"J-1": {"end": "a", "at": [0, 0], "to": [0.7, 0]}}})
    assert it["jumpers"][0]["a"] == [0.7, 0.0] and rows[0]["moved_mm"] == 0.7
    with pytest.raises(ValueError):
        O.j_wire_end_moves({"jumpers": [{"id": "J-1", "a": [1, 1], "b": [2, 2]}]}, {"j_wire_end": {"J-1": {"end": "a", "at": [0, 0], "to": [1, 0]}}})
    assert O.pad_drill_d({"d": 2.2, "drill": 0.8}, {"ribbon": {}, "pads": {"ring_min_mm": 0.15}, "pin_pad_d": {"R1.2": {"d_mm": 1.6}}},
                         "R1", "2") == (1.6, 0.8)


def test_build_w2():
    r_p = BUILD2 / "result.json"
    if not r_p.exists():
        pytest.skip("no C4-w build w-2")
    r = json.loads(r_p.read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (9, 24, 0, 9)
    assert all(p["applied"] for p in d["pair_exclusions"]) and "X-R54-C64-RV20" in [p["id"] for p in d["pair_exclusions"]]
    assert r["netlist_sha256"] == NETLIST_SHA and r["conflicts"] == []                    # the C64 conflict is gone too
    doc = json.loads((BUILD2 / "control-orig.doc.json").read_text())
    fp = {f["ref"]: f for f in doc["footprints"] if f.get("ref")}
    pads = lambda ref: {q.get("num"): q for q in fp[ref]["pads"] if not q.get("drop") and not q.get("npth")}   # noqa: E731
    assert (pads("C64")["1"]["id"], pads("C64")["1"]["net"], pads("C64")["2"].get("no_drawing_pad"), pads("C64")["2"]["net"]) == \
        ("k3398_1784", "+14V", True, "GNDPWR")
    assert (pads("D37")["1"]["id"], pads("D37")["1"]["net"], pads("D37")["2"]["id"], pads("D37")["2"]["net"]) == \
        ("k0523_2168", "Net-(D36-A)", "k0503_2167", "Net-(D37-A)")
    assert pads("R184")["2"]["d"] == 1.6 and [q["drill"] for q in fp["RV17"]["pads"] if q.get("npth")] == [1.7]
    v = [x for x in doc["vias"] if x.get("of") == "J-2043-1981"]
    assert len(v) == 1 and math.dist(v[0]["xy"], [247.6614, 240.6694]) < 1e-3
    assert not [t for t in doc["tracks"] if t["id"] == "t0678.003"]                   # the stitch is out
    assert {t["net"] for t in doc["tracks"] if t["id"].startswith("t0067.00")} == {"+14V"}   # the tongue at RV13 lug 2
    # DRC w-1 -> w-2: gone = Q2 (3), RV13 (8), RV17 (4) + the representatives that moved; new = Q7 (until C4-x) only
    w1 = SYN / "work/task-C4/build/w-1"
    if w1.is_dir():
        sys.path.insert(0, str(SYN / "work/task-C4/w"))
        import drcwin as DW
        gone, new, _ = DW.D.diff(DW.D.rows(DW.D.load(w1), False), DW.D.rows(DW.D.load(BUILD2), False), 0.01)
        import collections
        k = lambda rows: collections.Counter((x["type"], tuple(sorted(x["nets"]))) for x in rows)   # noqa: E731
        # by type + nets (KiCad may pick another representative of the same open: +14V, D36-A, J2-Pin_4)
        assert k(new) - k(gone) == collections.Counter({("clearance", ("N_e_t0676.000", "Net-(D36-A)")): 1,
                                                       ("unconnected_items", ("Net-(D37-A)",)): 1})     # Q7: until C4-x
        assert k(gone) - k(new) == collections.Counter({
            ("shorting_items", ("+14V", "Net-(J5-Pin_6)")): 1, ("unconnected_items", ("+14V",)): 1,
            ("unconnected_items", ("GNDPWR",)): 1,                                                         # Q2 (3)
            ("shorting_items", ("+5V", "<no net>")): 3, ("hole_clearance", ("+5V", "<no net>")): 2,
            ("solder_mask_bridge", ("+5V", "<no net>")): 3,                                                # RV13 (8)
            ("clearance", ("<no net>", "Net-(U18B--)")): 2, ("solder_mask_bridge", ("<no net>", "Net-(U18B--)")): 2,   # RV17 (4)
            ("clearance", ("N_e_t0676.000", "Net-(D37-A)")): 1})                                           # D37 pad 2 -> 1
