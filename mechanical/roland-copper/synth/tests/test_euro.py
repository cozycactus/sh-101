"""Task 5a: sc.euro on synthetic cases — clearance, edge, keep-outs, bus jog, B.Cu crossings and reachability,
shift choice on an artificial problem, orientation (mirror) check."""
import math

import numpy as np
import pytest
from shapely.geometry import LineString

from sc import euro

RES = 0.05


def _raster(w_mm=60.0, h_mm=30.0, origin=(0.0, 0.0)):
    arr = np.zeros((int(h_mm / RES), int(w_mm / RES)), bool)
    return arr, origin


def _cr(arr, origin=(0.0, 0.0)):
    return euro.CopperRaster(arr, RES, origin)


def _hline(arr, y_mm, x0_mm, x1_mm, w_mm, origin=(0.0, 0.0)):
    i0 = int(round((y_mm - w_mm / 2 - origin[1]) / RES))
    i1 = int(round((y_mm + w_mm / 2 - origin[1]) / RES))
    j0 = int(round((x0_mm - origin[0]) / RES))
    j1 = int(round((x1_mm - origin[0]) / RES))
    arr[i0:i1, j0:j1] = True


def _group(n=5, pin_pitch=2.54, pad_pitch=2.50, pin_x0=10.0, pin_y=5.0, pad_x0=16.0, pad_y=10.0, ref="JX", pad_d=1.7):
    lines = []
    for k in range(n):
        lines.append({"pin": str(k + 1), "pin_xy": (pin_x0 + k * pin_pitch, pin_y), "pin_size": [1.7, 1.7],
                      "pin_shape": "circle", "net": f"n{k}", "roland_no": k + 1, "pad_id": f"p{k}",
                      "tick_xy": (pad_x0 + k * pad_pitch, pad_y), "pad_xy": (pad_x0 + k * pad_pitch, pad_y),
                      "pad_d": pad_d, "control_pin": f"C.{k + 1}"})
    return {"ref": ref, "group": "g", "mate": "M", "side": "B", "fpid": "x", "lines": lines}


BBOX = (0.0, 0.0, 60.0, 30.0)
FAR_HOLES = [{"ref": "H9", "x": 55.0, "y": 25.0, "d": 3.2}]


# ---------------------------------------------------------------- keep-out radius and zones

def test_keepout_radius_is_largest_part_plus_margin():
    r, parts = euro.keepout_radius()
    assert parts["standoff_corners"] == pytest.approx(5.5 / math.cos(math.radians(30)))
    assert r == pytest.approx(7.0 / 2 + 0.3)          # the washer is the largest
    r2, _ = euro.keepout_radius(washer_od=0.0, head_d=0.0)
    assert r2 == pytest.approx(euro.standoff_corner_d() / 2 + 0.3)


def test_hole_zone_sees_copper_inside_radius_only():
    arr, o = _raster()
    _hline(arr, 15.0, 0, 60, 0.6)                                  # trace along y = 15 (edges 14.7 / 15.3)
    cr = _cr(arr)
    g = _group()
    near = [{"ref": "H1", "x": 30.0, "y": 18.0, "d": 3.2}]         # 2.7 mm from the trace edge
    far = [{"ref": "H1", "x": 30.0, "y": 19.5, "d": 3.2}]          # 4.2 mm
    r = 3.8
    zn = euro.zone_terms(cr, near, [g], 0.0, 0.0, r)
    zf = euro.zone_terms(cr, far, [g], 0.0, 0.0, r)
    assert bool(zn["holes"]["H1"]["bad"]) and zn["holes"]["H1"]["dist"] == pytest.approx(2.7, abs=0.06)
    assert not bool(zf["holes"]["H1"]["bad"])
    # the shift moves the Rev-A hole over the Roland copper: euro = roland + (dx, dy)
    zs = euro.zone_terms(cr, far, [g], 0.0, 2.0, r)                # roland y = 17.5 -> 2.2 mm
    assert bool(zs["holes"]["H1"]["bad"])


