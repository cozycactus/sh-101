"""Task 12 (pilot 2): window boards, repairs by the schematic (R22: by Rev-A; R23: Roland copper is never moved -- only a
bridge or a cut without a question), DRC classification, scan evidence for repairs.  Synthetic copper; no KiCad."""
import math
import pathlib

import numpy as np
import pytest

from sc import fit, repair, winboard as W

SYNTH = pathlib.Path(__file__).resolve().parents[1]


def seg(eid, a, b, w=0.6, comp=1):
    a, b = list(map(float, a)), list(map(float, b))
    return {"id": eid, "type": "seg", "start": a, "mid": [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], "end": b,
            "width_mm": w, "comp": comp, "chain": None}


def pad(pid, xy, keys=(), nets=(), d=1.6):
    return {"id": pid, "xy": list(map(float, xy)), "d": d, "drill": 0.8, "comp": 1, "keys": list(keys),
            "pin_nets": list(nets)}


def items_of(elements=(), pads=(), zones=()):
    return {"elements": list(elements), "tapers": [], "zones": list(zones), "pads": list(pads), "jumpers": []}


# ---- piece geometry --------------------------------------------------------------------------------------------

def test_split_piece_keeps_arcs_arcs_and_marks_cut_ends():
    arc = {"id": "t1.000", "type": "arc", "start": [10.0, 0.0], "mid": [0.0, 10.0], "end": [-10.0, 0.0],
           "width_mm": 0.5}
    parts = repair.split_piece(arc, lambda p: p[0] < 5.0)          # cut away the start (x >= 5)
    assert len(parts) == 1
    sub, cs, ce = parts[0]
    assert cs and not ce and sub["type"] == "arc"
    c = np.array([0.0, 0.0])
    for k in ("start", "mid", "end"):
        assert math.hypot(*(np.asarray(sub[k]) - c)) == pytest.approx(10.0, abs=1e-6)
    assert sub["start"][0] == pytest.approx(5.0, abs=1e-6)


# ---- repairs ---------------------------------------------------------------------------------------------------

def test_cut_with_elements_trims_only_that_track_and_leaves_zones():
    zone = {"id": "pz1", "kind": "pour", "outline": [[-1, -1], [1, -1], [1, 1], [-1, 1]], "holes": [], "comp": 1}
    it = items_of([seg("t1.000", (-5, 0), (5, 0), w=0.4), seg("t2.000", (-5, 0.3), (5, 0.3), w=0.4)], zones=[zone])
    out, rows = repair.apply(it, [{"id": "r", "kind": "cut", "at": [0, 0], "r_mm": 0.12, "elements": ["t1.000"]}])
    ids = sorted(e["id"] for e in out["elements"])
    assert ids == ["t1.000~0", "t1.000~1", "t2.000"]                 # t2 untouched although inside the disc
    a = next(e for e in out["elements"] if e["id"] == "t1.000~0")
    b = next(e for e in out["elements"] if e["id"] == "t1.000~1")
    assert b["start"][0] - a["end"][0] == pytest.approx(2 * (0.12 + 0.2), abs=1e-3)   # axis gap 2 (r + w/2)
    assert out["zones"][0]["outline"] == zone["outline"]          # no zone touched
    assert rows[0]["move_mm"] == 0 and rows[0]["changed"] == 1


def test_cut_refuses_a_pad():
    it = items_of([seg("t1.000", (-5, 0), (5, 0))], pads=[pad("p1", (0.5, 0))])
    with pytest.raises(ValueError, match="meets pad"):
        repair.apply(it, [{"id": "r", "kind": "cut", "at": [0, 0], "r_mm": 0.2}])


def test_bridge_ends_reach_into_the_copper():
    out, rows = repair.apply(items_of(), [{"id": "b", "kind": "bridge", "a": [0, 0], "b": [1, 0], "width_mm": 0.6}])
    e = out["elements"][0]
    assert e["start"] == pytest.approx([-repair.BRIDGE_INTO_MM, 0]) and e["end"] == pytest.approx(
        [1 + repair.BRIDGE_INTO_MM, 0])
    assert rows[0]["added_mm"] == pytest.approx(1.0 + 2 * repair.BRIDGE_INTO_MM)     # track length, ends inside
    with pytest.raises(ValueError, match="width"):
        repair.apply(items_of(), [{"id": "b", "kind": "bridge", "a": [0, 0], "b": [1, 0], "width_mm": 0.55}])


