import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import case_geom as cg  # noqa: E402

PARTS = json.loads((HERE.parent / "parts.json").read_text())
TH = math.radians(20.0)


def P(**kw):
    return cg.Params(**kw)


def bar(c, name):
    return next(b for b in c.bars if b["name"] == name)


def test_rail_axes():
    c = cg.build(P())
    axes = [a for b in c.bars for a in b["m3_axes"]]
    for got, want in zip(axes, [5.4, 39.05, 49.875, 172.375]):
        assert got == pytest.approx(want, abs=0.001)
    pts = [pt for b in c.bars for pt in b["m3_cheek"]]
    for a, b in zip(pts, pts[1:]):
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        assert ang == pytest.approx(20.0, abs=0.01)


@pytest.mark.parametrize("t", [11.5, 12.0, 12.3])
def test_inner_width(t):
    c = cg.build(P(ply_t=t))
    assert c.inner_w == pytest.approx(528.72, abs=1e-6)
    assert c.outer_w == pytest.approx(528.72 + 2 * t, abs=1e-6)
    assert cg.check(c) == []
    assert all(p["w"] == pytest.approx(528.72) for p in c.parts)


def test_tilt():
    c = cg.build(P())
    assert cg.top_edge_angle(c) == pytest.approx(20.0, abs=0.2)
    # independently written numbers: s=177.8 on the face plane (d=-1.6), cos/sin of 20 deg
    assert c.cheek[3][0] == pytest.approx(177.8 * 0.9396926 - 1.6 * 0.3420201, abs=1e-3)
    assert c.cheek[3][1] - c.y0 == pytest.approx(1.6 * 0.9396926 + 177.8 * 0.3420201, abs=1e-3)


def test_clearance_envelope():
    c = cg.build(P(power_zone_mode="tail"))
    # lowest point of the 1U panel extent: s=2.4, d=35+1.6 -> y0 = 12 + 5 + 36.6 cos - 2.4 sin
    assert c.y0 == pytest.approx(17.0 + 36.6 * 0.9396926 - 2.4 * 0.3420201, abs=1e-3)
    c = cg.build(P())
    assert c.floor_top == pytest.approx(12.0)
    for name, poly in c.env.items():
        assert min(y for _, y in poly) >= c.floor_top + 5.0 - 1e-6, name
        assert max(x for x, _ in poly) <= c.back_inner - 5.0 + 1e-6, name
        assert min(x for x, _ in poly) >= c.plank_inner + 5.0 - 1e-6, name
    assert c.env["3U"] and c.env["1U"]
    # depth rectangles: panel_t extra margin, from the panel underside
    assert c.env_d["3U"] == pytest.approx(41.3 + 1.6)
    assert c.env_d["1U"] == pytest.approx(35.0 + 1.6)


def test_bars():
    c = cg.build(P())
    assert [b["name"] for b in c.bars] == ["1U-bottom", "mid", "3U-top"]
    b1, bm, b3 = c.bars
    assert (b1["s0"], b1["s1"]) == pytest.approx((0, 12))
    assert (bm["s0"], bm["s1"]) == pytest.approx((34.45, 54.45))
    assert (b3["s0"], b3["s1"]) == pytest.approx((165.8, 177.8))
    assert [b["m4_s"] for b in c.bars] == pytest.approx([6.0, 44.45, 171.8])
    for b in c.bars:
        assert b["d0"] == 0 and b["d1"] == 8.0 and b["m4_d"] == 4.0 and b["len"] == 528.3
    assert bm["m3_axes"] == pytest.approx([39.05, 49.875])
    m4 = [h for h in c.cheek_holes if h[3] == "rail_m4"]
    assert len(m4) == 3 and all(h[2] == 5.5 for h in m4)
    assert cg.check(c) == []
    # outer bar 15x8: M3 axes stay, edges and M4 change
    c15 = cg.build(P(bar_w_outer=15.0))
    assert (c15.bars[0]["s0"], c15.bars[0]["s1"]) == pytest.approx((0, 15))
    assert c15.bars[0]["m4_s"] == pytest.approx(7.5)
    assert (c15.bars[2]["s0"], c15.bars[2]["s1"]) == pytest.approx((162.8, 177.8))
    assert c15.bars[2]["m4_s"] == pytest.approx(170.3)
    assert [b["m3_axes"] for b in c15.bars] == [b["m3_axes"] for b in c.bars]
    assert cg.check(c15) == []


