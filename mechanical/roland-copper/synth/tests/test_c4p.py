"""Task C4-p (25.11): qC4-c-02 / -03 were our merges -- fixed at the mask level (join c4c-j-J4P1-0 removed, mask cut in the paper
gap at '57' / the comb, pieces_ink of the label bar above VR13) + bridges under 'VR12' / '57' / 'Λ'; the held cuts that waited
for them are made (plan R44 + C4-k jumpers); RV17 moved -0.20 mm (R52) with the +15V B.Cu detour around lug 3."""
import json
import pathlib
import sys

import pytest
from shapely.geometry import LineString, Point

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN / "work" / "task-C4" / "panel"))
CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
PL = json.loads((SYN / "data/control/placement.json").read_text())
BUILD = SYN / "work/task-C4/build/p-3"
REP = {r["id"]: r for r in CUR["repairs"]}


def test_chain_records_of_the_merges():
    assert "c4c-j-J4P1-0" not in {j["id"] for j in CUR["joins"]}                # our stitch through the VR12 body line
    cut = next(c for c in CUR["cuts"] if c["id"] == "c4p-q02-cut-gap-57-comb")
    assert cut["a"][1] == cut["b"][1] == 2096.5 and cut["w_px"] == 2                 # the paper gap rows 2096-2097
    assert cut["a"][0] <= 2262 and cut["b"][0] >= 2305                             # both necks ('5' and the comb arc)
    assert any(p["id"] == "c4p-q03-pi-2112-1676" and p["at"] == [2112.17, 1675.67] for p in CUR["pieces_ink"])
    j = next(j for j in CUR["joins"] if j["id"] == "c4c-j-J4P4-2")
    assert "c4p_old" in j and j["a_mm"] == [284.824, 243.727] and j["b_mm"] == [285.242, 244.238]


def test_bridges_ahead_of_the_plan():
    ids = [r["id"] for r in CUR["repairs"]]
    first_plan = min(i for i, x in enumerate(ids) if x.startswith(("c4b-", "c4k-")))
    for rid, w in (("c4p-q02-bridge-under-vr12", 0.5), ("c4p-q02-bridge-under-57", 0.6), ("c4p-q03-bridge-under-lambda", 0.6),
                   ("c4p-rv17-p15v-detour-0", 1.0), ("c4p-rv17-p15v-detour-1", 1.0)):
        r = REP[rid]
        assert r["kind"] == "bridge" and r["width_mm"] == w and isinstance(r["comp"], int)
        assert ids.index(rid) < first_plan
    assert not [r for r in CUR["repairs"] if r["id"].startswith("c4p-") and r["kind"] == "cut"]   # way M: no element cuts


def test_no_wait_for_c02_c03_held_cuts():
    for ref in ("RV12", "RV13", "RV21", "RV22"):
        d = json.loads((SYN / f"work/task-C4/panel/plan-records/{ref}.json").read_text())
        waits = {h.get("held_wait") for h in d["held"]} - {None}
        assert not waits & {"qC4-c-02", "qC4-c-03"}, ref
        if ref == "RV21":                    # Task C4-t: g-04 answered (R48) -- made by c4t (held_c4t), no wait
            assert "qC4-g-04" not in waits and any(h.get("held_c4t") for h in d["held"])
        if ref == "RV22":                    # Task C4-x (R54-Q1): the cut at RV22.2 is made by the plan (C4W_HOLD taken out), no wait
            assert "qC4-c-01" not in waits and any(r["id"] == "c4b-rv22-cut-2-4" for r in d["repairs"])
    d = json.loads((SYN / "work/task-C4/panel/plan-records/RV12.json").read_text())
    w = next(l for l in d["nets"] if l["id"] == "c4b-rv12-pin2-5-wire")
    assert Point(w["a"]).distance(Point(211.44, 243.99)) > 3.0                        # no longer on the TUNE line


def test_c4k_jumpers_after_c02_c03():
    k = {l["id"] for l in CUR["nets"] if str(l["id"]).startswith("c4k-")}
    assert {"c4k-rv13-gndpwr-jw0", "c4k-rv14-j2pin2-jw1", "c4k-rv14-j2pin2-jw2"} <= k and len(k) == 17
    cuts = [r for r in CUR["repairs"] if r["id"].startswith("c4k-") and r["kind"] == "cut"]
    assert len(cuts) == 37            # Task C4-w: + c4k-rv13-cut-lug-1-j4pin6 (the J-2043-1981 via moved, R54 Q3-A)


def test_rv17_moved_with_detour():
    rv = next(p for p in PL["parts"] if p["ref"] == "RV17")
    assert rv["x"] == 351.9318 and rv["c4n_shift"]["dx_mm"] == -0.2 and "C4-p" in rv["c4n_shift"]["applied"]
    lug = min((q for q in rv["pins"] if q["role"] == "lug"), key=lambda q: Point(q["x"], q["y"]).distance(Point(357.9, 206.1)))
    for k in (0, 1):
        r = REP[f"c4p-rv17-p15v-detour-{k}"]
        d = LineString([r["a"], r["b"]]).distance(Point(lug["x"], lug["y"])) - r["width_mm"] / 2 - 2.5 / 2
        assert d >= 0.2                                                               # copper -> lug pad edge
    ex = {e["id"] for e in CFG["drc_exclusions"]}
    assert "X-R51-R184-RV17" in ex and "X-R51-RV17-R186" not in ex


@pytest.mark.skipif(not (BUILD / "result.json").exists(), reason="no C4-p build")
def test_build_p3():
    res = json.loads((BUILD / "result.json").read_text())
    assert res["drc"]["parity"] == 0 and res["drc"]["excluded"] == 5
    assert all(p["applied"] for p in res["drc"]["pair_exclusions"])
    drc = json.loads((BUILD / "drc-classified.json").read_text())
    bad = [x for x in drc if x["severity"] == "error" and not x.get("excluded") and (
        set(x["nets"]) == {"Net-(J2-Pin_3)", "Net-(J4-Pin_1)"} or set(x["nets"]) == {"GNDPWR", "Net-(J2-Pin_2)"}
        or (x["type"] == "unconnected_items" and (x["nets"][0] == "+15V" or (
            x["nets"][0] in ("Net-(J2-Pin_3)", "Net-(J4-Pin_1)", "Net-(J2-Pin_2)") and x["place"][0] > 190))))]
    # (the panel open J4-Pin_1 at RV9.2 (76.5, 212.6) is older than C4-p -- n-2 has it -- and not a c-02 place)
    assert not bad
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    at = {f["ref"]: f["xy"] for f in doc["footprints"] if f.get("ref")}
    assert at["RV17"] == pytest.approx([351.9318, 245.4945], abs=1e-4)