@pytest.mark.parametrize("kind,ok", [("cut", True), ("bridge", True), ("narrow", False), ("shift", False),
                                     ("drop", False), ("pad_fix", False)])
def test_r23_only_cut_and_bridge_without_the_user(kind, ok):
    r = {"id": "x", "kind": kind, "a": [0, 0], "b": [1, 0], "offset_mm": [0.1, 0], "xy": [0, 0]}
    assert repair.check_limits(r)[0] is ok
    assert repair.check_limits(dict(r, user_ok=True, offset_mm=[0.1, 0]))[0] is True


def test_for_window_picks_its_records():
    cur = {"repairs": [{"id": "a", "window": "vco"}, {"id": "b", "window": "gap4"}, {"id": "c", "window": "*"}]}
    assert [r["id"] for r in repair.for_window(cur, "vco")] == ["a", "c"]
    assert len(repair.for_window(cur)) == 3


# ---- connectivity ----------------------------------------------------------------------------------------------

def test_connect_conflict_and_open():
    it = items_of([seg("t1.000", (0, 0), (10, 0)), seg("t2.000", (0, 5), (3, 5)), seg("t3.000", (6, 5), (9, 5))],
                  pads=[pad("a", (0, 0), ["R1.1"], ["A"]), pad("b", (10, 0), ["R2.1"], ["B"]),
                        pad("c", (0, 5), ["R3.1"], ["C"]), pad("d", (9, 5), ["R4.1"], ["C"])])
    conn = W.connect(it)
    assert len(conn["conflicts"]) == 1 and conn["conflicts"][0]["nets"] == ["A", "B"]
    meet = conn["conflicts"][0]["meets"]
    assert meet and all(sorted(m["nets"]) == ["A", "B"] for m in meet)
    assert set(conn["opens"]) == {"C"}
    assert conn["item_net"]["e:t2.000"] == "C" and conn["item_net"]["e:t3.000"] == "C"
    # a bridge (repair) closes the open, a cut separates the conflict
    rep = [{"id": "b", "kind": "bridge", "a": [3, 5], "b": [6, 5], "width_mm": 0.6},
           {"id": "c", "kind": "cut", "at": [5, 0], "r_mm": 0.2}]
    conn2 = W.connect(repair.apply(it, rep)[0])
    assert not conn2["conflicts"] and not conn2["opens"]


# ---- DRC classification ----------------------------------------------------------------------------------------

def _ctx_doc():
    it = items_of([seg("t1.000", (0, 0), (4, 0)), seg("t2.000", (6, 0), (9, 0)), seg("t3.000", (0, 3), (9, 3))],
                  pads=[pad("a", (0, 0), ["R1.1"], ["A"]), pad("b", (9, 0), ["R2.1"], ["A"])])
    conn = W.connect(it)
    doc = {"tracks": [dict(e, net=conn["item_net"]["e:" + e["id"]]) for e in it["elements"]], "zones": [],
           "footprints": [{"ref": "R1", "kind": "part", "pads": [{"num": "1", "xy": [0, 0], "d": 1.6, "id": "a"}]}]}
    ctx = {"keep": [-5, -5, 15, 10], "edge": [-6, -6, 16, 11], "ports": [], "refs": ["R1"]}
    return it, conn, doc, ctx


def test_classify_places_arcs_by_their_copper_not_their_pos():
    it, conn, doc, ctx = _ctx_doc()
    drc = {"violations": [{"type": "clearance", "severity": "error", "description": "Clearance",
                           "items": [{"uuid": "u1", "description": "Track (arc)", "pos": {"x": 932.0, "y": -2147.0}},
                                     {"uuid": "u3", "description": "Track", "pos": {"x": 1.0, "y": 3.0}}]}],
           "unconnected_items": [{"type": "unconnected_items", "severity": "error", "description": "Missing",
                                  "items": [{"uuid": "u1", "pos": {"x": 2.0, "y": 0.0}},
                                            {"uuid": "u2", "pos": {"x": 7.0, "y": 0.0}}]}],
           "schematic_parity": [{"type": "missing_footprint", "severity": "warning",
                                 "description": "Missing footprint R9 (x)", "items": []}]}
    uu = {"u1": "e:t1.000", "u2": "e:t2.000", "u3": "e:t3.000"}
    rows, summ = W.classify(drc, ctx, conn, doc, uu)
    assert rows[0]["where"] == "inside" and 0 <= rows[0]["place"][0] <= 4      # not "edge" from the arc centre
    assert rows[1]["where"] == "inside" and rows[1]["groups"][0] != rows[1]["groups"][1]   # a real open
    assert rows[2]["where"] == "outside"
    assert summ["inside_errors"] == 1 and summ["inside_unconnected"] == 1


