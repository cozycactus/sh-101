"""Task 13a (copper): class rules for the whole board -- the drawn J at the sheet's jumper pitch (sc.nets), the
400 ppi check of Task 8's boundary pieces (sc.joins), the drill-hole rule of the wide stitches (sc.stitch)."""
from sc import nets


def _pad(pid, keys, piece):
    return {"id": pid, "keys": list(keys), "piece": piece, "xy": [0.0, 0.0]}


NETLIST = {"A": ["R1.1", "R2.1"], "B": ["R1.2", "R4.1"], "C": ["R3.1"]}


def _base():
    p2n = nets.pin_to_net(NETLIST)
    pads = [_pad("a1", ["R1.1"], 1), _pad("b1", ["R1.2"], 1),       # piece 1: conflict A / B
            _pad("a2", ["R2.1"], 2), _pad("c1", ["R3.1"], 3)]        # piece 2: A; piece 3: C; 4, 5: bare
    return nets.propagate(pads, p2n, pieces=[1, 2, 3, 4, 5])


def test_drawn_j_between_bare_pieces_is_taken_short_dashes_are_not():
    base = _base()
    j = {"piece_a": 4, "piece_b": 5}
    assert nets.jumper_verdict(dict(j, length_mm=10.0), base)["verdict"] == "J"
    assert nets.jumper_verdict(dict(j, length_mm=7.9), base)["verdict"] == "unclear"    # trimmer arrow length
    assert nets.jumper_verdict(j, base)["verdict"] == "unclear"


def test_drawn_j_into_a_conflict_only_without_a_new_net():
    base = _base()
    assert nets.jumper_verdict({"piece_a": 1, "piece_b": 2, "length_mm": 9.8}, base)["verdict"] == "J"   # A in {A, B}
    assert nets.jumper_verdict({"piece_a": 1, "piece_b": 4, "length_mm": 9.8}, base)["verdict"] == "J"   # bare
    assert nets.jumper_verdict({"piece_a": 1, "piece_b": 3, "length_mm": 9.8}, base)["verdict"] == "unclear"  # + C
    assert nets.jumper_verdict({"piece_a": 1, "piece_b": 2, "length_mm": 5.0}, base)["verdict"] == "unclear"


def test_two_nets_stay_not_j_at_any_length():
    base = _base()
    v = nets.jumper_verdict({"piece_a": 2, "piece_b": 3, "length_mm": 10.0}, base)
    assert v["verdict"] == "not J" and "would join" in v["why"]


# ---- sc.stitch: the drill-hole rule of the wide stitches records each rejection with the owner of the hole -----------

def test_wide_hole_rejection_is_recorded_with_its_side():
    import numpy as np
    from sc import stitch
    cu = np.zeros((90, 120), bool)
    ink = np.zeros_like(cu)
    cu[20:60, 5:115] = True                    # a pour band cut by a 7 px lead line (test_stitch geometry)
    ink[5:85, 56:63] = True
    cu &= ~ink
    holes = np.zeros_like(cu)
    holes[38:41, 50:53] = True                 # a drill hole in side A, 0.5 mm from the line
    cu &= ~holes
    m, recs, st = stitch.wide_stitches(cu, ~cu & ~ink & ~holes, holes=holes)
    assert recs == [] and st["wide_rejected"].get("hole") == 1
    (h,) = st["wide_hole_rejected"]
    assert h["hole_sides"] == ["A"] or h["hole_sides"] == ["B"]
    assert h["contact_mm"] > 0.5


# ---- sc.graph: curation holes_drop (a Task 3a hole that is no drill hole is no pad) ------------------------------------

def test_holes_drop_leaves_the_hole_out_of_the_pads():
    import pytest
    from sc import graph
    H = {"frame": "roland_mm", "holes": [{"id": "c1", "src_px": [10.0, 10.0], "src": "paper", "board": "synth"},
                                         {"id": "c2", "src_px": [30.0, 10.0], "src": "peak", "board": "synth"}]}
    holes, pins, wires, info = graph.load_pads(H, None, None, mm_to_px=lambda q: q,
                                               holes_drop=[{"id": "hd-c2", "hole": "c2", "why": "test"}])
    assert [h["id"] for h in holes] == ["c1"]
    assert [f["hole"] for f in info["_holes_drop"]] == ["c2"]
    with pytest.raises(ValueError):
        graph.load_pads(H, None, None, mm_to_px=lambda q: q, holes_drop=[{"id": "x", "hole": "c9"}])


# ---- the board after Task 13a ------------------------------------------------------------------------------------------

def test_board_pieces_record_why_a_boundary_piece_is_irrelevant():
    import json
    import pathlib
    p = pathlib.Path(__file__).resolve().parents[1] / "work" / "joins.json"
    if not p.exists():
        import pytest
        pytest.skip("python -m sc.joins not run")
    d = json.loads(p.read_text())
    bi = [q for q in d["pieces"] if q.get("boundary_irrelevant")]
    assert bi and all(q.get("irrelevant_why") in ("same", "bare") for q in bi)
    assert all(set(h["hole_sides"]) <= {"A", "B", "other", "none"} for h in d["stats"]["stitch"]["wide_hole_rejected"])
