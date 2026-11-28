"""Task C4-u (25.11): R24 by +5V on control orig -- our merge of the J-2043-1981 east land with the VR13 wiper land (pz99)
cut at the left line of the VR13 box (c4u-vr13-cut-line-0/1, by place), +5V bridges under the ink (G1 -> «S4» -> J land ->
round the box corner -> band t0591 / t0592 -> pz138 / pz139 (P61)), the bare «KYBD» pieces joined (c4u-post-*, after the
plan); plan.Board with a comp split into parts of different nets (split_nets), the build t-2."""
import collections
import json
import pathlib
import sys

import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "panel"))
import plan as PLN  # noqa: E402

CUR = json.loads((SYN / "data/control/curation.json").read_text())
REP = {r["id"]: r for r in CUR["repairs"]}
U = {i: r for i, r in REP.items() if i.startswith("c4u-")}
BUILD = SYN / "work/task-C4/build/t-2"


def _plan(ref):
    return json.loads((SYN / f"work/task-C4/panel/plan-records/{ref}.json").read_text())


def test_c4u_records():
    assert set(U) == {"c4u-vr13-cut-line-0", "c4u-vr13-cut-line-1", "c4u-p5v-under-s4", "c4u-p5v-corner-vr13",
                      "c4u-p5v-under-r-vr13", "c4u-p5v-band-pz138", "c4u-p5v-band-pz139", "c4u-post-kybd-under-d"}
    for i, r in U.items():
        assert r["user_ok"] == "R23 / R24" and r["why"] and r["checked"]
        if r["kind"] == "cut":                       # by place: no comps / elements (piece numbers change on a rebuild)
            assert "comps" not in r and "elements" not in r and r["r_mm"] <= 0.35 and abs(r["at"][0] - 250.86) < 1e-9
        else:
            assert r["kind"] == "bridge" and r["width_mm"] in (0.4, 0.5, 0.6, 0.8) and r["into_mm"] == 0.15
            assert LineString([r["a"], r["b"]]).length < 3.0
    # the c4u records come before the plan (f_merge keeps them there), the held c4q-p5v-vr14-band is not in the curation
    ids = [r["id"] for r in CUR["repairs"]]
    assert max(i for i, x in enumerate(ids) if x.startswith("c4u-")) < min(i for i, x in enumerate(ids) if x.startswith("c4b-"))
    assert "c4q-p5v-vr14-band" not in REP


def test_split_comp_net_rule():
    """a comp split into disjoint parts of different nets takes the net of its largest part; touching nets (one copper, two
    nets -- the conflicts) keep the old rule (sorted, first)."""
    B = PLN.Board.__new__(PLN.Board)
    sq = lambda x0, x1: Polygon([(x0, 0), (x1, 0), (x1, 1), (x0, 1)])                       # noqa: E731
    B.items = [{"comp": 1, "net": "+5V", "kind": "zone", "geom": sq(0, 1)},
               {"comp": 1, "net": "Net-(A)", "kind": "zone", "geom": sq(3, 9)},
               {"comp": 2, "net": "Net-(B)", "kind": "zone", "geom": sq(0, 1)},
               {"comp": 2, "net": "Net-(C)", "kind": "zone", "geom": sq(1, 9)}]
    B.split_nets = {}
    assert B._split_comp_net(1, {"+5V", "Net-(A)"}) == "Net-(A)" and B.split_nets[1] == {"+5V", "Net-(A)"}
    assert B._split_comp_net(2, {"Net-(B)", "Net-(C)"}) == "Net-(B)" and 2 not in B.split_nets


def test_plan_rv13_j_land_not_rejoined():
    """the plan's detours of piece 191 at RV13 stay on the J side (west of the box line) and carry +5V; RV13.1 gets an F.Cu
    wire to the band (R44); RV16 / other parts' plan of the wiper unchanged in kind."""
    d = _plan("RV13")
    det = [r for r in d["repairs"] if r["kind"] == "bridge" and "-detour-191-" in r["id"]]
    assert det and all(r["nets"] == ["+5V"] and max(r["a"][0], r["b"][0]) < 250.5 for r in det)
    assert not [r for r in d["repairs"] if r["kind"] == "bridge" and r["id"].startswith("c4b-rv13-")
                and max(r["a"][0], r["b"][0]) >= 250.75 and min(r["a"][0], r["b"][0]) < 250.75 and 237 < r["a"][1] < 243.5]
    w = {l_["id"]: l_ for l_ in d["nets"]}
    assert w["c4b-rv13-pin1-4-wire"]["nets"] == ["+5V"]
    assert not [q for q in d["questions"] if q.get("pad") == "1" and q.get("net") == "+5V"]
    for ref in PLN.ORDER:                                    # ids unique per part (two nets of a split comp, one comp number)
        p = _plan(ref)
        ids = [r["id"] for r in p["repairs"]] + [l_["id"] for l_ in p["nets"]]
        assert len(ids) == len(set(ids)), ref


