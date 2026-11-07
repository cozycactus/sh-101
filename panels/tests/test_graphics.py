"""Task 5: SH-101-style panel graphics (panels/tools/graphics.py, panels/labels.json, the graphics in make_panel and
the silkscreen checks of check_panel).  The panel is generated from the working control board, as make_panel.main
does, into a temporary directory."""
import json
import math
import re
from pathlib import Path

import pytest
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

import check_panel
import controls
import graphics
import make_panel

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
KNOBS = ROOT / "panels" / "knobs.json"
STANDOFFS = ROOT / "panels" / "standoffs.json"

# Grayhill Series 56 datasheet rev 2024/10, p.1 'PC Mount Style' front (shaft-end) view: POS. 1 lies Angle A = 105 deg
# clockwise from the bushing-flat line for the 30 deg throw; p.2: positions advance clockwise seen from the shaft end,
# 30 deg apart, so with the stops at 1-4 position 1 is the fully counter-clockwise one.
ANGLE_A = 105.0
THROW = 30.0
CLEAR = 0.3              # task brief: silkscreen >= 0.3 mm from every cutout and hole
RAIL_STRIP = 10.0        # Eurorack rail strip at the top / bottom panel edge (panel_geom.RAIL_ZONE)
SCREW_HEAD_R = 2.8       # ISO 7045 M3 pan head dk 5.6 on the panel face at every standoff hole


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    ol, holes, ops, _ = make_panel.build()
    cs = controls.read_controls(PCB, plan=controls.load_plan())
    labels = graphics.load_labels()
    fab = graphics.load_fab()
    lay = graphics.layout(cs, labels, ops, fab, board_pcb=PCB, outline=ol, holes=holes)
    out = tmp_path_factory.mktemp("panel") / "panel.kicad_pcb"
    make_panel.write(out, ol, holes, ops, graphics=graphics.render(lay, out.stem))
    return {"cs": {c.ref: c for c in cs}, "labels": labels, "fab": fab, "lay": lay, "out": out, "outline": ol}


def _fp(ref):
    return next(f for f in controls.footprints(PCB.read_text()) if f.ref == ref)


def _cw12(v):
    """Board vector (y down) -> clockwise angle from 12 o'clock in degrees, [0, 360)."""
    return math.degrees(math.atan2(v[0], -v[1])) % 360.0


def _adiff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _centre(item):
    x0, y0, x1, y1 = item.geom.bounds
    return ((x0 + x1) / 2, (y0 + y1) / 2)


# ------------------------------------------------------------------------------------------------- rotary legends
def test_s3_position1_is_ccw_end(built):
    lay, labels = built["lay"], built["labels"]
    off = labels["rotary"]["pointer_offset_deg"]
    for ref, first in (("S3", "16'"), ("S2", "TRIANGLE")):
        fp = _fp(ref)
        # the footprint draws the bushing flats (.203 = 5.16 across) as vertical F.Fab lines: the flat line is the
        # footprint's 12 o'clock, the datum of Angle A
        flats = [g for k, g in fp.graphics("F.Fab") if k == "fp_line"
                 and abs(g["start"][0] - g["end"][0]) < 1e-6 and abs(abs(g["start"][0]) - 5.16 / 2) < 0.01]
        assert len(flats) == 2
        pos1 = (ANGLE_A - fp.rot + off) % 360.0              # KiCad orientation turns counter-clockwise on screen
        names = [p["name"] for p in labels["controls"][ref]["positions"]]
        assert names[0] == first and len(names) == 4
        legends = {it.value: it for it in lay.items if it.kind == "position" and it.ref == ref}
        assert set(legends) == set(names)
        for k, n in enumerate(names):                        # position 1 at POS. 1, the others clockwise from it
            c = _centre(legends[n])
            assert _adiff(_cw12((c[0] - fp.x, c[1] - fp.y)), pos1 + THROW * k) < 2.0, (ref, n)
        assert [round(a, 6) for a in lay.detents[ref]] == [round((pos1 + THROW * k) % 360.0, 6) for k in range(4)]
    # on this board (control-board Task 5g, S2/S3 at 211.5 deg) position 1 lies left of the shaft, 16.5 deg below the
    # horizontal (task-5g report: 163.5 deg on screen), i.e. 253.5 deg clockwise from 12 o'clock
    s3 = {it.value: it for it in lay.items if it.kind == "position" and it.ref == "S3"}
    c = _centre(s3["16'"])
    assert _adiff(_cw12((c[0] - 182.220862, c[1] - 185.184907)), 253.5) < 2.0


