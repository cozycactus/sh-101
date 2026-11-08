"""tools/pilot12b.py: the Task 12b rule functions on small synthetic boards inside the pilot window.

Covered: narrow-instead-of-cut at a non-source pad, cut through a pad, kept pads left to narrowing, the
original-geometry narrowing (deficit taken by the wider track, never below MIN_W), the jumper_via rule (a via
on a foreign pad is removed and its F.Cu jumper shortened), dangling-stub pruning (a stub up to max_len = 2.5 mm
goes, a longer dead end stays whole, net-less copper only as a whole short piece), free ends, pad categories; fix round 1:
floating pieces (<= 2.5 mm deleted, longer kept), re-use of net-less original copper before routing, B.Cu at every
width before F.Cu, and on the real base: PTA bands at RV12, R51 at RV15.1, the audit trail; fix round 2: a kept
pad-less piece is linked only as a bridge to a pad or when it reaches out of the window (else recorded), no rule
re-fires on its own output, frozen copper of an earlier window is a fixed obstacle, prune at 2.5 mm, and the strip
x 300-345 builds on the real base after replaying the pilot.
"""
import collections
import math
import pathlib
import sys
from types import SimpleNamespace

from shapely.geometry import LineString, Point

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import fitlib as fl  # noqa: E402
import pilot12b as P  # noqa: E402


def seg(u, x0, y0, x1, y1, net="", layer="B.Cu", w=0.6):
    return (f'\n\t(segment\n\t\t(start {x0} {y0})\n\t\t(end {x1} {y1})\n\t\t(width {w})\n'
            f'\t\t(layer "{layer}")\n\t\t(net "{net}")\n\t\t(uuid "{u}")\n\t)')


def via(u, x, y, net=""):
    return (f'\n\t(via\n\t\t(at {x} {y})\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers "F.Cu" "B.Cu")\n'
            f'\t\t(net "{net}")\n\t\t(uuid "{u}")\n\t)')


def board(*blocks):
    return ('(kicad_pcb\n\t(version 20260206)\n\t(net 0 "")\n\t(net 1 "A")\n\t(net 2 "B")'
            + "".join(blocks) + '\n\t(embedded_fonts no)\n)\n')


def pad(ref, num, net, x, y, r=0.85, drill=1.0):
    return fl.Pad(uuid=f"pad-{ref}-{num}", ref=ref, num=num, net=net, at=(x, y),
                  shapes={ly: Point(x, y).buffer(r, 32) for ly in fl.LAYERS}, drill=drill, npth=False)


def cx_for(text, pads):
    ed = fl.Editor(text, pads, seed="t")
    return SimpleNamespace(ed=ed, pads=pads, padcat={p.uuid: P.category(p.ref) for p in pads},
                           log=collections.defaultdict(list), union={}, fps={}, links=[])


def gap(ed, u, geom):
    return ed.items[u].shape().distance(geom)


def test_category():
    assert P.category("RV12") == "replaced" and P.category("SW4") == "replaced" and P.category("D37") == "replaced"
    assert P.category("J20") == "connector" and P.category("J11") == "connector"
    assert P.category("H3") == "mount" and P.category("R175") == "kept" and P.category("C63") == "kept"


def test_nonsource_pad_narrow_when_enough():
    p = pad("RV12", "1", "B", 250, 190)                     # edge gap to the track: 1.5 - 0.3 - 0.85 = 0.35
    cx = cx_for(board(seg("s1", 240, 191.5, 260, 191.5, "A")), [p])
    P.cut_at_nonsource_pads(cx)
    segs = [it for it in cx.ed.items.values() if it.kind == "segment"]
    assert len(segs) == 3                                    # split, not cut: the path stays whole
    assert min(it.w for it in segs) >= fl.MIN_W
    assert all(it.shape().distance(p.shapes["B.Cu"]) >= fl.CLEAR - 1e-3 for it in segs)
    assert math.isclose(sum(math.dist(it.a, it.b) for it in segs), 20.0, abs_tol=1e-3)


def test_nonsource_pad_cut_through():
    p = pad("J11", "1", "B", 250, 190)
    cx = cx_for(board(seg("s1", 240, 190, 260, 190, "A")), [p])
    P.cut_at_nonsource_pads(cx)
    segs = [it for it in cx.ed.items.values() if it.kind == "segment"]
    assert len(segs) == 2
    assert all(it.shape().distance(p.shapes["B.Cu"]) >= fl.CLEAR for it in segs)
    assert [e["reason"] for e in cx.ed.adaptations()] == ["connector_shift"]


def test_kept_pad_is_left_to_narrowing():
    p = pad("R175", "1", "B", 250, 190)
    cx = cx_for(board(seg("s1", 240, 191.5, 260, 191.5, "A")), [p])
    P.cut_at_nonsource_pads(cx)
    assert set(cx.ed.items) == {"s1"}


