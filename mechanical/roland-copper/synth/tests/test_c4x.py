"""Task C4-x (decisions R54 / R55, user 25 Nov 2026): the bridges and F.Cu wires of the C-4 question package on top of the structural
build of C4-w (w-2): Q1-A (PRE records c4x-q1-*: the plan sees them and itself detours J6-Pin_3 round RV20.3, takes U18A-- of RV20.3
to an F.Cu wire and makes the cut + detour at RV22.2), Q4-A, Q5-A..Q9-A, Q11-A items 1 / 2 / 3 / 5, the seam t0453 under the moved
via of J-2043-1981, the bridge t0552 under the dash of J-2404-1904, the exclusion of the +5V edge 7 (closed on synth v-2).
Records: data/control/curation.json (c4x-*), work/task-C4/x/{c4x.py, post-records.json, regen_x.sh}; builds work/task-C4/build/x-N."""
import json
import math
import pathlib
import sys

import pytest
from shapely.geometry import LineString, Point

SYN = pathlib.Path(__file__).resolve().parents[1]
X = SYN / "work" / "task-C4" / "x"
CUR = json.loads((SYN / "data" / "control" / "curation.json").read_text())
CFG = json.loads((SYN / "data" / "control" / "build.json").read_text())
BUILD = SYN / "work" / "task-C4" / "build" / "x-5"
BASE = SYN / "work" / "task-C4" / "build" / "w-2"
sys.path.insert(0, str(X))
import c4x  # noqa: E402

PRE = ["c4x-q1-bridge-E", "c4x-q1-bridge-L", "c4x-q1-bridge-MOD", "c4x-q1-jwire-3398-1613"]
WIRES = {"c4x-rv9-pin1-wire": "+5V", "c4x-rv9-pin2-wire": "Net-(J4-Pin_1)", "c4x-q41-pin3-wire": "Net-(Q41-B)",
         "c4x-rv16-pin1-wire": "+5V", "c4x-rv16-pin3-wire": "Net-(J2-Pin_4)", "c4x-q11-p14-1-wire": "+14V",
         "c4x-q11-p14-2-wire": "+14V", "c4x-q11-5-u18a-wire": "Net-(U18A--)"}


R72_DROP = {"c4x-q11-5-u18a-wire", "c4x-rv9-pin1-wire", "c4x-rv9-pin2-wire"}     # Task C4-r72 (R72): U18A-- -> B.Cu track r67-u18a-bcu; RV9 turned -> pin stubs c4r67-rv9-*


def _ids(lst):
    return [r["id"] for r in lst]


def test_records_and_order():
    rep, nets = CUR["repairs"], CUR["nets"]
    x_rep = [r for r in rep if r["id"].startswith("c4x-")]
    x_net = [r for r in nets if r["id"].startswith("c4x-")]
    assert len(x_rep) == 23 and len(x_net) == 9 - len(R72_DROP)
    assert set(PRE) <= set(_ids(x_rep) + _ids(x_net))
    # PRE before the plan (c4b-*), POST last of all (after c4w-*)
    ir = {r["id"]: k for k, r in enumerate(rep)}
    first_b = min(k for i, k in ir.items() if i.startswith("c4b-"))
    last_w = max(k for i, k in ir.items() if i.startswith("c4w-"))
    for i in ("c4x-q1-bridge-E", "c4x-q1-bridge-L", "c4x-q1-bridge-MOD"):
        assert ir[i] < first_b
    post = [k for i, k in ir.items() if i.startswith("c4x-") and not i.startswith("c4x-q1-")]
    n_y = sum(1 for r in rep if r["id"].startswith(("c4y-", "c4z-", "c4z2-", "r67-", "r67m-", "c4r67-", "c4r72-")))    # Task C4-y / C4-z / C4-r72: c4y-*, c4z-*, r67*-* come after the POST group
    assert min(post) > last_w and max(post) == len(rep) - 1 - n_y
    assert all(r["id"].startswith(("c4y-", "c4z-", "c4z2-", "r67-", "r67m-", "c4r67-", "c4r72-")) for r in rep[len(rep) - n_y:])
    for r in x_rep + x_net:
        assert r.get("user_ok") and r.get("what") and r.get("why") and r.get("checked") and r.get("c4x", {}).get("find")
        assert r.get("nets")
    for i, n in WIRES.items():
        if i in R72_DROP:
            continue
        w = next(r for r in nets if r["id"] == i)
        assert w["wire"] and w["width_mm"] == 0.6 and w["nets"] == [n]
        assert w["user_ok"] == ("R54" if i.startswith("c4x-rv9") else "R55")
        assert (i in CFG["j_wire_detours"]) == bool(w["c4x"].get("via_mm"))