def test_bars_errors():
    with pytest.raises(cg.CaseError, match="intersects"):
        cg.build(P(bar_w_outer=40.0))        # crosses the middle bar
    with pytest.raises(cg.CaseError, match="leaves its row"):
        cg.build(P(bar_w_outer=200.0))       # leaves its row
    with pytest.raises(cg.CaseError, match="intersects"):
        cg.build(P(bar_w_mid=80.0))          # hits both outer bars
    with pytest.raises(cg.CaseError, match="thicker than rail_depth"):
        cg.build(P(bar_t=11.0))


def test_check_flags_bar_problems():
    c = cg.build(P())
    c.bars[0]["s1"] = 40.0                   # now crosses the middle bar
    assert any("intersects" in m for m in cg.check(c))


def test_m4_edge_distance():
    c = cg.build(P())
    import shapely.geometry as sg
    poly = sg.Polygon(c.cheek)
    for x, y, d, k in c.cheek_holes:
        if k == "rail_m4":
            assert poly.exterior.distance(sg.Point(x, y)) >= 5.0 - 1e-6
    # shrink the allowed distance -> error
    with pytest.raises(cg.CaseError, match="M4"):
        cg.build(P(m4_edge_min=6.0))


def test_cheek_top_edge():
    c = cg.build(P())
    # top edge lies in the panel face plane: panel_t above the bar-top plane.
    # Bar top plane point s=0,d=0 -> (0, y0); face plane point s=0,d=-1.6.
    xf, yf = -1.6 * math.sin(TH), c.y0 + 1.6 * math.cos(TH)
    top = c.top_edge
    (xa, ya), (xb, yb) = top
    # distance of the face-plane point from the top edge line
    dist = abs((xb - xa) * (ya - yf) - (xa - xf) * (yb - ya)) / math.hypot(xb - xa, yb - ya)
    assert dist == pytest.approx(0.0, abs=1e-6)
    # plank rear face does not pass s=0 on the bar's face side
    assert c.plank_inner <= 0.0 + 1e-9
    # M13: horizontal distance plank face -> bar front-bottom (s=0,d=0) and front-top
    # (s=0,d=8: x = 8 sin 20) corners is at least the clearance
    for dd in (0.0, 8.0):
        assert 0.0 + dd * 0.3420201 - c.plank_inner >= 5.0 - 1e-6
    assert c.plank_inner == pytest.approx(-5.0, abs=1e-6)
    assert c.plank_inner <= min(x for x, _ in c.env["1U"]) - 5.0 + 1e-6


@pytest.mark.parametrize("mode", ["raise", "tail"])
def test_power_zone(mode):
    import shapely.geometry as sg
    c = cg.build(P(power_zone_mode=mode))
    z = c.power_zone
    assert (z["w"], z["depth"], z["h"]) == (120.0, 80.0, 35.0)
    assert len(z["holes"]) == 4
    assert z["x1"] == pytest.approx(c.back_inner)          # rear face on the back wall
    box = sg.box(z["x0"], c.floor_top, z["x1"], c.floor_top + 35.0)
    for k in ("3U", "1U"):
        assert box.intersection(sg.Polygon(c.env[k])).area == pytest.approx(0.0, abs=1e-9)
    assert box.distance(sg.Polygon(c.env["3U"])) >= 5.0 - 1e-6
    # vertical gap at the rear-top corner: underside line of the 3U envelope (d = 42.9)
    xa, ya = c.env["3U"][3]
    gap = ya + (z["x1"] - xa) * math.tan(TH) - (c.floor_top + 35.0)
    assert gap >= 15.0 - 1e-6
    assert c.inner_w - 120.0 >= 2 * 15.0
    # back wall stays 5 mm behind the 3U rear face (no tail) in raise mode
    rear = max(x for x, _ in c.env["3U"])
    if mode == "raise":
        assert c.back_inner == pytest.approx(rear + 5.0, abs=1e-3)
        assert c.y0_extra > 0
    else:
        assert c.back_inner > rear + 5.0 and c.y0_extra == 0


