"""21HP blank panel of the 1U row: real saved files, fit in the row and in the bars, order files."""
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'panels/tools'))
import check_panel
import make_outputs
import make_panel_blank as make

DIR = ROOT / 'panels/sh101-panel-blank'
GEOMETRY = json.loads((ROOT / 'mechanical/case/out/geometry.json').read_text())


@pytest.fixture(scope='module')
def panel():
    return check_panel.read_panel(make.OUT)


def test_saved_plate(panel):
    assert panel.problems == []
    assert panel.thickness == 1.6
    assert panel.outline_rect == pytest.approx((0, 0, 106.34, 39.65))
    assert {(round(h.cx, 4), round(h.cy, 4), round(2*h.r, 4), h.src) for h in panel.holes} == {
        (x, y, 3.2, 'npth') for x in (10.06, 96.28) for y in (3.0, 36.65)}
    assert len(panel.holes) == 4 and panel.cutouts == [] and panel.silk == []


def test_symmetric_both_ways(panel):
    at = {(round(h.cx, 4), round(h.cy, 4)) for h in panel.holes}
    assert at == {(round(106.34-x, 4), y) for x, y in at} == {(x, round(39.65-y, 4)) for x, y in at}


def test_saved_file_is_current(tmp_path):
    out = make.write(tmp_path / make.OUT.name)
    for name in (make.OUT.name, 'sh101-panel-blank.kicad_pro', 'sh101-panel-blank.kicad_dru', 'panel.json'):
        assert (DIR / name).read_text() == (out.parent / name).read_text(), name


def test_fits_the_row_and_the_bars(panel):
    row = GEOMETRY['params']['panels_1u']
    edge, *holes = row[2]
    tile_edge = row[1][0]
    assert edge == pytest.approx(83 * 5.08)                             # after 55HP + 28HP
    assert edge - (tile_edge + 141.90) == pytest.approx(0.34, abs=0.001)    # the same gap as I/O to tile
    right = edge + panel.outline_rect[2]
    assert 527.9 < right <= 528.0, 'ends flush with the 528.0 mm 3U panel, inside 104HP'
    assert sorted({round(h.cx, 4) for h in panel.holes}) == pytest.approx(holes)
    # holes meet the bar axes: y from the panel top, s from the lower edge of the row (panel top at s 42.05)
    assert sorted({round(42.05 - h.cy, 4) for h in panel.holes}) == pytest.approx([5.4, 39.05])
    for b in GEOMETRY['bars']:
        for s, cols in zip(b['m3_axes'], b['m3_axis_cols_x']):
            if s < 44.45:
                assert {round(0.12 + edge + x, 2) for x in holes} <= {round(c, 2) for c in cols}, b['name']


def test_order_files():
    fab = DIR / 'fab'
    stem = make.OUT.stem
    names = {f'{stem}-{n}' for n in ('Edge_Cuts.gm1', 'F_Cu.gtl', 'F_Mask.gts', 'F_Silkscreen.gto',
                                     'NPTH.drl', 'PTH.drl')}
    assert {p.name for p in fab.iterdir()} == names | {'README.md', f'{stem}-jlcpcb.zip'}
    with zipfile.ZipFile(fab / f'{stem}-jlcpcb.zip') as z:
        assert set(z.namelist()) == names
        assert all(z.read(n) == (fab / n).read_bytes() for n in names)
    edge = (fab / f'{stem}-Edge_Cuts.gm1').read_text()
    xy = [(int(x)/1e6, int(y)/1e6) for x, y in re.findall(r'X(-?\d+)Y(-?\d+)D0[12]\*', edge)]
    assert [max(c)-min(c) for c in zip(*xy)] == pytest.approx([106.34, 39.65], abs=1e-3)
    for empty in ('F_Cu.gtl', 'F_Silkscreen.gto'):
        assert not re.search(r'D0[123]\*', (fab / f'{stem}-{empty}').read_text()), empty
    drill = (fab / f'{stem}-NPTH.drl').read_text()
    assert re.findall(r'^T\d+C([\d.]+)', drill, re.M) == ['3.200']
    got = {(float(x), abs(float(y))) for x, y in re.findall(r'^X([-\d.]+)Y([-\d.]+)$', drill, re.M)}
    assert got == {(x, y) for x in (10.06, 96.28) for y in (3.0, 36.65)}
    assert not re.search(r'^X', (fab / f'{stem}-PTH.drl').read_text(), re.M)
    readme = (fab / 'README.md').read_text()
    for s in ('1U 21HP', 'make_panel_blank.py', '106.34 × 39.65', 'Remove Order Number', '4 × ⌀3.2', 'no slots'):
        assert s in readme, s
    assert 'all 0 slots' not in readme and '(slots  mm' not in readme


def test_other_panels_keep_their_readme():
    """The blank-panel branch of make_outputs must not change the order notes of the three other panels."""
    for project in ('sh101-panel-3u', 'sh101-panel-1u', 'sh101-panel-io'):
        p = make_outputs.paths(str(ROOT / 'panels' / project))
        files = sorted(f for f in p.fab.iterdir() if f.suffix != '.zip' and f.name != 'README.md') + [p.zip]
        assert make_outputs._readme(files, make_outputs._panel_facts(p), p) == (p.fab / 'README.md').read_text(), project


def test_drc(tmp_path):
    report = tmp_path / 'drc.txt'
    r = subprocess.run([make_outputs.KICAD_CLI, 'pcb', 'drc', '--severity-all', '--exit-code-violations',
                        '-o', str(report), str(make.OUT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr + report.read_text()
    assert 'Found 0 DRC violations' in report.read_text()
