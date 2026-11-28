"""Task C4-g2 (audits A / B of the control orig copper): the polyline step-8 join (sc.joins "via"), the panel planner
(work/task-C4/panel/plan.py) seeing splits of pieces the plan itself gave a net (net_assign), the twin-pad rule, stub
targets, the R48 / R49 marks of held cuts; the live control data after C4-g2 (layer-1 table S2 / S3 / S7, Ø 2.0 ribbon
pads instead of RCgap-01 / 02, RCgap-03 gone with the GNDPWR tail, audit-A seam axes)."""
import json
import pathlib
import sys

import cv2
import numpy as np
from shapely.geometry import LineString, Point, box

SYN = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYN))
sys.path.insert(0, str(SYN / "work" / "task-C4" / "panel"))
import plan as PLN  # noqa: E402
from sc import joins, mask  # noqa: E402

PAPER, CU, INK = 250, 165, 45


# ---------------------------------------------------------------- sc.joins "via"
def _joins(img, cur):
    H, W = img.shape
    return joins.region_joins(img, mask.region((0, 0, W, H), pad=0), holes=[], curation=cur)


def test_polyline_join_follows_the_ink_line():
    img = np.full((120, 240), PAPER, np.uint8)
    img[58:63, 10:61] = CU                                    # track A
    img[58:63, 140:231] = CU                                  # track B
    cv2.polylines(img, [np.array([(60, 60), (100, 30), (140, 60)], np.int32)], False, INK, 3)   # ink path between
    via = {"id": "tv", "a": [58, 60], "b": [142, 60], "via": [[100, 30]], "w_px": 3, "why": "t", "checked": "t"}
    r = _joins(img, {"joins": [via]})
    _, lab = cv2.connectedComponents(r["joined"].astype(np.uint8), connectivity=8)
    ox, oy = r["origin"]
    assert lab[60 - oy, 20 - ox] == lab[60 - oy, 200 - ox] != 0
    ids = [j["id"] for j in r["joins"] if j["kind"] == "manual"]
    assert ids == ["tv#0", "tv#1"]
    # without "via" one straight joint over the paper (the old behaviour: forced, a single id)
    r2 = _joins(img, {"joins": [{k: v for k, v in via.items() if k != "via"}]})
    assert [j["id"] for j in r2["joins"] if j["kind"] == "manual"] == ["tv"]


# ---------------------------------------------------------------- plan.py on a small synthetic board
def _trk(i, net, comp, a, b, w):
    ax = LineString([a, b])
    return {"id": i, "kind": "track", "layer": "B", "net": net, "comp": comp, "geom": ax.buffer(w / 2), "w": w, "axis": ax}


def _zone(i, net, comp, rect):
    return {"id": i, "kind": "zone", "layer": "B", "net": net, "comp": comp, "geom": box(*rect)}


def _pad(i, num, xy, net, d=1.6):
    return {"ref": "PX", "i": i, "num": num, "role": "pin", "xy": xy, "d": d, "drill": 1.0, "net": net,
            "geom": Point(xy).buffer(d / 2, quad_segs=16)}


def _board(items, ours, assign=None):
    B = PLN.Board.__new__(PLN.Board)
    B.items, B.panel_refs, B.PL, B.ours = items, {"PX"}, {"PX": {"ref": "PX"}}, {"PX": ours}
    cn = {}
    for it in items:
        if it["comp"] is not None:
            cn.setdefault(it["comp"], set()).add(it["net"])
    B.comp_net = {c: sorted(v)[0] for c, v in cn.items()}
    B.dropped, B.cuts, B.new, B.assign, B.stubs = set(), [], [], dict(assign or {}), []
    B._tree()
    return B


STRIP = _trk("t0007.000", "N_e_t0007.000", 7, (0, 0), (20, 0), 1.0)          # a bare bus under the pin
WALLS = [_trk("t0008.000", "NZ", 8, (-10, 1.6), (30, 1.6), 0.6), _trk("t0009.000", "NZ2", 9, (-10, -1.6), (30, -1.6), 0.6)]


def test_assigned_piece_split_by_a_later_cut_is_held():
    """assign-then-cut (comp 14 U18A-- at RV12.3): an earlier part gave the bare bus its net; this part's cut splits it,
    no detour fits between the walls -> the cut is held (question), not silently cut."""
    B = _board([STRIP] + WALLS, [_pad(0, "1", (10.0, 0.0), "NY")], assign={7: "NX"})
    res = PLN.plan_part(B, "PX", {"rows": []})
    assert [h["comps"] for h in res["held"]] == [[7]]
    assert not [r for r in res["repairs"] if r["kind"] == "cut" and 7 in r["comps"]]
    assert any(q["kind"] == "detour" and q["net"] == "NX" for q in res["questions"])
    PLN.mark_held(B, [res])
    assert res["held"][0]["held_r48"] == "R48" and res["held"][0]["held_net"] == "NX"


def test_assigned_piece_split_gets_a_detour_when_one_fits():
    B = _board([STRIP], [_pad(0, "1", (10.0, 0.0), "NY")], assign={7: "NX"})
    res = PLN.plan_part(B, "PX", {"rows": []})
    assert not res["held"]
    det = [r for r in res["repairs"] if r["kind"] == "bridge" and "-detour-7-" in r["id"]]
    assert det and all(r["nets"] == ["NX"] for r in det)


