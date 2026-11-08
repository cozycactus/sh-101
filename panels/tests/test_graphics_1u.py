"""Task 4: graphics of the 1U 28HP button-tile panel (panels/labels_1u.json, make_panel_1u.build_graphics).

The panel is made from the tile board as make_panel_1u.main does, with the silkscreen, into a temporary directory.
Panel-local coordinates: the outline origin is subtracted; the button windows are 12.6 mm square at y 23.025, the LED
windows 5.6 x 2.6 at y 14.225, so a button's name sits below its window at the same x.
"""
import json
import subprocess
from pathlib import Path

import pytest
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

import check_panel
import check_panel_1u
import graphics
import make_panel_1u
import panel_1u_geom as g1
import panel_geom as pg

ROOT = Path(__file__).resolve().parents[2]
TILE = ROOT / "sh101-sw-1u" / "sh101-sw-1u.kicad_pcb"
GEOMETRY = ROOT / "mechanical" / "case" / "out" / "geometry.json"
LABELS = ROOT / "panels" / "labels_1u.json"
KICAD_CLI = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")

CLEAR = 0.3                 # spec: silkscreen >= 0.3 mm from windows, holes and screw heads
HEAD_R = 5.7 / 2            # ISO 7380 M3 button head dk 5.7 at every standoff
BUTTON_REFS = ["SW14", "SW13", "SW12", "SW11", "SW10", "SW9", "SW8"]
LED_REFS = ["D46", "D45", "D44", "D43", "D42", "D41", "D40"]
NAMES = ["LOAD", "PLAY", "DOWN", "U&D", "UP", "HOLD", "KEY TRANSP."]
SECTIONS = {"SEQUENCER": ["SW14", "SW13"], "ARPEGGIO": ["SW12", "SW11", "SW10"]}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    ol, holes, ops = make_panel_1u.build()
    labels = make_panel_1u.load_labels()
    lay = make_panel_1u.build_graphics(ol, holes, ops, labels=labels)
    out = tmp_path_factory.mktemp("panel-1u-graphics") / "sh101-panel-1u.kicad_pcb"
    make_panel_1u.write(out, outline=ol, holes=holes, openings=ops,
                        graphics=graphics.render(lay, out.stem))
    return {"outline": ol, "holes": holes, "opens": {o.ref: o for o in ops}, "labels": labels,
            "lay": lay, "out": out, "panel": check_panel.read_panel(out)}


def _label(built, ref):
    return next(it for it in built["lay"].items if it.kind == "label" and it.ref == ref)


def _frame_polygon(f):
    x0, y0, x1, y1 = f
    return Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


# ---------------------------------------------------------------------------------------------- labels
def test_labels_data():
    labels = json.loads(LABELS.read_text())
    assert list(labels["controls"]) == BUTTON_REFS
    assert [labels["controls"][r]["label"] for r in BUTTON_REFS] == NAMES
    assert [labels["controls"][r]["led"] for r in BUTTON_REFS] == LED_REFS
    assert all(e.get("source") for e in labels["controls"].values())
    assert [s["name"] for s in labels["sections"]] == list(SECTIONS)
    for s in labels["sections"]:
        assert s["refs"] == SECTIONS[s["name"]]
        assert s.get("source")
    assert "roland" not in LABELS.read_text().lower()


def test_label_under_its_window(built):
    """Each name is centred on its button window's x and below the window (y grows down)."""
    for ref, name in zip(BUTTON_REFS, NAMES):
        o, it = built["opens"][ref], _label(built, ref)
        assert it.value == name and it.font == graphics.FONT_NAME
        assert it.cap == graphics.LABEL_CAP
        x0, y0, x1, y1 = it.geom.bounds
        assert (x0 + x1) / 2 == pytest.approx(o.cx, abs=1e-6)
        assert y0 > o.cy + o.width / 2 + CLEAR          # ink below the window bottom, clear of it
    # the two labels named in the brief
    for ref in ("SW14", "SW8"):
        o, it = built["opens"][ref], _label(built, ref)
        assert (it.geom.bounds[0] + it.geom.bounds[2]) / 2 == pytest.approx(o.cx, abs=1e-6)
        assert it.geom.bounds[1] > o.cy + o.width / 2


# ---------------------------------------------------------------------------------------------- frames
def test_frames(built):
    frames = built["lay"].frames
    assert list(frames) == list(SECTIONS)
    for name, refs in SECTIONS.items():
        frame = _frame_polygon(frames[name])
        for ref in refs:
            assert frame.contains(pg.opening_geometry(built["opens"][ref])), (name, ref)
        # the frame stops before the next group's buttons
        nxt = {"SEQUENCER": "SW12", "ARPEGGIO": "SW9"}[name]
        assert not frame.intersects(pg.opening_geometry(built["opens"][nxt])), (name, nxt)
    # the frames do not touch the screw heads either (the top line is above them)
    heads = unary_union([Point(x, y).buffer(HEAD_R, quad_segs=64) for x, y, d in g1.standoff_holes(TILE)])
    for name, f in frames.items():
        assert _frame_polygon(f).boundary.distance(heads) >= CLEAR, name


# ---------------------------------------------------------------------------------------------- clearances
def test_silk_clear(built):
    pnl = built["panel"]
    assert pnl.silk
    cuts = unary_union([c.poly for c in pnl.cutouts] + [h.geom for h in pnl.holes])
    heads = unary_union([Point(x, y).buffer(HEAD_R, quad_segs=64) for x, y, d in g1.standoff_holes(TILE)])
    for s in pnl.silk:
        assert s.geom.distance(cuts) >= CLEAR - 1e-3, s.desc
        assert s.geom.distance(heads) >= CLEAR - 1e-3, s.desc
        assert pnl.outline.contains(s.geom) and pnl.outline.exterior.distance(s.geom) >= CLEAR - 1e-3, s.desc


def test_min_silk(built):
    fab = graphics.load_fab()
    assert fab["min_line"] == 0.15 and fab["min_text_h"] == 1.0
    pnl = built["panel"]
    lines = [s for s in pnl.silk if s.kind == "line"]
    polys = [s for s in pnl.silk if s.kind == "poly"]
    assert lines and polys and len(lines) + len(polys) == len(pnl.silk)
    assert min(s.width for s in lines) >= fab["min_line"]
    for s in polys:
        assert check_panel.thin_parts(s.geom, fab["min_line"]) == [], s.desc
    for it in built["lay"].items:
        if it.polys:
            assert it.cap >= fab["min_text_h"], it.value


def test_no_roland(built):
    text = built["out"].read_text().lower()
    assert "roland" not in text
    assert not any("roland" in it.value.lower() for it in built["lay"].items)


# ---------------------------------------------------------------------------------------------- whole panel
def test_generated_panel_with_graphics_passes_check(built):
    assert check_panel_1u.run(TILE, built["out"], GEOMETRY) == []


@pytest.mark.skipif(not KICAD_CLI.exists(), reason="needs kicad-cli")
def test_drc(built, tmp_path):
    report = tmp_path / "drc.txt"
    r = subprocess.run([str(KICAD_CLI), "pcb", "drc", "--severity-all", "--exit-code-violations",
                        "-o", str(report), str(built["out"])], capture_output=True, text=True)
    text = report.read_text() if report.exists() else ""
    assert r.returncode == 0, r.stdout + r.stderr + text
    assert "Found 0 DRC violations" in text, text
