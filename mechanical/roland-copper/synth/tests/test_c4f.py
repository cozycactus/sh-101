"""Task C4-f: the control orig builder against the panel plan (R44) -- pins at the library place as connectivity seeds
(sc.winboard.connect `seeds`), wires to a pin (no via, the pin's net), vias where a drawing pad under a J end is gone,
net_assign seeds, the library pad outline, and DRC attribution of seeded copper.  One test per change."""
import uuid

import numpy as np
from shapely.geometry import Polygon

from sc import origboard as O, winboard as W


def _seg(id_, a, b, w=0.5, comp=None):
    return {"id": id_, "type": "seg", "start": list(a), "mid": [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], "end": list(b),
            "width_mm": w, "comp": comp, "chain": None}


def _sq(x, y, h=0.5):
    return [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]


def _items():
    # bare piece e1 (no pin); netted piece e2 with the drawing pad p2 (net X)
    return {"elements": [_seg("e1", (0, 0), (2, 0), comp=7), _seg("e2", (0, 5), (2, 5), comp=8)],
            "tapers": [], "zones": [],
            "pads": [{"id": "p2", "xy": [2, 5], "d": 1.0, "pin_nets": ["X"], "keys": ["R1.1"]}], "jumpers": []}


def test_connect_without_seeds_is_unchanged():
    a, b = W.connect(_items()), W.connect(_items(), seeds=None)
    assert a["item_net"] == b["item_net"] and a["opens"] == b["opens"] and "seeds" not in a
    assert a["item_net"]["e:e1"].startswith("N_") and a["item_net"]["e:e2"] == "X"


def test_seed_nets_bare_copper_only():
    seeds = [{"id": "RV1.1#0", "net": "Y", "poly": _sq(0, 0)}, {"id": "RV1.2#1", "net": "Y", "poly": _sq(0, 5)}]
    c = W.connect(_items(), seeds=seeds)
    assert c["item_net"]["e:e1"] == "Y"                      # the bare piece takes the pin's net
    assert c["item_net"]["e:e2"] == "X"                      # a netted piece keeps its net ...
    r = {s["id"]: s for s in c["seeds"]}
    assert r["RV1.2#1"]["foreign"] and r["RV1.2#1"]["foreign"][0]["nets"] == ["X"]     # ... reported as foreign
    assert r["RV1.1#0"]["groups"] and not r["RV1.1#0"]["foreign"]
    assert c["pad_net"] == W.connect(_items())["pad_net"]    # drawing pins unchanged


def test_two_seed_nets_on_one_bare_piece_is_a_conflict():
    it = _items()
    it["elements"].append(_seg("e3", (2, 0), (5, 0), comp=7))
    seeds = [{"id": "A#0", "net": "Y", "poly": _sq(0, 0)}, {"id": "B#0", "net": "Z", "poly": _sq(5, 0)}]
    c = W.connect(it, seeds=seeds)
    assert any(cf["nets"] == ["Y", "Z"] for cf in c["conflicts"])
    assert (c["item_net"]["e:e1"], c["item_net"]["e:e3"]) == ("Y", "Z")     # nearest pin along the copper
    seeds = [{"id": "A#0", "net": "Y", "poly": _sq(0, 0)}, {"id": "B#0", "net": "Z", "poly": _sq(1.5, 0)}]
    c = W.connect(_items(), seeds=seeds)                     # two pins on one item: the second is reported
    assert {s["id"]: s for s in c["seeds"]}["B#0"]["foreign"][0]["seed"]


def test_seed_by_items_net_assign():
    it = _items()
    seeds = O.net_assign_seeds(it, [{"comp": 7, "net": "Q"}, {"comp": 8, "net": "Q"}])
    assert seeds[0]["items"] == [("e", "e1")]
    c = W.connect(it, seeds=seeds)
    assert c["item_net"]["e:e1"] == "Q" and c["item_net"]["e:e2"] == "X"
    rep = O.seeds_report(c, it, [{"comp": 7, "net": "Q"}, {"comp": 8, "net": "Q"}], [])
    assert rep["net_assign"]["ok"] == 1 and rep["net_assign"]["not_ok"][0]["got"] == ["X"]


