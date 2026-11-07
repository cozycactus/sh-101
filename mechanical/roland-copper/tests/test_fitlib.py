"""tools/fitlib.py: Task 12b generators that turn local fitting rules into adaptations.json entries.

Covered: parsing copper blocks, KiCad 10 block text, the edit log (remove / add / re-net with the same uuid,
deterministic uuids, an item added by one rule and changed by a later one), cutting a track at a keep-out,
local narrowing, the grid router (B.Cu detour, F.Cu with two vias when B.Cu is blocked and no via or F.Cu
inside a frame, clearances held), connectivity by net, and adapt.apply on the result.  Fix round 1: the audit
trail (a deleted or reshaped re-netted base block is the deleting op's entry; copper derived from new copper stays
with the op that made it; every entry reverts on its own) and replaying an earlier window's entries frozen.
The frame stub disc and B.Cu-before-F.Cu at every width are pilot12b rules (tests/test_pilot12b.py).
"""
import math
import pathlib
import sys

import pytest
from shapely.geometry import LineString, Point, box

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import adapt  # noqa: E402
import fitlib  # noqa: E402


def seg(u, x0, y0, x1, y1, net="", layer="B.Cu", w=0.6):
    return (f'\n\t(segment\n\t\t(start {x0} {y0})\n\t\t(end {x1} {y1})\n\t\t(width {w})\n'
            f'\t\t(layer "{layer}")\n\t\t(net "{net}")\n\t\t(uuid "{u}")\n\t)')


def via(u, x, y, net=""):
    return (f'\n\t(via\n\t\t(at {x} {y})\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers "F.Cu" "B.Cu")\n'
            f'\t\t(net "{net}")\n\t\t(uuid "{u}")\n\t)')


def zone(u, pts, net=""):
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'\n\t(zone\n\t\t(net "{net}")\n\t\t(layer "B.Cu")\n\t\t(uuid "{u}")\n\t\t(hatch edge 0.5)\n'
            f'\t\t(connect_pads yes\n\t\t\t(clearance 0.4)\n\t\t)\n\t\t(min_thickness 0.25)\n'
            f'\t\t(polygon\n\t\t\t(pts\n\t\t\t\t{xy}\n\t\t\t)\n\t\t)\n\t)')


BASE = ('(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n\t(net 0 "")\n\t(net 1 "A")\n\t(net 2 "B")'
        + seg("s-1", 0, 0, 10, 0, "A") + seg("s-2", 10, 0, 10, 5, "A") + seg("s-3", 0, 3, 10, 3, "")
        + seg("s-4", 0, 8, 4, 8, "B", "F.Cu", 1.0) + via("v-1", 4, 8, "B")
        + zone("z-1", [(20, 0), (30, 0), (30, 10), (20, 10)], "B")
        + '\n\t(embedded_fonts no)\n)\n')


def pad(ref, num, net, x, y, r=0.85, drill=1.0):
    return fitlib.Pad(uuid=f"pad-{ref}-{num}", ref=ref, num=num, net=net, at=(x, y),
                      shapes={ly: Point(x, y).buffer(r, 32) for ly in ("F.Cu", "B.Cu")}, drill=drill, npth=False)


# --- parsing and block text ----------------------------------------------------------------------------------

def test_parse_items():
    items = fitlib.parse_copper(BASE)
    assert set(items) == {"s-1", "s-2", "s-3", "s-4", "v-1", "z-1"}
    s = items["s-1"]
    assert (s.kind, s.a, s.b, s.w, s.layer, s.net) == ("segment", (0.0, 0.0), (10.0, 0.0), 0.6, "B.Cu", "A")
    assert items["s-4"].layer == "F.Cu" and items["s-4"].w == 1.0
    v = items["v-1"]
    assert (v.kind, v.at, v.size, v.drill, v.net) == ("via", (4.0, 8.0), 0.6, 0.3, "B")
    z = items["z-1"]
    assert z.kind == "zone" and z.net == "B" and z.layer == "B.Cu" and len(z.outline) == 4


def test_block_text_round_trip():
    items = fitlib.parse_copper(BASE)
    for u in ("s-1", "s-4", "v-1"):
        blk = fitlib.block_text(items[u])
        assert blk in BASE                                   # same bytes as KiCad wrote them
    z = fitlib.renet_zone_text(items["z-1"].text, "A")
    assert '(net "A")' in z and '(net "B")' not in z and z.count("(uuid \"z-1\")") == 1


# --- edit log -> adaptations ----------------------------------------------------------------------------------

