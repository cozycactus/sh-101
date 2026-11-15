"""Task 11: nets of the copper (pad nets from the netlist, propagation over the copper graph, conflicts, connectivity
equal to the netlist, J jumpers).  Plan item 6: two nets on one piece of copper is a conflict, never a majority vote."""
import json
import pathlib

import pytest

from sc import nets

SYNTH = pathlib.Path(__file__).resolve().parents[1]
WORK = SYNTH / "work"


def pad(pid, keys, piece, xy=(0.0, 0.0)):
    return {"id": pid, "keys": list(keys), "piece": piece, "xy": list(xy)}


NETLIST = {"A": ["R1.1", "R2.1", "R3.1", "P5.1"], "B": ["R1.2", "R4.1"], "C": ["R2.2", "R3.2"],
           "D": ["R4.2", "RV1.2"]}


# ---- pad keys and nets -------------------------------------------------------------------------------------------

def test_pad_keys_map_to_netlist_pins():
    assert nets.pin_key("wpad-12") == "P12.1"
    assert nets.pin_key("RV1.2#1") == "RV1.2"
    assert nets.pin_key("RV1.2#2") == "RV1.2"
    assert nets.pin_key("U6.38") == "U6.38"


def test_pad_nets_from_the_netlist():
    p2n = nets.pin_to_net(NETLIST)
    pn = nets.pad_nets([pad("a", ["wpad-5"], 1), pad("b", ["RV1.2#1"], 2), pad("c", [], 3), pad("d", ["X9.1"], 4)],
                       p2n)
    assert pn["a"]["nets"] == ["A"] and pn["b"]["nets"] == ["D"]
    assert pn["c"]["nets"] == [] and pn["c"]["keys"] == []
    assert pn["d"]["nets"] == [] and pn["d"]["missing"] == ["X9.1"]      # a pin the netlist does not know: listed


# ---- plan item 6: two nets on one piece is a conflict -------------------------------------------------------------

def test_two_nets_on_one_piece_is_a_conflict_not_a_majority():
    pads = [pad("p1", ["R1.1"], 7), pad("p2", ["R2.1"], 7), pad("p3", ["R3.1"], 7), pad("p4", ["R1.2"], 7)]
    r = nets.propagate(pads, nets.pin_to_net(NETLIST), pieces=[7])
    grp = r["groups"][r["piece_group"][7]]
    assert grp["status"] == "conflict"
    assert grp["net"] is None                              # three pads of A do not outvote one pad of B
    assert sorted(grp["nets"]) == ["A", "B"]
    assert grp["nets"]["B"] == ["p4"]
    assert r["counts"]["conflicts"] == 1


def test_net_propagates_over_pieces_and_links():
    pads = [pad("p1", ["R1.1"], 1), pad("p2", [], 2), pad("p3", ["R2.1"], 3)]
    links = [{"id": "J1", "a": 1, "b": 2, "kind": "jumper"}, {"id": "J2", "a": 2, "b": 3, "kind": "jumper"}]
    r = nets.propagate(pads, nets.pin_to_net(NETLIST), pieces=[1, 2, 3, 4], links=links)
    g = r["groups"]
    assert g[r["piece_group"][2]]["net"] == "A"            # the bare piece between gets the net through the links
    assert r["piece_group"][1] == r["piece_group"][3]
    assert g[r["piece_group"][4]]["status"] == "none"      # a piece without pads and links: no net
    assert r["counts"]["no_net"] == 1


def test_conflict_on_one_piece_versus_extra_connection_through_a_link():
    p2n = nets.pin_to_net(NETLIST)
    pads = [pad("p1", ["R1.1"], 1), pad("p2", ["R1.2"], 2)]
    r = nets.propagate(pads, p2n, pieces=[1, 2], links=[{"id": "J9", "a": 1, "b": 2, "kind": "jumper"}])
    grp = r["groups"][r["piece_group"][1]]
    assert grp["status"] == "conflict" and grp["kind"] == "extra"       # each piece alone is clean: the link joins
    assert grp["links"] == ["J9"]
    pads = [pad("p1", ["R1.1"], 1), pad("p2", ["R1.2"], 1)]
    r = nets.propagate(pads, p2n, pieces=[1])
    assert r["groups"][r["piece_group"][1]]["kind"] == "piece"        # two nets on one piece of copper