def test_wire_to_a_pin_takes_the_pin_net_and_no_via():
    it = _items()
    it["jumpers"] = [{"id": "w1", "a": [1.0, 0.0], "b": [9.0, 0.0], "verdict": "J", "via_needed": ["a", "b"],
                      "hand": True}]
    seeds = [{"id": "RV1.1#0", "net": "Y", "xy": [9.0, 0.0], "poly": _sq(9, 0)}]
    rows = O.wire_ends(it, it["pads"], seeds)
    j = it["jumpers"][0]
    assert j["pin_ends"] == {"b": "RV1.1#0"} and j["via_needed"] == ["a"] and rows[0]["end"] == "b"
    c = W.connect(it, seeds=seeds)
    jr = c["jumpers"][0]
    assert jr["joined"] and jr["net"] == "Y" and jr["pin"] == "RV1.1#0"
    assert c["item_net"]["e:e1"] == "Y"                      # the piece at the other end is seeded through the wire


def test_drawing_j_end_on_a_dropped_pad_gets_a_via():
    it = _items()
    it["jumpers"] = [{"id": "J-1", "a": [2.0, 5.0], "b": [2.0, 0.0], "verdict": "J", "via_needed": ["b"]}]
    before = list(it["pads"])
    it["pads"] = []                                          # pad_fix drop of p2
    rows = O.wire_ends(it, before, [])
    assert sorted(it["jumpers"][0]["via_needed"]) == ["a", "b"] and rows[0]["jumper"] == "J-1"


def test_lib_pad_poly_rect_round_oval():
    sq = Polygon(O.lib_pad_poly({"xy": [10.0, 20.0], "rot": 90.0}, {"xy": [0, 0], "size": [2.0, 2.0], "shape": 1}))
    assert np.allclose(sq.bounds, (9.0, 19.0, 11.0, 21.0)) and abs(sq.area - 4.0) < 1e-9
    rc = Polygon(O.lib_pad_poly({"xy": [0.0, 0.0], "rot": 90.0}, {"xy": [1.0, 0], "size": [3.0, 1.0], "shape": 1}))
    assert np.allclose(rc.bounds, (-0.5, -2.5, 0.5, 0.5))    # KiCad rot 90: lib +x -> board -y, long side along y
    ov = Polygon(O.lib_pad_poly({"xy": [0.0, 0.0], "rot": 0.0}, {"xy": [0, 0], "size": [2.7, 3.1], "shape": 2}))
    assert np.allclose(ov.bounds, (-1.35, -1.55, 1.35, 1.55), atol=1e-6)
    ci = Polygon(O.lib_pad_poly({"xy": [0.0, 0.0], "rot": 0.0}, {"xy": [0, 0], "size": [2.0, 2.0], "shape": 0}))
    assert abs(ci.area - np.pi) < 0.02


def test_classify_attributes_seeded_copper_to_the_group():
    ns = "2dcff712-726c-5962-b85b-97fd5b8096f7"
    doc = {"uuid_ns": ns, "variant": "control-orig", "edge_poly": [[0, 0], [10, 0], [10, 10], [0, 10]],
           "tracks": [{"id": "t1", "type": "seg", "start": [1, 1], "mid": [2, 1], "end": [3, 1], "width_mm": 0.5},
                      {"id": "t2", "type": "seg", "start": [5, 1], "mid": [6, 1], "end": [7, 1], "width_mm": 0.5}],
           "zones": [], "footprints": []}
    u = {t: str(uuid.uuid5(uuid.UUID(ns), f"control-orig:track:{t}/1")) for t in ("t1", "t2")}
    drc = {"violations": [], "unconnected_items": [
        {"type": "unconnected_items", "severity": "error", "description": "u", "items": [
            {"description": "Track [Y] on B.Cu", "uuid": u["t1"]}, {"description": "Track [Y] on B.Cu", "uuid": u["t2"]}]}]}
    rows, summ = O.classify(drc, doc, {}, prof="control")
    assert rows[0]["group"] == "main" and "attributed" not in summ
    rows, summ = O.classify(drc, doc, {}, prof="control", attrib={("track", "t2"): "panel"})
    assert rows[0]["group"] == "panel" and rows[0]["attributed"] and summ["attributed"] == {"panel:unconnected": 1}
    assert summ["panel"] == {"unconnected": 1}


