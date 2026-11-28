"""Task C4-r (25.11): re-check of the 9 C4-q bridges the second reader flagged -- Q39-E x3 reverted (the gap of the TR39 flat-side
double line is paper on 400: the open goes to question qC4-r-01), two axes replaced (FREQ along the ground band; NOISE from the copper
part of t0077 under the middle stroke of 'S'), four kept with a C4-r note."""
import json
import pathlib
import sys

from shapely.geometry import LineString

SYN = pathlib.Path(__file__).resolve().parents[1]
CUR = json.loads((SYN / "data/control/curation.json").read_text())
REP = {r["id"]: r for r in CUR["repairs"]}
BUILD = SYN / "work/task-C4/build/r-1"
sys.path.insert(0, str(SYN / "work/task-C4/audit/c"))


def test_c4r_records():
    assert not any(i.startswith("c4q-q39e-") for i in REP)                              # reverted (qC4-r-01)
    f, n1 = REP["c4q-gnd-under-freq"], REP["c4q-gnd-under-noise-1"]
    assert (f["a"], f["b"], f["width_mm"]) == ([352.42, 203.8], [355.25, 203.64], 0.6)   # along the band at mid height
    assert (n1["a"], n1["b"], n1["width_mm"]) == ([329.4, 203.8], [330.45, 203.4], 0.4)  # t0077 copper part -> under 'S' -> t0068
    for r in (f, n1):
        assert r["kind"] == "bridge" and "C4-r" in r["checked"] and "R23" in r["user_ok"]
        assert LineString([r["a"], r["b"]]).length < 3.0
    for i in ("c4q-gnd-under-noise-0", "c4q-gnd-under-noise-2", "c4q-gnd-under-res", "c4q-u17ad-under-outline-0"):
        assert "Task C4-r" in REP[i]["checked"] and "KEEP" in REP[i]["checked"]
    old = json.loads((SYN / "work/task-C4/r/records/reverted.json").read_text())["repairs"]
    assert sorted(r["id"] for r in old) == ["c4q-q39e-tr39-0", "c4q-q39e-tr39-1", "c4q-q39e-tr39-2"]  # kept for a later answer


def test_build_r1_groups():
    import kpcb
    from c4k_check import Conn
    C = Conn(kpcb.Board(BUILD / "control-orig.kicad_pcb"))

    def groups(net):
        return sorted(sorted(C.pads_of(m)) for m in C.comp_members(net).values())

    assert groups("Net-(Q39-E)") == [["Q39.1"], ["R14.2"]]                              # open again (qC4-r-01)
    assert groups("Net-(U17A-D)") == [["U17.2", "U17.5"]]                               # kept
    g = groups("GNDPWR")
    main = max(g, key=len)
    assert {"P69.1", "Q42.2", "U18.4", "C63.2", "U17.4"} <= set(main) and len(g) == 3  # NOISE / FREQ / RES still join