def test_narrow_pass_wider_takes_deficit():
    cx = cx_for(board(seg("s1", 240, 190, 260, 190, "A", w=1.0), seg("s2", 245, 191.0, 255, 191.0, "B", w=0.4)), [])
    P.narrow_pass(cx)
    a = [it for it in cx.ed.items.values() if it.net == "A"]
    b = [it for it in cx.ed.items.values() if it.net == "B"]
    assert [round(it.w, 3) for it in b] == [0.4]             # the narrower one is not touched
    assert min(it.w for it in a) >= fl.MIN_W
    for x in a:
        assert x.shape().distance(b[0].shape()) >= fl.CLEAR - 1e-3


def test_via_pass_moves_jumper_off_a_foreign_pad():
    p = pad("RV13", "", "", 250, 214.9, r=1.25, drill=1.7)        # a lug without a net
    cx = cx_for(board(seg("j", 250.9, 205, 250.9, 214.9, "A", "F.Cu", 1.0), via("v", 250.9, 214.9, "A")), [p])
    P.via_pass(cx)
    assert "v" not in cx.ed.items
    jumps = [it for it in cx.ed.items.values() if it.kind == "segment"]
    assert len(jumps) == 1 and jumps[0].shape().distance(p.shapes["F.Cu"]) >= fl.CLEAR + 0.6 - 1e-3


def test_prune_short_stub_and_trim_long_dead_end():
    p1, p2 = pad("R1", "1", "A", 240, 190), pad("R1", "2", "A", 260, 190)
    text = board(seg("main", 240, 190, 260, 190, "A"), seg("stub", 250, 190, 250, 191, "A"),
                 seg("d1", 245, 190, 245, 195, "A"), seg("d2", 245, 195, 245, 200, "A"))
    cx = cx_for(text, [p1, p2])
    assert fl.Editor.__name__ and P.free_ends(cx.ed, cx.ed.items["stub"]) == [(250.0, 191.0)]
    P.prune_pass(cx, max_len=3.0)
    assert "stub" not in cx.ed.items and "main" in cx.ed.items
    assert "d1" in cx.ed.items and "d2" in cx.ed.items       # the 5 mm piece is longer than max_len: kept


def test_prune_keeps_a_segment_with_a_via_in_its_middle():
    p1 = pad("R1", "1", "A", 240, 190)
    text = board(seg("lane", 240, 190, 245, 190, "A"), via("v", 244, 190, "A"),
                 seg("hop", 244, 190, 244, 195, "A", "F.Cu"), seg("tail", 244, 195, 250, 195, "A", "F.Cu"))
    cx = cx_for(text, [p1])
    P.prune_pass(cx, max_len=3.0)
    assert {"lane", "v", "hop"} <= set(cx.ed.items)            # lane's free end is beyond the via: kept whole


def test_no_cut_and_no_via_move_at_parts_removed_in_5h():
    p = pad("J7", "53", "B", 250, 214.9)
    cx = cx_for(board(seg("s1", 240, 214.9, 260, 214.9, "A"), seg("j", 250.9, 205, 250.9, 214.9, "A", "F.Cu", 1.0),
                      via("v", 250.9, 214.9, "A")), [p])
    P.via_pass(cx)
    P.cut_at_nonsource_pads(cx)
    assert {"s1", "j", "v"} <= set(cx.ed.items) and cx.ed.adaptations() == []


def test_prune_netless_only_whole_short_pieces():
    text = board(seg("long1", 240, 180, 246, 180, ""), seg("long2", 246, 180, 252, 180, ""),
                 seg("deb1", 240, 185, 241, 185, ""), seg("deb2", 241, 185, 242, 185, ""))
    cx = cx_for(text, [])
    P.prune_pass(cx, max_len=3.0)
    assert {"long1", "long2"} <= set(cx.ed.items) and "deb1" not in cx.ed.items and "deb2" not in cx.ed.items


# --- fix round 1 (review 1, R58) ---------------------------------------------------------------------------------

import json  # noqa: E402

import pytest  # noqa: E402
from shapely.geometry import box  # noqa: E402

REAL = (ROOT / "work" / "t12" / "base.kicad_pcb").exists()


def _ncomp(cx, net):
    return len(fl.components(cx.ed, net))


def test_floating_pieces_short_deleted_long_kept_and_linked():
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R1", "2", "A", 240, 190)
    text = board(seg("main", 220, 190, 240, 190, "A"), seg("long", 224, 194, 229, 194, "A"),
                 seg("short", 234, 194, 235, 194, "A"))
    cx = cx_for(text, [p1, p2])
    P.connect_net(cx, "A")
    assert "short" not in cx.ed.items and "long" in cx.ed.items       # 1 mm debris goes, 5 mm original stays
    assert any(e["id"].startswith("DEL-stub-A-") for e in cx.ed.adaptations())
    assert [d["uuids"] for d in cx.log["dead_end"]] == [["long"]]       # R60: a dead end, left for 12c


