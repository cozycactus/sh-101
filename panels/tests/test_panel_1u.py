"""Task 3: geometry and alignment of the 1U 28HP button-tile front panel.

The panel frame is the tile board's frame: the panel's left-top corner is (99.05, 91.975) in tile coordinates
(the board is 1.0 mm above the panel centre).  The brief's control values are panel coordinates from that corner;
the geometry functions return tile coordinates (like panel_geom does for the 3U panel), so the tests subtract the
outline origin.  Windows are milled slots with router radius 0.8: buttons 12.6 x 12.6 (B32-1310 cap 12.0 + 0.6),
LEDs 5.6 x 2.6 (WP113IDT lens 5.0 x 2.0 + 0.6, so the sharp lens corner clears the r 0.8 window corner)."""
import json
import math
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from shapely.geometry import Point, box

import check_panel
import check_panel_1u
import controls
import make_panel_1u
import panel_1u_geom as pg1
import panel_geom

ROOT = Path(__file__).resolve().parents[2]
TILE = ROOT / "sh101-sw-1u" / "sh101-sw-1u.kicad_pcb"
PANEL_DIR = ROOT / "panels" / "sh101-panel-1u"
PANEL = PANEL_DIR / "sh101-panel-1u.kicad_pcb"
GEOMETRY = ROOT / "mechanical" / "case" / "out" / "geometry.json"
PARTS = json.loads((ROOT / "panels" / "parts_1u.json").read_text())
KICAD_CLI = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")

TOL = 0.01
POS_TOL = 1e-3
BUTTON_REFS = ["SW14", "SW13", "SW12", "SW11", "SW10", "SW9", "SW8"]
LED_REFS = ["D46", "D45", "D44", "D43", "D42", "D41", "D40"]
BUTTON_X = 17.61
BUTTON_PITCH = 17.78
BUTTON_Y = 23.025
LED_Y = 14.225
WEB = 1.20
HEAD_R = 5.7 / 2


@pytest.fixture(scope="module")
def outline():
    return pg1.outline(TILE)


@pytest.fixture(scope="module")
def opens():
    return {o.ref: o for o in pg1.openings(TILE, PARTS)}


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("panel-1u") / "sh101-panel-1u.kicad_pcb"
    make_panel_1u.write(out)
    return {"out": out, "panel": check_panel.read_panel(out)}


def _local(outline, x, y):
    return round(x - outline[0], 6), round(y - outline[1], 6)


def _bar_boxes():
    geom = json.loads(GEOMETRY.read_text())
    return geom, [box(b["s0"], b["d0"], b["s1"], b["d1"]) for b in geom["bars"]]


def _s(y, y0):
    geom = json.loads(GEOMETRY.read_text())
    return geom["params"]["panel_1u"][1] - (y - y0)


def _conn_s_range(fp, y0):
    """s range of a connector footprint's courtyard (B.CrtYd rect), in the panel's s frame."""
    rects = [g for k, g in fp.graphics("B.CrtYd") if k == "fp_rect"] \
        or [g for k, g in fp.graphics("F.CrtYd") if k == "fp_rect"]
    assert rects, f"{fp.ref}: no courtyard"
    g = max(rects, key=lambda r: max(abs(r["end"][0] - r["start"][0]), abs(r["end"][1] - r["start"][1])))
    pts = [fp.to_board((x, y)) for x in (g["start"][0], g["end"][0]) for y in (g["start"][1], g["end"][1])]
    s = [_s(p[1], y0) for p in pts]
    return min(s), max(s)


# ------------------------------------------------------------------------------------------------- outline / holes
def test_outline(outline):
    x0, y0, x1, y1 = outline
    assert (x0, y0) == pytest.approx((99.05, 91.975), abs=TOL)
    assert (x1 - x0, y1 - y0) == pytest.approx((141.90, 39.65), abs=TOL)
    bx0, by0, bx1, by1 = panel_geom.board_bbox(TILE.read_text())
    assert (bx1 - bx0, by1 - by0) == pytest.approx((140.0, 21.6), abs=TOL)
    assert (by0 + by1) / 2 == pytest.approx((y0 + y1) / 2 - 1.0, abs=TOL)     # board centre 1.0 above panel centre


