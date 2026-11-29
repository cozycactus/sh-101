"""Task C4-v (25.11): the panel plan's own pin links (R44) the planner did not lay, made after the plan / c4k / c4t
(work/task-C4/v/c4v.py): F.Cu wires RV14.3 -> t0194 (J2-Pin_1) and RV17.1 -> the main ground (GNDPWR, via 0.45 mm outside the
RV17 window -- controller, RV12 precedent), a B.Cu bridge RV21.2 -> the end of the Roland Q42-B track t0593 (F.Cu closed);
RV18.3 -> the J5-Pin_2 bus at the bottom of the window, 48.7 mm (orchestrator C-4: laid; the brief's 45 mm limit withdrawn).
Records last (after c4t), the router bases without them, the build t-4."""
import json
import pathlib
import sys

import pytest
from shapely.geometry import LineString, Point, box

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "panel"))
import plan as PLN  # noqa: E402

CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())
VW = {r["id"]: r for r in CUR["nets"] if r["id"].startswith("c4v-")}
VB = {r["id"]: r for r in CUR["repairs"] if r["id"].startswith("c4v-")}
BUILD = SYN / "work/task-C4/build/t-4"                    # orchestrator: RV18.3 laid (t-3: without it)


def _win(ref):
    return json.loads((SYN / f"work/task-C4/panel/plan-records/{ref}.json").read_text())["window_mm"]


def _pts(w):
    return [w["a"]] + CFG["j_wire_detours"].get(w["id"], {}).get("via_mm", []) + [w["b"]]


def test_c4v_records():
    assert set(VW) == {"c4v-rv14-pin3-wire", "c4v-rv18-pin3-wire", "c4v-rv17-pin2-wire"}     # Task C4-r72: c4v-rv17-pin1-wire -> B.Cu
    assert set(VB) == {"c4v-rv21-pin2-0", "c4v-r186-bridge-0"}
    pins = {"c4v-rv14-pin3-wire": (267.3688, 201.9945, "Net-(J2-Pin_1)", "RV14"),
            "c4v-rv17-pin1-wire": (351.9318, 245.4945, "GNDPWR", "RV17"),
            "c4v-rv18-pin3-wire": (367.4938, 201.9945, "Net-(J5-Pin_2)", "RV18")}
    for i, w in VW.items():
        if i not in pins:
            continue
        x, y, net, ref = pins[i]
        assert w["kind"] == "link" and w["wire"] and w["width_mm"] == 0.6 and w["user_ok"] == "R44" and w["nets"] == [net]
        assert Point(w["b"]).distance(Point(x, y)) < 0.01                      # the pin end on the THT pin
        L = LineString(_pts(w)).length
        assert L <= 50.0 and abs(L - w["c4v"]["length_mm"]) < 0.01           # orchestrator: RV18.3 48.7 mm laid
        W = _win(ref)
        assert all(W[0] - 0.5 <= p[0] <= W[2] + 0.5 and W[1] - 0.5 <= p[1] <= W[3] + 0.5 for p in _pts(w))
    assert box(*_win("RV14")).contains(Point(VW["c4v-rv14-pin3-wire"]["a"]))     # via in the window
    a17 = json.loads((SYN / "work/task-C4/r72/ctrl/curation-before-r72.json").read_text())      # Task C4-r72: the wire before R72
    a17 = next(r for r in a17["nets"] if r["id"] == "c4v-rv17-pin1-wire")
    assert a17["c4v"]["end_outside_window"] and 0 < a17["a"][1] - _win("RV17")[3] <= 0.5
    assert "controller: via centre 0.45 mm outside the window" in a17["what"]
    # R186-Pad2 <-> RV17.2 (audit F item 4): the bridge under the right line of the VR17 box, then an F.Cu wire via -> via
    r = VB["c4v-r186-bridge-0"]
    assert r["kind"] == "bridge" and r["user_ok"] == "R23 / R24" and r["nets"] == ["Net-(R186-Pad2)"] and r["comp"] == 193
    assert r["a"] == [358.9, 228.2] and r["b"] == [357.6, 228.3] and r["width_mm"] == 0.6
    w2 = VW["c4v-rv17-pin2-wire"]
    assert w2["user_ok"] == "R44" and w2["nets"] == ["Net-(R186-Pad2)"] and w2["width_mm"] == 0.6
    W = _win("RV17")
    assert all(box(*W).contains(Point(q)) for q in (w2["a"], w2["b"])) and LineString(_pts(w2)).length < 10.5
    assert Point(w2["a"]).distance(Point(351.13, 230.02)) < 0.3 and Point(w2["b"]).distance(Point(351.34, 239.44)) < 0.4
    b = VB["c4v-rv21-pin2-0"]
    assert b["kind"] == "bridge" and b["user_ok"] == "R44" and b["nets"] == ["Net-(Q42-B)"] and b["width_mm"] == 0.6
    assert Point(b["a"]).distance(Point(422.1846, 245.4945)) < 0.01 and b["comp"] == 301 and b["into_mm"] == 0.0


