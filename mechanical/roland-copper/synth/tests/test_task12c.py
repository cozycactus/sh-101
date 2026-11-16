"""Task 12c: hand J wires (sc.winboard.hand_wires) and the KiCad near-straight arc rule (tools/build_pcb.py)."""
import ast
import math
import pathlib

from sc import winboard as W

SYN = pathlib.Path(__file__).resolve().parents[1]


def _arc_rule():
    """arc_is_kicad_safe and ARC_R_MAX_MM from tools/build_pcb.py without importing pcbnew."""
    src = (SYN / "tools" / "build_pcb.py").read_text()
    mod = ast.parse(src)
    keep = [n for n in mod.body if (isinstance(n, ast.FunctionDef) and n.name == "arc_is_kicad_safe")
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "ARC_R_MAX_MM" for t in n.targets))]
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "build_pcb_arc", "exec"), ns)
    return ns["arc_is_kicad_safe"], ns["ARC_R_MAX_MM"]


def _arc(r, half_deg):
    a = math.radians(half_deg)
    return [r * math.sin(-a), r * (1 - math.cos(a))], [0.0, 0.0], [r * math.sin(a), r * (1 - math.cos(a))]


def test_arc_rule_keeps_ordinary_arcs():
    safe, rmax = _arc_rule()
    assert rmax == 1000.0
    for r, h in ((0.5, 80), (2.0, 30), (50.0, 2.0), (999.0, 0.3)):
        assert safe(*_arc(r, h)), (r, h)


def test_arc_rule_flattens_huge_and_degenerate_arcs():
    safe, _ = _arc_rule()
    assert not safe(*_arc(1001.0, 0.3))
    assert not safe(*_arc(1200.0, 0.25))           # the vco strip t0004.037 (r 1199.8, chord 10.7)
    assert not safe([0, 0], [1, 0], [2, 0])        # collinear
    assert not safe([0, 0], [1, 1], [0, 0])        # zero chord


def test_hand_wires_from_curation_links():
    pads = [{"id": "h1", "xy": [10.0, 10.0]}, {"id": "h2", "xy": [30.0, 10.0]}]
    cur = {"nets": [
        {"id": "w1", "kind": "link", "wire": True, "a": [10.1, 10.0], "b": [20.0, 10.0], "why": "dashed J"},
        {"id": "w2", "kind": "link", "wire": True, "a": [10.0, 10.0], "b": [29.8, 10.1]},
        {"id": "l3", "kind": "link", "a": [1, 1], "b": [2, 2]},                       # a net link, not a wire
        {"id": "x", "kind": "exception", "pins": ["R1.1"]}]}
    w = W.hand_wires(cur, pads)
    assert [j["id"] for j in w] == ["w1", "w2"]
    assert w[0]["verdict"] == "J" and w[0]["layer"] == "F.Cu" and w[0]["hand"]
    assert w[0]["via_needed"] == ["b"]              # a on hole h1 (0.1 mm), b on no hole
    assert w[1]["via_needed"] == []                 # both ends within WIRE_HOLE_MM of a hole
    assert W.hand_wires({}, pads) == []


def test_hand_wire_joins_pieces_in_connect():
    items = {"elements": [
        {"id": "t1.000", "type": "seg", "start": [0, 0], "mid": [1, 0], "end": [2, 0], "width_mm": 0.6, "comp": 1,
         "chain": 1},
        {"id": "t2.000", "type": "seg", "start": [0, 5], "mid": [1, 5], "end": [2, 5], "width_mm": 0.6, "comp": 2,
         "chain": 2}],
        "tapers": [], "zones": [],
        "pads": [{"id": "p1", "xy": [0, 0], "d": 1.2, "pin_nets": ["GND"], "keys": ["R1.1"]},
                 {"id": "p2", "xy": [2, 5], "d": 1.2, "pin_nets": ["GND"], "keys": ["R2.1"]}]}
    items["jumpers"] = W.hand_wires({"nets": [{"id": "w", "kind": "link", "wire": True, "a": [2, 0], "b": [0, 5]}]},
                                    items["pads"])
    conn = W.connect(items)
    assert not conn["opens"] and not conn["conflicts"]
    assert conn["jumpers"][0]["joined"]