# ------------------------------------------------------------------------------------------------- slider scales
def test_scale_direction(built):
    lay = built["lay"]
    sliders = [c for c in built["cs"].values() if c.kind == "slider"]
    assert len(sliders) == 16
    numbered = 0
    for c in sliders:
        fp = _fp(c.ref)
        pads = {n: fp.to_board((x, y)) for n, x, y in fp.pads() if n}
        u = c.axis_dir

        def s(p):
            return (p[0] - c.mid[0]) * u[0] + (p[1] - c.mid[1]) * u[1]

        end3 = math.copysign(c.parts["travel"] / 2, s(pads["3"]))    # travel end on the pin-3 side
        assert s(pads["1"]) * end3 < 0                                 # pin 1 at the other end
        ticks = lay.ticks[c.ref]
        assert sorted(ticks) == list(range(11))
        assert abs(s(ticks[10]) - end3) < 1e-6 and abs(s(ticks[0]) + end3) < 1e-6
        assert all(abs(s(ticks[v]) - (-end3 + v * end3 / 5)) < 1e-6 for v in range(11))
        for it in (it for it in lay.items if it.kind == "scale" and it.ref == c.ref):
            v = int(it.value)
            assert min(range(11), key=lambda w: abs(s(ticks[w]) - s(_centre(it)))) == v, (c.ref, v)
            numbered += v == 10
        # this board: pin 3 at the top on all 16 (control-board Task 5d review) -> 10 at the top
        assert ticks[10][1] < ticks[0][1]
    # numbers on the first slider of every section that has sliders (all sliders of a section run the same way)
    with_sliders = [s for s in built["labels"]["sections"] if any(built["cs"][r].kind == "slider" for r in s["refs"])]
    assert numbered == len(with_sliders) == 5


def test_scale_follows_pins_not_a_fixed_side(built):
    c = built["cs"]["RV17"]
    fp = _fp("RV17")
    pads = {n: fp.to_board((x, y)) for n, x, y in fp.pads() if n}
    swapped = dict(pads, **{"1": pads["3"], "3": pads["1"]})
    t, ts = graphics.slider_ticks(c, pads), graphics.slider_ticks(c, swapped)
    assert math.dist(t[10], ts[0]) < 1e-9 and math.dist(t[0], ts[10]) < 1e-9


# ------------------------------------------------------------------------------------------------- clearances
def test_silk_clear_of_cutouts(built, tmp_path):
    pnl = check_panel.read_panel(built["out"])
    assert len(pnl.silk) > 100
    cuts = unary_union([c.poly for c in pnl.cutouts] + [h.geom for h in pnl.holes])
    for s in pnl.silk:
        assert s.geom.distance(cuts) >= CLEAR - 1e-3, s.desc
        assert pnl.outline.contains(s.geom) and pnl.outline.exterior.distance(s.geom) >= CLEAR - 1e-3, s.desc
    # the panel check sees a silk line drawn across the RV10 slot
    rv10 = built["cs"]["RV10"].mid
    line = (f'\t(gr_line\n\t\t(start {rv10[0] - 3} {rv10[1]})\n\t\t(end {rv10[0] + 3} {rv10[1]})\n\t\t(stroke\n'
            f'\t\t\t(width 0.2)\n\t\t\t(type solid)\n\t\t)\n\t\t(layer "F.SilkS")\n'
            f'\t\t(uuid "00000000-0000-4000-8000-000000000001")\n\t)\n')
    text = built["out"].read_text()
    bad = tmp_path / "bad.kicad_pcb"
    bad.write_text(text[:text.rindex("\t(embedded_fonts no)")] + line + "\t(embedded_fonts no)\n)\n")
    msgs = check_panel.run(PCB, bad)
    assert msgs and all("silk" in m for m in msgs)