def test_editor_remove_add_renet_and_apply():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("E-1", "netless_multinet", (5, 3)):
        ed.renet("s-3", "A")
    with ed.op("E-2", "conflict", (10, 2)):
        ed.remove("s-2")
        n = ed.add_seg((10, 0), (12, 2), 0.5, "B.Cu", "A")
        v = ed.add_via((12, 2), "A")
    ad = ed.adaptations()
    assert [e["id"] for e in ad] == ["E-1", "E-2"]
    assert ad[0]["remove"] == ["s-3"] and '(uuid "s-3")' in ad[0]["add"][0] and '(net "A")' in ad[0]["add"][0]
    assert ad[1]["remove"] == ["s-2"] and len(ad[1]["add"]) == 2
    assert all(k in ad[1] for k in ("id", "where", "reason", "remove", "add"))
    out = adapt.apply(BASE, ad)
    again = fitlib.Editor(BASE, pads=[], seed="t")
    with again.op("E-1", "netless_multinet", (5, 3)):
        again.renet("s-3", "A")
    with again.op("E-2", "conflict", (10, 2)):
        again.remove("s-2")
        assert again.add_seg((10, 0), (12, 2), 0.5, "B.Cu", "A") == n       # deterministic uuids
        assert again.add_via((12, 2), "A") == v
    assert adapt.apply(BASE, again.adaptations()) == out
    items = fitlib.parse_copper(out)
    assert items["s-3"].net == "A" and "s-2" not in items and items[n].w == 0.5


def test_editor_later_rule_changes_an_added_item():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("E-1", "conflict", (0, 0)):
        n = ed.add_seg((0, 1), (10, 1), 0.6, "B.Cu", "A")
    with ed.op("E-2", "original_geometry", (5, 1)):
        ed.narrow(n, 0.4, 0.6, 0.3)                          # changes E-1's segment
    ad = ed.adaptations()                                    # fix round 1: new copper stays with its op (E-1),
    assert [e["id"] for e in ad] == ["E-1"] and len(ad[0]["add"]) == 3 and ad[0]["also"] == ["E-2"]   # E-2 noted
    out = adapt.apply(BASE, ad)
    ws = sorted(round(i.w, 3) for i in fitlib.parse_copper(out).values() if i.kind == "segment" and i.a[1] == 1)
    assert ws == [0.3, 0.6, 0.6]


def test_editor_refuses_unknown_and_double_remove():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("E-1", "x", (0, 0)):
        with pytest.raises(KeyError):
            ed.remove("nope")
        ed.remove("s-1")
        with pytest.raises(KeyError):
            ed.remove("s-1")
    with pytest.raises(ValueError):
        ed.remove("s-2")                                      # outside an op


# --- cut and narrow -------------------------------------------------------------------------------------------

def test_cut_segment_at_keepout():
    keep = Point(5, 0).buffer(1.0)
    parts = fitlib.cut_outside((0, 0), (10, 0), keep)
    assert [(round(a[0], 3), round(b[0], 3)) for a, b in parts] == [(0, 4.0), (6.0, 10)]
    assert fitlib.cut_outside((0, 0), (10, 0), Point(50, 50).buffer(1)) == [((0, 0), (10, 0))]
    assert fitlib.cut_outside((4.5, 0), (5.5, 0), keep) == []


def test_editor_cut_at_pad():
    p = pad("RV1", "1", "B", 5, 0)
    ed = fitlib.Editor(BASE, pads=[p], seed="t")
    with ed.op("C-1", "part_pinout", (5, 0)):
        new = ed.cut_at("s-1", p.shapes["B.Cu"].buffer(fitlib.CLEAR + 0.3 + fitlib.SAFE))
    assert len(new) == 2
    for u in new:
        s = ed.items[u]
        assert s.net == "A" and s.w == 0.6
        assert LineString([s.a, s.b]).buffer(0.3).distance(p.shapes["B.Cu"]) >= fitlib.CLEAR - 1e-6


def test_narrow_splits_three():
    parts = fitlib.narrow_parts((0, 0), (10, 0), 0.6, 3.0, 5.0, 0.3)
    assert [(round(a[0], 3), round(b[0], 3), w) for a, b, w in parts] == [(0, 3.0, 0.6), (3.0, 5.0, 0.3), (5.0, 10, 0.6)]
    parts = fitlib.narrow_parts((0, 0), (10, 0), 0.6, 0.0, 10.0, 0.3)
    assert len(parts) == 1 and parts[0][2] == 0.3


# --- router ---------------------------------------------------------------------------------------------------

