"""Task 11: transferred copper written into the candidate PCB (tools/build_copper.py -> work/copper.json,
tools/apply_copper.py -> candidate PCB), rulings R45 / R46.

Unit tests use synthetic geometry and PCB text.  The real-data tests compare the frozen pair of the LATEST
apply_copper.py run, which always matches today's work/copper.json: work/t12/base.pre_apply.kicad_pcb (the
candidate refreshed from the working project, copied right before the apply) and work/t12/base.kicad_pcb (the Task 12
base, copied right after it; the candidate itself moves on in Task 12, Ruling R39).  Freezing a new base refreshes
both files, so a pipeline rerun needs no test edit (Task 9c fix round 1).  Task 11's own pair (before/task11/,
work/t11/) matches the Task 11 copper.json only.  The tests are skipped without those files.
"""
import json
import pathlib
import re
import sys
from collections import Counter

import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
from apply_copper import STRAY_UUIDS, nm, old_copper, rewrite  # noqa: E402
from build_copper import (jumper_net, land_centre, resolve_end, simplify, source_pads,  # noqa: E402
                          track_width)
from rc.geom import ORIG_REGION  # noqa: E402
from splice import block_uuid, iter_blocks, remove_blocks  # noqa: E402

T12 = ROOT / "work" / "t12"
OLD_PCB = T12 / "base.pre_apply.kicad_pcb"         # the latest apply's input ...
NEW_PCB = T12 / "base.kicad_pcb"                   # ... and its result (the frozen Task 12 base)
COPPER = ROOT / "work" / "copper.json"
CONFLICTS = ROOT / "work" / "conflicts.json"
REAL = pytest.mark.skipif(not (OLD_PCB.exists() and NEW_PCB.exists() and COPPER.exists() and CONFLICTS.exists()),
                          reason="needs work/t12/base.pre_apply.kicad_pcb, base.kicad_pcb, work/copper.json, conflicts.json")
COPPER_KINDS = ("segment", "arc", "via", "zone")
UNION_KINDS = ("floating", "multi_net", "contact_unconnected")


# ------------------------------------------------------------------ helpers
def seg(x0, y0, x1, y1, uuid, layer="B.Cu", net=""):
    return (f'\n\t(segment\n\t\t(start {x0} {y0})\n\t\t(end {x1} {y1})\n\t\t(width 0.6)\n\t\t(layer "{layer}")\n'
            f'\t\t(net "{net}")\n\t\t(uuid "{uuid}")\n\t)')


def via(x, y, uuid):
    return (f'\n\t(via\n\t\t(at {x} {y})\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers "F.Cu" "B.Cu")\n'
            f'\t\t(net "")\n\t\t(uuid "{uuid}")\n\t)')


def zone(pts, uuid):
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'\n\t(zone\n\t\t(net "GND")\n\t\t(layer "B.Cu")\n\t\t(uuid "{uuid}")\n\t\t(polygon\n\t\t\t(pts\n'
            f'\t\t\t\t{xy}\n\t\t\t)\n\t\t)\n\t)')


def strip_kinds(text, kinds):
    for k in kinds:
        text = "".join(_cut(text, list(iter_blocks(text, k))))
    return text


def _cut(text, spans):
    pos = 0
    for i, j in spans:
        yield text[pos:i]
        pos = j
    yield text[pos:]


def block_info(blk):
    kind = re.match(r"\n\t\(([a-z_]+)", blk).group(1)
    net = re.search(r'\n\t\t\(net "([^"]*)"\)', blk)
    lay = re.search(r'\n\t\t\(layers? "([^"]+)"', blk)
    d = {"kind": kind, "uuid": block_uuid(blk), "net": net.group(1) if net else "",
         "layer": lay.group(1) if lay else None}
    if kind == "segment":
        s = re.search(r"\(start ([-\d.]+) ([-\d.]+)\)", blk).groups()
        e = re.search(r"\(end ([-\d.]+) ([-\d.]+)\)", blk).groups()
        d["pts"] = (nm(float(s[0])), nm(float(s[1])), nm(float(e[0])), nm(float(e[1])))
        d["width"] = nm(float(re.search(r"\(width ([-\d.]+)\)", blk).group(1)))
    elif kind == "via":
        a = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", blk).groups()
        d["at"] = (nm(float(a[0])), nm(float(a[1])))
        d["size"] = nm(float(re.search(r"\(size ([-\d.]+)\)", blk).group(1)))
        d["drill"] = nm(float(re.search(r"\(drill ([-\d.]+)\)", blk).group(1)))
    return d


