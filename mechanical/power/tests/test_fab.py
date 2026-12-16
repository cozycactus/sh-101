"""Independent PCB-text / manufacturing-text checks for Task 8 outputs."""
from pathlib import Path
import re
import zipfile
import pytest
from test_power_pcb import parse_sexpr

ROOT = Path(__file__).resolve().parents[3]
PROJECTS = ['sh101-power', 'sh101-io-1u', 'panels/sh101-panel-io', 'panels/sh101-panel-blank']
LAYERS = {'F_Cu':'gtl','B_Cu':'gbl','F_Mask':'gts','B_Mask':'gbs',
          'F_Silkscreen':'gto','B_Silkscreen':'gbo','Edge_Cuts':'gm1'}

def child(node, key):
    return next((x for x in node if isinstance(x,list) and x and x[0] == key), None)

def board_facts(path):
    pcb = parse_sexpr(path.read_text())
    points, holes = [], {'PTH':0, 'NPTH':0}
    for item in pcb:
        if not isinstance(item,list): continue
        layer = child(item,'layer')
        if item[0].startswith('gr_') and layer and layer[1] == 'Edge.Cuts':
            for k in ('start','end','mid','center'):
                p = child(item,k)
                if p: points.append(tuple(map(float,p[1:3])))
        if item[0] == 'via': holes['PTH'] += 1
        if item[0] == 'footprint':
            for pad in item:
                if isinstance(pad,list) and pad and pad[0] == 'pad' and child(pad,'drill'):
                    holes['NPTH' if pad[2]=='np_thru_hole' else 'PTH'] += 1
    return [max(p[i] for p in points)-min(p[i] for p in points) for i in (0,1)], holes

@pytest.mark.parametrize('project', PROJECTS)
def test_fab(project):
    directory = ROOT/project
    stem = directory.name
    fab = directory/'fab'
    panel = project.startswith('panels/')
    layers = {k:v for k,v in LAYERS.items() if not panel or not k.startswith('B_')}
    expected = [f'{stem}-{k}.{v}' for k,v in layers.items()] + [f'{stem}-{p}.drl' for p in ('PTH','NPTH')]
    for name in expected + ['README.md',f'{stem}-jlcpcb.zip']:
        assert (fab/name).is_file(), name
        assert (fab/name).stat().st_size > 0, name
    for view in (('front','iso') if panel else ('top','bottom','iso')):
        p = directory/f'render_{view}.png'
        assert p.is_file() and 0 < p.stat().st_size < 5_000_000, p
    if panel:
        step = directory/f'{stem}.step'
        assert step.is_file() and 0 < step.stat().st_size < 5_000_000
    size, holes = board_facts(directory/f'{stem}.kicad_pcb')
    gerber = (fab/f'{stem}-Edge_Cuts.gm1').read_text()
    assert '%FSLAX46Y46*%' in gerber
    coords = [(int(x)/1e6,int(y)/1e6) for x,y in re.findall(r'X(-?\d+)Y(-?\d+)D0[12]\*',gerber)]
    measured = [max(p[i] for p in coords)-min(p[i] for p in coords) for i in (0,1)]
    assert measured == pytest.approx(size, abs=0.05)
    for kind in holes:
        drill = (fab/f'{stem}-{kind}.drl').read_text()
        hits = re.findall(r'^X[-\d.]+Y[-\d.]+(?:G85X[-\d.]+Y[-\d.]+)?$', drill, re.M)
        assert len(hits) == holes[kind], (kind,len(hits),holes[kind])
    with zipfile.ZipFile(fab/f'{stem}-jlcpcb.zip') as z:
        assert set(expected) <= set(z.namelist())
        for name in expected: assert z.read(name) == (fab/name).read_bytes()
        if panel: assert not any(n.endswith('.gbrjob') for n in z.namelist())