def test_connector_body_and_pins_against_copper():
    arr, o = _raster()
    g = _group(pin_y=5.0)
    _hline(arr, 7.0, 0, 60, 0.4)                                   # 6.8-7.2: below the body (y 3.53-6.47 with margin)
    cr = _cr(arr)
    z = euro.zone_terms(cr, [], [g], 0.0, 0.0, 3.8)
    assert not bool(z["bodies"]["JX"]["bad"]) and not bool(z["pins"]["JX"]["bad"])
    arr2, _ = _raster()
    _hline(arr2, 6.2, 0, 60, 0.4)                                  # 6.0-6.4: inside body + margin, 0.15 from pads
    z2 = euro.zone_terms(_cr(arr2), [], [g], 0.0, 0.0, 3.8)
    assert bool(z2["bodies"]["JX"]["bad"])
    assert bool(z2["pins"]["JX"]["bad"]) and float(z2["pins"]["JX"]["depth"]) == pytest.approx(0.05, abs=0.06)


# ---------------------------------------------------------------- clearance and edge

def test_line_line_clearance():
    g = _group(n=2)
    a = LineString([(5, 20), (40, 20)])
    ok = LineString([(5, 20.65), (40, 20.65)])                     # gap 0.65 - 0.4 = 0.25
    bad = LineString([(5, 20.55), (40, 20.55)])                    # gap 0.15
    t_ok = euro.slack_terms([a, ok], 0, [g], 0, 0, 0.4, BBOX, FAR_HOLES, 3.8)
    t_bad = euro.slack_terms([a, bad], 0, [g], 0, 0, 0.4, BBOX, FAR_HOLES, 3.8)
    ll = lambda t: [x for x in t if x[1] == "line-line"][0][0]
    assert ll(t_ok) == pytest.approx(0.05) and ll(t_bad) == pytest.approx(-0.05)


def test_edge_clearance():
    g = _group(n=1)
    near = LineString([(10, 0.45), (20, 0.45)])                    # copper edge 0.25 from the board edge
    ok = LineString([(10, 0.55), (20, 0.55)])                      # 0.35
    e = lambda l: [x for x in euro.slack_terms([l], 0, [g], 0, 0, 0.4, BBOX, FAR_HOLES, 3.8) if x[1] == "edge"][0][0]
    assert e(near) == pytest.approx(-0.05) and e(ok) == pytest.approx(0.05)


def test_line_enters_h_keepout():
    g = _group(n=1)
    l = LineString([(10, 20), (50, 20)])
    holes = [{"ref": "H1", "x": 30.0, "y": 23.5, "d": 3.2}]       # centre 3.5 from the line
    t = [x for x in euro.slack_terms([l], 0, [g], 0, 0, 0.4, BBOX, holes, 3.8) if x[1] == "H keep-out"][0]
    assert t[0] == pytest.approx(3.5 - 3.8 - 0.2) and t[3] == "H1"


# ---------------------------------------------------------------- bus jog

def test_jog_keeps_ends_and_is_monotone():
    l = euro.jog((0, 0), (6, 5), 1.0, 1.2)
    c = np.asarray(l.coords)
    assert tuple(c[0]) == (0, 0) and tuple(c[-1]) == (6, 5)
    assert np.all(np.diff(c[:, 1]) > 0)
    assert c[1].tolist() == [0, 1.0] and c[2].tolist() == [6, 3.8]


def test_route_group_free_space_passes_and_tight_space_fails():
    g = _group(n=5, pad_x0=16.0, pad_y=10.0)                       # shift 6 mm over 5 mm
    lines, l1, l2, slack, terms = euro.route_group(g, 0, [g], 0.0, 0.0, 0.4, BBOX, FAR_HOLES, 3.8)
    assert slack >= 0, terms
    assert len(lines) == 5 and all(t[0] >= 0 for t in terms)
    g2 = _group(n=5, pad_x0=16.0, pad_y=7.0)                       # same shift over 2 mm: pads touch the pins
    *_, slack2, terms2 = euro.route_group(g2, 0, [g2], 0.0, 0.0, 0.4, BBOX, FAR_HOLES, 3.8)
    assert slack2 < 0


