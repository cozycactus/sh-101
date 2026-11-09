"""Task 6 contract: 55HP front panel, board-derived axes and real output checks."""
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from shapely.geometry import Point

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import check_panel
import panel_geom as pg
import panel_io_geom as gio
import make_panel_io as make
import check_panel_io as check

REFS = ['S_POWER1', 'RV_VOL1', 'J_OUT1', 'RV_PORT1', 'S_PORT1', 'J_VCFIN1', 'J_CVIN1',
        'J_GATEIN1', 'J_CLKIN1', 'J_HOLD1', 'J_CVOUT1', 'J_GATEOUT1']
XS = [20, 46, 68, 98, 122, 140, 152, 174, 196, 218, 240, 262]

@pytest.fixture(scope='module')
def built():
    out = make.OUT
    return out, check_panel.read_panel(out)


def test_outline_and_rail_holes(built):
    assert gio.outline(make.BOARD) == (0, 0, 279.06, 39.65)
    assert built[1].outline_rect == pytest.approx((0, 0, 279.06, 39.65))
    assert built[1].thickness == 1.6
    assert set(gio.rail_holes(gio.outline(make.BOARD))) == {
        (x, y) for x in (10.06, 139.53, 269.0) for y in (3.0, 36.65)}
    assert {(round(h.cx, 4), round(h.cy, 4)) for h in built[1].holes if h.ref.startswith('RAIL')} == {
        (x, y) for x in (10.06, 139.53, 269.0) for y in (3.0, 36.65)}
    h = next(h for h in built[1].holes if h.ref == 'H1')
    assert (h.cx, h.cy, 2*h.r) == pytest.approx((35, 18.85, 3.2))


def test_axes_and_sizes_from_board():
    ops = gio.openings(make.BOARD, make.load_parts(), make.load_map())
    assert [o.ref for o in ops] == REFS
    for o, x in zip(ops, XS):
        assert (o.cx, o.cy) == pytest.approx((x, 18.85))
        if o.ref.startswith('J_'):
            assert o.d == 8.4 and o.cut == 'edge'
        elif o.ref.startswith('RV_'):
            assert o.d == 6.4 and o.cut == 'edge'
        else:
            assert (o.length, o.width, o.r) == pytest.approx(
                (10.49 if o.ref == 'S_POWER1' else 14.81, 3.78, 0.8))
            assert o.angle == (90 if o.ref == 'S_POWER1' else 0)


def test_footprint_changes_drive_openings(tmp_path):
    text = make.BOARD.read_text()
    assert '(at 122 71.25)' in text
    changed = tmp_path / 'moved.kicad_pcb'
    changed.write_text(text.replace('(at 122 71.25)', '(at 122.5 71.25)', 1))
    ops = gio.openings(changed, make.load_parts(), make.load_map())
    assert next(o for o in ops if o.ref == 'J_OUT1').cx == 68.5


def test_openings_clear_edge_and_holes(built):
    pnl = built[1]
    assert len(pnl.cutouts) == 2 and len(pnl.holes) == 17
    holes = [h.geom for h in pnl.holes if h.ref.startswith(('RAIL', 'H'))]
    cuts = [c.poly for c in pnl.cutouts] + [h.geom for h in pnl.holes if h.src == 'edge']
    for g in cuts:
        assert pnl.outline.exterior.distance(g) >= 1.5
        assert all(g.distance(h) >= 1.5 for h in holes)
        assert 7.6 <= g.bounds[1] < g.bounds[3] <= 30.05


def test_graphics_and_legends(built):
    ol, holes, ops = make.build()
    lay = make.build_graphics(ol, holes, ops)
    labels = {it.value for it in lay.items}
    assert {'POWER', 'VOLUME', 'OUT', 'PORTAMENTO', 'VCF IN', 'CV IN', 'GATE IN',
            'EXT CLK IN', 'HOLD', 'CV OUT', 'GATE OUT', 'OFF', 'ON', 'AUTO'} <= labels
    assert not {'POWER', 'PORTAMENTO'} & {it.value for it in lay.items if it.kind == 'label'}, 'group title only'
    assert not any('ROLAND' in s.upper() or 'BENDER' in s.upper() for s in labels)
    assert check.check_legend_nets(make.BOARD, built[1], make.MAP) == []
    assert len(lay.frames) == 5
    assert lay.frames['PORTAMENTO'][2] < lay.frames['INPUT'][0], 'frames must not touch'
    head = Point(139.53, 3).buffer(2.85)
    frame = next(it for it in lay.items if it.kind == 'frame' and it.ref == 'INPUT')
    assert frame.geom.distance(head) >= 0.3
    assert built[1].silk
    cuts = [c.poly for c in built[1].cutouts] + [h.geom for h in built[1].holes]
    for s in built[1].silk:
        assert all(s.geom.distance(g) >= 0.3 - 1e-3 for g in cuts)
        assert pnl_contains(built[1], s.geom)