def test_c4v_last_and_bases_without_it():
    _xp = lambda i: (i.startswith("c4x-") and not i.startswith("c4x-q1-")) or i.startswith(("c4y-", "c4z-", "c4z2-", "r67-", "r67m-", "c4r67-", "c4r72-"))      # noqa: E731   (Task C4-x: POST group after c4w; C4-y / C4-z / C4-r72 after it)
    ids = [r["id"] for r in CUR["repairs"] if not r["id"].startswith("c4w-") and not _xp(r["id"])]   # Task C4-w: c4w-* last of all
    assert ids[-len(VB):] == list(VB)
    nids = [r["id"] for r in CUR["nets"] if not _xp(r["id"])]
    assert nids[-len(VW):] == list(VW)
    for p in (SYN / "work/task-C4/build/plan-doc/control/control-orig.doc.json", SYN / "work/task-C4/k/base-doc.json"):
        d = json.loads(p.read_text())
        assert not [t for t in d["tracks"] if "c4v-" in t["id"]], p
        assert not [v for v in d["vias"] if str(v.get("of", "")).startswith("c4v-")], p
    src = "".join((SYN / f).read_text() for f in ("work/task-C4/build/f_trial.py", "work/task-C4/k/trial.py",
                                                    "work/task-C4/build/f_merge.py", "work/task-C4/k/jumpers.py",
                                                    "work/task-C4/t/c4t.py"))
    assert src.count('"c4v-"') >= 5


def test_c4v_write_idempotent(tmp_path):
    sys.path.insert(0, str(SYN / "work" / "task-C4" / "v"))
    import c4v as V
    cur, bld = tmp_path / "curation.json", tmp_path / "build.json"
    cur.write_text((SYN / "data/control/curation.json").read_text())
    bld.write_text((SYN / "data/control/build.json").read_text())
    files = [json.loads((V.REC / f"{pl['id']}.json").read_text()) for pl in V.PLACES]     # in the order c4v.py writes them
    V.write(cur, bld, files)
    sys.path.insert(0, str(SYN / "work/task-C4/r72"))
    import c4r72                                        # Task C4-r72: its records last, the wires it drops dropped
    c4r72.write_files(cur, bld)
    assert json.loads(cur.read_text()) == CUR and json.loads(bld.read_text()) == CFG
    assert not [f for f in files if f.get("not_done")]


def test_plan_questions_c4v():
    d = json.loads((SYN / "work/task-C4/panel/plan-questions.json").read_text())
    nr = {(q["ref"], q.get("pad")): q["cls"] for q in d["questions"] if q["kind"] == "no-route"}
    assert nr[("RV14", "3")] == nr[("RV17", "1")] == nr[("RV21", "2")] == nr[("RV18", "3")] == "done-C4-v"


def test_build_t3():
    r_p = BUILD / "result.json"
    if not r_p.exists():
        pytest.skip("no C4-v build")
    r = json.loads(r_p.read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (23, 26, 0, 8)
    assert all(p["applied"] for p in d["pair_exclusions"])
    rows = json.loads((BUILD / "drc-classified.json").read_text())
    un = [x for x in rows if x["type"] == "unconnected_items" and not x.get("excluded")]
    txt = [" ".join(x["items"]) for x in un]
    assert not [t for t in txt if "of RV14" in t and "J2-Pin_1" in t]
    assert not [t for t in txt if "of RV17" in t and "GNDPWR" in t]
    assert not [t for t in txt if "of RV21" in t and "Q42-B" in t]
    assert not [t for t in txt if "of RV18" in t and "J5-Pin_2" in t]             # RV18.3 laid (orchestrator)
    assert not [x for x in un if "Net-(R186-Pad2)" in (x.get("nets") or [])]         # R186-Pad2 <-> RV17.2 joined
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    wires = [t for t in doc["tracks"] if t["id"].startswith("J:c4v-")]
    assert {t["id"][2:].split("~")[0] for t in wires} == set(VW) | {"c4v-rv17-pin1-wire"} and all(t["layer"] == "F.Cu" for t in wires)   # t-4: before C4-r72
    assert sum(1 for v in doc["vias"] if str(v.get("of", "")).startswith("c4v-")) == 5
    # the new F.Cu keeps 0.2 mm from F.Cu of other nets (J wires) and from every pad / via of another net
    for t in wires:
        g = PLN.track_geom(t)
        for o, tn in [(PLN.track_geom(x), x["net"]) for x in doc["tracks"] if x["layer"] == "F.Cu" and not x["id"].startswith("J:c4v-")]:
            if tn != t["net"]:
                assert g.distance(o) >= 0.199, (t["id"], tn)
        for v in doc["vias"]:
            if v["net"] != t["net"]:
                assert g.distance(Point(v["xy"]).buffer(v["d"] / 2)) >= 0.199, (t["id"], v.get("of"))
    # the B.Cu bridge of RV21.2 keeps 0.2 mm from B.Cu copper of other nets (Q42-E t0490: 0.32 after the c4k cut)
    for bid, bnet in (("r.c4v-rv21-pin2-0", "Net-(Q42-B)"), ("r.c4v-r186-bridge-0", "Net-(R186-Pad2)")):
        br = [t for t in doc["tracks"] if t["id"] == bid]
        assert len(br) == 1 and br[0]["layer"] == "B.Cu" and br[0]["net"] == bnet
        g = PLN.track_geom(br[0])
        for x in doc["tracks"]:
            if x["layer"] == "B.Cu" and x["net"] != bnet:
                assert g.distance(PLN.track_geom(x)) >= 0.199, (bid, x["id"])
        for z in doc["zones"]:
            if z["net"] != bnet:
                assert g.distance(PLN.zone_geom(z)) >= 0.199, (bid, z["id"])