def test_rail_holes(outline, generated):
    x0, y0, x1, y1 = outline
    holes = pg1.rail_holes(outline)
    assert len(holes) == 4
    assert {_local(outline, x, y) for x, y in holes} == {
        (7.5, 3.0), (134.5, 3.0), (7.5, 36.65), (134.5, 36.65)}
    assert pg1.RAIL_D == 3.2
    for x, y in holes:
        hit = [h for h in generated["panel"].holes if math.dist((h.cx, h.cy), (x, y)) <= POS_TOL]
        assert hit and abs(2 * hit[0].r - 3.2) <= POS_TOL, (x, y)


def test_standoff_holes(outline, generated):
    holes = pg1.standoff_holes(TILE)
    assert len(holes) == 4
    assert {(*_local(outline, x, y), round(d, 6)) for x, y, d in holes} == {
        (5.45, 19.025, 3.2), (136.45, 19.025, 3.2), (62.06, 11.025, 3.2), (79.84, 11.025, 3.2)}
    for x, y, d in holes:
        hit = [h for h in generated["panel"].holes if math.dist((h.cx, h.cy), (x, y)) <= POS_TOL]
        assert hit and abs(2 * hit[0].r - d) <= POS_TOL, (x, y, d)


# ------------------------------------------------------------------------------------------------- windows
def test_button_windows(outline, opens):
    assert set(opens) == set(BUTTON_REFS) | set(LED_REFS)
    for k, ref in enumerate(BUTTON_REFS):
        o = opens[ref]
        assert o.shape == "slot" and o.kind == "button"
        assert _local(outline, o.cx, o.cy) == pytest.approx((BUTTON_X + BUTTON_PITCH * k, BUTTON_Y), abs=POS_TOL)
        assert (o.length, o.width, o.r, o.angle) == pytest.approx((12.6, 12.6, 0.8, 0.0), abs=POS_TOL)


def test_led_windows(outline, opens):
    for k, ref in enumerate(LED_REFS):
        o = opens[ref]
        assert o.shape == "slot" and o.kind == "led"
        assert _local(outline, o.cx, o.cy) == pytest.approx((BUTTON_X + BUTTON_PITCH * k, LED_Y), abs=POS_TOL)
        assert (o.length, o.width, o.r, o.angle) == pytest.approx((5.6, 2.6, 0.8, 0.0), abs=POS_TOL)


def test_not_mirrored(outline, opens):
    assert opens["SW14"].cx < opens["SW8"].cx                              # 17.61 left of 124.29, not mirrored
    for led, button in (("D46", "SW14"), ("D40", "SW8")):
        assert opens[led].cx == pytest.approx(opens[button].cx, abs=POS_TOL)
        assert opens[led].cy < opens[button].cy                            # LED above its button (KiCad y grows down)


def test_web_led_to_button(opens):
    for led, button in zip(LED_REFS, BUTTON_REFS):
        web = ((opens[button].cy - opens[button].width / 2)
               - (opens[led].cy + opens[led].width / 2))
        assert web == pytest.approx(WEB, abs=0.02), (button, led, web)


def test_missing_part_raises():
    """A part missing from panels/parts_1u.json raises KeyError naming it (brief step 3)."""
    parts = dict(PARTS)
    del parts["WP113IDT"]
    with pytest.raises(KeyError, match="WP113IDT"):
        pg1.openings(TILE, parts)
    parts = dict(PARTS)
    del parts["B32-1310"]
    with pytest.raises(KeyError, match="B32-1310"):
        pg1.openings(TILE, parts)


# ------------------------------------------------------------------------------------------------- checks
def test_check_ok(generated):
    assert check_panel_1u.run(TILE, generated["out"], GEOMETRY) == []


def test_check_flags_shift(tmp_path, opens):
    """A window moved 0.5 mm off its button / LED is reported with its reference."""
    for ref, (dx, dy) in (("SW14", (0.5, 0.0)), ("D46", (0.0, 0.5))):
        shifted = [replace(o, cx=o.cx + dx, cy=o.cy + dy) if o.ref == ref else o for o in opens.values()]
        out = tmp_path / f"panel-{ref}.kicad_pcb"
        make_panel_1u.write(out, openings=shifted)
        msgs = check_panel_1u.run(TILE, out, GEOMETRY)
        assert msgs and any(ref in m for m in msgs), (ref, msgs)