def test_seed_attrib_takes_only_copper_without_a_drawing_pin():
    it = _items()
    seeds = [{"id": "RV1.1#0", "net": "Y", "poly": _sq(0, 0)}]
    c = W.connect(it, seeds=seeds)
    doc = {"tracks": []}
    att = O.seed_attrib(c, doc, {"off_drawing": {"panel": {}}})
    assert att == {("track", "e1"): "panel"}


def test_item_geoms_pad_poly():
    it = _items()
    it["pads"][0]["poly"] = _sq(2, 5, h=1.5)                 # a square pad, not the 1 mm circle
    keys, geos = W.item_geoms(it)
    g = geos[keys.index(("p", "p2"))]
    assert abs(g.area - 9.0) < 1e-9


import json  # noqa: E402
import pathlib  # noqa: E402

import pytest  # noqa: E402

F6 = pathlib.Path(__file__).resolve().parents[1] / "work" / "task-C4" / "build" / "f-6" / "control"


@pytest.mark.skipif(not (F6 / "libs.json").exists(), reason="needs the C4-f trial build work/task-C4/build/f-6")
def test_off_drawing_seeds_of_the_control_panel():
    prof = O.profile("control")
    syms = W.read_symbols(prof["schematic"])
    facts = json.loads((F6 / "libs.json").read_text())
    p2n = {f"RV10.{k}": n for k, n in (("1", "A"), ("2", "B"), ("3", "C"))}
    seeds = O.off_drawing_seeds(prof, syms, facts, p2n)
    assert sorted(s["id"] for s in seeds) == ["RV10.1#0", "RV10.2#1", "RV10.3#2"]     # lugs (no number) are no pins
    s1 = next(s for s in seeds if s["num"] == "1")
    pl = {p["ref"]: p for p in json.loads(pathlib.Path(prof["placement"]).read_text())["parts"]}["RV10"]
    assert np.allclose(s1["xy"], [pl["x"], pl["y"]], atol=1e-6)
    g = Polygon(s1["poly"])
    assert abs(g.area - 4.0) < 1e-6 and len(s1["poly"]) == 4       # PTA3043 pin 1: square 2 x 2


@pytest.mark.skipif(not (F6 / "control-orig.doc.json").exists(), reason="needs the C4-f trial build f-6")
def test_trial_doc_wires_to_pins_carry_the_pin_net():
    doc = json.loads((F6 / "control-orig.doc.json").read_text())
    res = json.loads((F6 / "result.json").read_text())
    pins = {f["ref"] + "." + str(q["num"]): q for f in doc["footprints"] for q in f["pads"] if q.get("no_drawing_pad")}
    wires = res["seeds"]["wires_to_pins"]
    assert wires and all(w["joined"] for w in wires)
    for w in wires:
        pin = pins[w["pin"].split("#")[0]]
        tr = [t for t in doc["tracks"] if t["id"].split("~")[0] == "J:" + w["id"]]
        assert tr and all(t["net"] == pin["net"] == O.kicad_net(w["net"]) for t in tr)
        assert not [v for v in doc["vias"] if v["of"] == w["id"] and np.hypot(*np.subtract(v["xy"], pin["xy"])) < 0.3]