def pnl_contains(pnl, g):
    return pnl.outline.contains(g) and pnl.outline.exterior.distance(g) >= 0.3 - 1e-3


def test_checker_clean(built):
    assert check.run(make.BOARD, built[0], make.MAP) == []


@pytest.mark.parametrize('ref,net', [('S_PORT1', '/S3_OFF'),
                                   ('S_PORT1', '/AUTO_NODE'),
                                   ('S_POWER1', '/POWER_B')])
def test_legends_require_board_nets(built, tmp_path, ref, net):
    import controls
    text = make.BOARD.read_text()
    fp = next(f for f in controls.footprints(text) if f.ref == ref)
    changed = tmp_path / 'wrong-net.kicad_pcb'
    changed.write_text(text.replace(fp.block, fp.block.replace(f'(net "{net}")', '(net "GND")')))
    assert any(net in m for m in check.check_legend_nets(changed, built[1], make.MAP))


def test_iso_note_only_at_h1(built):
    import controls
    fps = controls.footprints(built[0].read_text())
    assert [f.ref for f in fps if 'ISO 7380' in f.block] == ['H1']

@pytest.mark.parametrize('ref', ['S_PORT1', 'J_OUT1', 'RV_VOL1'])
def test_checker_detects_shift(tmp_path, ref):
    ol, holes, ops = make.build()
    ops = [replace(o, cx=o.cx+0.5) if o.ref == ref else o for o in ops]
    out = make.write(tmp_path / 'shift.kicad_pcb', openings=ops, graphics=[])
    assert any(ref in m for m in check.run(make.BOARD, out, make.MAP))


def test_checker_detects_missing_silk(tmp_path):
    out = make.write(tmp_path / 'bare.kicad_pcb', graphics=[])
    assert any('silk' in m for m in check.run(make.BOARD, out, make.MAP))


def test_drc(built, tmp_path):
    report = tmp_path / 'drc.txt'
    result = subprocess.run(['/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli',
        'pcb', 'drc', '--severity-all', '--exit-code-violations', '-o', str(report), str(built[0])],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr + report.read_text()
    assert 'Found 0 DRC violations' in report.read_text()

@pytest.mark.parametrize('change, expected', [
    ('rail', 'RAIL1'), ('jack_diameter', 'J_OUT1'), ('outline', 'outline'),
    ('silk_in_hole', 'silk'), ('legend', 'silk'), ('power_legend', 'silk'),
])
def test_checker_rejects_corrupted_output(built, tmp_path, change, expected):
    import graphics as gfx
    out = tmp_path / 'corrupt.kicad_pcb'
    text = built[0].read_text()
    if change == 'rail':
        text = text.replace('(at 10.06 3)', '(at 10.56 3)', 1)
    elif change == 'outline':
        text = text.replace('(end 279.06 39.65)', '(end 278.06 39.65)', 1)
    elif change == 'jack_diameter':
        ol, holes, ops = make.build()
        make.write(out, openings=[replace(o,d=8.0) if o.ref=='J_OUT1' else o for o in ops])
        text = out.read_text()
    elif change == 'silk_in_hole':
        line = gfx.line_item('bad','bad','bad',[((67,18.85),(69,18.85))],0.2)
        bad = gfx.Layout(items=[line],ticks={},detents={},frames={},font='',font_sha256='')
        text = text.rsplit(')',1)[0] + ''.join(gfx.render(bad,'bad')) + ')\n'
    else:
        ol,holes,ops = make.build()
        lay = make.build_graphics(ol,holes,ops)
        from shapely import affinity
        for it in lay.items:
            if change == 'legend' and it.ref=='S_PORT1' and it.kind=='legend' and it.value in ('OFF','AUTO'):
                shift = 12 if it.value=='OFF' else -12
                it.polys = [affinity.translate(p,shift,0) for p in it.polys]
            if change == 'power_legend' and it.ref=='S_POWER1' and it.kind=='legend':
                shift = 14 if it.value=='ON' else -14
                it.polys = [affinity.translate(p,0,shift) for p in it.polys]
        make.write(out,graphics=gfx.render(lay,'wrong'))
        text=out.read_text()
    out.write_text(text)
    if change in ('legend', 'power_legend'):
        assert check.check_legend_nets(make.BOARD, check_panel.read_panel(out), make.MAP)
    assert any(expected in m for m in check.run(make.BOARD,out,make.MAP))