def blocks(text, kinds=COPPER_KINDS):
    return [text[i:j] for k in kinds for i, j in iter_blocks(text, k)]


def inside(x, y, region=ORIG_REGION):
    return region[0] <= x <= region[2] and region[1] <= y <= region[3]


def segs_outside(text):
    out = set()
    for b in blocks(text, ("segment", "via")):
        d = block_info(b)
        ends = [d["pts"][:2], d["pts"][2:]] if d["kind"] == "segment" else [d["at"]]
        if not all(inside(x / 1e6, y / 1e6) for x, y in ends):
            out.add((d["uuid"], d.get("pts"), d.get("at"), d["layer"], d["net"]))
    return out


def new_blocks(old_text, new_text):
    old = {block_uuid(b) for b in blocks(old_text)}
    return [b for b in blocks(new_text) if block_uuid(b) not in old]


def expected_blocks(cu):
    c = Counter()
    for t in cu["tracks"]:
        c[("segment", "B.Cu")] += len(t["pts"]) - 1
    c[("segment", "F.Cu")] += len(cu["jumpers"])
    c[("via", "F.Cu")] += len(cu["vias"])
    c[("zone", "B.Cu")] += len(cu["zones"])
    return c


def count_new_blocks(old_text, new_text):
    return Counter((d["kind"], d["layer"]) for d in map(block_info, new_blocks(old_text, new_text)))