def test_netless_lane_reused_before_routing():
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R2", "1", "A", 240, 190)
    cx = cx_for(board(seg("lane", 221.5, 190, 238.5, 190, "")), [p1, p2])
    P.connect_net(cx, "A")
    assert cx.ed.items["lane"].net == "A"                              # the original lane, same uuid, now net A
    assert len(cx.log["reuse"]) == 1 and cx.log["reuse"][0]["gap_a_mm"] <= 1.5   # end to pad centre
    new = [it for u, it in cx.ed.items.items() if u != "lane" and it.kind == "segment"]
    assert sum(math.dist(it.a, it.b) for it in new) < 3.0             # only the short missing pieces are new
    assert _ncomp(cx, "A") == 1


def test_router_bcu_at_every_width_before_fcu():
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R2", "1", "A", 230, 190)
    text = board(seg("w1", 225, 170, 225, 189.1, "B", w=0.5), seg("w2", 225, 190.9, 225, 210, "B", w=0.5))
    cx = cx_for(text, [p1, p2])                       # a 1.3 mm gap in a B.Cu wall: 0.3-0.4 mm fits, 0.6 does not
    got = P.route_pair(cx, "A", list(p1.shapes.items()), list(p2.shapes.items()), [0.6, 0.5, 0.4, 0.3])
    segs = [cx.ed.items[u] for u in got if cx.ed.items[u].kind == "segment"]
    assert segs and all(s.layer == "B.Cu" for s in segs) and not any(cx.ed.items[u].kind == "via" for u in got)
    assert max(s.w for s in segs) <= 0.4


@pytest.mark.skipif(not REAL, reason="frozen base not present")
def test_pta_rules_rv12_bands():
    cx = P.Ctx()
    P.pta_rules(cx)
    g = cx.pta["RV12"]
    for it in cx.ed.items.values():
        if it.kind != "segment" or it.layer != "B.Cu":
            continue
        if LineString([it.a, it.b]).intersects(g["bottom"].buffer(-0.01)):
            assert it.net in g["pin_nets"]["bottom"]                    # foreign lanes are cut out of the band
    term = {t["key"]: t for t in json.loads((ROOT / "work" / "replaced_nets.json").read_text())["terminals"]}
    for pin in ("1", "2"):
        hole = Point(term[f"RV12.{pin}"]["xy_board"])
        assert not any(it.kind == "segment" and LineString([it.a, it.b]).distance(hole) < 1.4 - 1e-3
                       for it in cx.ed.items.values())                 # old lands gone
    assert not any(it.kind == "zone" and not it.net and g["frame"].contains(Point(it.outline[0]))
                   for it in cx.ed.items.values())                      # the old centre land gone


@pytest.mark.skipif(not REAL, reason="frozen base not present")
def test_r51_rv15_drops_jumper_12_and_bar():
    cx = P.Ctx()
    P.r51_rv15(cx)
    (e,) = [x for x in cx.ed.adaptations() if x["id"] == "R51-RV15.1"]
    base = fl.parse_copper(cx.ed.base_text)
    kinds = collections.Counter((base[u].kind, base[u].layer) for u in e["remove"])
    assert kinds[("segment", "F.Cu")] == 1 and kinds[("via", "")] == 2 and kinds[("segment", "B.Cu")] >= 6
    assert all(base[u].net == "GNDPWR" for u in e["remove"]) and e["add"] == []


@pytest.mark.skipif(not (ROOT / "adaptations" / "pilot.json").exists(), reason="pilot list not built")
def test_pilot_list_audit_trail():
    ad = json.loads((ROOT / "adaptations" / "pilot.json").read_text())
    import re
    for e in ad:
        added = {re.search(r'\(uuid "([^"]+)"\)', b).group(1) for b in e["add"]}
        if e["id"].startswith(("NET-", "REUSE-")) and not e["id"].count("-a") and not e["id"].endswith("-b"):
            assert set(e["remove"]) <= added, e["id"]                   # a re-net never hides a deletion
    assert not any(e["id"].startswith("DEL-leaf") for e in ad)          # R58: no floating-leaf deletions


def test_router_fcu_enters_a_slider_frame_only_as_the_stub_into_its_pad():
    from shapely.geometry import Polygon
    ring = [(240, 160), (250, 160), (250, 200), (240, 200)]
    pin = pad("RV12", "1", "A", 245, 199)                             # 1 mm inside the frame bottom
    src = pad("R1", "1", "A", 245, 210)
    text = board(seg("wall", 230, 204, 260, 204, "B", w=1.0))        # B.Cu wall between them: F.Cu needed
    cx = cx_for(text, [pin, src])
    cx.fps = {"RV12": {"courtyard": [ring], "at": (245, 180)}}
    cx.frame = lambda ref: Polygon(cx.fps[ref]["courtyard"][0])
    got = P.route_pair(cx, "A", list(src.shapes.items()), list(pin.shapes.items()), [0.6], margin=4.0)
    assert got
    frame, disc = Polygon(ring), Point(245, 199).buffer(1.3)
    for u in got:
        it = cx.ed.items[u]
        if it.kind == "via":
            assert not frame.buffer(0.3).contains(Point(it.at))           # no via in or at the frame
        elif it.layer == "F.Cu":
            inside = LineString([it.a, it.b]).buffer(it.w / 2).intersection(frame)
            assert inside.is_empty or disc.buffer(it.w / 2 + 0.05).contains(inside)


