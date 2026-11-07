"""tools/drc_triage.py: the pure helpers behind the strip-wise (uncapped) DRC counts (Task 12a)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import drc_triage as dt  # noqa: E402
from test_adapt import BASE, S1, S2, S3, V1, Z1, Z2  # noqa: E402


def test_windows_cover_the_board_once():
    w = dt.windows()
    assert w[0][0] == 39.4 and w[-1][1] == 562.4
    assert all(abs(b - a - 50.0) < 1e-9 for a, b in w[:-1]) and 0 < w[-1][1] - w[-1][0] <= 50.0
    assert all(w[k][1] == w[k + 1][0] for k in range(len(w) - 1))
    s = dt.windows(offset=25.0)
    assert s[0] == (39.4, 64.4) and s[-1] == (514.4, 562.4) and len(s) == len(w)


def test_window_index_half_open_last_closed():
    w = dt.windows()
    assert dt.window_index(39.4, w) == 0 and dt.window_index(89.4, w) == 1
    assert dt.window_index(562.4, w) == len(w) - 1 and dt.window_index(600, w) is None
    assert dt.window_name(*w[3]) == "x189.4-239.4"


def test_strip_text_drops_only_unkept_copper():
    out = dt.strip_text(BASE, {"s-1", "z-1"})
    assert out == BASE.replace(S2, "").replace(S3, "").replace(V1, "").replace(Z2, "")
    assert S1 in out and Z1 in out and '(uuid "fp-1")' in out


def test_keep_set_margin_and_conflicting_clusters():
    def seg(u, x0, x1):
        return {"uuid": u, "type": "segment", "start": [x0, 0], "end": [x1, 0], "width": 0.6, "layers": ["B.Cu"]}
    geom = {"tracks": [seg("a", 100, 101), seg("b", 108, 109), seg("c", 300, 301), seg("d", 120, 121)],
            "zones": [{"uuid": "z", "outline": [[[[150, 0], [160, 0], [160, 5]]]]}],
            "clusters": [{"items": ["a", "c", "pad-x"], "conflicting": True},
                         {"items": ["d", "z"], "conflicting": False}]}
    keep = dt.keep_set(geom, 90, 103, margin=5.0)
    assert keep == {"a", "b", "c"}                          # b within the margin, c completes a's conflicting cluster
    assert dt.keep_set(geom, 90, 103, margin=5.0, complete=False) == {"a", "b"}
    assert dt.keep_set(geom, 140, 149.5, margin=1.0) == {"z"}


def test_violation_key_ignores_item_order():
    a = {"uuid": "1", "description": "Track [A]"}
    b = {"uuid": "2", "description": "PTH pad 1 [B] of R1"}
    v1 = {"type": "clearance", "description": "Clearance violation", "items": [a, b]}
    v2 = {"type": "clearance", "description": "Clearance violation", "items": [b, a]}
    assert dt.vkey(v1) == dt.vkey(v2)
    assert dt.cap_of("clearance") == 499 and dt.cap_of("shorting_items") == 199


def test_item_net_from_description():
    assert dt.item_net("Track [<no net>] on B.Cu, length 1 mm") == ""
    assert dt.item_net("PTH pad 2 [Net-(J2-Pin_3)] of RV12") == "Net-(J2-Pin_3)"
    assert dt.item_net("Footprint J11") is None


def test_cause_lists_are_consistent():
    assert set(dt.PRECEDENCE) == set(dt.LABEL) == set(dt.RULES)
    assert dt.pad_category("RV12") == "replaced" and dt.pad_category("D37") == "replaced"
    assert dt.pad_category("J11") == "connector" and dt.pad_category("H3") == "mount"
    assert dt.pad_category("R184") == "kept"
    assert dt.in_unanchored(260.0) and not dt.in_unanchored(220.0)
    assert dt.in_pilot((250.0, 185.0)) and not dt.in_pilot((310.0, 185.0))


# --- fix round 1: sites, classify_pair, locate, free_end_fn, neck, base check --------------------------------

import hashlib  # noqa: E402
import types  # noqa: E402

import pytest  # noqa: E402


def rec(x, y, uuids=(), cause="transfer_geometry", pilot=False):
    return {"loc": [x, y], "uuids": list(uuids), "cause": cause, "pilot": pilot}


def test_sites_never_chain_through_pads_or_zones():
    r = [rec(0, 0, ["pad-1"]), rec(3, 0, ["pad-1"]), rec(6, 0, ["zone-1"]), rec(9, 0, ["zone-1"])]
    assert dt.sites(r, link_items=set()) == [[0], [1], [2], [3]]


def test_sites_link_by_track_and_by_distance():
    r = [rec(0, 0, ["t-1"]), rec(3, 0, ["t-1"]), rec(10, 0), rec(10.8, 0), rec(20, 0)]
    assert dt.sites(r, link_items={"t-1"}) == [[0, 1], [2, 3], [4]]


def test_sites_extent_capped():
    r = [rec(0.8 * k, 0, ["bus"]) for k in range(30)]                  # 23.2 mm of one chained bus
    g = dt.sites(r, link_items={"bus"}, cap_mm=5.0)
    assert sorted(k for grp in g for k in grp) == list(range(30))
    for grp in g:
        xs = [r[k]["loc"][0] for k in grp]
        assert max(xs) - min(xs) <= 5.0
    assert len(g) >= 5
    st = dt.site_stats(r, g)
    assert st["sites"] == len(g) and st["records"] == 30 and sum(st["records_per_site"].values()) == len(g)


def _geom(tracks=(), pads=(), zones=()):
    return {"tracks": list(tracks), "pads": list(pads), "zones": list(zones), "footprints": []}


def _seg(u, a, b, w=0.6, layer="B.Cu"):
    return {"uuid": u, "type": "segment", "start": list(a), "end": list(b), "width": w, "layers": [layer], "net": ""}


def _pad(u, ref, num, at, half=1.0, net="N"):
    x, y = at
    sq = [[x - half, y - half], [x + half, y - half], [x + half, y + half], [x - half, y + half]]
    return {"uuid": u, "ref": ref, "num": num, "net": net, "at": list(at), "layers": ["F.Cu", "B.Cu"],
            "poly": {"F.Cu": [sq], "B.Cu": [sq]}, "drill": [0.8, 0.8]}


class FakeDrawing:
    def __init__(self, gap=None, land=None):
        self._gap, self._land, self.calls = gap, land, []

    def gap(self, pa, pb, half_mm=2.0, snap_mm=0.35):
        if self._gap is None:
            raise AssertionError("the drawing must not be asked here")
        self.calls.append((tuple(pa), tuple(pb), snap_mm))
        return dict(self._gap)

    def land_extent(self, centre, toward, max_mm=3.0):
        return self._land


def _board(geom, info):
    return types.SimpleNamespace(info=info, shapes=dt.Shapes(geom), geom=geom)


T_A = {"cls": "track", "net": "A", "fnet": "A", "union": 1, "ukind": "assigned"}
T_B = {"cls": "track", "net": "B", "fnet": "B", "union": 2, "ukind": "assigned"}


def _clr(u1, u2, loc, actual=0.3):
    return {"type": "clearance", "loc": list(loc),
            "description": f"Clearance violation (board minimum clearance 0.4000 mm; actual {actual:.4f} mm)",
            "items": [{"uuid": u1, "description": "Track [A] on B.Cu"}, {"uuid": u2, "description": "Track [B] on B.Cu"}]}


TWO = _geom([_seg("t1", (0, 0), (10, 0)), _seg("t2", (0, 0.9), (10, 0.9))])


@pytest.mark.parametrize("gap,x,cause", [
    ({"kind": "gap", "gap_mm": 0.25}, 5, "original_geometry"),
    ({"kind": "joined", "gap_mm": 0.0}, 5, "netless_multinet"),
    ({"kind": "silk", "gap_mm": 0.3}, 5, "netless_multinet"),
    ({"kind": "gap", "gap_mm": 0.6}, 5, "transfer_geometry"),
    ({"kind": "gap", "gap_mm": 0.6}, 260, "unanchored_strip"),
])
def test_classify_pair_geometry(gap, x, cause):
    g = _geom([_seg("t1", (x - 5, 0), (x + 5, 0)), _seg("t2", (x - 5, 0.9), (x + 5, 0.9))])
    b = _board(g, {"t1": T_A, "t2": T_B})
    c, flags, ev = dt.classify_pair(_clr("t1", "t2", (x, 0.45)), b, FakeDrawing(gap))
    assert c == cause and ev["board_gap"] == 0.3


def test_classify_pair_pad_larger_reachable_and_pad_centre_sampled():
    g = _geom([_seg("t3", (18.5, 1.5), (21.5, 1.5))], [_pad("p1", "R1", "1", (20, 0), half=1.0, net="N")])
    info = {"t3": T_A, "p1": {"cls": "pad", "net": "N", "fnet": "N", "ref": "R1", "num": "1", "pcat": "kept",
                              "at": [20, 0]}}
    d = FakeDrawing({"kind": "gap", "gap_mm": 0.6}, land=0.7)
    v = _clr("p1", "t3", (20, 1.1), actual=0.2)
    c, flags, ev = dt.classify_pair(v, _board(g, info), d)
    assert c == "pad_larger" and ev["pad_vs_land"][0]["pad_mm"] == pytest.approx(1.0, abs=0.01)
    assert d.calls[0][0] == (20, 0) and d.calls[0][2][0] == 1.0          # pad centre, 1 mm snap (white drill)


def test_classify_pair_new_pad_does_not_ask_the_drawing():
    g = _geom([_seg("t3", (18.5, 1.5), (21.5, 1.5))], [_pad("p2", "RV12", "1", (20, 0))])
    info = {"t3": T_A, "p2": {"cls": "pad", "net": "N", "fnet": "N", "ref": "RV12", "num": "1", "pcat": "replaced",
                              "at": [20, 0]}}
    c, flags, ev = dt.classify_pair(_clr("p2", "t3", (20, 1.1)), _board(g, info), FakeDrawing(None))
    assert c == "part_pinout" and flags == ["part_pinout"] and ev["drawing"]["kind"] == "not_applicable"


def test_classify_pair_propagation_first():
    info = {"t1": {"cls": "track", "net": "A", "fnet": "", "union": 5, "ukind": "floating"},
            "t2": {"cls": "track", "net": "", "fnet": "", "union": 6, "ukind": "floating"}}
    c, flags, _ = dt.classify_pair(_clr("t1", "t2", (5, 0.45)), _board(TWO, info),
                                   FakeDrawing({"kind": "gap", "gap_mm": 0.25}))
    assert c == "net_propagation" and "original_geometry" in flags


def test_locate_pair_dangling_and_fallback():
    sh = dt.Shapes(TWO)
    loc = dt.locate(_clr("t1", "t2", (0, 0)), sh)
    assert loc[1] == pytest.approx(0.45)
    dang = {"type": "track_dangling", "items": [{"uuid": "t1", "description": "Track", "pos": {"x": 0, "y": 0}}]}
    assert dt.locate(dang, sh, free_end=lambda u: (10.0, 0.0)) == (10.0, 0.0)
    silk = {"type": "silk_overlap", "items": [{"uuid": "x", "description": "Ref", "pos": {"x": 7, "y": 8}},
                                              {"uuid": "y", "description": "Ref", "pos": {"x": 1, "y": 1}}]}
    assert dt.locate(silk, sh) == (7, 8)


def test_free_end_prefers_the_end_inside_the_core():
    g = _geom([_seg("a", (0, 0), (1, 0)), _seg("b", (1, 0), (2, 0)), _seg("c", (5, 0), (8, 0))])
    sh = dt.Shapes(g)
    f = dt.free_end_fn(sh, {"a", "b", "c"})
    assert f("a") == (0, 0) and f("b") == (2, 0) and f("c") == (5, 0)
    assert dt.free_end_fn(sh, {"a", "b", "c"}, core=(6, 9))("c") == (8, 0)
    assert dt.free_end_fn(sh, {"a", "b"})("a") == (0, 0)


def test_neck_is_the_narrowest_track_between_the_sources():
    g = _geom([_seg("n1", (0, 0), (5, 0), 1.0), _seg("n2", (5, 0), (10, 0), 0.4), _seg("n3", (10, 0), (15, 0), 1.0),
               _seg("x", (20, 5), (21, 5), 0.2)])
    info = {u: {"cls": "track", "net": "", "union": 7, "ukind": "multi_net"} for u in ("n1", "n2", "n3")}
    info["x"] = {"cls": "track", "net": "", "union": 8, "ukind": "floating"}
    r = dt.neck(_board(g, info), 7, (0, 0), (15, 0))
    assert r["connected"] and r["neck"]["uuid"] == "n2" and r["neck"]["gap_needed_mm"] == 0.8


def test_check_base(tmp_path):
    base = tmp_path / "base.kicad_pcb"
    base.write_text("x")
    sha = hashlib.sha256(b"x").hexdigest()
    (tmp_path / "base.kicad_pcb.sha256").write_text(sha + "  base.kicad_pcb\n")
    assert dt.check_base({"log": {"base_sha256": sha}}, base) == sha
    with pytest.raises(SystemExit):
        dt.check_base({"log": {"base_sha256": "0" * 64}}, base)


def test_contact_rows_copy_matches_assign_nets():
    import assign_nets
    assert dt.CONTACT_ROWS == assign_nets.CONTACT_NET


def test_report_blocks_regenerated_and_idempotent(tmp_path, monkeypatch):
    tri = {"base_sha256": "ab" * 32}
    monkeypatch.setattr(dt, "BLOCKS", {"x": lambda t: ["line 1", f"sha {t['base_sha256'][:4]}"]})
    monkeypatch.setattr(dt, "T12", tmp_path)
    (tmp_path / "triage.json").write_text(__import__("json").dumps(tri))
    rep = tmp_path / "r.md"
    rep.write_text("head\n<!-- drc_triage:BEGIN x -->\n<!-- drc_triage:END x -->\ntail\n")
    dt.report_cli(rep)
    once = rep.read_text()
    assert once == "head\n<!-- drc_triage:BEGIN x -->\nline 1\nsha abab\n<!-- drc_triage:END x -->\ntail\n"
    dt.report_cli(rep)
    assert rep.read_text() == once