# ------------------------------------------------------------------ unit: geometry -> copper.json
def test_simplify_drops_only_collinear_points():
    straight = [[0.25 * i, 1.0] for i in range(9)]
    assert simplify(straight) == [[0.0, 1.0], [2.0, 1.0]]
    ell = [[0.25 * i, 0.0] for i in range(5)] + [[1.0, 0.25 * i] for i in range(1, 5)]
    assert simplify(ell) == [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
    arc = [[5 * __import__("math").cos(a / 40), 5 * __import__("math").sin(a / 40)] for a in range(20)]
    assert simplify(arc) == arc                                  # 0.125 mm steps on r=5: sagitta > tol
    assert simplify([[0, 0], [0, 0], [1, 0]]) == [[0, 0], [1, 0]]   # zero-length piece dropped


def test_track_width_rounds_to_tenth_with_floor():
    assert track_width(0.64, 0.0) == 0.6
    assert track_width(0.66, 0.0) == 0.7
    assert track_width(0.3, 0.4) == 0.4


LAND = unary_union([Point(10, 10).buffer(1.1, 32), LineString([(10, 10), (20, 10)]).buffer(0.3, 16)])
POUR = Polygon([(0, 0), (30, 0), (30, 30), (0, 30)])
R1 = {"ref": "R1", "num": "1", "x": 10.3, "y": 10.0, "w": 1.6, "h": 1.6, "net": "N"}


def test_land_centre_finds_the_land_and_keeps_pour_points():
    x, y = land_centre(LAND, (10.5, 10.2))
    assert abs(x - 10) <= 0.12 and abs(y - 10) <= 0.12
    assert land_centre(POUR, (15.0, 15.0)) == (15.0, 15.0)       # deep in a pour: stays
    assert land_centre(LAND, (14.0, 14.0)) is None               # no copper within 1 mm


def test_resolve_end_pad_land_and_hole_rules():
    e = resolve_end((10.5, 10.2), "dash_on_pad", LAND, [R1])     # source pad within 1 mm: its centre, no via
    assert e["at"] == [10.3, 10.0] and not e["via"] and e["how"] == "pad" and e["pad"] == "R1.1"
    far = dict(R1, x=11.8)                                       # pad 1.3 mm away: not snapped
    e = resolve_end((10.5, 10.2), "dash_on_pad", LAND, [far])
    assert e["via"] and e["how"] == "land" and Point(e["at"]).distance(Point(10, 10)) <= 0.12
    e = resolve_end((10.1, 10.0), "hole", LAND, [])              # hole end well inside its copper: kept
    assert e["at"] == [10.1, 10.0] and e["via"] and e["how"] == "kept"
    e = resolve_end((10.0, 11.3), "curated", LAND, [])           # outside its copper: onto the land
    assert e["via"] and e["how"] == "land" and LAND.contains(Point(e["at"])) and e["shift"] <= 1.0
    with pytest.raises(ValueError):
        resolve_end((14.0, 14.0), "hole", LAND, [])


def test_source_pads_excludes_connectors_holes_and_replaced_parts():
    pads = [R1, dict(R1, ref="J7", num="54"), dict(R1, ref="H1", num=""), dict(R1, ref="RV13", num="1"),
            dict(R1, ref="D37")]
    assert [p["ref"] for p in source_pads(pads)] == ["R1"]


def test_jumper_net_from_its_union():
    union_of = {5: 5, 6: 5, 7: 7, 8: 7}
    net_of = {5: "N", 7: None}
    assert jumper_net({"comp_a": 5, "comp_b": 6}, union_of, net_of) == (5, "N")
    assert jumper_net({"comp_a": 8, "comp_b": 7}, union_of, net_of) == (7, None)
    with pytest.raises(ValueError):
        jumper_net({"comp_a": 5, "comp_b": 7}, union_of, net_of)


# ------------------------------------------------------------------ unit: PCB text
HEAD = '(kicad_pcb\n\t(version 20260206)\n\t(footprint "x"\n\t\t(uuid "fp")\n\t)'
REG = (0.0, 0.0, 100.0, 100.0)


def test_old_copper_removes_inside_reports_crossing_keeps_outside():
    t = (HEAD + seg(1, 1, 2, 2, "in") + via(3, 3, "vin") + seg(150, 1, 160, 1, "out") + seg(90, 1, 110, 1, "cross")
         + via(150, 150, "vout") + zone([(1, 1), (5, 1), (5, 5)], "zin") + zone([(90, 1), (120, 1), (90, 5)], "zx")
         + "\n\t(embedded_fonts no)\n)\n")
    remove, boundary = old_copper(t, REG)
    assert remove == ["in", "vin", "zin"]
    assert [(b["uuid"], b["type"], b["kind"]) for b in boundary] == [("cross", "segment", "region_boundary"),
                                                                       ("zx", "zone", "region_boundary")]


def test_rewrite_changes_only_copper_blocks_and_strays():
    stray = '\n\t(image\n\t\t(at 1 1)\n\t\t(layer "B.Cu")\n\t\t(uuid "img")\n\t)'
    t = (HEAD + stray + seg(1, 1, 2, 2, "in") + via(3, 3, "vin") + seg(150, 1, 160, 1, "out")
         + "\n\t(embedded_fonts no)\n)\n")
    new = [seg(5, 5, 6, 6, "n1", net="GND"), via(6, 6, "n2"), zone([(1, 1), (5, 1), (5, 5)], "n3")]
    out = rewrite(t, ["in", "vin", "img"], new)
    assert strip_kinds(out, COPPER_KINDS) == strip_kinds(remove_blocks(t, {"img"}), COPPER_KINDS)
    assert [block_uuid(b) for b in blocks(out, ("segment", "via", "zone"))] == ["n1", "out", "n2", "n3"]
    assert out.index('"n1"') < out.index('"out"') < out.index('"n3"') < out.index("embedded_fonts")


# ------------------------------------------------------------------ real data (brief tests + R45 / R46)
@REAL
def test_outside_region_untouched():          # SW-board area, J7/J8 copper stays
    assert segs_outside(NEW_PCB.read_text()) == segs_outside(OLD_PCB.read_text())


@REAL
def test_only_copper_blocks_change():
    old, new = OLD_PCB.read_text(), NEW_PCB.read_text()
    assert all(u in old and u not in new for u in STRAY_UUIDS)     # R46: the two stray drawing items
    assert strip_kinds(new, COPPER_KINDS) == strip_kinds(remove_blocks(old, set(STRAY_UUIDS)), COPPER_KINDS)


@REAL
def test_all_assigned_copper_written():
    old, new = OLD_PCB.read_text(), NEW_PCB.read_text()
    cu = json.loads(COPPER.read_text())
    assert count_new_blocks(old, new) == expected_blocks(cu)
    got = Counter()
    for d in map(block_info, new_blocks(old, new)):
        if d["kind"] == "segment":
            got[("seg", d["layer"], d["net"], d["width"], d["pts"])] += 1
        elif d["kind"] == "via":
            got[("via", d["net"], d["size"], d["drill"], d["at"])] += 1
        else:
            got[("zone", d["layer"], d["net"])] += 1
    want = Counter()
    for t in cu["tracks"]:
        for a, b in zip(t["pts"], t["pts"][1:]):
            want[("seg", "B.Cu", t["net"] or "", nm(t["width"]), (nm(a[0]), nm(a[1]), nm(b[0]), nm(b[1])))] += 1
    for j in cu["jumpers"]:
        a, b = j["a"], j["b"]
        want[("seg", "F.Cu", j["net"] or "", nm(j["width"]), (nm(a[0]), nm(a[1]), nm(b[0]), nm(b[1])))] += 1
    for v in cu["vias"]:
        want[("via", v["net"] or "", nm(v["size"]), nm(v["drill"]), (nm(v["at"][0]), nm(v["at"][1])))] += 1
    for z in cu["zones"]:
        want[("zone", "B.Cu", z["net"] or "")] += 1
    assert got == want
    # every old segment / via inside the drawing region is gone
    assert not [b for b in blocks(new, ("segment", "via")) if block_uuid(b) in old]


@REAL
def test_zones_solid_clearance_0_4_unfilled():
    old, new = OLD_PCB.read_text(), NEW_PCB.read_text()
    zs = [b for b in new_blocks(old, new) if b.startswith("\n\t(zone")]
    assert zs
    for z in zs:
        assert '(layer "B.Cu")' in z and "(connect_pads yes\n\t\t\t(clearance 0.4)\n\t\t)" in z
        assert "(island_removal_mode 1)" in z and "filled_polygon" not in z and "(mode hatch)" not in z


@REAL
def test_conflict_unions_written_netless_and_listed():
    cu = json.loads(COPPER.read_text())
    cf = json.loads(CONFLICTS.read_text())
    listed = {c["union"]: c for c in cf["conflicts"] if c["kind"] in UNION_KINDS}
    netless = {t["union"] for t in cu["tracks"] + cu["zones"] if t["net"] is None}
    assert netless == set(listed)
    assert {t["union"] for t in cu["tracks"] + cu["zones"] if t["net"]}.isdisjoint(listed)
    for c in listed.values():
        assert {"kind", "union", "area", "bbox", "today_pads"} <= set(c) and c["area"] > 0
        for p in c["today_pads"]:
            assert {"ref", "pin", "net"} <= set(p)
    mn = [c for c in listed.values() if c["kind"] == "multi_net"]
    assert mn and all(len(c["nets"]) >= 2 for c in mn)
    # the PCB: every segment / zone of a conflict union has no net
    old, new = OLD_PCB.read_text(), NEW_PCB.read_text()
    by_pts = {d["pts"]: d for d in map(block_info, new_blocks(old, new)) if d["kind"] == "segment"}
    for t in cu["tracks"]:
        if t["union"] in listed:
            a, b = t["pts"][0], t["pts"][1]
            assert by_pts[(nm(a[0]), nm(a[1]), nm(b[0]), nm(b[1]))]["net"] == ""
    for k, s in cf["summary"].items():
        assert s["count"] == sum(1 for c in cf["conflicts"] if c["kind"] == k)


@REAL
def test_jumper_ends_snapped_and_vias_on_their_copper():
    cu = json.loads(COPPER.read_text())
    union_geom = {}
    for t in cu["tracks"]:
        union_geom.setdefault(t["union"], []).append(LineString(t["pts"]).buffer(t["width"] / 2, 16))
    for z in cu["zones"]:
        union_geom.setdefault(z["union"], []).append(Polygon(z["polygon"], z["holes"]))
    union_geom = {u: unary_union(g) for u, g in union_geom.items()}
    vias = {(v["jumper"], v["end"]): v for v in cu["vias"]}
    assert len(cu["jumpers"]) == 22
    for j in cu["jumpers"]:
        assert j["layer"] == "F.Cu" and j["width"] == 1.0
        for e in "ab":
            end = j[f"end_{e}"]
            assert end["shift"] <= 1.0
            assert end["at"] == j[e]
            if end["via"]:
                v = vias[(j["id"], e)]
                assert v["at"] == j[e] and v["net"] == j["net"] and v["size"] == 0.6 and v["drill"] == 0.3
                assert union_geom[j["union"]].contains(Point(v["at"]))       # the via lands on its own copper
            else:
                assert end["how"] == "pad" and (j["id"], e) not in vias
    assert len(vias) == sum(j[f"end_{e}"]["via"] for j in cu["jumpers"] for e in "ab")