# ---- connectivity equal to the netlist (pairs of pads) -----------------------------------------------------------

def _clean():
    pads = [pad("a1", ["R1.1"], 1), pad("a2", ["R2.1"], 1), pad("a3", ["wpad-5"], 1),
            pad("b1", ["R1.2"], 2), pad("b2", ["R4.1"], 2),
            pad("c1", ["R2.2"], 3), pad("c2", ["R3.2"], 3)]
    return pads


def test_connectivity_equal_when_copper_matches_the_netlist():
    p2n = nets.pin_to_net(NETLIST)
    r = nets.propagate(_clean(), p2n, pieces=[1, 2, 3])
    eq = nets.equivalence(r, p2n, scope=None)
    assert eq["opens"] == [] and eq["extra"] == []
    assert eq["pairs"]["same_net_connected"] == 3 + 1 + 1
    assert eq["pairs"]["open"] == 0 and eq["pairs"]["extra"] == 0
    assert eq["equal"]


def test_synthetic_open_is_found():
    p2n = nets.pin_to_net(NETLIST)
    pads = _clean()
    pads[2]["piece"] = 9                                 # P5 on its own copper: net A is cut
    r = nets.propagate(pads, p2n, pieces=[1, 2, 3, 9])
    eq = nets.equivalence(r, p2n)
    assert not eq["equal"]
    assert [o["net"] for o in eq["opens"]] == ["A"]
    assert eq["pairs"]["open"] == 2                      # P5-R1.1, P5-R2.1
    assert len(eq["opens"][0]["parts"]) == 2


def test_synthetic_short_is_found():
    p2n = nets.pin_to_net(NETLIST)
    r = nets.propagate(_clean(), p2n, pieces=[1, 2, 3], links=[{"id": "s", "a": 2, "b": 3, "kind": "jumper"}])
    eq = nets.equivalence(r, p2n)
    assert not eq["equal"]
    assert eq["pairs"]["extra"] == 2 * 2                 # every B pad with every C pad
    assert sorted(eq["extra"][0]["nets"]) == ["B", "C"]
    assert r["counts"]["conflicts"] == 1


def test_scope_and_exceptions():
    p2n = nets.pin_to_net(NETLIST)
    pads = _clean()
    pads[2]["piece"] = 9
    r = nets.propagate(pads, p2n, pieces=[1, 2, 3, 9])
    # pins outside the scope (e.g. a part that is not placed) are not compared
    eq = nets.equivalence(r, p2n, scope=lambda k: not k.startswith("P"))
    assert eq["equal"]
    # a recorded exception (D2 / D5 / D6 / power) takes the pins out of the comparison and is listed
    exc = [{"id": "D9", "pins": ["P5.1"], "why": "test"}]
    eq = nets.equivalence(r, p2n, exceptions=exc)
    assert eq["equal"] and eq["excepted"] == ["D9"]


def test_pin_not_on_the_board_is_listed_not_compared():
    p2n = nets.pin_to_net(NETLIST)
    r = nets.propagate(_clean()[:-1], p2n, pieces=[1, 2, 3])          # R3.2 has no pad
    eq = nets.equivalence(r, p2n)
    assert "R3.2" in eq["pins_without_pad"]
    assert eq["equal"]


# ---- J jumpers ---------------------------------------------------------------------------------------------------

def test_jumper_verdicts_by_nets():
    p2n = nets.pin_to_net(NETLIST)
    pads = [pad("a1", ["R1.1"], 1), pad("a2", ["R2.1"], 2), pad("b1", ["R1.2"], 3)]
    base = nets.propagate(pads, p2n, pieces=[1, 2, 3, 4])
    js = [{"id": "j-open", "piece_a": 1, "piece_b": 2}, {"id": "j-short", "piece_a": 1, "piece_b": 3},
          {"id": "j-bare", "piece_a": 3, "piece_b": 4}, {"id": "j-same", "piece_a": 1, "piece_b": 1},
          {"id": "j-none", "piece_a": 4, "piece_b": None}]
    v = {j["id"]: nets.jumper_verdict(j, base) for j in js}
    assert v["j-open"]["verdict"] == "J" and v["j-open"]["why"] == "closes an open of A"
    assert v["j-short"]["verdict"] == "not J"                     # it would join A and B
    assert v["j-bare"]["verdict"] == "J"                          # a bare piece gets B through it
    assert v["j-same"]["verdict"] == "not J"                      # both ends on one piece: nothing to connect
    assert v["j-none"]["verdict"] == "unclear"


