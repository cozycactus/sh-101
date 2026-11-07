"""Task 6: knob and cap models on the panel (board-only footprints lib/footprints/sh-101.pretty/Panel_Knob_*.kicad_mod
placed by make_panel), and the outputs in panels/sh101-panel-3u/ (fab/ Gerbers, drill and zip with the order README,
the STEP, the renders) written by panels/tools/make_outputs.py.

Heights: in KiCad the panel's top face is z = 0 of a front-side model, so a model's z offset is its height above the
panel face; above the control board that is standoff_h + panel thickness + offset.  The brief's "standoff_h + 2.0 + cap
gap" was written for PCBWay 2.0 mm; the panel is JLCPCB aluminium 1.6 mm (USER decision 2026-11-07)."""
import json
import math
import re
import struct
import zipfile
from pathlib import Path

import pytest

import controls
import make_panel

ROOT = Path(__file__).resolve().parents[2]
PCB = ROOT / "sh101-control" / "sh-101_control_board.kicad_pcb"
PANEL_DIR = ROOT / "panels" / "sh101-panel-3u"
PANEL_PCB = PANEL_DIR / "sh101-panel-3u.kicad_pcb"
FAB = PANEL_DIR / "fab"
LIB = ROOT / "lib" / "footprints" / "sh-101.pretty"
STACK = json.loads((ROOT / "panels" / "stack.json").read_text())
KNOBS = json.loads((ROOT / "panels" / "knobs.json").read_text())
PARTS = json.loads((ROOT / "panels" / "parts.json").read_text())
PANEL_T = 1.6                                # JLCPCB aluminium (USER decision 2026-11-07)
POS_TOL = 1e-3
MAX_COMMIT = 5 * 1024 * 1024                 # CLAUDE.md: no files over 5 MB in git

_MODEL = re.compile(r'\(model "([^"]*)"\s*\(offset\s*\(xyz ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)\)\s*\)\s*'
                    r'\(scale\s*\(xyz ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)\)\s*\)\s*'
                    r'\(rotate\s*\(xyz ([-\d.e]+) ([-\d.e]+) ([-\d.e]+)\)\s*\)', re.S)


def _key(c):
    """knobs.json entry that covers control c (None: nothing sits on it)."""
    if c.kind == "slider":
        return "slider_cap_ptl" if c.mpn.startswith("PTL") else "slider_cap"
    return {"rotary": "knob_rotary", "pot_rotary": "knob_tune"}.get(c.kind)


def _model(block):
    m = _MODEL.search(block)
    assert m, "no 3D model"
    v = [float(x) for x in m.groups()[1:]]
    return m.group(1), v[0:3], v[3:6], v[6:9]


def _resolve(path, project_dir=PANEL_DIR):
    return Path(path.replace("${KIPRJMOD}", str(project_dir))).resolve()


@pytest.fixture(scope="module")
def ctl():
    return {c.ref: c for c in controls.read_controls(PCB, plan=controls.load_plan())}


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """The panel as make_panel.main writes it, into a temporary directory."""
    out = tmp_path_factory.mktemp("panel") / "sh101-panel-3u.kicad_pcb"
    make_panel.main([str(out)])
    text = out.read_text()
    fps = {f.ref: f for f in controls.footprints(text) if f.fpid.startswith("sh-101:Panel_Knob_")}
    return {"out": out, "text": text, "fps": fps}