def test_power_zone_modes_compare():
    r, t = cg.build(P()), cg.build(P(power_zone_mode="tail"))
    assert r.front_h > t.front_h and r.depth < t.depth
    assert r.y0 - t.y0 == pytest.approx(r.y0_extra, abs=1e-6)


def test_power_zone_not_fitting():
    with pytest.raises(cg.CaseError, match="power zone"):
        cg.build(P(power_zone=(120.0, 80.0, 90.0)))
    with pytest.raises(cg.CaseError, match="power zone"):
        cg.build(P(max_y0_extra=2.0))
    with pytest.raises(cg.CaseError, match="lateral"):
        cg.build(P(power_zone=(500.0, 80.0, 35.0)))


def test_depth_1u_45():
    c35 = cg.build(P())
    c45 = cg.build(P(depth_1u=45.0))
    # compact mode: the power zone already forces y0 up by more than 1U depth would, so
    # the front height is unchanged (within 0.01 mm); it grows when 1U binds (tail mode)
    assert c45.front_h == pytest.approx(c35.front_h, abs=0.01)
    assert c45.y0_extra < c35.y0_extra
    t35 = cg.build(P(power_zone_mode="tail"))
    t45 = cg.build(P(depth_1u=45.0, power_zone_mode="tail"))
    assert t45.front_h > t35.front_h
    assert cg.check(t45) == []
    assert cg.check(c45) == []


def test_jack_counterbore():
    c = cg.build(P())
    j = c.dc_jack
    mx = PARTS["dc_jack"]["max_panel_t"]
    assert 2.0 <= j["remaining"] <= mx
    assert j["remaining"] == pytest.approx(3.0)
    assert j["cb_depth"] == pytest.approx(12.0 - 3.0)
    assert j["hole_d"] == pytest.approx(12.7 + 0.3)
    back = next(p for p in c.parts if p["name"] == "back")
    assert 15 <= j["x"] <= back["w"] - 15 and 15 <= j["y"] <= back["h"] - 15
    # nut volume (6 mm deep, radius flange/2+2) clear of the envelope; band placement
    assert j["nut_depth"] == pytest.approx(9.0 - 3.0) and j["nut_r"] == pytest.approx(10.0)
    assert c.floor_top + 25.0 == pytest.approx(j["y_abs"])
    assert j["y_abs"] <= c.floor_top + 35.0 - 8.0
    import shapely.geometry as sg
    nut = sg.box(c.back_inner - 6.0, j["y_abs"] - 10.0, c.back_inner, j["y_abs"] + 10.0)
    for q in c.env.values():
        assert nut.distance(sg.Polygon(q)) >= 5.0 - 1e-6
    assert j["x"] - 10 >= 15 and j["y"] - 10 >= 0
    with pytest.raises(cg.CaseError, match="jack"):
        cg.build(P(jack_remaining=1.5))
    with pytest.raises(cg.CaseError, match="jack"):
        cg.build(P(jack_remaining=4.5))


def test_fits_one_sheet():
    c = cg.build(P())
    pl = PARTS["plywood"]
    items = cg.sheet_parts(c)
    assert sorted(i["name"] for i in items) == ["back", "cheek_L", "cheek_R", "floor", "plank"]
    out = cg.pack_sheet(items, pl["sheet_w"], pl["sheet_h"], pl["kerf"])
    assert len(out) == 5
    boxes = []
    by = {i["name"]: i for i in items}
    for name, x, y, rot in out:
        w, h = (by[name]["h"], by[name]["w"]) if rot else (by[name]["w"], by[name]["h"])
        assert x >= 0 and y >= 0 and x + w <= pl["sheet_w"] and y + h <= pl["sheet_h"]
        boxes.append((x, y, x + w + pl["kerf"], y + h + pl["kerf"]))
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] + 1e-9 or b[2] <= a[0] + 1e-9 or a[3] <= b[1] + 1e-9 or b[3] <= a[1] + 1e-9
    with pytest.raises(cg.CaseError, match="sheet"):
        cg.pack_sheet(items, 300, 300, 3.0)


