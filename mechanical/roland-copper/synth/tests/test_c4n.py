"""Task C4-n (user R50 / R52 / R51, 25.11): transverse shift of the sliders RV10 / RV15 / RV16 / RV18 (R50) and RV24 (R52) in
data/control/placement.json (RV17 held: its west shift breaks +15V at lug 3 -- a question), the panel plan R44 and the C4-k
jumpers regenerated for them, the R51 courtyard exclusions of the pairs whose bodies do not touch in 3D.
Task C4-p (25.11): RV17 -0.20 applied too, with the B.Cu +15V detour around lug 3 (qC4-n-01 answer A); its R186 pair is
cleared by the move, R184 x RV17 (3D gap 0.146 mm by STEP) gets the exclusion X-R51-R184-RV17; build p-3."""
import json
import pathlib
import sys

import pytest

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN / "work" / "task-C4" / "n"))
import shift as SH  # noqa: E402

PL = json.loads((SYN / "data/control/placement.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
BEFORE = SYN / "work/task-C4/n/before/placement.json"
APPLIED = {"RV10": 0.04, "RV15": 0.22, "RV16": 0.22, "RV18": 0.28, "RV24": 0.10, "RV17": -0.20}   # C4-p: RV17 too
BUILD = SYN / "work/task-C4/build/p-3"                                                         # C4-p (was n-2)


def test_shift_table_is_the_decision():
    assert {r: v[0] for r, v in SH.SHIFT.items()} == {**APPLIED, "RV17": -0.20}
    assert {r for r, v in SH.SHIFT.items() if v[1] == "R50"} == {"RV10", "RV15", "RV16", "RV18"}


def _r54(d):
    """Task C4-w (R54 Q2-A / Q7-A): the placement edits of work/task-C4/w/p2_inputs.py (D37 180 deg, C64 Roland place); Task C4-r72
    (R72): + RV9 turned 180 deg about its shaft (work/task-C4/r72/c4r72.py edit_placement)."""
    sys.path.insert(0, str(SYN / "work/task-C4/w"))
    import p2_inputs as P2
    sys.path.insert(0, str(SYN / "work/task-C4/r72"))
    import c4r72
    return c4r72.edit_placement(P2.edit_placement(d))


@pytest.mark.skipif(not BEFORE.exists(), reason="no copy of placement.json before C4-n")
def test_placement_is_a_pure_x_shift_of_the_applied_parts():
    b = _r54(json.loads(BEFORE.read_text()))           # Task C4-w: + the R54 edits (D37 turned, C64 on the Roland place)
    assert {k: v for k, v in PL.items() if k != "parts"} == {k: v for k, v in b.items() if k != "parts"}
    old = {p["ref"]: p for p in b["parts"]}
    assert [p["ref"] for p in PL["parts"]] == [p["ref"] for p in b["parts"]]
    for p in PL["parts"]:
        o = old[p["ref"]]
        if p["ref"] not in APPLIED:
            assert p == o, p["ref"]                            # every other part untouched
            continue
        dx = APPLIED[p["ref"]]
        assert p["x"] == pytest.approx(o["x"] + dx, abs=1e-9) and p["y"] == o["y"] and p["kicad_rot"] == o["kicad_rot"]
        assert p["board_xy"] == o["board_xy"]                  # the place on the source board does not move
        for q, qo in zip(p["pins"], o["pins"]):
            assert q["x"] == pytest.approx(qo["x"] + dx, abs=1e-9) and q["y"] == qo["y"]
        assert p["actuator"]["centre"][0] == pytest.approx(o["actuator"]["centre"][0] + dx, abs=1e-9)
        assert p["actuator"]["centre"][1] == o["actuator"]["centre"][1]       # sliders stay on one y line
        assert p["centroid"][0] == pytest.approx(o["centroid"][0] + dx, abs=1e-9)
        assert p["c4n_shift"]["dx_mm"] == dx and p["c4n_shift"]["x_before"] == o["x"]


@pytest.mark.skipif(not BEFORE.exists(), reason="no copy of placement.json before C4-n")
def test_placement_is_what_the_script_writes():
    d = _r54(SH.shifted(BEFORE, set(APPLIED)))            # Task C4-w: + the R54 edits
    assert json.dumps(d, indent=1, ensure_ascii=False) + "\n" == (SYN / "data/control/placement.json").read_text()
    v = json.loads((SYN / "data/control/variants.json").read_text())
    import hashlib
    sha = hashlib.sha256((SYN / "data/control/placement.json").read_bytes()).hexdigest()
    assert v["inputs"]["mechanical/roland-copper/synth/data/control/placement.json"] == sha


def test_plan_cuts_follow_the_moved_pads():
    """the plan's pin cuts of a moved part are centred on its new pads (plan R44 regenerated, f_merge in place)."""
    cur = json.loads((SYN / "data/control/curation.json").read_text())
    reps = {r["id"]: r for r in cur["repairs"]}
    P = {p["ref"]: p for p in PL["parts"]}
    for ref in APPLIED:
        pins = {q["num"]: q for q in P[ref]["pins"] if q["role"] == "pin"}
        for r in reps.values():
            if r["kind"] == "cut" and r["id"].startswith((f"c4b-{ref.lower()}-cut-", f"c4k-{ref.lower()}-cut-")):
                tag = r["id"].split("-cut-", 1)[1]
                if tag[0].isdigit():                          # "1-4", "2-5", "3-6": our pin N on the Roland hole
                    q = pins[tag[0]]
                    assert r["at"] == pytest.approx([q["x"], q["y"]], abs=2e-3), r["id"]


def test_r51_exclusions():
    ex = {e["id"]: e for e in CFG["drc_exclusions"] if str(e.get("id", "")).startswith("X-R51-")}
    assert set(ex) == {"X-R51-R179-RV13", "X-R51-R184-RV17", "X-R51-CMH15-RV23", "X-R51-RV24-CMH15"}   # C4-p
    for e in ex.values():
        assert e["type"] == "courtyards_overlap" and e["a"].startswith("fp:") and e["b"].startswith("fp:")
        assert len(e["at_nm"]) == 2 and all(isinstance(v, int) for v in e["at_nm"])
        assert "R51" in e["why"] and "3D" in e["why"] and "мм" in e["why"]
    pairs = {frozenset((e["a"][3:], e["b"][3:])) for e in ex.values()}
    assert frozenset(("R184", "RV17")) in pairs               # C4-p: RV17 -0.20 -> 3D gap 0.146 mm (STEP), courtyard overlap left
    assert frozenset(("RV17", "R186")) not in pairs           # C4-p: courtyards clear after the move
    for a, b in (("R14", "RV10"), ("R180", "RV15"), ("R183", "RV16"), ("R185", "RV18"), ("R187", "RV18")):
        assert frozenset((a, b)) not in pairs                 # cleared by R50, no exclusion


@pytest.mark.skipif(not (BUILD / "result.json").exists(), reason="no C4-n build")
def test_build_n2_positions_and_exclusions():
    res = json.loads((BUILD / "result.json").read_text())
    pe = res["drc"]["pair_exclusions"]
    assert len(pe) == 5 and all(r["applied"] for r in pe)
    cy = json.loads((BUILD / "courtyard-overlaps.json").read_text())
    got = {frozenset(c["refs"]) for c in cy}
    for a, b in (("R14", "RV10"), ("R180", "RV15"), ("R183", "RV16"), ("R185", "RV18"), ("R187", "RV18")):
        assert frozenset((a, b)) not in got
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    at = {f["ref"]: f["xy"] for f in doc["footprints"] if f.get("ref")}
    P = {p["ref"]: p for p in PL["parts"]}
    for ref in list(APPLIED):
        assert at[ref] == pytest.approx([P[ref]["x"], P[ref]["y"]], abs=1e-4), ref