def test_post_file_is_what_the_curation_has():
    post = json.loads((X / "post-records.json").read_text())
    ids = _ids(post["repairs"]) + _ids(post["nets"])
    live = {r["id"]: r for r in CUR["repairs"] + CUR["nets"]}
    for r in post["repairs"] + post["nets"]:
        assert r["id"] in R72_DROP or live[r["id"]] == r
    assert all(i in ids for i in live if i.startswith("c4x-") and not i.startswith("c4x-q1-"))
    pr, pn = c4x.pre_records()
    for r in pr + pn:
        assert live[r["id"]] == r


def test_plan_takes_q1():
    rv20 = json.loads((SYN / "work/task-C4/panel/plan-records/RV20.json").read_text())
    rv22 = json.loads((SYN / "work/task-C4/panel/plan-records/RV22.json").read_text())
    ids20 = _ids(rv20["repairs"]) + _ids(rv20["nets"])
    assert {"c4b-rv20-detour-19-0-0", "c4b-rv20-detour-19-0-1", "c4b-rv20-pin3-6-wire"} <= set(ids20)
    assert "c4b-rv20-pin3-6-0" not in ids20            # the B.Cu route of U18A-- across the MOD bridge is gone
    ids22 = _ids(rv22["repairs"])
    assert {"c4b-rv22-cut-2-4", "c4b-rv22-detour-73-0-0", "c4b-rv22-detour-73-0-1"} <= set(ids22)
    assert not any(h["id"].startswith("c4b-rv22-cut-2-4") for h in rv22.get("held", []))


def test_bridges_axes_and_clearances_on_the_base():
    """the shifted axes of the C4-prepB mismatches (E, Q9) and the 0.5 mm bridge Q5-2 as recorded"""
    by = {r["id"]: r for r in CUR["repairs"]}
    assert by["c4x-q1-bridge-E"]["a"] == [456.65, 221.0] and by["c4x-q1-bridge-E"]["width_mm"] == 0.4
    assert by["c4x-q9-bridge-under-3"]["a"] == [83.5, 240.45] and by["c4x-q9-hidden-0"]["a"] == [82.46, 241.85]
    assert by["c4x-q5-bridge-lfo-2"]["width_mm"] == 0.5
    assert by["c4x-q8-cut-bend"]["kind"] == "cut" and by["c4x-q8-cut-bend"]["comps"] == [27]
    for i in ("c4x-q5-detour-rv10-44-0-0", "c4x-q5-detour-rv10-44-0-1", "c4x-q5-detour-rv10-44-0-2", "c4x-q3-t0453-seam"):
        assert by[i]["into_mm"] == 0.0
    out = {r["id"]: r for r in json.loads((X / "br-x0-out.json").read_text())}
    # foreign copper (other net, bare pieces included) of the checked capsules on the base x-0, the nets the bridge joins left out
    for i in ("c4x-q5-bridge-lfo-1", "c4x-q5-bridge-lfo-2", "c4x-q6-d36k-bar", "c4x-q6-j4p3-bar", "c4x-q6-r184-R", "c4x-q9-bridge-under-3",
              "c4x-q9-hidden-0", "c4x-q9-hidden-1"):
        near = [n for n in out[i]["nearest_other"] if not str(n[2]).startswith(("N_e_t0666", "N_e_t0557"))]
        assert not near or near[0][0] >= 0.2, (i, near)


def test_reader_batch():
    b = json.loads((X / "bridges-for-reader.json").read_text())["bridges"]
    ids = _ids(b)
    for i in ("c4x-q1-bridge-E", "c4b-rv20-detour-19-0-0", "c4x-q9-bridge-under-3", "c4x-q9-hidden-0", "c4x-q9-hidden-1"):
        assert i in ids
    for r in b:
        assert {"paper_run_300", "paper_run_400", "barrier_300", "barrier_400"} <= set(r)