def _clear(path_items, obstacles, w):
    for it in path_items:
        if it[0] == "seg":
            sh = LineString([it[1], it[2]]).buffer(w / 2)
            for o in obstacles.get(it[3], []):
                assert sh.distance(o) >= fitlib.CLEAR - 0.02


def test_router_bcu_detour():
    obst = {"B.Cu": [box(4, -3, 6, 1.0)], "F.Cu": []}
    r = fitlib.Router(box(-1, -4, 11, 4), res=0.05)
    r.block("B.Cu", obst["B.Cu"][0], fitlib.CLEAR + 0.25)
    r.source_point("B.Cu", (0, 0))
    r.target_point("B.Cu", (10, 0))
    res = r.solve(w=0.5)
    assert res is not None and res["vias"] == []
    assert all(s[3] == "B.Cu" for s in res["segs"])
    _clear([("seg", a, b, ly) for a, b, ly in [(s[0], s[1], s[3]) for s in res["segs"]]], obst, 0.5)
    assert res["segs"][0][0] == (0, 0) and res["segs"][-1][1] == (10, 0)


def test_router_fcu_hop_with_vias_outside_frame():
    wall = box(4.5, -4, 5.5, 4)                         # B.Cu wall across the box: B.Cu alone cannot pass
    frame = box(3, -4, 7, 1.0)                          # no F.Cu and no via inside the frame
    r = fitlib.Router(box(-1, -4, 11, 4), res=0.05, f_cost=3.0, via_cost=2.0)
    r.block("B.Cu", wall, fitlib.CLEAR + 0.25)
    r.block("F.Cu", frame, 0.25)
    r.block_via(frame, 0.3)
    r.source_point("B.Cu", (0, 0))
    r.target_point("B.Cu", (10, 0))
    res = r.solve(w=0.5)
    assert res is not None and len(res["vias"]) == 2
    assert all(not frame.buffer(0.3).contains(Point(v)) for v in res["vias"])
    for a, b, w, ly in res["segs"]:
        if ly == "F.Cu":
            assert LineString([a, b]).buffer(w / 2).distance(frame) >= 0.25 - 0.02


def test_router_no_path():
    r = fitlib.Router(box(-1, -1, 11, 1), res=0.05)
    r.block("B.Cu", box(4, -2, 6, 2), 0.0)
    r.block("F.Cu", box(4, -2, 6, 2), 0.0)
    r.source_point("B.Cu", (0, 0))
    r.target_point("B.Cu", (10, 0))
    assert r.solve(w=0.5) is None


# --- connectivity ---------------------------------------------------------------------------------------------

def test_components_by_net():
    pa, pb = pad("R1", "1", "A", 0, 0), pad("R1", "2", "A", 10, 5)
    ed = fitlib.Editor(BASE, pads=[pa, pb], seed="t")
    comps = fitlib.components(ed, "A")
    assert len(comps) == 1 and {"pad-R1-1", "pad-R1-2", "s-1", "s-2"} <= comps[0]
    with ed.op("X", "conflict", (5, 0)):
        ed.cut_at("s-1", Point(5, 0).buffer(0.5))
    comps = fitlib.components(ed, "A")
    assert len(comps) == 2
    pc, pd = pad("R2", "1", "B", 0, 8), pad("R2", "2", "B", 25, 5)
    ed2 = fitlib.Editor(BASE, pads=[pc, pd], seed="t")
    assert len(fitlib.components(ed2, "B")) == 2               # F.Cu track + via, and the zone with R2.2


# --- fix round 1: audit attribution, replay of earlier windows ---------------------------------------------------

def test_deleting_a_renetted_base_block_is_the_deleting_ops_entry():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("NET-1", "netless_multinet", (5, 3)):
        ed.renet("s-3", "A")
    with ed.op("DEL-1", "netless_multinet", (5, 3)):
        ed.remove("s-3")
    ad = ed.adaptations()
    assert [e["id"] for e in ad] == ["DEL-1"]                 # the re-net left nothing; the deletion is DEL-1's
    assert ad[0]["remove"] == ["s-3"] and ad[0]["add"] == []
    out = adapt.apply(BASE, ad)
    assert "s-3" not in fitlib.parse_copper(out)
    assert adapt.revert(out, ad[0], BASE) == BASE              # revertible on its own


