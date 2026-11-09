"""Кабельная карта: независимая таблица спецификации, реальные netlist и площадки."""
import copy
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'mechanical/power/tools'))
import netlist

# Rev-A pin -> 1U pin, Rev-A net -> 1U net. Не выводится из cables.json.
SIGNALS = {
    'Сигнал 1': ('J14', 'J_J14', [('1','1','Net-(J14-Pin_1)','VCO_MOD_IN'), ('4','4','+5V','5V'), ('6','6','Net-(J14-Pin_6)','CV_PORT'), ('8','8','/GATE_IN','GATE_TAP')]),
    'Сигнал 2': ('J10', 'J_J10', [('1','1','+14V','14V'), ('2','2','Net-(D17-K)','OCT_COM'), ('3','3','Net-(D18-K)','OCT_COM'), ('4','4','Net-(J10-Pin_4)','PORTA_OFF'), ('5','5','Net-(J10-Pin_5)','OCT_COM')]),
    'Сигнал 3': ('J4', 'J_J4', [('70','1','Net-(J3-Pin_2)','5V'), ('71','2','Net-(J3-Pin_3)','5V'), ('72','3','Net-(J4-Pin_3)','VCO_MOD'), ('73','4','Net-(J4-Pin_4)','CV_FOLLOW')]),
    'Сигнал 4': ('J6', 'J_J6', [('111','111','/VCA_OUT','VCA_OUT')]),
    'Сигнал 5': ('J13', 'J_J13', list(zip(map(str,range(3,13)), map(str,range(3,13)), ['Net-(J13-Pin_3)','/CLK_IN','/CLK','/GATE_OUT','/CV_IN','/GATE_IN','/CV_OUT','GNDPWR','+9V','-5V'], ['HOLD','CLK_IN','CLK','GATE_OUT','CV_IN','GATE_IN','CV_OUT','GND','9V','M5V'])))
}

@pytest.fixture(scope='module')
def cables():
    return json.loads((ROOT / 'mechanical/power/cables.json').read_text())

@pytest.fixture(scope='module')
def nets():
    return {b:netlist.load(ROOT / p) for b,p in {
        'rev-a':'sh-101.kicad_sch', 'io':'sh101-io-1u/sh101-io-1u.kicad_sch',
        'power':'sh101-power/sh101-power.kicad_sch'}.items()}


def geom():
    import cable_geometry
    return cable_geometry


def test_signal_table(cables,nets):
    by = {c['name']:c for c in cables}
    for name,(fr,to,rows) in SIGNALS.items():
        c=by[name]
        assert (c['from_ref'],c['to_ref']) == (fr,to)
        assert c['pairs'] == [[a,b] for a,b,_,_ in rows]
        for a,b,na,nb in rows:
            assert nets['rev-a'][(fr,a)] == na
            assert nets['io'][(to,b)].lstrip('/') == nb


def test_power_table(cables,nets):
    expected = {
      '+9 В': ('J_9V1','J13',[['1','2']],['+9V'],['Net-(J13-Pin_2)']),
      'Сырые шины': ('J_RAW1','C1/C8',[['1','C1.1'],['2','C8.2'],['3','C1.2']],['RAW+','RAW-','GND'],['/+18V MAXIMUM','/-18V MAXIMUM','GNDPWR']),
      'Питание ОУ': ('J_OP1','J_OP1',[['1','1'],['2','2']],['RAW+','RAW-'],['RAW+','RAW-']),
      'POWER': ('J_POWER1','J_POWER1',[['1','1'],['2','2']],['/P12','+12S'],['POWER_A','POWER_B']),
      'Адаптер': ('FC681473','J_12V1',[['centre','1'],['sleeve','2']],None,['VIN','GND'])}
    by={c['name']:c for c in cables}
    assert set(by) == set(SIGNALS)|set(expected)
    for name,(fr,to,pairs,an,bn) in expected.items():
        c=by[name];assert (c['from_ref'],c['to_ref'],c['pairs']) == (fr,to,pairs)
        for i,(a,b) in enumerate(pairs):
            if an: assert nets['power'][(fr,a)] == an[i]
            target='io' if name in ('Питание ОУ','POWER') else 'power' if name=='Адаптер' else 'rev-a'
            ref,pin=b.split('.') if '.' in b else (to,b)
            assert nets[target][(ref,pin)].lstrip('/') == bn[i].lstrip('/')
    # Единственная земля 1U — J13.10; не добавлять землю к паре сырых шин.
    assert len(by['Питание ОУ']['pairs']) == 2


