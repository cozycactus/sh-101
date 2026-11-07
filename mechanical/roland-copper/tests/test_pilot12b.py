"""tools/pilot12b.py: the Task 12b rule functions on small synthetic boards inside the pilot window.

Covered: narrow-instead-of-cut at a non-source pad, cut through a pad, kept pads left to narrowing, the
original-geometry narrowing (deficit taken by the wider track, never below MIN_W), the jumper_via rule (a via
on a foreign pad is removed and its F.Cu jumper shortened), dangling-stub pruning (short stubs go, long dead ends
are trimmed by at most max_len), free ends, and pad categories.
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
                           log=collections.defaultdict(list), union={}, fps={})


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