# ------------------------------------------------------------------------------------------------- knob models
def test_knob_models_at_height(generated, ctl):
    """Every slider cap and knob model: standoff_h + panel thickness + z offset = standoff_h + 1.6 + the cap gap / knob
    seat of stack.json (height above the control board), x, y = the lever mid-travel / the shaft centre."""
    fps = generated["fps"]
    want = {r for r, c in ctl.items() if _key(c)}
    assert want == {f"RV{i}" for i in range(9, 26)} | {"S2", "S3"}
    got = {f.ref.split("_", 1)[1] for f in fps.values()}
    assert got == want, f"missing {want - got}, extra {got - want}"
    standoff_h = STACK["standoff"]["h"]
    assert STACK["panel_t"] == PANEL_T and standoff_h == 10.0
    for f in fps.values():
        ref = f.ref.split("_", 1)[1]
        c = ctl[ref]
        path, off, scale, rot = _model(f.block)
        if c.kind == "slider":
            gap = STACK["cap_gap"][ref]
            # independent of stack.py: lever top (datasheet, parts.json) - cap insert depth (drawing, knobs.json)
            lever = PARTS[c.mpn]["lever_top"] - KNOBS[_key(c)]["insert_depth"]
            assert standoff_h + PANEL_T + off[2] == pytest.approx(lever, abs=POS_TOL), ref
        else:
            gap = STACK["knob_seat"][ref]["h"]
        assert standoff_h + PANEL_T + off[2] == pytest.approx(standoff_h + 1.6 + gap, abs=POS_TOL), ref
        assert 0.5 - POS_TOL <= gap <= (1.5 if c.kind == "slider" else 4.5) + POS_TOL, (ref, gap)
        assert (f.x, f.y) == pytest.approx(c.mid, abs=POS_TOL), ref
        assert off[:2] == [0.0, 0.0] and scale == [1.0, 1.0, 1.0] and rot == [0.0, 0.0, 0.0], ref


def test_knob_models_right_part_and_orientation(generated, ctl):
    """Printed caps SH101-CAP-PTA on the PTA sliders and SH101-CAP-PTL30 on the PTL30 (Task 7), OEJL-50-4-6 on S2/S3,
    OEJL-50-4-7 on RV9; the cap length (model +y) along the travel, so both caps' lines run across it; knob lines
    (model +y) on S2/S3 position 1, RV9 at 12 o'clock."""
    detents = json.loads((PANEL_DIR / "panel.json").read_text())["graphics"]["rotary_positions_cw_from_12"]
    assert len(generated["fps"]) == 19
    for f in generated["fps"].values():
        ref = f.ref.split("_", 1)[1]
        c = ctl[ref]
        key = _key(c)
        stem = Path(KNOBS[key]["step"]).stem
        assert f.fpid == f"sh-101:Panel_Knob_{stem}", ref
        path, *_ = _model(f.block)
        assert _resolve(path) == (ROOT / KNOBS[key]["step"]).resolve(), (ref, path)
        assert _resolve(path).is_file(), path
        assert KNOBS[key]["mpn"] in f.props["Value"], ref
        k = math.radians(f.rot)
        y_dir = (-math.sin(k), -math.cos(k))              # model +y on the board (KiCad: model y up = board -y)
        if c.kind == "slider":
            ax = c.axis_dir
            assert abs(y_dir[0] * ax[1] - y_dir[1] * ax[0]) < 1e-6, (ref, f.rot, ax)
        else:
            cw = math.degrees(math.atan2(y_dir[0], -y_dir[1])) % 360.0
            target = detents[ref][0] if c.kind == "rotary" else 0.0
            assert abs((cw - target + 180) % 360 - 180) < 1e-6, (ref, cw, target)
    assert {KNOBS[_key(ctl[r])]["mpn"] for r in ("RV10", "RV21", "RV24")} == {"SH101-CAP-PTA"}
    assert {KNOBS[_key(ctl[r])]["mpn"] for r in ("RV22", "RV23", "RV25")} == {"SH101-CAP-PTL30"}
    for f in generated["fps"].values():                    # F.Fab line across the travel (footprint x) on every cap
        if f.ref.startswith("CAP_"):
            lines = [g for k, g in f.graphics("F.Fab") if k == "fp_line"]
            assert len(lines) == 1 and abs(lines[0]["start"][1]) < 1e-9 and abs(lines[0]["end"][1]) < 1e-9, f.ref
    assert {KNOBS[_key(ctl[r])]["mpn"] for r in ("S2", "S3")} == {"OEJL-50-4-6"}
    assert KNOBS[_key(ctl["RV9"])]["mpn"] == "OEJL-50-4-7"