def validate_pin_order(c):
    g=geom()
    for side in ('from','to'):
        e=g.endpoint(c,side)
        assert c[side+'_pin1_xy'] == pytest.approx(e['pin1_xy']), (c['name'],side,'pin1')
        if e['step_xy'] is not None:
            assert c[side+'_step_xy'] == pytest.approx(e['step_xy']), (c['name'],side,'mirrored pitch')
            # Check every numbered cavity from real pads, including empty cavities.
            for index,pin in enumerate(e['pins']):
                pos=g.pad_xy(c[side+'_board'],c[side+'_ref'],pin)
                calc=[c[side+'_pin1_xy'][k]+index*c[side+'_step_xy'][k] for k in (0,1)]
                assert calc == pytest.approx(pos)
    if c['from_housing'] and c['to_housing'] and c['name'] != '+9 В':
        a=g.endpoint(c,'from')['pins'];b=g.endpoint(c,'to')['pins']
        assert all(a.index(x)==b.index(y) for x,y in c['pairs']), 'переставлены жилы'


def test_pin_order(cables):
    data=copy.deepcopy(cables)
    if os.environ.get('TASK7_MIRROR') == '1':
        data[0]['to_step_xy']=[-x for x in data[0]['to_step_xy']]
    for c in data: validate_pin_order(c)


def test_mirror_is_rejected(cables):
    mirrored=copy.deepcopy(cables[0])
    mirrored['to_step_xy']=[-v for v in mirrored['to_step_xy']]
    with pytest.raises(AssertionError, match='mirrored pitch'): validate_pin_order(mirrored)


def test_lengths_and_housings(cables):
    parts=json.loads((ROOT/'mechanical/power/parts.json').read_text())
    for c in cables:
        route=geom().route(c)
        for a,b in zip(c['route_mm'],route): assert a == pytest.approx(b,abs=0.001)
        assert len(route)==len(c['route_mm'])
        required=sum(math.dist(a,b) for a,b in zip(route,route[1:]))+30
        assert c['length_mm'] >= required
        assert c['length_mm'] == geom().cut_length(c)
        for side in ('from','to'):
            if c[side+'_housing']:
                assert parts[c[side+'_housing']]['positions'] == len(geom().endpoint(c,side)['pins'])


def test_bom_preserves_head_and_covers_schematics(tmp_path):
    # HEAD captured before any changes; compare a multiset of ALL lines.
    from collections import Counter
    old=subprocess.check_output(['git','show','HEAD:mechanical/roland-copper/bom.md'],cwd=ROOT,text=True)
    script=ROOT/'mechanical/roland-copper/tools/make_bom.py'
    spec=importlib.util.spec_from_file_location('task7_bom',script);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    rows=m.power_rows()
    for board in ('sh101-power','sh101-io-1u'):
        for ref,comp in netlist.components(ROOT/board/(board+'.kicad_sch')).items():
            matches=[r for r in rows if r['board']==board and ref in r['refs'].split(', ')]
            assert len(matches)==1,(board,ref)
            assert matches[0]['value']==comp['value']
    subprocess.run([sys.executable,str(script)],cwd=ROOT,check=True,capture_output=True,text=True)
    result=(ROOT/'mechanical/roland-copper/bom.md').read_text()
    assert not Counter(old.splitlines())-Counter(result.splitlines())
    subprocess.run([sys.executable,str(script)],cwd=ROOT,check=True,capture_output=True,text=True)
    assert (ROOT/'mechanical/roland-copper/bom.md').read_text()==result
    assert all(r['mpn'] not in ('LM337','MINI_PV_WIRE_EXIT','PTV09A-4030F-A105') for r in rows)
    lm=[r for r in rows if r['mpn']=='LM317T'];assert sum(r['qty'] for r in lm)==2
    assert all(r['maker']=='STMicroelectronics' for r in lm)


def test_bom_cable_counts_and_required_mechanics():
    script=ROOT/'mechanical/roland-copper/tools/make_bom.py'
    spec=importlib.util.spec_from_file_location('task7_bom_counts',script)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    from collections import Counter
    rows=m.power_rows()
    totals=Counter()
    for r in rows:
        if r['board']=='Кабели': totals[r['mpn']]+=r['qty']
    assert {k:v for k,v in totals.items() if k!='26 AWG'} == {
        '65039-029LF':2,'65039-032LF':2,'65039-033LF':2,
        '65039-035LF':9,'65039-027LF':2,'65039-034LF':1,'47457-000LF':63}
    assert totals['26 AWG']==pytest.approx(10.375)
    mechanics={r['mpn']:r for r in rows if r['board']=='Механика 1U'}
    assert mechanics['OEJL-50-4-7']['qty']==2
    assert mechanics['OEJL-50-4-7']['stock']==1266
    assert mechanics['970130321']['qty']==1
    assert mechanics['MFW030A']['qty']==1
    assert mechanics['ISO 7380 M3×6']['qty']==7
    assert not any(r['mpn']=='FC681473' for r in rows)


def test_readme_first_power_steps_are_verbatim():
    spec=(ROOT/'docs/superpowers/specs/2026-11-08-power-and-bender-1u-design.md').read_text()
    steps=spec.split('## Первое включение (стенд, после изготовления)\n\n',1)[1].split('\n## Риски',1)[0]
    assert steps in (ROOT/'mechanical/power/README.md').read_text()