def test_jumper_ends_need_a_hole_and_flag_two_pads_closer_than_1mm():
    pads = [{"id": "h1", "xy": [0.0, 0.0], "hole": "h1", "piece": 1},
            {"id": "h2", "xy": [10.0, 0.0], "hole": "h2", "piece": 2},
            {"id": "h3", "xy": [10.0, 0.8], "hole": "h3", "piece": 2},
            {"id": "q1", "xy": [0.0, 20.0], "hole": None, "piece": 5}]
    e = nets.jumper_ends({"a": [0.05, 0.0], "b": [10.0, 0.05]}, pads)
    assert e["a"]["pad"] == "h1" and e["a"]["via"] is False
    assert e["b"]["pad"] == "h2" and e["b"]["close_pads"] == ["h3"]        # second pad 0.8 mm away: flagged
    e = nets.jumper_ends({"a": [0.0, 19.9], "b": [5.0, 5.0]}, pads)
    assert e["a"]["pad"] == "q1" and e["a"]["via"] is True                 # pad without a Roland hole: a via there
    assert e["b"]["pad"] is None and e["b"]["via"] is True                 # end on bare copper: a via


# ---- vector copper graph (tracks, arcs, pads, zones) -------------------------------------------------------------

def test_vector_pieces_follow_touching_copper():
    els = [{"id": "t1", "type": "seg", "start": [0, 0], "end": [5, 0], "width_mm": 0.5},
           {"id": "t2", "type": "arc", "start": [5, 0], "mid": [7, 2], "end": [9, 0], "width_mm": 0.5},
           {"id": "t3", "type": "seg", "start": [9.3, 0.1], "end": [12, 0], "width_mm": 0.4},      # overlaps t2's end
           {"id": "t4", "type": "seg", "start": [0, 3], "end": [5, 3], "width_mm": 0.5}]           # 2.5 mm away
    pads = [{"id": "p1", "xy": [12.2, 0.0], "d": 1.6}, {"id": "p2", "xy": [-5, -5], "d": 1.6}]
    zones = [{"id": "z1", "outline": [[-1, 2.6], [1, 2.6], [1, 4], [-1, 4]], "holes": []}]
    pc = nets.vector_pieces(els, pads, zones)
    assert pc["t1"] == pc["t2"] == pc["t3"] == pc["p1"]
    assert pc["t4"] == pc["z1"] != pc["t1"]
    assert pc["p2"] not in (pc["t1"], pc["t4"])


# ---- inputs ------------------------------------------------------------------------------------------------------

def test_lock_check(tmp_path):
    canon = {"nets": {"A": ["R1.1"]}, "parts": {"R1": ["1k", "R"]}}
    lock = {"orig": {"netlist_sha256": nets.canonical_sha(canon), "nets": 1, "parts": 1}}
    nets.check_lock(canon, lock, "orig")
    with pytest.raises(ValueError):
        nets.check_lock({"nets": {"A": ["R1.2"]}, "parts": canon["parts"]}, lock, "orig")


def test_params_json_mirrors_nets_params():
    p = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in nets.PARAMS.items():
        assert k in p, k
        assert p[k] == (list(v) if isinstance(v, tuple) else v), k


# ---- the board (after a run of python -m sc.nets) ----------------------------------------------------------------

@pytest.mark.skipif(not (WORK / "nets.json").exists(), reason="python -m sc.nets not run")
def test_board_nets_document():
    d = json.loads((WORK / "nets.json").read_text())
    lock = json.loads((SYNTH / "data" / "netlists.lock").read_text())
    assert d["netlist"]["sha256"] == lock["orig"]["netlist_sha256"]
    assert d["frame"] == "roland_mm"
    pieces = {p["id"]: p for p in d["pieces"]}
    for pid, el in d["elements"].items():                 # every copper element sits on a piece with a status
        assert el["piece"] in pieces, pid
    for p in d["pieces"]:
        assert p["status"] in ("net", "conflict", "none")
        assert (p["net"] is not None) == (p["status"] == "net")
    c = json.loads((WORK / "conflicts.json").read_text())
    assert c["counts"]["conflicts"] == sum(1 for p in d["groups"] if p["status"] == "conflict")