def test_check_detects_problems():
    c = cg.build(P())
    bad = replace(c, cheek=[(x, y * 0.5) if i == 4 else (x, y) for i, (x, y) in enumerate(c.cheek)])
    assert cg.check(bad) != []


def test_m3_cols():
    d = json.loads((HERE.parents[2] / "panels/sh101-panel-3u/panel.json").read_text())
    n = len({round(h["x"], 3) for h in d["rail_holes"]})
    c = cg.build(P())
    for b in c.bars:
        cols = b["m3_cols_x"]
        assert cols[0] == pytest.approx(7.62)
        assert cols[-1] < b["len"] - 2.5
        assert len(cols) == n
        assert cols == sorted(cols)
    assert c.bars[0]["m3_cols_x"] == c.bars[2]["m3_cols_x"]


def test_plank_and_screws():
    c = cg.build(P())
    plank = next(q for q in c.parts if q["name"] == "plank")
    assert plank["bevel_top_deg"] == 20.0
    assert all(q["bevel_top_deg"] == 0.0 for q in c.parts if q["name"] != "plank")
    import shapely.geometry as sg
    poly = sg.Polygon(c.cheek)
    screws = [h for h in c.cheek_holes if h[3] == "screw"]
    assert all(h[2] == 4.5 for h in screws)
    assert all(poly.exterior.distance(sg.Point(h[0], h[1])) >= 5.0 for h in screws)
    floor = sorted(h[0] for h in screws if h[1] == pytest.approx(6.0))
    back = sorted(h[1] for h in screws if h[0] == pytest.approx(c.back_inner + 6.0))
    front = sorted(h[1] for h in screws if h[0] == pytest.approx(c.plank_inner - 6.0))
    assert len(floor) + len(back) + len(front) == len(screws)
    for line in (floor, back, front):
        assert len(line) >= 2
        assert all(b - a <= 120.0 + 1e-6 for a, b in zip(line, line[1:]))
    assert floor[0] == pytest.approx(c.plank_inner - 12.0 + 12.0)
    assert back[0] == pytest.approx(c.floor_top + 12.0)


def test_hole_spacing_check():
    c = cg.build(P())
    x, y, d, k = c.cheek_holes[0]
    bad = replace(c, cheek_holes=c.cheek_holes + [(x + 3.0, y, 4.0, "screw")])
    assert any("too close" in m for m in cg.check(bad))


def test_jack_beside_zone():
    c = cg.build(P())
    j, z = c.dc_jack, c.power_zone
    zone_hi = z["v0"] + z["w"]
    assert j["x"] - j["nut_r"] - zone_hi >= 5.0 - 1e-6
    assert j["x"] == pytest.approx(528.72 / 2 + 60.0 + 10.0 + 5.0)
    assert c.inner_w - j["x"] >= 15.0 and j["x"] >= 15.0
    assert j["y_abs"] == pytest.approx(c.floor_top + 25.0)
    bad = replace(c, dc_jack=dict(j, x=c.inner_w / 2))
    assert any("power zone width span" in m for m in cg.check(bad))
    with pytest.raises(cg.CaseError, match="cheek inner face"):
        cg.build(P(inner_w=528.72, power_zone=(500.0, 80.0, 35.0), cable_pass=1.0))