def test_bases_without_post_records():
    for p in (SYN / "work/task-C4/build/plan-doc/control/control-orig.doc.json", SYN / "work/task-C4/k/base-doc.json"):
        d = json.loads(p.read_text())
        assert not [t for t in d["tracks"] if t["id"].startswith("r.c4u-post-")], p
        assert [t for t in d["tracks"] if t["id"] == "r.c4u-p5v-under-s4"], p              # the pre-plan ones are there
    src = (SYN / "work/task-C4/build/f_trial.py").read_text() + (SYN / "work/task-C4/k/trial.py").read_text()
    assert src.count('"c4u-post-"') == 2


def _groups(doc, net):
    """B.Cu copper + THT pads (both layers) + F.Cu wires and vias of net -> list of (geometry, pad names) groups."""
    from shapely.geometry import Point as P_
    gB, gF, pads = [], [], []
    for t in doc["tracks"]:
        if t["net"] == net:
            g = PLN.track_geom(t)
            (gB if t["layer"] == "B.Cu" else gF).append(g)
    for z in doc["zones"]:
        if z["net"] == net:
            gB.append(PLN.zone_geom(z))
    for v in doc["vias"]:
        if v["net"] == net:
            g = P_(v["xy"]).buffer(v["d"] / 2)
            gB.append(g)
            gF.append(g)
    for f in doc["footprints"]:
        for p in f["pads"]:
            if p.get("net") == net and p.get("xy"):
                g = P_(p["xy"]).buffer((p.get("d") or 1.0) / 2)
                gB.append(g)
                gF.append(g)
                pads.append((f"{f['ref']}.{p['num']}", g))
    parts = list(getattr(unary_union(gB), "geoms", [unary_union(gB)])) + list(getattr(unary_union(gF), "geoms", [unary_union(gF)]))
    # union-find over parts touching (B parts and F parts meet at the pads / vias, which are in both)
    par = list(range(len(parts)))

    def f_(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            if parts[i].intersects(parts[j]):
                par[f_(i)] = f_(j)
    out = collections.defaultdict(set)
    for name, g in pads:
        k = next(i for i, p in enumerate(parts) if p.intersects(g))
        out[f_(k)].add(name)
    return list(out.values())


def test_build_t2():
    r_p = BUILD / "result.json"
    if not r_p.exists():
        pytest.skip("no C4-u build")
    r = json.loads(r_p.read_text())
    d = r["drc"]
    assert (d["errors"], d["unconnected"], d["parity"], d["excluded"]) == (23, 31, 0, 8)
    assert all(p["applied"] for p in d["pair_exclusions"])
    assert {tuple(c["nets"]) for c in r["conflicts"]} == {("Net-(J6-Pin_3)", "Net-(R197-Pad2)"), ("+14V", "Net-(J5-Pin_6)")}
    rows = json.loads((BUILD / "drc-classified.json").read_text())
    live = [x for x in rows if not x.get("excluded") and (x["severity"] == "error" or x["section"] == "unconnected_items")]
    assert not [x for x in live if set(x.get("nets") or []) & {"N_e_t0073.000", "N_e_t0078.000"}]
    assert not [x for x in live if x["section"] == "unconnected_items" and "+5V" in (x.get("nets") or [])
                and 238 < x["place"][0] < 262]                      # the two RV13.1 opens are gone
    doc = json.loads((BUILD / "control-orig.doc.json").read_text())
    # no +5V copper touches J4-Pin_6 copper (B.Cu)
    g5 = unary_union([PLN.track_geom(t) for t in doc["tracks"] if t["net"] == "+5V" and t["layer"] == "B.Cu"]
                     + [PLN.zone_geom(z) for z in doc["zones"] if z["net"] == "+5V"])
    g6 = unary_union([PLN.track_geom(t) for t in doc["tracks"] if t["net"] == "Net-(J4-Pin_6)" and t["layer"] == "B.Cu"]
                     + [PLN.zone_geom(z) for z in doc["zones"] if z["net"] == "Net-(J4-Pin_6)"])
    assert g5.distance(g6) >= 0.2
    # J4-Pin_6: P67 and RV13.2 one group; +5V: RV13.1 with P61 and C63 (G1 west), 4 groups
    j6 = _groups(doc, "Net-(J4-Pin_6)")
    assert any({"P67.1", "RV13.2"} <= g for g in j6)
    p5 = _groups(doc, "+5V")
    assert any({"RV13.1", "P61.1", "C63.1", "RV14.1", "RV12.1"} <= g for g in p5)
    assert len(p5) == 4
    # the J-2043-1981 wire is +5V now
    assert {t["net"] for t in doc["tracks"] if t["id"].startswith("J:J-2043-1981")} == {"+5V"}