def test_windows_registry_merge_keeps_earlier_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "ADIR", tmp_path)
    monkeypatch.setattr(P, "OUT", tmp_path / "adaptations.json")
    monkeypatch.setattr(P, "REGISTRY", tmp_path / "windows.json")
    first = [{"id": "A-1", "where": [0, 0], "reason": "conflict", "remove": ["x"], "add": []}]
    second = [{"id": "B-1", "where": [1, 1], "reason": "conflict", "remove": ["y"], "add": []}]
    P.register("pilot", P.PILOT)
    (tmp_path / "pilot.json").write_text(json.dumps(first))
    P.register("strip2", (300, 150, 350, 222))
    (tmp_path / "strip2.json").write_text(json.dumps(second))
    assert P.earlier_windows("strip2") == [first] and P.earlier_windows("pilot") == []
    assert P.merge() == first + second
    with pytest.raises(SystemExit):
        P.register("pilot", (0, 0, 1, 1))                            # a window keeps its box
    P.set_window(P.PILOT)


# --- fix round 2 (review 2, R60) ---------------------------------------------------------------------------------

def test_dead_end_piece_is_left_unlinked_and_recorded():
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R1", "2", "A", 230, 190)
    text = board(seg("main", 220, 190, 230, 190, "A"), seg("dead", 222, 194, 228, 194, "A"))
    cx = cx_for(text, [p1, p2])
    P.connect_net(cx, "A")
    assert "dead" in cx.ed.items and _ncomp(cx, "A") == 2           # kept, not linked
    assert [d["uuids"] for d in cx.log["dead_end"]] == [["dead"]]
    assert not any(e["id"].startswith("LINK") for e in cx.ed.adaptations())


def test_bridge_piece_is_linked():
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R2", "1", "A", 250, 190)
    cx = cx_for(board(seg("bridge", 222, 194, 248, 194, "A")), [p1, p2])
    P.connect_net(cx, "A")
    assert _ncomp(cx, "A") == 1 and not cx.log["dead_end"]


def test_piece_reaching_out_of_the_window_is_linked():
    p1 = pad("R1", "1", "A", 290, 190)
    cx = cx_for(board(seg("out", 292, 194, 299.8, 194, "A")), [p1])     # its east end is at the window edge
    P.connect_net(cx, "A")
    assert _ncomp(cx, "A") == 1 and not cx.log["dead_end"]


def test_cut_rule_does_not_refire_on_its_own_output():
    p = pad("J11", "1", "B", 250, 190)
    cx = cx_for(board(seg("s1", 240, 190, 260, 190, "A"), seg("s2", 240, 191.6, 260, 191.6, "A")), [p])
    P.cut_at_nonsource_pads(cx)
    before = cx.ed.adaptations()
    P.cut_at_nonsource_pads(cx)                                         # a second pass finds nothing to do
    assert cx.ed.adaptations() == before


def test_rules_skip_frozen_copper():
    p = pad("SW5", "", "", 250, 190, r=1.25)
    ed0 = fl.Editor(board(seg("s1", 240, 190, 260, 190, "A")), [p], seed="w1")
    with ed0.op("W1-x", "conflict", (245, 191)):
        ed0.add_seg((240, 191.5), (260, 191.5), 0.6, "B.Cu", "A")      # an earlier window's copper, 0.0 mm off
    cx = cx_for(board(seg("s1", 240, 190, 260, 190, "A")), [p])
    cx.ed.replay(ed0.adaptations())
    P.cut_at_nonsource_pads(cx)
    P.narrow_pass(cx)
    P.prune_pass(cx)
    own = cx.ed.adaptations(own_only=True)
    assert all(not (set(e["remove"]) & cx.ed.frozen) for e in own)
    assert cx.ed.adaptations()[0] == ed0.adaptations()[0]             # the replayed entry is unchanged


def test_prune_keeps_a_netless_piece_over_2_5_mm():
    cx = cx_for(board(seg("p1", 240, 185, 242.6, 185, "")), [])        # 2.6 mm
    P.prune_pass(cx)
    assert "p1" in cx.ed.items


@pytest.mark.skipif(not (REAL and (ROOT / "adaptations" / "pilot.json").exists()), reason="base or pilot list missing")
def test_strip_next_to_the_pilot_builds_after_replaying_it():
    pilot = json.loads((ROOT / "adaptations" / "pilot.json").read_text())
    try:
        cx = P.Ctx("strip-test", (300.0, 150.0, 345.0, 222.0), [pilot])
        P.run_rules(cx)
    finally:
        P.set_window(P.PILOT)
    full = cx.ed.adaptations()
    assert full[:len(pilot)] == pilot                                   # the pilot's entries, byte for byte
    own = cx.ed.adaptations(own_only=True)
    assert own and not ({e["id"] for e in own} & {e["id"] for e in pilot})
    frozen_or_pilot = {u for e in pilot for u in e["remove"]} | cx.ed.frozen
    assert all(not (set(e["remove"]) & frozen_or_pilot) for e in own)