@pytest.mark.parametrize("ref, change", [
    ("D46", {"dy": 0.05}),
    ("SW14", {"dx": 0.09}),
    ("D46", {"length": 5.5, "width": 2.5}),
])
def test_check_flags_small_window_error(tmp_path, opens, ref, change):
    """A window a little off in place or size still holds its part, and must be reported all the same."""
    fields = {k: v for k, v in change.items() if k in ("length", "width")}
    wrong = [replace(o, cx=o.cx + change.get("dx", 0), cy=o.cy + change.get("dy", 0), **fields) if o.ref == ref else o
             for o in opens.values()]
    out = tmp_path / "panel-small-error.kicad_pcb"
    make_panel_1u.write(out, openings=wrong)
    msgs = check_panel_1u.run(TILE, out, GEOMETRY)
    assert any(ref in m and "off the" in m for m in msgs), msgs


def test_check_flags_lens_corner(tmp_path, opens):
    """A window whose r 0.8 corner arc cuts the sharp lens corner is reported (the old 5.3 x 2.3 window)."""
    o = opens["D46"]
    small = [replace(x, length=5.3, width=2.3) if x.ref == "D46" else x for x in opens.values()]
    out = tmp_path / "panel-lens-corner.kicad_pcb"
    make_panel_1u.write(out, openings=small)
    msgs = check_panel_1u.run(TILE, out, GEOMETRY)
    assert any("D46" in m and "corner" in m for m in msgs), (o, msgs)


def test_writer_cuts(generated):
    pnl = generated["panel"]
    assert pnl.thickness == pytest.approx(1.6, abs=1e-6)
    assert len(pnl.cutouts) == 14
    assert len([h for h in pnl.holes if abs(2 * h.r - 3.2) <= POS_TOL]) == 8   # 4 rail + 4 standoff
    for c in pnl.cutouts:
        assert not c.sharp_corners, c.poly.centroid
        assert c.arcs and min(c.arcs) >= pg1.ROUTER_R - 1e-4, c.arcs


# ------------------------------------------------------------------------------------------------- case / bars
def test_bars_clearance(outline):
    """Board and the 6.35-across-corners hex standoffs stay >= 0.2 mm from the bars of geometry.json; J1/J2 do not
    enter the bar zone.  Panel y -> s: s = panel_1u[1] - (y - y0); depth from the panel rear is the second axis."""
    geom, bars = _bar_boxes()
    y0 = outline[1]
    bx0, by0, bx1, by1 = panel_geom.board_bbox(TILE.read_text())
    board = box(min(_s(by0, y0), _s(by1, y0)), 7.0, max(_s(by0, y0), _s(by1, y0)), 8.6)  # board front 7.0, back 8.6
    for b in bars:
        assert board.distance(b) >= 0.2 - 1e-9, ("board", b.bounds, board.distance(b))
    for x, y, d in pg1.standoff_holes(TILE):
        s = _s(y, y0)
        hex_box = box(s - 6.35 / 2, 0.0, s + 6.35 / 2, 7.0)            # standoff 7 mm from the panel rear
        for b in bars:
            assert hex_box.distance(b) >= 0.2 - 1e-9, ("standoff", x, y, b.bounds, hex_box.distance(b))
    fps = {fp.ref: fp for fp in controls.footprints(TILE.read_text())}
    for ref in ("J1", "J2"):
        s0, s1 = _conn_s_range(fps[ref], y0)
        conn = box(s0, 8.6, s1, 8.6 + 2.54)                            # on the board back, 2.54 mm body
        for b in bars:
            assert conn.distance(b) >= 0.2 - 1e-9, (ref, b.bounds, conn.distance(b))


def test_heads_clear(outline, opens):
    """ISO 7380 M3 button head dk 5.7 at every standoff: >= 0.3 mm from every window."""
    for x, y, d in pg1.standoff_holes(TILE):
        head = Point(x, y).buffer(HEAD_R, quad_segs=64)
        for o in opens.values():
            clear = head.distance(panel_geom.opening_geometry(o))
            assert clear >= 0.3 - 1e-9, (x, y, o.ref, clear)


@pytest.mark.skipif(not KICAD_CLI.exists(), reason="needs kicad-cli")
def test_drc(generated, tmp_path):
    report = tmp_path / "drc.txt"
    r = subprocess.run([str(KICAD_CLI), "pcb", "drc", "--severity-all", "--exit-code-violations",
                        "-o", str(report), str(generated["out"])], capture_output=True, text=True)
    text = report.read_text() if report.exists() else ""
    assert r.returncode == 0, r.stdout + r.stderr + text
    assert "Found 0 DRC violations" in text, text
