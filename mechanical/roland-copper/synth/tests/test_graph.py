"""Task 9a: copper topology (sc.graph.build): skeleton of the joined mask with filled holes, pads as protected nodes,
journal of every pruned spur, chains through junctions, early nets = copper components.

Synthetic masks (bool, region frame); 1 px = sc.geom.MM_PX mm.  Tracks are drawn as exact rectangles (bar), pads as
discs with a paper drill dot.
"""
import json
import math
import pathlib

import cv2
import numpy as np
import pytest
from skimage.morphology import skeletonize

from sc import geom, graph

SYNTH = pathlib.Path(__file__).resolve().parents[1]
MM = 1 / geom.MM_PX                                      # px per mm


def px(v_mm):
    return v_mm * MM


def bar(m, a, b, w_px):
    """Exact rectangle of width w_px from a to b (x, y), drawn into bool mask m."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = (b - a) / np.hypot(*(b - a))
    n = np.array([-d[1], d[0]]) * w_px / 2
    poly = np.array([a + n, b + n, b - n, a - n])
    img = m.astype(np.uint8)
    cv2.fillPoly(img, [np.round(poly * 16).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=4)
    m |= img.astype(bool)
    return m


def disc(m, c, r_px, hole_px=0.0):
    img = m.astype(np.uint8)
    cv2.circle(img, (int(round(c[0] * 16)), int(round(c[1] * 16))), int(round(r_px * 16)), 1, -1, shift=4)
    m |= img.astype(bool)
    if hole_px:
        yy, xx = np.mgrid[:m.shape[0], :m.shape[1]]
        m &= ~(np.hypot(xx - c[0], yy - c[1]) <= hole_px)
    return m


def pad(pid, c, tol_mm=0.15, status="hole", origin=(0, 0)):
    return {"id": pid, "px": [c[0] + origin[0], c[1] + origin[1]], "tol_px": px(tol_mm), "status": status}


def run(m, pads=(), origin=(0, 0), **kw):
    return graph.build(m, origin=origin, pads=list(pads), **kw)


def chains_ending(g, kind):
    return [c for c in g["chains"] if any(e["kind"] == kind for e in c["ends"])]


def pad_chains(g, pid):
    return [c for c in g["chains"] if any(e.get("pad") == pid for e in c["ends"])]


# ---- plan item 2: the branch to a pad is not pruned ---------------------------------------------------------------

def _pad_beside_track():
    """Pad 1.6 mm (drill dot 0.4 mm) sitting beside a 0.5 mm track and joined to it: the skeleton runs from the track
    into the pad centre as a short side branch, which the spur rule (L <= 1.5 r + 3 px) alone would prune."""
    m = np.zeros((120, 260), bool)
    bar(m, (10, 60), (250, 60), px(0.5))
    c = (130.0, 60 - px(0.95))
    disc(m, c, px(0.8), hole_px=px(0.2))
    return m, c


def test_branch_to_pad_is_pruned_without_protection():
    """Control case: without the pad the branch is a spur, so the protected test below means something."""
    m, c = _pad_beside_track()
    g = run(m)
    assert g["stats"]["spurs_pruned"] >= 1
    assert any(math.dist(s["tip_px"], c) < px(0.5) for s in g["spurs"])
    assert len(g["chains"]) == 1


def test_branch_to_pad_is_not_pruned():
    m, c = _pad_beside_track()
    g = run(m, [pad("P1", c)])
    assert not any(math.dist(s["tip_px"], c) < px(1.5) for s in g["spurs"])
    assert all(not s["to_pad"] for s in g["spurs"])
    p = g["pads"][0]
    assert p["node"] is not None and g["nodes"][p["node"]]["deg"] >= 1
    assert pad_chains(g, "P1")
    assert g["stats"]["spurs_pruned_to_pad"] == 0


def test_short_track_to_hidden_pad_is_kept():
    """A pad hidden under ink (no copper at its centre, predicted position): the 0.5 mm track stops 0.4 mm short of
    it.  The branch is protected and ends on the pad."""
    m = np.zeros((120, 260), bool)
    bar(m, (10, 60), (250, 60), px(1.2))
    c = (130.0, 60 - px(0.6) - px(0.9))                  # the branch would reach 0.5 mm into the hidden pad
    bar(m, (130, 60), (130, c[1] + px(0.4)), px(0.5))
    g0 = run(m)
    assert any(abs(s["tip_px"][0] - 130) < 3 for s in g0["spurs"])          # unprotected: pruned
    g = run(m, [pad("U1.3", c, tol_mm=0.3, status="predicted")])
    assert not any(abs(s["tip_px"][0] - 130) < 3 for s in g["spurs"])
    assert pad_chains(g, "U1.3")
    assert g["pads"][0]["comp_by"] == "nearest"


def test_every_pruned_spur_is_in_the_journal():
    m = np.zeros((100, 300), bool)
    bar(m, (10, 50), (290, 50), px(0.6))
    for x in (60, 120, 180, 240):                         # bumps on both sides: skeleton spurs
        disc(m, (x, 50 + (4.5 if x % 120 else -4.5)), 3.5)
    g = run(m)
    assert g["stats"]["spurs_pruned"] == len(g["spurs"]) >= 4
    for s in g["spurs"]:
        for k in ("id", "tip_px", "junction_px", "len_px", "threshold_px", "reason", "to_pad", "nearest_pad",
                  "path_px", "comp", "iteration"):
            assert k in s
        assert s["len_px"] <= s["threshold_px"]
    # every skeleton pixel that disappeared lies on a journalled spur path
    raw = skeletonize(np.pad(graph.fill_holes(m, ())[0], 1))[1:-1, 1:-1]
    gone = raw & ~g["skeleton"]
    on = np.zeros_like(gone)
    for s in g["spurs"]:
        p = np.round(np.asarray(s["path_px"])).astype(int)
        on[p[:, 1], p[:, 0]] = True
    assert gone.any() and not (gone & ~cv2.dilate(on.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)).any()
    assert len(g["chains"]) == 1


# ---- junctions: two branches >= 145 deg and widths within 35 % make one chain, the third ends on it ---------------

def _star(arms, size=240):
    """arms [(angle deg, width px)] from the centre, 8 mm long each."""
    m = np.zeros((size, size), bool)
    c = np.array([size / 2, size / 2])
    for ang, w in arms:
        d = np.array([math.cos(math.radians(ang)), -math.sin(math.radians(ang))])
        bar(m, c - d * w / 2, c + d * px(8), w)
    disc(m, c, max(w for _, w in arms) / 2)
    return m


def _junction_chains(g):
    j = [n for n in g["nodes"] if n["kind"] == "junction"]
    assert len(j) == 1
    return j[0], g["chains"]


def test_t_junction_through_chain_and_third_ends_on_it():
    m = _star([(0, 5), (180, 5), (270, 5)])
    g = run(m)
    j, ch = _junction_chains(g)
    assert len(ch) == 2 and g["stats"]["through_joins"] == 1
    through = [c for c in ch if all(e["kind"] == "tip" for e in c["ends"])]
    branch = [c for c in ch if any(e["kind"] == "junction" for e in c["ends"])]
    assert len(through) == 1 and len(branch) == 1
    e = [e for e in branch[0]["ends"] if e["kind"] == "junction"][0]
    assert e["node"] == j["id"] and e["on_chain"] == [through[0]["id"]]


@pytest.mark.parametrize("ang,joined", [(155, True), (150, True), (140, False), (120, False)])
def test_branch_angle_rule(ang, joined):
    m = _star([(0, 5), (ang, 5), (ang / 2 + 180, 5)])
    g = run(m)
    _junction_chains(g)
    assert (g["stats"]["through_joins"] == 1) is joined
    assert len(g["chains"]) == (2 if joined else 3)


@pytest.mark.parametrize("w2,joined", [(6, True), (7, True), (9, False), (3, False)])
def test_branch_width_rule(w2, joined):
    """widths 5 px against w2: |dw| / max <= 0.35 joins (5 vs 7: 0.29; 5 vs 9: 0.44; 5 vs 3: 0.40)."""
    m = _star([(0, 5), (180, w2), (270, 4)])
    g = run(m)
    assert (g["stats"]["through_joins"] == 1) is joined


def test_cross_gives_two_through_chains():
    m = _star([(0, 5), (90, 5), (180, 5), (270, 5)])
    g = run(m)
    assert g["stats"]["through_joins"] == 2 and len(g["chains"]) == 2


def test_y_junction_without_pair_ends_three_chains():
    m = _star([(90, 5), (210, 5), (330, 5)])
    g = run(m)
    j, ch = _junction_chains(g)
    assert len(ch) == 3 and all(any(e["kind"] == "junction" for e in c["ends"]) for c in ch)
    assert g["stats"]["junctions"]["deg3"] == 1 and g["stats"]["junctions"]["no_pair"] == 1


# ---- pads are protected nodes ---------------------------------------------------------------------------------------

def test_pad_on_a_through_track_splits_it():
    m = np.zeros((100, 300), bool)
    bar(m, (10, 50), (290, 50), px(0.6))
    disc(m, (150, 50), px(0.8), hole_px=px(0.2))
    g = run(m, [pad("R5.1", (150, 50))])
    p = g["pads"][0]
    assert g["nodes"][p["node"]]["kind"] == "pad" and g["nodes"][p["node"]]["deg"] == 2
    assert len(g["chains"]) == 2 and len(pad_chains(g, "R5.1")) == 2
    assert not any(n["kind"] == "ring" for n in g["nodes"])            # the drill hole is filled


def test_pad_at_a_junction_is_not_passed_through():
    m = _star([(0, 5), (180, 5), (270, 5)])
    g = run(m, [pad("X1", (120, 120))])
    assert g["stats"]["through_joins"] == 0 and len(g["chains"]) == 3
    assert len(pad_chains(g, "X1")) == 3


def test_pad_capture_stays_in_its_own_copper():
    m = np.zeros((120, 300), bool)
    bar(m, (10, 40), (150, 40), px(0.5))                 # track A ends on the pad
    c = (150.0, 40.0)
    disc(m, c, px(0.8), hole_px=px(0.2))
    bar(m, (10, 40 + px(1.6)), (290, 40 + px(1.6)), px(0.5))   # track B 1.6 mm below, not joined (gap ~0.35 mm)
    g = run(m, [pad("P", c, tol_mm=0.5)])
    assert len(pad_chains(g, "P")) == 1
    b = [ch for ch in g["chains"] if not any(e.get("pad") == "P" for e in ch["ends"])]
    assert len(b) == 1 and all(e["kind"] == "tip" for e in b[0]["ends"])
    assert len(g["nets"]) == 2


def test_ribbon_finger_pad_by_mask_within_tolerance():
    """Ribbon pads: a finger 1.2 mm wide; the pad point is the tick estimate, 0.45 mm off the finger's top; two
    fingers 2.5 mm apart stay two pads on two nets."""
    m = np.zeros((140, 160), bool)
    tops = []
    for k in range(2):
        x = 50 + k * px(2.5)
        bar(m, (x, 20), (x, 120), px(1.2))
        tops.append((x, 20 + px(0.6)))
    pads = [pad(f"wpad-{k + 1}", (x + px(0.25), y + px(0.37)), tol_mm=0.5, status="ribbon_tick")
            for k, (x, y) in enumerate(tops)]
    g = run(m, pads)
    for p in g["pads"]:
        assert p["node"] is not None and p["comp"] and len(pad_chains(g, p["id"])) == 1
    assert g["pads"][0]["comp"] != g["pads"][1]["comp"]
    assert not g["spurs"] or all(not s["to_pad"] for s in g["spurs"])


def test_pad_without_any_copper_is_an_isolated_protected_node():
    m = np.zeros((80, 200), bool)
    bar(m, (10, 40), (190, 40), px(0.5))
    g = run(m, [pad("NC", (100, 10), tol_mm=0.3, status="predicted")])
    p = g["pads"][0]
    assert p["comp"] is None and p["comp_by"] is None and g["nodes"][p["node"]]["deg"] == 0
    assert len(g["chains"]) == 1


# ---- pours, contested places, nets, region ------------------------------------------------------------------------

def test_track_into_pour_is_kept_and_ends_on_the_pour():
    m = np.zeros((120, 300), bool)
    m[20:100, 180:290] = True                            # pour (a 2 mm disc fits)
    bar(m, (20, 60), (182, 60), px(0.5))
    bar(m, (100, 60), (100, 60 - px(0.5)), px(0.5))       # a real tiny spur elsewhere
    g = run(m)
    ends = [e for c in g["chains"] for e in c["ends"]]
    assert any(e["kind"] == "pour" for e in ends)
    assert len(g["pours"]) == 1 and g["pours"][0]["comp"] == g["chains"][0]["comp"]


def test_contested_place_marks_edges_and_either_outcome_works():
    m = np.zeros((100, 300), bool)
    bar(m, (10, 50), (140, 50), px(0.6))
    bar(m, (160, 50), (290, 50), px(0.6))
    bar(m, (60, 85), (240, 85), px(0.6))                 # far from the place: not contested
    ink = np.zeros_like(m)
    ink[44:57, 140:160] = True                           # the ink piece that Task 8 left for review
    review = [{"id": "rv-boundary-150-50", "pieces": [[150, 50]], "at": [150, 50]}]
    g = run(m, review=review, ink_left=ink)
    ce = [e for e in g["edges"] if e["contested"]]
    assert ce and all(e["contested"] == ["rv-boundary-150-50"] for e in ce)
    far = [e for e in g["edges"] if abs(np.mean(np.asarray(e["path_px"])[:, 1]) - 85) < 3]
    assert far and not far[0]["contested"]
    cm = g["contested"][0]
    assert cm["id"] == "rv-boundary-150-50" and len(cm["comps"]) == 2
    g2 = run(m | ink)                                    # the other outcome: the piece is copper
    assert len(g2["nets"]) == 2 and len(g["nets"]) == 3
    key = lambda e: tuple(np.round(np.asarray(e["path_px"])[[0, -1]].ravel()).astype(int))   # noqa: E731
    assert {key(e) for e in g["edges"] if not e["contested"]} <= {key(e) for e in g2["edges"]}


def test_same_graph_anywhere_on_the_page():
    m = _star([(0, 5), (180, 5), (270, 5)])
    c = (120.0, 120.0 - px(3))
    g0 = run(m, [pad("A", c)])
    g1 = run(m, [pad("A", c, origin=(1000, 2000))], origin=(1000, 2000))
    assert len(g0["edges"]) == len(g1["edges"]) and g0["stats"]["through_joins"] == g1["stats"]["through_joins"]
    for e0, e1 in zip(g0["edges"], g1["edges"]):
        assert np.allclose(np.asarray(e0["path_px"]) + (1000, 2000), e1["path_px"])
    assert np.allclose(np.asarray(g0["nodes"][g0["pads"][0]["node"]]["px"]) + (1000, 2000),
                       g1["nodes"][g1["pads"][0]["node"]]["px"])


def test_early_nets_are_copper_components():
    m = np.zeros((100, 300), bool)
    bar(m, (10, 30), (290, 30), px(0.5))
    bar(m, (10, 70), (290, 70), px(0.5))
    bar(m, (150, 30), (150, 70), px(0.5))
    bar(m, (10, 92), (100, 92), px(0.5))
    g = run(m, [pad("a", (12, 30)), pad("b", (288, 70)), pad("c", (12, 92))])
    assert len(g["nets"]) == 2
    by = {p["id"]: p["comp"] for p in g["pads"]}
    assert by["a"] == by["b"] != by["c"]
    assert sorted(len(n["pads"]) for n in g["nets"]) == [1, 2]


def test_merge_pads_sources():
    """A Roland hole, the part pin matched to it and a wire pad 0.4 mm away are one pad; a predicted pin far from any
    hole is a pad of its own with its status kept."""
    holes = [{"id": "c1", "px": [100.0, 100.0], "status": "hole"}]
    pins = [{"id": "R1.1", "px": [100.5, 100.2], "hole": "c1", "status": "ok", "kind": "hole"},
            {"id": "R1.2", "px": [140.0, 100.0], "hole": None, "status": "partial", "kind": "scan_peak"}]
    wires = [{"id": "wpad-13", "px": [100.0 + px(0.4), 100.0], "status": "estimate", "tol_mm": 0.15}]
    out = graph.merge_pads(holes, pins, wires)
    assert len(out) == 2
    a = [p for p in out if p["hole"] == "c1"][0]
    assert a["pins"] == ["R1.1"] and a["wires"] == ["wpad-13"] and a["px"] == [100.0, 100.0]
    b = [p for p in out if p["pins"] == ["R1.2"]][0]
    assert b["hole"] is None and b["status"].startswith("predicted") and b["pin_status"] == ["partial/scan_peak"]


def test_params_json_mirrors_graph_params():
    d = json.loads((SYNTH / "data" / "params.json").read_text())
    for k, v in graph.PARAMS.items():
        assert d[k] == v, k


# ---- added after the first run: pours are forced nodes (see the report) -------------------------------------------

def test_track_across_a_pour_ends_on_it_from_both_sides():
    m = np.zeros((120, 320), bool)
    m[25:95, 130:200] = True                             # pour 8.5 x 8.5 mm
    bar(m, (10, 60), (310, 60), px(0.5))
    g = run(m)
    pour_ends = [e for c in g["chains"] for e in c["ends"] if e["kind"] == "pour"]
    assert len(g["chains"]) == 2 and len(pour_ends) == 2 and g["stats"]["through_joins"] == 0
    for c in g["chains"]:                                # the end on the pour lies on the pour edge, not its centre
        assert min(abs(c["pts_px"][0][0] - 130), abs(c["pts_px"][-1][0] - 199)) < 3 or \
            min(abs(c["pts_px"][-1][0] - 130), abs(c["pts_px"][0][0] - 199)) < 3


def test_a_round_2mm_pad_is_not_a_pour():
    m = np.zeros((100, 200), bool)
    bar(m, (10, 50), (100, 50), px(0.5))
    disc(m, (100, 50), px(1.1), hole_px=px(0.25))
    g = run(m, [pad("P", (100, 50))])
    assert not g["pours"] and g["nodes"][g["pads"][0]["node"]]["deg"] == 1


def test_short_tip_at_a_pour_edge_is_a_journalled_spur():
    m = np.zeros((120, 300), bool)
    m[20:100, 100:200] = True
    bar(m, (200, 60), (200 + 4, 60), px(0.5))           # a 0.5 mm bump on the pour edge
    g = run(m)
    assert all(s["at"] in ("junction", "pour edge") for s in g["spurs"])
    assert not [c for c in g["chains"] if c["role"] == "track" and any(e["kind"] == "tip" for e in c["ends"])]


def test_pad_stub_and_pad_in_pour_are_not_tracks():
    m = np.zeros((120, 300), bool)
    m[20:100, 150:260] = True                            # pour
    disc(m, (150, 60), px(0.8), hole_px=px(0.2))         # pad on the pour edge
    bar(m, (40, 30), (100, 30), px(0.5))
    a = np.zeros_like(m)
    cv2.ellipse(a.view(np.uint8), (100, 30), (int(px(1.2)), int(px(0.7))), 0, 0, 360, 1, -1)
    m |= a                                               # an oval pad at the end of a track: the oval leaves a stub
    g = run(m, [pad("A", (150, 60)), pad("B", (100 - px(0.2), 30))])
    roles = {c["role"] for c in g["chains"]}
    assert "pad_pour" in roles
    assert all(c["role"] in ("track", "pad_stub", "pad_pour") for c in g["chains"])