def test_final_state_counts_split_of_a_piece_with_a_plan_net():
    """cut-then-assign: the board-wide check now sees a split of a piece whose net came from net_assign (before C4-g2 a
    bare build name made it skip the piece)."""
    disc = Point(10, 0).buffer(1.02)
    B = _board([STRIP], [_pad(0, "1", (10.0, 0.0), "NY")])
    B.cuts = [({7}, disc)]
    assert PLN.final_state(B, [])["netted_comps_split"] == []            # bare: not a net, not a split
    B.assign = {7: "NX"}
    sp = PLN.final_state(B, [])["netted_comps_split"]
    assert [(s["comp"], s["net"], s["pieces_before"], s["pieces_after"]) for s in sp] == [(7, "NX", 1, 2)]


def test_two_pins_of_one_net_route_to_the_copper_not_to_each_other():
    """S3.7 / S3.9 (J11-Pin_4): a pad of another pin of the same net is no route target (only twin pads of one pin)."""
    own = _zone("z1", "NY", 11, (8.0, 2.2, 14.0, 2.45))                  # inside the window, 1.4 mm from the pads
    B = _board([own], [_pad(0, "7", (10.0, 0.0), "NY"), _pad(1, "9", (11.9, 0.0), "NY")])     # the pads 0.3 mm apart
    res = PLN.plan_part(B, "PX", {"rows": []})
    br = [r for r in res["repairs"] if r["kind"] == "bridge"]
    assert {r["id"].split("-")[2] for r in br} == {"pin7", "pin9"}
    from shapely.ops import unary_union
    u = unary_union([own["geom"]] + [LineString([r["a"], r["b"]]).buffer(r["width_mm"] / 2) for r in br]
                    + [q["geom"] for q in B.ours["PX"]])
    assert u.geom_type == "Polygon"                       # both pins reach the copper (one piece), not only each other
    first7 = next(r for r in br if r["id"].startswith("c4b-px-pin7-"))
    assert own["geom"].buffer(0.06).contains(Point(first7["b"]))           # pin 7 goes to the copper, not to pin 9


def test_a_cut_stub_is_no_route_target():
    """a pad-less fragment a cut left (step 3 'stub') is not where a pin route ends (S3.1 ended on such a stub of comp 170
    and split it off its piece)."""
    main = _zone("z7a", "N_e_z7", 7, (7.6, 2.05, 12.4, 2.45))              # the piece, inside the window
    stub = _zone("z7b", "N_e_z7", 7, (9.7, 1.0, 10.3, 1.4))                 # nearer to the pin
    B = _board([main, stub], [_pad(0, "1", (10.0, 0.0), "NY")])
    B.stubs = [stub["geom"].buffer(0.01)]
    row = {"ref": "PX", "k": 0, "hole": "hx", "role": "pin", "xy_mm": [10.0, 0.0], "pin": "1", "pad": 0, "piece": 7}
    res = PLN.plan_part(B, "PX", {"rows": [row]})
    br = [r for r in res["repairs"] if r["kind"] == "bridge" and "-pin1-" in r["id"]]
    assert br and main["geom"].buffer(0.06).contains(Point(br[-1]["b"]))


# ---------------------------------------------------------------- the live control data after C4-g2
CUR = json.loads((SYN / "data/control/curation.json").read_text())
CFG = json.loads((SYN / "data/control/build.json").read_text())


def test_table_layer1_s2_s3_s7_rows():
    T = json.loads((SYN / "work/task-C4/panel/holes-to-pins-c4c.json").read_text())
    row = {(r["ref"], r["k"]): r for r in T["rows"]}
    want = {("S3", 6): "7", ("S3", 4): "9", ("S3", 7): "6", ("S3", 2): None, ("S3", 3): None,
            ("S2", 4): "9", ("S2", 10): "3", ("S2", 11): "2", ("S7", 0): "2", ("S7", 4): "6", ("S7", 1): None, ("S7", 5): None}
    assert {k: row[k]["pin"] for k in want} == want
    pads = [(r["ref"], r["pad"]) for r in T["rows"] if r.get("pad") is not None]
    assert len(pads) == len(set(pads))


def test_ribbon_pads_and_rules():
    assert {k: (v["d_mm"], v["drill_mm"]) for k, v in CFG["ribbon"]["override"].items()} == \
        {p: (2.0, 1.5) for p in ("P64", "P65", "P87", "P88")}
    assert CFG["rule_areas"] == []
    dru = (SYN.parents[2] / "sh101-control-orig" / "sh101-control-orig.kicad_dru").read_text()
    assert "RC scan gap" not in dru and "enclosedByArea('RCgap" not in dru


def test_audit_a_records():
    J = {j["id"]: j for j in CUR["joins"]}
    V = {v["id"]: v for v in json.loads((SYN / "work/task-C4/audit/a/verdicts.json").read_text())}
    for jid in ("c4c-b2-D39A-0", "c4c-b2-Q42E-0", "c4c-j-D36A-0"):
        assert (J[jid]["a"], J[jid]["b"]) == (V[jid]["replace"]["a_px"], V[jid]["replace"]["b_px"]) and "c4g2_old" in J[jid]
    R = {r["id"]: r for r in CUR["repairs"]}
    assert R["c4g2-q42-drop-tail"]["kind"] == "drop" and len(R["c4g2-q42-drop-tail"]["elements"]) == 2
    assert len(R["c4e-s1-strip-rv9"]["c4g2_added"]["elements"]) == 3
    assert set(R["c4e-s1-strip-rv9"]["c4g2_added"]["elements"]) <= set(R["c4e-s1-strip-rv9"]["elements"])


def test_held_cuts_marked_for_r48_r49():
    P = SYN / "work/task-C4/panel/plan-records"
    held = [h for ref in PLN.ORDER for h in json.loads((P / f"{ref}.json").read_text())["held"]]
    assert held and all(h["held_r48"] in ("R48", "R49") and h["held_net"] for h in held)
    assert {h["id"] for h in held if h["held_r48"] == "R49"} <= {h["id"] for h in held if h["id"].startswith("c4b-rv10-")}