def test_cutting_a_renetted_base_block_moves_its_removal():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("NET-1", "netless_multinet", (5, 3)):
        ed.renet("s-3", "A")
        ed.renet("s-1", "B")
    with ed.op("CUT-1", "part_pinout", (5, 3)):
        parts = ed.cut_at("s-3", Point(5, 3).buffer(0.5))
    ad = {e["id"]: e for e in ed.adaptations()}
    assert ad["NET-1"]["remove"] == ["s-1"]
    assert ad["CUT-1"]["remove"] == ["s-3"] and len(ad["CUT-1"]["add"]) == 2
    assert all(ed.items[u].net == "A" for u in parts)


def test_replay_earlier_window_frozen():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("W1-A", "conflict", (10, 2)):
        ed.remove("s-2")
        n = ed.add_seg((10, 0), (12, 2), 0.5, "B.Cu", "A")
    first = ed.adaptations()
    ed2 = fitlib.Editor(BASE, pads=[], seed="t2")
    ed2.replay(first)
    assert n in ed2.items and "s-2" not in ed2.items
    with ed2.op("W2-A", "conflict", (0, 0)):
        with pytest.raises(fitlib.Frozen):
            ed2.remove(n)
        ed2.remove("s-1")
    assert [e["id"] for e in ed2.adaptations(own_only=True)] == ["W2-A"]
    full = ed2.adaptations()
    assert full[0] == first[0] and adapt.apply(BASE, full) == adapt.apply(BASE, first + [full[1]])


def test_reshaping_new_copper_stays_with_the_entry_that_cut_the_base():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("CUT-1", "part_pinout", (5, 0)):
        parts = ed.cut_at("s-1", Point(5, 0).buffer(0.5))
    with ed.op("NARROW-1", "original_geometry", (2, 0)):
        ed.narrow(parts[0], 0.2, 0.8, 0.3)
    ad = ed.adaptations()
    assert [e["id"] for e in ad] == ["CUT-1"]                   # one entry: base s-1 -> everything derived from it
    assert ad[0]["remove"] == ["s-1"] and len(ad[0]["add"]) == 4 and ad[0]["also"] == ["NARROW-1"]
    out = adapt.apply(BASE, ad)
    assert adapt.revert(out, ad[0], BASE) == BASE


# --- fix round 2 (review 2, R60) -----------------------------------------------------------------------------------

def test_restore_base_undoes_a_renet():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("NET-1", "netless_multinet", (5, 3)):
        ed.renet("s-3", "A")
        ed.renet("s-1", "B")
    ed.restore_base("s-3")
    assert ed.items["s-3"].net == "" and fitlib.block_text(ed.items["s-3"]) in BASE
    ad = ed.adaptations()
    assert ad[0]["remove"] == ["s-1"] and len(ad[0]["add"]) == 1


def test_no_edit_is_filed_under_a_replayed_entry():
    ed = fitlib.Editor(BASE, pads=[], seed="t")
    with ed.op("W1-A", "conflict", (10, 2)):
        n = ed.add_seg((10, 0), (12, 2), 0.5, "B.Cu", "A")
    ed2 = fitlib.Editor(BASE, pads=[], seed="t2")
    ed2.replay(ed.adaptations())
    with ed2.op("W2-A", "conflict", (0, 0)):
        with pytest.raises(fitlib.Frozen):
            ed2.renet(n, "B")
        with pytest.raises(fitlib.Frozen):
            ed2.narrow(n, 0.2, 0.8, 0.3)
    assert ed2.adaptations(own_only=True) == []
    with ed2.op("W1-A", "conflict", (0, 0)):                     # an earlier window's id: this window's own entry
        ed2.add_seg((0, 0), (1, 1), 0.3, "B.Cu", "A")
    assert [e["id"] for e in ed2.adaptations(own_only=True)] == ["W1-A#t2"]   # not dropped, not merged


def test_renet_a_netless_zone_puts_the_net_line_in():
    """Task 12c: a net-less zone has no (net ...) line; re-netting it must add one where KiCad writes it (union 60's
    zone kept no net in the text before), and parse_copper reads the net back; net "" takes it out again."""
    z = ('\n\t(zone\n\t\t(layer "B.Cu")\n\t\t(uuid "z-9")\n\t\t(hatch edge 0.5)\n\t\t(polygon\n\t\t\t(pts\n'
         '\t\t\t\t(xy 0 0) (xy 1 0) (xy 1 1)\n\t\t\t)\n\t\t)\n\t)')
    t = fitlib.renet_zone_text(z, "GNDPWR")
    assert t.startswith('\n\t(zone\n\t\t(net "GNDPWR")\n\t\t(layer "B.Cu")')
    (it,) = fitlib.parse_copper("(kicad_pcb" + t + "\n)").values()
    assert it.net == "GNDPWR"
    assert fitlib.renet_zone_text(t, "") == z