def test_edge7_exclusion():
    e = [x for x in CFG["drc_exclusions"] if x.get("id") == "X-C4X-5V-EDGE7"]
    assert len(e) == 1 and e[0]["type"] == "unconnected_items" and e[0]["net"] == "+5V" and e[0]["edge"] == 7
    assert "v-2" in e[0]["why"]
    assert len(CFG["drc_exclusions"]) == 10


@pytest.mark.skipif(not (BUILD / "result.json").exists(), reason="build x-5 not present")
def test_build_x():
    r = json.loads((BUILD / "result.json").read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (2, 6, 0, 10)
    assert [(x["id"], x["applied"]) for x in d["unconnected_exclusions"]] == [("X-C4X-5V-EDGE7", True)]
    nc = r["build"]["net_check"]
    assert nc["touches"] == 0 and nc["mismatches"] == 0
    assert r["netlist_sha256"].startswith("64ca3b1f")
    assert r["conflicts"] == []
    # +5V: the two groups P61 / P77 (edge 7, excluded in DRC: closed on synth v-2)
    assert set(r["opens"]) == {"+5V", "Net-(J11-Pin_1)", "Net-(J11-Pin_2)", "Net-(J11-Pin_5)", "Net-(S2-COMMON_2)", "Net-(J6-Pin_4)"}
    rows = json.loads((BUILD / "drc-classified.json").read_text())
    left = sorted((x["type"], tuple(sorted(x.get("nets") or []))) for x in rows if not x.get("excluded")
                  and (x["section"] == "unconnected_items" or x["severity"] == "error"))
    assert left == sorted([("clearance", ("N_e_r.c4b-rv12-detour-8-0-0", "N_e_t0024.000")),
                           ("clearance", ("N_e_t0024.000", "Net-(J11-Pin_2)")),
                           ("unconnected_items", ("Net-(J11-Pin_1)",)), ("unconnected_items", ("Net-(J11-Pin_2)",)),
                           ("unconnected_items", ("Net-(J11-Pin_5)",)), ("unconnected_items", ("Net-(S2-COMMON_2)",)),
                           ("unconnected_items", ("Net-(J6-Pin_4)",)), ("unconnected_items", ("Net-(J6-Pin_4)",))])
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    vias = {v["of"] for v in doc["vias"]}
    for i in WIRES:
        assert i in vias                               # each wire has its via end on own copper
    tr = {t["id"]: t for t in doc["tracks"]}
    assert tr["t0453.005"]["net"] == "+5V" and tr["t0552.001"]["net"] == "GNDPWR" and tr["t0125.000~0"]["net"] == "Net-(U18A--)"
    assert tr["t0022.001"]["net"] == "Net-(R190-Pad2)" and tr["t0070.000"]["net"] == "Net-(J6-Pin_3)"


@pytest.mark.skipif(not (BUILD / "control-orig.doc.json").exists(), reason="build x-5 not present")
def test_new_fcu_wires_keep_clear():
    """the c4x F.Cu wires: >= 0.2 mm from F.Cu copper of other nets (wires, vias) in the built doc"""
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    mine = [t for t in doc["tracks"] if t["layer"] == "F.Cu" and t["id"].startswith("J:c4x-")]
    other = [t for t in doc["tracks"] if t["layer"] == "F.Cu" and not t["id"].startswith("J:c4x-")]
    assert mine
    for t in mine:
        g = LineString([t["start"], t["end"]]).buffer(t["width_mm"] / 2)
        for o in other + [t2 for t2 in mine if t2["id"].split("~")[0] != t["id"].split("~")[0]]:
            if o["net"] == t["net"]:
                continue
            assert g.distance(LineString([o["start"], o["end"]]).buffer(o["width_mm"] / 2)) >= 0.2 - 1e-6, (t["id"], o["id"])
        for v in doc["vias"]:
            if v["net"] != t["net"]:
                assert g.distance(Point(v["xy"]).buffer(v["d"] / 2)) >= 0.2 - 1e-6, (t["id"], v["of"])