def _no_copper_or_silk(block, ref):
    assert "(attr board_only exclude_from_pos_files exclude_from_bom)" in block, ref
    assert "(pad " not in block, ref
    for layer in re.findall(r'\(layer "([^"]*)"\)', block):
        assert layer in ("F.Cu", "F.Fab"), (ref, layer)          # F.Cu = the footprint side, nothing drawn on it


def test_knob_footprints_board_only(generated):
    for f in generated["fps"].values():
        blk = f.block[:f.block.find("\n\t)", 1) + 3]
        _no_copper_or_silk(blk, f.ref)


def test_library_footprints(generated):
    """lib/footprints/sh-101.pretty/Panel_Knob_<model>.kicad_mod for every knobs.json part: 3D model only, board-only,
    excluded from BOM and position files, the same text make_panel writes."""
    for key in ("slider_cap", "slider_cap_ptl", "knob_rotary", "knob_tune"):
        stem = Path(KNOBS[key]["step"]).stem
        p = LIB / f"Panel_Knob_{stem}.kicad_mod"
        assert p.is_file(), p
        text = p.read_text()
        assert text == make_panel.knob_library_text(key, KNOBS), p
        _no_copper_or_silk(text, p.name)
        path, off, scale, rot = _model(text)
        assert _resolve(path) == (ROOT / KNOBS[key]["step"]).resolve()


def test_check_panel_with_knobs(generated):
    import check_panel
    assert check_panel.run(PCB, generated["out"]) == []


def test_committed_panel_is_current(generated):
    """panels/sh101-panel-3u/sh101-panel-3u.kicad_pcb is what make_panel writes now (knobs included)."""
    assert PANEL_PCB.read_text() == generated["text"]


# ------------------------------------------------------------------------------------------------- fab outputs
def _gerber_bbox(path):
    text = path.read_text()
    fs = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", text)
    assert fs and "%MOMM*%" in text, path
    scale = 10 ** int(fs.group(2))
    xs, ys, x, y = [], [], None, None
    for m in re.finditer(r"(?:X(-?\d+))?(?:Y(-?\d+))?(?:I-?\d+J-?\d+)?D0[123]\*", text):
        if m.group(1):
            x = int(m.group(1)) / scale
        if m.group(2):
            y = int(m.group(2)) / scale
        if x is not None and y is not None:
            xs.append(x)
            ys.append(y)
    return min(xs), min(ys), max(xs), max(ys)