def test_silk_visible_beside_caps_knobs_and_rails(built):
    """Nothing is printed where a slider cap (over its whole travel), a knob, a standoff screw head or a light-pipe
    dome covers the face, nor in the Eurorack rail strips."""
    pnl = check_panel.read_panel(built["out"])
    x0, y0, x1, y1 = built["outline"]
    knobs = json.loads(KNOBS.read_text())
    covers = []
    for c in built["cs"].values():
        if c.kind == "slider":                     # knobs.json: body_l along the travel, body_w across
            k = knobs["slider_cap_ptl"] if c.mpn.startswith("PTL") else knobs["slider_cap"]
            ln, wd = c.parts["travel"] + k["body_l"], k["body_w"]
            u = c.axis_dir
            n = (-u[1], u[0])
            covers.append((c.ref, Polygon([(c.mid[0] + a * u[0] * ln / 2 + b * n[0] * wd / 2,
                                            c.mid[1] + a * u[1] * ln / 2 + b * n[1] * wd / 2)
                                           for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))])))
        elif c.kind == "rotary":
            covers.append((c.ref, Point(c.mid).buffer(knobs["knob_rotary"]["d"] / 2)))
        elif c.kind == "pot_rotary":
            covers.append((c.ref, Point(c.mid).buffer(knobs["knob_tune"]["d"] / 2)))
        elif c.kind == "led":
            covers.append((c.ref, Point(c.mid).buffer(c.pipe["dome_d"] / 2)))
    for s in json.loads(STANDOFFS.read_text()):
        covers.append((s["id"], Point(s["x"], s["y"]).buffer(SCREW_HEAD_R)))
    assert len(covers) == 16 + 3 + 2 + 8
    allc = unary_union([g for _, g in covers])
    for s in pnl.silk:
        if s.geom.distance(allc) < CLEAR - 1e-3:
            hit = [r for r, g in covers if s.geom.distance(g) < CLEAR - 1e-3]
            raise AssertionError(f"{s.desc} under / next to {hit}")
        b = s.geom.bounds
        assert b[1] >= y0 + RAIL_STRIP - 1e-6 and b[3] <= y1 - RAIL_STRIP + 1e-6, s.desc


def test_generated_panel_with_graphics_passes_check(built):
    assert check_panel.run(PCB, built["out"]) == []


# ------------------------------------------------------------------------------------------------- text
def test_title_text(built):
    lay = built["lay"]
    titles = [it for it in lay.items if it.kind == "title"]
    assert built["labels"]["title"] == "SH-101"
    assert [t.value for t in titles] == ["SH-101"]
    assert len(titles[0].polys) == len("SH-101")                # one outline per glyph
    words = [it.value for it in lay.items if it.polys]
    assert not any("roland" in w.lower() for w in words)
    text = built["out"].read_text()
    assert "roland" not in text.lower()
    # the panel font: the title is drawn like every other text (one face, filled outlines, no KiCad stroke text)
    assert {it.font for it in lay.items if it.polys} == {graphics.FONT_NAME}
    assert "(gr_text" not in text
    assert [it.value for it in lay.items if it.kind == "section"] == \
        ["MODULATOR", "VCO", "SOURCE MIXER", "VCF", "VCA", "ENV"]