# ------------------------------------------------------------------------------- Task 5h: rules after the rebuild
def test_narrow_pass_fixes_a_long_lane_beside_many_pieces():
    """An untouched other side is not 'done' for the round: a lane beside short pieces of another net (each
    0.38 mm away, equal widths; six pieces) gets every gap fixed, not four (the rounds limit hid the 5th one in the rebuild,
    J2-Pin_3 by J4-Pin_1 at the J2 row)."""
    pieces = [seg(f"p{k}", 210 + 4 * k, 180.98, 211 + 4 * k, 180.98, "B") for k in range(6)]
    cx = cx_for(board(seg("zlane", 208, 180, 236, 180, "A"), *pieces), [])
    P.narrow_pass(cx)
    a = [it for it in cx.ed.items.values() if it.net == "A"]
    for b in (it for it in cx.ed.items.values() if it.net == "B"):
        assert min(b.shape().distance(x.shape()) for x in a) >= fl.CLEAR - 1e-3, b.uuid
    assert not cx.log["narrow_unfixed"]


def test_route_pair_ends_with_a_wider_look():
    """R58 order kept (B.Cu at +4 / +8 mm, then F.Cu), then one last look at +12 mm - only for a link every
    narrower look failed."""
    got = P.attempts(4.0)
    assert got[:8] == [(f, zh, m) for f in (False, True) for zh in (True, False) for m in (4.0, 8.0)]
    assert got[8:] == [(True, True, 12.0), (True, False, 12.0)]
    assert P.attempts(4.0, allow_f=False)[-2:] == [(False, True, 12.0), (False, False, 12.0)]


def test_ripup_wanted_for_a_zone_net_only_at_a_slider_pin_pad():
    """A zone net's gap is re-tried by rip-up only when it ends on a slider pin pad of the net (the RV12.1 +5V drop);
    a closed gap never; a non-zone net always."""
    pin = pad("RV12", "1", "+5V", 220, 200, r=1.0)
    lug = pad("RV12", "", "", 224, 196, r=1.1, drill=1.7)
    other = pad("R1", "1", "+5V", 240, 200)
    text = board(seg("lane", 215, 190, 230, 190, "+5V"), seg("far", 232, 200, 238, 200, "+5V"),
                 seg("b1", 215, 205, 218, 205, "B"), seg("b2", 225, 205, 228, 205, "B"))
    text = text.replace('(net 2 "B")', '(net 2 "B")\n\t(net 3 "+5V")')
    cx = cx_for(text, [pin, lug, other])
    Pt = SimpleNamespace
    zones = {"+5V"}
    assert P.ripup_wanted(cx, "+5V", Pt(x=220, y=199), Pt(x=220, y=190.3), zones)          # pin pad <-> lane
    assert not P.ripup_wanted(cx, "+5V", Pt(x=230, y=190), Pt(x=232, y=200), zones)       # lane <-> lane
    assert not P.ripup_wanted(cx, "+5V", Pt(x=239.15, y=200), Pt(x=238, y=200), zones)    # a kept part's pad
    assert P.ripup_wanted(cx, "B", Pt(x=218, y=205), Pt(x=225, y=205), zones)             # a non-zone net
    assert not P.ripup_wanted(cx, "B", Pt(x=215, y=205), Pt(x=218, y=205), zones)         # closed: one piece


def test_link_order_pin_nets_first_in_the_pass_and_in_rip_up():
    """Rip-up links its victims again in the first pass's order: a slider's wiper (J2-Pin_3 at RV12) before the
    foreign J11 hops that would otherwise take the F.Cu under the frame first."""
    got = P.link_order({"Net-(J11-Pin_7)", "Net-(J2-Pin_3)", "+5V", "GNDPWR", "Net-(J11-Pin_3)"},
                       {"Net-(J2-Pin_3)", "+5V"}, {"+5V", "GNDPWR"})
    assert got == ["Net-(J2-Pin_3)", "+5V", "Net-(J11-Pin_3)", "Net-(J11-Pin_7)", "GNDPWR"]
    import inspect
    assert "link_order(" in inspect.getsource(P.rip_up) and "link_order(" in inspect.getsource(P.connect_pass)


# ------------------------------------------------------------------- Task 12c step 0 (R62 / R63, 5h review I1, M1, M2)
def _nets(text, *names):
    extra = "".join(f'\n\t(net {3 + k} "{n}")' for k, n in enumerate(names))
    return text.replace('(net 2 "B")', '(net 2 "B")' + extra)