def test_m4_end_thread_and_tap_policy():
    c = cg.build(P())
    p = c.params
    assert (p.m4_thread_len, p.m4_drill_len, p.m4_axis_depth) == (4.0, 5.0, 4.0)
    for b in c.bars:
        assert b["m4_thread_len"] == 4.0 and b["m4_drill_len"] == 5.0 and b["m4_d"] == 4.0
    b1, bm, b3 = c.bars
    # M17: only the 3U axes are tapped
    assert b1["m3_tap_axes"] == [] and b1["m3_untapped_axes"] == [5.4]
    assert bm["m3_tap_axes"] == [49.875] and bm["m3_untapped_axes"] == [39.05]
    assert b3["m3_tap_axes"] == [172.375]
    # M16: the first/last column of the outer bars stay untapped, the mid bar taps all
    assert b3["m3_skipped_cols_x"] == [b3["m3_cols_x"][0], b3["m3_cols_x"][-1]]
    assert len(b3["m3_tap_cols_x"]) == len(b3["m3_cols_x"]) - 2
    assert bm["m3_skipped_cols_x"] == [] and bm["m3_tap_cols_x"] == bm["m3_cols_x"]
    # independently: M3 r 1.25 vs M4 r 1.65, M4 bore reaches x = 5 + 1; wall >= 1.0
    import math
    for b in c.bars:
        for a in b["m3_tap_axes"]:
            for col in b["m3_tap_cols_x"]:
                for x in (col, b["len"] - col):
                    dist = math.hypot(max(x - 6.0, 0.0), a - b["m4_s"])
                    assert dist - 1.25 - 1.65 >= 1.0


def test_m3_m4_wall_errors():
    # end columns tapped on the 12x8 outer bars: the bores merge
    with pytest.raises(cg.CaseError, match="M4 bore"):
        cg.build(P(m3_end_untapped=0))
    # a long M4 drill (12) reaching the first column also fails with the end columns tapped
    with pytest.raises(cg.CaseError, match="M4 bore"):
        cg.build(P(m4_drill_len=12.0, m3_end_untapped=0))
    # mid bar (20x8): 5.4 mm between axes, passes even with a 12 mm drill (tile panel only: its columns
    # are far from the ends)
    c = cg.build(P(m4_drill_len=12.0, panels_1u=((279.4, 7.5, 134.5),)))
    assert cg.check(c) == []
    # with the I/O panel the home-tapped column 10.18 on the 1U-bottom bar (10.18 mm from the left end, 0.6 mm
    # off the M4 axis) is the only casualty of a 12 mm drill; the mid bar is still fine
    with pytest.raises(cg.CaseError) as e:
        cg.build(P(m4_drill_len=12.0))
    assert "bar 1U-bottom" in str(e.value) and "x=10.18" in str(e.value)
    assert "bar mid" not in str(e.value) and "bar 3U-top" not in str(e.value)
    # the check() path sees it too
    c = cg.build(P())
    c.bars[2]["m3_tap_cols_x"] = c.bars[2]["m3_cols_x"]
    assert any("M4 bore" in m for m in cg.check(c))