def test_bcu_crossing_and_reachability():
    g = _group(n=3, pad_x0=12.0, pad_y=12.0)
    arr, o = _raster()
    cr0 = _cr(arr)
    lines = [euro.jog(ln["pin_xy"], ln["pad_xy"], 1.5, 1.5) for ln in g["lines"]]
    b0, _ = euro.bcu_check(cr0, lines, g, 0.0, 0.0, 0.4)
    assert all(x["crossings"] == 0 for x in b0)
    assert all(x["reachable"] for x in euro.bcu_reachable(cr0, g, 0.0, 0.0, 0.4, BBOX))
    # a trace between the pin row and the pad row, both ends running off the board: every line must cross it
    arr2, _ = _raster()
    _hline(arr2, 8.5, 0, 60, 0.6)
    cr = _cr(arr2)
    b, _ = euro.bcu_check(cr, lines, g, 0.0, 0.0, 0.4)
    assert all(x["crossings"] == 1 for x in b)
    assert not any(x["reachable"] for x in euro.bcu_reachable(cr, g, 0.0, 0.0, 0.4, BBOX))
    # a trace that ends before the bus: crossing on the jog, but a detour exists
    arr3, _ = _raster()
    _hline(arr3, 8.5, 5, 25, 0.6)
    assert all(x["reachable"] for x in euro.bcu_reachable(_cr(arr3), g, 0.0, 0.0, 0.4, BBOX))


def test_own_pad_copper_is_not_an_obstacle():
    g = _group(n=1, pin_x0=10.0, pad_x0=10.0, pad_y=12.0)
    arr, o = _raster()
    cr = _cr(arr)
    j, i = int(10.0 / RES), int(12.0 / RES)
    yy, xx = np.mgrid[0:arr.shape[0], 0:arr.shape[1]]
    arr[(xx - j) ** 2 + (yy - i) ** 2 <= (0.85 / RES) ** 2] = True   # the pad itself
    arr[i:i + int(5 / RES), j - 4:j + 4] = True                      # its trace going down
    lines = [euro.jog((10.0, 5.0), (10.0, 12.0), 1.0, 1.0)]
    b, _ = euro.bcu_check(_cr(arr), lines, g, 0.0, 0.0, 0.4)
    assert b[0]["crossings"] == 0 and b[0]["slack_mm"] >= 0


# ---------------------------------------------------------------- shift choice

def test_minimax_dx_and_outline_range():
    ga = _group(n=1, pin_x0=10.0, pad_x0=30.0, ref="A")            # offset -20
    gb = _group(n=1, pin_x0=50.0, pad_x0=60.0, ref="B")            # offset -10
    dx, s = euro.minimax_dx([ga, gb])
    assert dx == pytest.approx(-15.0) and s == pytest.approx(5.0)
    m, per = euro.max_shift([ga, gb], np.array([-15.0, -12.0]))
    assert m.tolist() == pytest.approx([5.0, 8.0])
    edge = [(20, 10), (70, 10), (70, 30), (20, 30)]
    lo_x, hi_x, lo_y, hi_y = euro.shift_range(edge, (0, 0, 60, 25))
    assert (lo_x, hi_x, lo_y, hi_y) == pytest.approx((-20, -10, -10, -5))
    assert bool(euro.outline_inside(edge, (0, 0, 60, 25), -15, -7))
    assert not bool(euro.outline_inside(edge, (0, 0, 60, 25), -9, -7))