def test_link_found_only_by_the_wider_look_is_taken_and_logged():
    """Fix 2 (behaviour): a wall on both layers that ends 9.5 mm beyond the gap - the +4 and +8 mm boxes see no way
    round it, the +12 mm look does; the link is laid, logged with its margin and length, and within the bound."""
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R2", "1", "A", 230, 190)
    text = board(seg("wb", 225, 180.5, 225, 199.5, "B", "B.Cu"), seg("wf", 225, 180.5, 225, 199.5, "B", "F.Cu"))
    cx = cx_for(text, [p1, p2])
    got = P.route_pair(cx, "A", list(p1.shapes.items()), list(p2.shapes.items()), [0.6, 0.5, 0.4, 0.3])
    assert got and _ncomp(cx, "A") == 1
    (rec,) = cx.log["links"]
    assert rec["margin"] == 12.0 and cx.log["wide_look"] == [rec]
    assert rec["len_mm"] > rec["straight_mm"] + 10                     # round the wall end, out and back
    assert rec["len_mm"] <= P.DETOUR_MAX_X * rec["straight_mm"] + P.DETOUR_MAX_ADD


def test_wider_look_detour_over_the_bound_is_refused_and_logged(monkeypatch):
    """Fix 2 bound (M1): the same detour with a tighter bound is not laid; it is logged as a rejected detour and
    the gap is reported as failed."""
    monkeypatch.setattr(P, "DETOUR_MAX_ADD", 5.0)
    monkeypatch.setattr(P, "DETOUR_MAX_X", 1.0)
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R2", "1", "A", 230, 190)
    text = board(seg("wb", 225, 180.5, 225, 199.5, "B", "B.Cu"), seg("wf", 225, 180.5, 225, 199.5, "B", "F.Cu"))
    cx = cx_for(text, [p1, p2])
    got = P.route_pair(cx, "A", list(p1.shapes.items()), list(p2.shapes.items()), [0.6])
    assert got is None and _ncomp(cx, "A") == 2
    assert cx.log["detour_rejected"] and cx.log["link_failed"]
    assert not any(it.kind == "segment" and it.net == "A" for it in cx.ed.items.values())


def _ripup_board():
    """A zone net's slider pin pad (+5V, RV16.1) whose drop to its lane is blocked by net B's first-pass link
    (B.Cu) and net C's F.Cu wall under it; plus a second +5V gap that no rip-up can close (a +5V pad under net C)."""
    pin = pad("RV16", "1", "+5V", 220, 200)
    src = pad("R1", "1", "+5V", 215, 190)                 # the lane's own pad: the lane is not a dead end
    iso = pad("R9", "1", "+5V", 232, 190)                 # buried under net C on both layers: never linked
    b1, b2 = pad("R2", "1", "B", 205, 195), pad("R3", "1", "B", 235, 195)
    text = board(seg("lane", 215, 190, 225, 190, "+5V"),
                 seg("cf", 207, 195, 233, 195, "C", "F.Cu"),
                 seg("cbx", 231, 190, 233, 190, "C", "B.Cu", w=2.4), seg("cfx", 231, 190, 233, 190, "C", "F.Cu", w=2.4))
    cx = cx_for(_nets(text, "+5V", "C"), [pin, src, iso, b1, b2])
    with cx.ed.op("LINK-B-first-pass", "conflict", (220, 195)):
        u = cx.ed.add_seg((205.0, 195.0), (235.0, 195.0), 0.6, "B.Cu", "B")
    cx.links.append({"net": "B", "uuids": [u], "geom": cx.ed.items[u].shape()})
    return cx, pin


def test_ripup_at_a_slider_pin_is_kept_when_another_gap_of_the_net_stays_open():
    """Fix 3 + I1 (behaviour): the +5V drop at RV16.1 fails in the first pass (B's link, C's F.Cu wall); rip-up takes
    B out, drops +5V on B.Cu and re-links B round the pin pad.  The attempt is kept although the net's other gap
    (R9.1, buried) stays open: the target gap closed and B has no more components than before."""
    cx, pin = _ripup_board()
    zones = {"+5V"}
    left = P.connect_net(cx, "+5V")
    assert left, "the drop must fail in the first pass"
    target = next((pa, pb) for net, pa, pb in left
                  if min(pin.shapes["B.Cu"].distance(pa), pin.shapes["B.Cu"].distance(pb)) < 0.05)
    assert P.ripup_wanted(cx, "+5V", *target, zones)
    P.rip_up(cx, "+5V", *target, exclude=zones)
    (rec,) = cx.log["ripup"]
    assert rec["kept"] is True and rec["victims"] == ["B"]
    assert P.gap_closed(cx, "+5V", *target)
    assert _ncomp(cx, "B") == 1                                        # B is linked again
    assert _ncomp(cx, "+5V") == 2                                      # only the buried R9.1 is still apart


def test_ripup_is_rolled_back_when_a_victim_ends_worse(monkeypatch):
    """The other half of the I1 rule: if a victim net ends with more components than before (here its first
    re-link is made to fail), the attempt is taken out - the +5V drop goes again - and the victim is linked again
    as in the first pass."""
    cx, pin = _ripup_board()
    left = P.connect_net(cx, "+5V")
    target = next((pa, pb) for net, pa, pb in left
                  if min(pin.shapes["B.Cu"].distance(pa), pin.shapes["B.Cu"].distance(pb)) < 0.05)
    real, calls = P.connect_net, collections.Counter()

    def flaky(cx_, net, *a, **k):
        calls[net] += 1
        if net == "B" and calls[net] == 1:
            return [("B", None, None)]                              # B's re-link inside the attempt fails
        return real(cx_, net, *a, **k)
    monkeypatch.setattr(P, "connect_net", flaky)
    P.rip_up(cx, "+5V", *target, exclude={"+5V"})
    (rec,) = cx.log["ripup"]
    assert rec["kept"] is False and rec["worse"] == ["B"]
    assert not P.gap_closed(cx, "+5V", *target)                        # the attempt's +5V drop is taken out
    assert _ncomp(cx, "B") == 1                                        # B linked again after the rollback