def test_classify_unconnected_joined_outside_is_outside():
    it, conn, doc, ctx = _ctx_doc()
    it2 = dict(it, elements=it["elements"] + [seg("t9.000", (4, 0), (6, 0))])
    conn2 = W.connect(it2)
    drc = {"unconnected_items": [{"type": "unconnected_items", "severity": "error", "description": "Missing",
                                  "items": [{"uuid": "u1"}, {"uuid": "u2"}]}]}
    rows, summ = W.classify(drc, ctx, conn2, doc, {"u1": "e:t1.000", "u2": "e:t2.000"})
    assert rows[0]["where"] == "outside" and summ["inside_unconnected"] == 0


# ---- scan evidence and open candidates --------------------------------------------------------------------------

class _Look(W.ScanLook):
    """ScanLook on a synthetic raster, 0.1 mm per px, origin 0: column ranges of copper and ink."""

    def __init__(self, cu_cols=(), ink_cols=()):
        self.origin = np.array([0, 0])
        self.cu = np.zeros((200, 200), bool)
        self.ink = np.zeros((200, 200), bool)
        for a, b in cu_cols:
            self.cu[:, a:b] = True
        for a, b in ink_cols:
            self.ink[:, a:b] = True
        self.warp = None


@pytest.fixture
def identity_px(monkeypatch):
    monkeypatch.setattr(fit, "_mm_to_px", lambda warp, X, iters=4: np.asarray(X, float).reshape(-1, 2) * 10)


def test_scanlook_line_counts_paper_runs(identity_px):
    look = _Look(cu_cols=[(0, 30), (70, 200)], ink_cols=[(30, 50)])
    ev = look.line((1.0, 5.0), (9.0, 5.0))
    assert ev["copper"] > 0.5 and ev["ink"] > 0.1
    assert ev["paper_run_mm"] == pytest.approx(2.0, abs=0.15)
    assert look.disc((1.0, 5.0), 0.3)["copper"] == 1.0


def test_open_candidates_under_ink_paper_and_foreign(identity_px):
    look = _Look(cu_cols=[(0, 40), (45, 200)], ink_cols=[(40, 45)])          # ink at x 4.0-4.5 mm
    it = items_of([seg("t1.000", (1, 2), (4, 2)), seg("t2.000", (5, 2), (8, 2)),          # a break under the ink
                   seg("t3.000", (1, 8), (4, 8)), seg("t4.000", (6, 8), (8, 8)),            # apart, foreign between
                   seg("t5.000", (5, 6), (5, 10), comp=2)],
                  pads=[pad("a", (1, 2), ["R1.1"], ["A"]), pad("b", (8, 2), ["R2.1"], ["A"]),
                        pad("c", (1, 8), ["R3.1"], ["C"]), pad("d", (8, 8), ["R4.1"], ["C"]),
                        pad("e", (5, 10), ["R5.1"], ["E"])])
    conn = W.connect(it)
    gA = {str(conn["group"][conn["idx"][("p", p)]]): [p] for p in ("a", "b")}
    gC = {str(conn["group"][conn["idx"][("p", p)]]): [p] for p in ("c", "d")}
    res = W.open_candidates(conn, it, [{"net": "A", "groups": gA}, {"net": "C", "groups": gC}], [0, 0, 20, 20], look)
    a, c = res[0]["candidates"][0], res[1]["candidates"][0]
    assert a["verdict"] == "under_ink" and a["chosen"] and a["gap_mm"] == pytest.approx(0.4, abs=0.02)
    assert c["verdict"] == "foreign" and "E" in c["foreign"]


# ---- stray file of tools/make_rules_board.py ---------------------------------------------------------------------

def test_make_rules_board_writes_no_board_into_the_cwd():
    src = (SYNTH / "tools" / "make_rules_board.py").read_text()
    assert 'NewBoard("rules")' not in src and "NewBoard(str(path))" in src