def test_min_silk(built):
    fab = built["fab"]
    assert fab["min_line"] == 0.15 and fab["min_text_h"] == 1.0          # panels/fab.md, JLCPCB (was PCBWay 0.8)
    pnl = check_panel.read_panel(built["out"])
    lines = [s for s in pnl.silk if s.kind == "line"]
    polys = [s for s in pnl.silk if s.kind == "poly"]
    assert lines and polys and len(lines) + len(polys) == len(pnl.silk)
    assert min(s.width for s in lines) >= fab["min_line"]
    for s in polys:
        assert check_panel.thin_parts(s.geom, fab["min_line"]) == [], s.desc
    for it in built["lay"].items:
        if it.polys and re.search(r"[A-Z0-9]", it.value):
            assert it.cap >= fab["min_text_h"], it.value
            assert max(p.bounds[3] - p.bounds[1] for p in it.polys) >= fab["min_text_h"] - 1e-6, it.value
    # the width check does see a feature under the minimum
    assert check_panel.thin_parts(box(0, 0, 0.10, 2.0), 0.15)
    assert not check_panel.thin_parts(box(0, 0, 0.20, 2.0), 0.15)


# ------------------------------------------------------------------------------------------------- labels.json
def test_labels_match_the_board(built):
    labels, cs = built["labels"], built["cs"]
    assert set(labels["controls"]) == set(cs)
    assert all(e.get("source") for e in labels["controls"].values())
    assert all(s.get("source") for s in labels["sections"])
    refs = [r for s in labels["sections"] for r in s["refs"]]
    assert len(refs) == len(set(refs)) and set(refs) <= set(cs)
    text = PCB.read_text()
    for ref, e in labels["controls"].items():
        c = cs[ref]
        assert (e["scale"] == "0-10") == (c.kind == "slider"), ref
        if c.kind in ("rotary", "slide_switch"):
            if c.kind == "rotary":
                want = 4                                                  # Grayhill stops set to positions 1-4
            else:                                                         # L203: 2 x 4.06 travel, L102: 2 positions
                want = round(c.parts["travel"] / c.parts.get("travel_step", c.parts["travel"])) + 1
            assert len(e["positions"]) == want, ref
            fp = next(f for f in controls.footprints(text) if f.ref == ref)
            nets = dict(re.findall(r'\(pad "(\w+)" .*?\(net (?:\d+ )?"([^"]*)"\)', fp.block, re.S))
            for p in e["positions"]:
                assert len(p["pads"]) == len(p["nets"])
                for n, net in zip(p["pads"], p["nets"]):
                    assert nets[n] == net, (ref, p["name"], n)
        else:
            assert e["positions"] is None, ref


def test_sections_frame_their_controls(built):
    lay, labels, cs = built["lay"], built["labels"], built["cs"]
    frames = lay.frames
    assert list(frames) == [s["name"] for s in labels["sections"]]
    xs = [frames[n] for n in frames]
    assert all(a[2] < b[0] for a, b in zip(xs, xs[1:]))                       # left to right, apart
    for s in labels["sections"]:
        fx0, fy0, fx1, fy1 = frames[s["name"]]
        for c in cs.values():
            inside = fx0 < c.mid[0] < fx1 and fy0 < c.mid[1] < fy1
            assert inside == (c.ref in s["refs"]), (s["name"], c.ref)


def test_d37_lfo_legend(built):
    """USER 2026-11-07: D37 is labelled LFO, beside its light-pipe window."""
    assert built["labels"]["controls"]["D37"]["label"] == "LFO"
    c = built["cs"]["D37"]
    it = [it for it in built["lay"].items if it.kind == "label" and it.ref == "D37"]
    assert [i.value for i in it] == ["LFO"] and it[0].font == graphics.FONT_NAME
    assert it[0].cap == graphics.LABEL_CAP                       # same size as the other control names
    x0, y0, x1, y1 = it[0].geom.bounds
    assert y0 < c.mid[1] < y1                                      # on the window's row
    assert Point(c.mid).buffer(c.pipe["dome_d"] / 2).distance(it[0].geom) <= 1.5   # next to it