def test_slider_pin_nets_cover_ptl30_sliders():
    """R63: slider_pin_nets reads every slider in the window, not only the PTA3043 sites (cx.pta): PTL30 RV22's pin
    nets count; a slider outside the window does not."""
    pads = [pad("RV22", "1", "N1", 495.87, 206.7), pad("RV22", "2", "N2", 493.37, 206.7),
            pad("RV22", "3", "N2", 495.87, 166.7), pad("RV22", "", "", 498.37, 206.7),
            pad("RV11", "1", "FAR", 152.5, 207.1)]
    cx = cx_for(board(), pads)
    cx.fps = {"RV22": {"at": (495.9, 206.7)}, "RV11": {"at": (152.5, 208.5)}}
    try:
        P.set_window((470.0, 130.0, 563.0, 237.0))
        assert P.slider_pin_nets(cx) == {"N1", "N2"}
        assert P.link_order({"Z", "N1", "A"}, P.slider_pin_nets(cx), set()) == ["N1", "A", "Z"]
    finally:
        P.set_window(P.PILOT)


def test_sequential_windows_seam_edit_stays_in_the_earlier_entry_and_applies():
    """Task 12c seam rule (parked a): window A re-nets a lane that runs on past its box; window B cuts that part at
    a replaced part's pad.  The part inside A's box stays frozen; the outside part is cut by B, and the base block
    moves from A's re-net to B's cut, so the merged list applies with each base block changed once."""
    import adapt

    class C(P.Ctx):
        def __init__(self, cx):
            self.__dict__.update(cx.__dict__)
    text = board(seg("inA", 250, 190, 290, 190, ""), seg("out", 290, 190, 320, 190, ""),
                 seg("nA", 250, 180, 251, 180, "A"), seg("nB", 250, 175, 251, 175, "B"))   # nets in use
    p = pad("RV16", "1", "B", 310, 190)                         # a replaced part's pad on the lane, net B
    cx = C(cx_for(text, [p]))
    cx.name = cx.ed.window = "A"
    try:
        P.set_window((200.0, 150.0, 300.0, 222.0))
        with cx.ed.op("NET-uX", "netless_multinet", (270, 190)):
            for u in ("inA", "out"):
                cx.ed.renet(u, "A")
        cx.next_window("B", (300.0, 150.0, 400.0, 222.0))
        assert "inA" in cx.ed.frozen and "out" not in cx.ed.frozen
        P.cut_at_nonsource_pads(cx)
    finally:
        P.set_window(P.PILOT)
    a, b = cx.ed.window_entries("A"), cx.ed.window_entries("B")
    assert [e["id"] for e in a] == ["NET-uX"] and a[0]["remove"] == ["inA"]
    assert len(b) == 1 and b[0]["id"].startswith("CUT-RV16.1") and b[0]["remove"] == ["out"]
    assert all('(net "A")' in blk for blk in b[0]["add"]) and len(b[0]["add"]) == 2
    out = adapt.apply(text, a + b)                             # each base block changed by one entry
    assert out.count('(net "A")') == 4


def test_op_ids_of_a_later_window_get_its_suffix():
    ed = fl.Editor(board(seg("s", 0, 0, 1, 0, "A")), [], seed="t")
    ed.window = "A"
    with ed.op("RIPUP", "conflict", (0, 0)):
        ed.add_seg((0, 1), (1, 1), 0.6, "B.Cu", "A")
    ed.window = "B"
    with ed.op("RIPUP", "conflict", (0, 0)) as o:
        ed.add_seg((0, 2), (1, 2), 0.6, "B.Cu", "A")
    assert o["id"] == "RIPUP#B"
    assert [e["id"] for e in ed.window_entries("A")] == ["RIPUP"]
    assert [e["id"] for e in ed.window_entries("B")] == ["RIPUP#B"]


# ------------------------------------------------------------------------------------- Task 12c rules for the windows
def test_far_pair_with_pads_on_both_sides_is_routed_and_logged():
    """Parked b: two pad components 38 mm apart (> max_d 30) that no original lane joins get a router link, logged
    as a far link; before, the pair was never tried and stayed unconnected."""
    p1, p2 = pad("R1", "1", "A", 210, 190), pad("R2", "1", "A", 250, 190)
    cx = cx_for(board(), [p1, p2])
    assert P.connect_net(cx, "A") == [] and _ncomp(cx, "A") == 2     # not in the pass itself: after it
    P.connect_pass(cx, nets={"A"})
    assert _ncomp(cx, "A") == 1 and len(cx.log["far_links"]) == 1