def test_1u_columns():
    """1U-row panel holes, derived independently: the I/O 55HP panel (panels/sh101-panel-io/panel.json
    RAIL holes) at the left edge of the 3U panel -> 10.18, 139.65, 269.12; the SW tile (spec
    2026-11-08-panel-1u-and-tile) after the 55HP slot, with holes 7.5 / 134.5 -> 287.02, 414.02; the blank 21HP panel
    (panels/sh101-panel-blank/panel.json) in the last slot -> 431.82, 518.04. Bar x = hole position relative to
    the bar's left end (3U first hole - 7.62)."""
    root = HERE.parents[2]
    d = json.loads((root / "panels/sh101-panel-3u/panel.json").read_text())
    first = min(h["x"] for h in d["rail_holes"])
    edge = d["outline"][0]
    bar_left = first - 7.62                               # bar's left end in KiCad x
    io = json.loads((root / "panels/sh101-panel-io/panel.json").read_text())
    io_x = sorted({h[0] for h in io["holes"] if h[3].startswith("RAIL")})
    tile_edge = 55 * 5.08                                 # the I/O panel's 55HP slot, then the tile
    blank = json.loads((root / "panels/sh101-panel-blank/panel.json").read_text())
    blank_x = sorted({h[0] for h in blank["holes"]})
    blank_edge = (55 + 28) * 5.08                         # after the I/O and tile slots
    want = sorted([edge + h - bar_left for h in io_x] +
                  [edge + tile_edge + h - bar_left for h in (7.5, 134.5)] +
                  [edge + blank_edge + h - bar_left for h in blank_x])
    assert want == pytest.approx([10.18, 139.65, 269.12, 287.02, 414.02, 431.82, 518.04], abs=0.005)
    # the order other tools rely on: [0] I/O, [1] tile, [2] blank; no overlap, the blank ends inside 104HP
    assert [p[0] for p in cg.Params().panels_1u] == pytest.approx([0.0, 279.4, 421.64])
    assert list(cg.Params().panels_1u[2][1:]) == pytest.approx(blank_x)
    assert tile_edge + 141.90 < blank_edge and blank_edge + blank["outline"][2] < 104 * 5.08
    assert list(cg.Params().panels_1u[0][1:]) == pytest.approx(io_x)
    assert io["outline"][2] < tile_edge
    assert io["outline"][2] == pytest.approx(279.06)      # the I/O panel's own width
    c = cg.build(P())
    grid = bar(c, "mid")["m3_cols_x"]
    for b in c.bars:
        assert len(b["m3_axis_cols_x"]) == len(b["m3_axes"]) == len(b["m3_tap"])
        for a, cols in zip(b["m3_axes"], b["m3_axis_cols_x"]):
            if a < 44.45:                                  # 1U axes: s = 5.4, 39.05
                assert cols == pytest.approx(want, abs=0.001)
            else:                                          # 3U axes keep the 3U grid
                assert cols == grid
    # m3_cols_x stays the 3U grid on every bar (Blender tap_lookup indexes the panel columns by it)
    assert all(b["m3_cols_x"] == grid for b in c.bars)
    # the 1U holes stay home-tapped (M17): not in the tapped columns, axes not tapped
    assert bar(c, "1U-bottom")["m3_tap_axes"] == [] and bar(c, "mid")["m3_untapped_axes"] == [39.05]
    # worst wall to the M4 end bore of the left column (10.18 mm from the left end) is 1.32 mm
    import math
    b1 = bar(c, "1U-bottom")
    wall = math.hypot(b1["m3_axis_cols_x"][0][0] - 6.0, 5.4 - b1["m4_s"]) - 1.25 - 1.65
    assert wall == pytest.approx(1.32, abs=0.01) and wall >= 1.0
    # and of the right column (518.04, 10.26 mm from the right end) 1.40 mm
    right = math.hypot(b1["len"] - b1["m3_axis_cols_x"][0][-1] - 6.0, 5.4 - b1["m4_s"]) - 1.25 - 1.65
    assert right == pytest.approx(1.40, abs=0.01) and right >= 1.0


def test_1u_columns_checked():
    # a 1U hole 4 mm from the bar end is inside the M4 bore of the 1U-bottom bar even though it is home-tapped
    with pytest.raises(cg.CaseError, match="M4 bore"):
        cg.build(P(panels_1u=((-3.62, 7.5, 134.5),)))
    # a 1U axis too close to the bar edge: s=3.0 on the 12 mm bar leaves 3.0 - 1.25 = 1.75 mm
    with pytest.raises(cg.CaseError, match="bar edge"):
        cg.build(P(m3_axes=((3.0,), (39.05, 49.875), (172.375,))))
    # hole-to-hole wall, synthetic bar
    b = {"name": "x", "s0": 0.0, "s1": 20.0, "m3_axes": [5.0, 8.0], "m3_axis_cols_x": [[50.0], [50.0]],
         "m3_tap": [True, False], "m3_tap_axes": [5.0], "m3_tap_cols_x": [50.0]}
    msgs = cg._hole_spacing_problems([b], P())
    assert any("leave 0.50 mm of metal" in m for m in msgs)      # 3.0 - 2.5