def test_choose_shift_prefers_free_keepout_over_smaller_shift():
    """Two lines (offsets -20, -10: best dx -15, shift 5).  Copper near the H hole forbids dx in (-16, -14);
    the choice must leave the minimax and take the nearest free dx (shift 6), then the smallest shift."""
    ga = _group(n=1, pin_x0=10.0, pin_y=3.0, pad_x0=30.0, pad_y=8.0, ref="A")
    gb = _group(n=1, pin_x0=40.0, pin_y=3.0, pad_x0=50.0, pad_y=8.0, ref="B")
    arr, o = _raster(w_mm=80, h_mm=40)
    # roland copper strip at x 34-36 (all y); the H hole at euro (20, 30): roland (20 - dx, 30 - dy), inside the raster
    arr[:, int(34 / RES):int(36 / RES)] = True
    cr = _cr(arr)
    holes = [{"ref": "H1", "x": 20.0, "y": 30.0, "d": 3.2}]
    edge = [(25, 5), (60, 5), (60, 20), (25, 20)]
    scan = euro.scan_shifts(cr, [ga, gb], holes, edge, (0, 0, 80, 40), 1.0, step=0.5)
    best, table = euro.choose_shift(scan, lambda dx, dy: 1.0)
    assert best["n_holes"] == 0
    assert abs(best["dx"] + 15) == pytest.approx(2.0, abs=0.01) or abs(best["dx"] + 15) == pytest.approx(2.5, abs=0.01)
    assert best["smax"] == pytest.approx(5 + abs(best["dx"] + 15))
    # without the copper the minimax wins
    scan0 = euro.scan_shifts(_cr(np.zeros_like(arr)), [ga, gb], holes, edge, (0, 0, 80, 40), 1.0, step=0.5)
    best0, _ = euro.choose_shift(scan0, lambda dx, dy: 1.0)
    assert best0["dx"] == pytest.approx(-15.0) and best0["smax"] == pytest.approx(5.0)


def test_choose_shift_puts_bus_geometry_first():
    ga = _group(n=1, pin_x0=10.0, pad_x0=30.0, ref="A")
    gb = _group(n=1, pin_x0=40.0, pad_x0=50.0, ref="B")
    cr = _cr(np.zeros((800, 1600), bool))
    edge = [(25, 5), (60, 5), (60, 20), (25, 20)]
    scan = euro.scan_shifts(cr, [ga, gb], [], edge, (0, 0, 80, 40), 1.0, step=0.5)
    # bus fits only when dy >= 15
    best, _ = euro.choose_shift(scan, lambda dx, dy: 1.0 if dy >= 15 else -1.0)
    assert best["dy"] >= 15 and best["bus_ok"]


# ---------------------------------------------------------------- orientation

def test_orientation_check_detects_mirror():
    """Six different ICs at irregular places; Roland holes = Rev-A pads shifted (+ noise).  As is: slopes +1;
    the same board mirrored in x: the layout of the matched parts gives slope -1."""
    rng = np.random.default_rng(3)
    kinds = [(4, 7.62, False), (7, 7.62, False), (8, 7.62, True), (20, 15.24, False), (9, None, False), (8, 7.62, False)]
    places = [(20, 12), (95, 30), (160, 8), (230, 25), (330, 15), (400, 33)]
    parts, holes = [], []
    for k, ((n, w, vert), (cx, cy)) in enumerate(zip(kinds, places)):
        rows = (0,) if w is None else (0, w)
        pads = []
        for b in rows:
            for a in range(n):
                x, y = (cx + a * 2.54, cy + b) if not vert else (cx + b, cy + a * 2.54)
                pads.append({"x": x, "y": y})
        parts.append({"ref": f"U{k + 1}", "value": "x", "pads": pads})
        for q in pads:
            holes.append({"board": "synth", "class": "hole", "xy_mm": [q["x"] + 5 + rng.normal(0, 0.05),
                                                                       q["y"] + 80 + rng.normal(0, 0.05)]})
    reva = {"parts": parts}
    res = euro.orientation_check(reva, {"holes": holes, "grid_candidates": []}, (-5, -80))
    assert not res["mirror"]
    assert res["fit_roland_vs_reva"]["slope_x"] == pytest.approx(1.0, abs=0.01)
    assert res["fit_roland_vs_reva"]["slope_y"] == pytest.approx(1.0, abs=0.01)
    mh = [{"board": "synth", "class": "hole", "xy_mm": [450 - h["xy_mm"][0], h["xy_mm"][1]]} for h in holes]
    res_m = euro.orientation_check(reva, {"holes": mh, "grid_candidates": []}, (-5, -80), search_mm=450)
    assert res_m["mirror"] and res_m["fit_roland_vs_reva"]["slope_x"] == pytest.approx(-1.0, abs=0.01)