def test_union_parts_cut_apart_are_reused_whole():
    """A net-less lane that a rule cut in two (one transfer union, a gap at a slider band) continues pad to pad only
    as a whole: it is re-netted whole, its ends are joined to the pads and its own gap is linked."""
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R2", "1", "A", 250, 190)
    cx = cx_for(board(seg("p1", 221.6, 190, 234, 190, ""), seg("p2", 237, 190, 248.4, 190, "")), [p1, p2])
    cx.union = {"p1": 7, "p2": 7}
    P.connect_pass(cx, nets={"A"})
    assert cx.ed.items["p1"].net == "A" and cx.ed.items["p2"].net == "A"
    assert any(r["parts"] == 2 for r in cx.log["reuse"])
    assert _ncomp(cx, "A") == 1


def test_dead_end_within_3_mm_of_its_net_is_linked():
    """A pad-less piece 1.4 mm from its lane is linked (cheaper than an unconnected item, U17A-C at 328, 175)."""
    p1, p2 = pad("R1", "1", "A", 220, 190), pad("R1", "2", "A", 230, 190)
    text = board(seg("main", 220, 190, 230, 190, "A"), seg("near", 222, 192, 228, 192, "A"))
    cx = cx_for(text, [p1, p2])
    P.connect_net(cx, "A")
    assert not cx.log["dead_end"] and _ncomp(cx, "A") == 1


def test_near_miss_at_a_pad_is_cut():
    """A track whose model gap to a non-source pad is 0.402 mm (KiCad measures less: the pad polygon is inscribed)
    is fixed; one at 0.41 (a rule's own output) is not touched."""
    p = pad("J4", "6", "B", 250, 190)                         # r 0.85
    y_near, y_ok = 190 + 0.85 + 0.402 + 0.35, 190 - (0.85 + 0.412 + 0.35)
    cx = cx_for(board(seg("s1", 240, y_near, 260, y_near, "A", w=0.7), seg("s2", 240, y_ok, 260, y_ok, "A", w=0.7)), [p])
    P.cut_at_nonsource_pads(cx)
    assert "s1" not in cx.ed.items and "s2" in cx.ed.items
    assert all(it.shape().distance(p.shapes["B.Cu"]) >= fl.CLEAR for it in cx.ed.items.values())


@pytest.mark.skipif(not REAL, reason="frozen base not present")
def test_r38_neck_cut_and_both_sides_netted():
    """R38: union 82's neck is removed; the P85 side becomes J6-Pin_3, the R197 side R197-Pad2, CLEAR apart."""
    from shapely.ops import unary_union
    try:
        cx = P.Ctx("t38", (480.0, 132.0, 563.0, 235.0))
        P.r38_neck(cx)
    finally:
        P.set_window(P.PILOT)
    mine = [it for it in cx.ed.items.values() if P._union_of(cx, it.uuid) == 82]
    a = [it for it in mine if it.net == "Net-(J6-Pin_3)"]
    b = [it for it in mine if it.net == "Net-(R197-Pad2)"]
    assert a and b and len(a) + len(b) == len(mine)
    assert unary_union([i.shape() for i in a]).distance(unary_union([i.shape() for i in b])) >= fl.CLEAR
    assert cx.log["r38"][0]["neck"] == ["fc9178b3"]


def test_chain_of_netless_pieces_split_by_silk_is_reused(monkeypatch):
    """Fix window: a lane split into two net-less unions by a legend (2.5 mm gap) joins two pads 60 mm apart only as
    a chain; both pieces take the net and the gaps between them and the pads are linked."""
    from shapely.ops import unary_union
    p1, p2 = pad("R1", "1", "A", 210, 190), pad("R2", "1", "A", 272, 190)
    cx = cx_for(board(seg("c1", 211.6, 190, 240, 190, ""), seg("c2", 242.5, 190, 270.4, 190, "")), [p1, p2])
    cx.union = {"c1": 1, "c2": 2}
    cx.pieces = P.PieceIndex(cx.ed, box(200, 150, 300, 222).buffer(3.0), lambda u: cx.union.get(u))
    infos = [{"c": c, "gs": P.comp_geom(cx.ed, c)} for c in fl.components(cx.ed, "A")]
    for i in infos:
        i["g"] = unary_union([g for _, g in i["gs"]])
    assert P.try_reuse(cx, "A", infos[0], infos[1]) is False             # no single piece continues both
    import fixpass
    monkeypatch.setattr(fixpass, "drawing_ok", lambda f, a: False)        # the drawing shows a real gap: refused
    assert not fixpass.try_reuse_chain(cx, "A", infos[0], infos[1])
    monkeypatch.setattr(fixpass, "drawing_ok", lambda f, a: True)         # one trace or silk on the drawing
    assert fixpass.try_reuse_chain(cx, "A", infos[0], infos[1])
    assert cx.ed.items["c1"].net == "A" and cx.ed.items["c2"].net == "A" and _ncomp(cx, "A") == 1
    assert cx.log["reuse"][-1]["parts"] == 2