def test_fab_files():
    """JLCPCB set (their KiCad 9 guide: Protel extensions, X2, Excellon mm, PTH / NPTH separate): top copper (empty),
    top mask, top silkscreen, outline with the milled cutouts, drill files; no back-side layers (1-layer aluminium)."""
    names = {p.name for p in FAB.iterdir()}
    stem = "sh101-panel-3u"
    need = [f"{stem}-{s}" for s in ("F_Cu.gtl", "F_Mask.gts", "F_Silkscreen.gto", "Edge_Cuts.gm1", "NPTH.drl")]
    assert set(need) <= names, set(need) - names
    assert not [n for n in names if n.endswith((".gbl", ".gbs", ".gbo", ".gbr"))], names
    x0, y0, x1, y1 = _gerber_bbox(FAB / f"{stem}-Edge_Cuts.gm1")
    assert (x1 - x0, y1 - y0) == pytest.approx((528.0, 128.5), abs=0.005)
    assert not re.search(r"D0[123]\*", (FAB / f"{stem}-F_Cu.gtl").read_text()), "copper drawn on the panel"
    # every drilled hole of the panel (NPTH pads) is in the NPTH drill file, nothing plated
    pcb = PANEL_PCB.read_text()
    pads = re.findall(r'\(pad "[^"]*" (\S+) circle\n\t\t\t\(at [^)]*\)\n\t\t\t\(size [^)]*\)\n\t\t\t\(drill ([-\d.]+)\)',
                      pcb)
    assert pads and {k for k, _ in pads} == {"np_thru_hole"}
    drl = (FAB / f"{stem}-NPTH.drl").read_text()
    assert "METRIC" in drl
    tools = dict(re.findall(r"^(T\d+)C([\d.]+)", drl, re.M))
    hits, tool = {}, None
    for line in drl.split("\n"):
        if re.match(r"^T\d+$", line):
            tool = line
        elif line.startswith("X") and tool:
            hits[tool] = hits.get(tool, 0) + 1
    by_d = {}
    for t, n in hits.items():
        by_d[round(float(tools[t]), 3)] = by_d.get(round(float(tools[t]), 3), 0) + n
    want = {}
    for _, d in pads:
        want[round(float(d), 3)] = want.get(round(float(d), 3), 0) + 1
    assert by_d == want
    pth = FAB / f"{stem}-PTH.drl"
    assert not pth.exists() or not re.search(r"^X", pth.read_text(), re.M), "plated holes on the panel"


def test_fab_zip_and_readme():
    zips = list(FAB.glob("*.zip"))
    assert len(zips) == 1 and re.fullmatch(r"[A-Za-z0-9_.-]+", zips[0].name)     # JLC: plain English names
    with zipfile.ZipFile(zips[0]) as z:
        inside = set(z.namelist())
    files = {p.name for p in FAB.iterdir() if p.suffix in (".gtl", ".gts", ".gto", ".gm1", ".drl", ".gbrjob")}
    assert files and files == inside, (files ^ inside)
    readme = (FAB / "README.md").read_text()
    for s in ("JLCPCB", "Aluminum", "1.6 mm", "528 × 128.5", "Black", "White",
              "NPTH milled slots/holes on Edge.Cuts", "Remove Order Number", "Quantity"):
        assert s in readme, s


def _png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", head[16:24])


def test_step_and_renders():
    step = PANEL_DIR / "sh101-panel-3u.step"
    assert step.is_file() and 0 < step.stat().st_size < MAX_COMMIT
    text = step.read_text(errors="replace")
    for name in ("SH101_cap_PTA", "SH101_cap_PTL30", "Kilo_OEJL-50-4-6", "Kilo_OEJL-50-4-7"):
        assert name in text, name
    for name in ("render_front.png", "render_iso.png"):
        w, h = _png_size(PANEL_DIR / name)
        assert w >= 6000, (name, w)
    closeups = sorted(PANEL_DIR.glob("render_closeup_*.png"))
    assert 2 <= len(closeups) <= 3
    for p in [PANEL_DIR / "render_front.png", PANEL_DIR / "render_iso.png", *closeups]:
        assert p.stat().st_size < MAX_COMMIT, p


def test_thinnest_silk_stroke_at_least_jlc_minimum():
    """JLCPCB legend minimum line width 0.15 mm: the thinnest stroke of the outlined Helvetica Bold glyphs at the
    smallest text size on the panel (scale numerals, 1.1 mm cap height) - measured 0.1775 mm on 2026-11-07."""
    import check_panel
    import graphics
    from shapely.ops import unary_union
    ol, holes, ops, _ = make_panel.build()
    lay = make_panel.build_graphics(ol, holes, ops)
    texts = [it for it in lay.items if it.polys and re.search(r"[A-Za-z0-9]", it.value)]
    smallest = min(it.cap for it in texts)
    assert smallest == graphics.SCALE_CAP == 1.1
    worst = min(check_panel.min_stroke(unary_union(it.polys)) for it in texts if it.cap == smallest)
    assert worst >= 0.15, worst
    assert worst == pytest.approx(0.1775, abs=0.005)
