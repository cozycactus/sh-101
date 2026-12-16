"""Кабельная карта: независимая таблица спецификации, реальные netlist и площадки."""
import copy
import importlib.util
import json
import math
import functools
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
    'Сигнал 3': ('J4', 'J_J4', [('70','1','Net-(J3-Pin_2)','VCF_BEND'), ('71','2','Net-(J3-Pin_3)','5V'), ('72','3','Net-(J4-Pin_3)','VCO_MOD'), ('73','4','Net-(J4-Pin_4)','CV_FOLLOW')]),
    # 110: земля витой пары звука, только со стороны synth; на плате 1U контакт никуда не подключён.
    'Сигнал 4': ('J6', 'J_J6', [('110','110','GNDPWR',None), ('111','111','/VCA_OUT','VCA_OUT')]),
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


def test_signal_table(cables,nets):
    by = {c['name']:c for c in cables}
    for name,(fr,to,rows) in SIGNALS.items():
        c=by[name]
        assert (c['from_ref'],c['to_ref']) == (fr,to)
        assert c['pairs'] == [[a,b] for a,b,_,_ in rows]
        for a,b,na,nb in rows:
            assert nets['rev-a'][(fr,a)] == na
            if nb is None: assert (to,b) not in nets['io']
            else: assert nets['io'][(to,b)].lstrip('/') == nb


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


# Only the S-expression tokenizer is shared with another test, never generator geometry.
from test_io_pcb import parse_sexpr, find, find_all

BOARD_PATHS = {'rev-a':'sh-101.kicad_pcb',
               'io':'sh101-io-1u/sh101-io-1u.kicad_pcb',
               'power':'sh101-power/sh101-power.kicad_pcb'}

@pytest.fixture(scope='module')
def pcb_texts():
    return {b:(ROOT/p).read_text() for b,p in BOARD_PATHS.items()}


@functools.lru_cache(None)
def parsed_board(text):
    return parse_sexpr(text)


@functools.lru_cache(None)
def connector(text, ref):
    fp=next(f for f in find_all(parsed_board(text),'footprint')
            if any(p[1:3]==['Reference',ref] for p in find_all(f,'property')))
    at=find(fp,'at'); x,y=map(float,at[1:3]); angle=math.radians(-float(at[3]) if len(at)>3 else 0)
    back=find(fp,'layer')[1]=='B.Cu'
    pads={}; square=[]
    for p in find_all(fp,'pad'):
        local=find(p,'at'); u,v=map(float,local[1:3])
        # Back-side footprint data already carries KiCad's flipped local geometry.
        pads[p[1]]=(x+u*math.cos(angle)-v*math.sin(angle),
                    y+u*math.sin(angle)+v*math.cos(angle))
        if p[3]=='rect': square.append(p[1])
    if '1' in pads and square: assert '1' in square, (ref,'pin 1 marker')
    return pads,back


def row_pins(c, side, pads):
    # Housing coverage from the assembly specification, independent of JSON geometry.
    ref=c[side+'_ref']
    if c[side+'_board']=='rev-a':
        if ref=='J6': return ['110','111']
        if ref=='J13': return ['1','2'] if c['name']=='+9 В' else list(map(str,range(3,13)))
    return sorted(pads,key=int)


def validate_pin_order(c, texts):
    frames={}
    for side in ('from','to'):
        if not c[side+'_housing']: continue
        pads,back=connector(texts[c[side+'_board']],c[side+'_ref'])
        assert back == (c[side+'_board']=='io')
        pins=row_pins(c,side,pads)
        first=pads[pins[0]]; second=pads[pins[1]]
        step=tuple(b-a for a,b in zip(first,second))
        assert c[side+'_pin1_xy']==pytest.approx(first), 'pin1'
        assert c[side+'_step_xy']==pytest.approx(step), 'mirrored pitch'
        assert c[side+'_pins']==pins
        # Mating frame: origin at the marked first cavity, +X along the row.
        pitch=math.hypot(*step); assert pitch==pytest.approx(2.54)
        frames[side]={}
        for k,pin in enumerate(pins):
            delta=tuple(b-a for a,b in zip(first,pads[pin]))
            along=sum(a*b for a,b in zip(delta,step))/pitch
            across=(delta[0]*step[1]-delta[1]*step[0])/pitch
            assert along==pytest.approx(k*2.54)
            assert across==pytest.approx(0,abs=1e-6)
            frames[side][pin]=along
    if len(frames)==2 and c['name']!='+9 В':
        for a,b in c['pairs']: assert frames['from'][a]==pytest.approx(frames['to'][b])


def test_pin_order(cables,pcb_texts):
    for c in cables: validate_pin_order(c,pcb_texts)


def test_mirror_is_rejected(cables,pcb_texts):
    texts=dict(pcb_texts)
    # Reverse pad numbering on the actual footprint, retaining its square first pad.
    root=parse_sexpr(texts['io'])
    fp=next(f for f in find_all(root,'footprint') if
            any(p[1:3]==['Reference','J_J14'] for p in find_all(f,'property')))
    for pad in find_all(fp,'pad'): pad[1]=str(9-int(pad[1]))
    def serialize(node):
        if isinstance(node,list): return '('+' '.join(serialize(x) for x in node)+')'
        return '"'+node.replace('"',r'\"')+'"'
    texts['io']=serialize(root)
    with pytest.raises(AssertionError): validate_pin_order(cables[0],texts)


def independent_world(board,xy):
    g=json.loads((ROOT/'mechanical/case/out/geometry.json').read_text())
    x,y=xy
    if board=='case': return (x,g['dimensions_mm']['back_inner_x'],y)
    if board=='power': return (g['power_zone']['v0']+x-60,g['power_zone']['x1']-y+60,g['params']['ply_t']+7.6)
    if board=='rev-a':
        across=x-8.8; along=g['params']['panel_3u'][0]+y-145.86; depth=23.7
    else:
        across=x-54.0; along=g['params']['panel_1u'][1]-y+52.4; depth=13.5
    theta=math.radians(g['params']['tilt_deg'])
    return (across,along*math.cos(theta)+depth*math.sin(theta),
            g['dimensions_mm']['y0_panel_plane_at_s0']+along*math.sin(theta)-depth*math.cos(theta))


def test_lengths_and_housings(cables,pcb_texts):
    parts=json.loads((ROOT/'mechanical/power/parts.json').read_text())
    g=json.loads((ROOT/'mechanical/case/out/geometry.json').read_text())
    for c in cables:
        paths=[]
        for a,b in c['pairs']:
            points=[]
            for side,pin in [('from',a),('to',b)]:
                board,ref=c[side+'_board'],c[side+'_ref']
                if board=='case': xy=(g['dc_jack']['x'],g['dc_jack']['y_abs'])
                else:
                    if ref=='C1/C8': ref,pin=pin.split('.')
                    pads,_=connector(pcb_texts[board],ref); xy=pads[pin]
                points.append(independent_world(board,xy))
            paths.append(points)
        route=max(paths,key=lambda p:math.dist(*p))
        # Витые пары и тройка: 5 % провода уходит на скрутку.
        twist=1.05 if c['name'] in ('Сигнал 4','Сырые шины','Питание ОУ','POWER') else 1
        for a,b in zip(c['route_mm'],route): assert a==pytest.approx(b,abs=.001)
        assert c['length_mm']==max(150 if c['name'].startswith('Сигнал') else 0,
                                  25*math.ceil((math.dist(*route)*twist+30)/25))
        for side in ('from','to'):
            if c[side+'_housing']:
                pads,_=connector(pcb_texts[c[side+'_board']],c[side+'_ref'])
                assert parts[c[side+'_housing']]['positions']==len(row_pins(c,side,pads))


def test_signal1_hand_computed(cables,pcb_texts):
    assert connector(pcb_texts['rev-a'],'J14')[0]['1']==pytest.approx((93.02,178.6))
    assert connector(pcb_texts['io'],'J_J14')[0]['1']==pytest.approx((209,80.6))
    a=(84.22,82.9195,64.9312); b=(155.00,17.6320,52.0231)
    assert independent_world('rev-a',(93.02,178.6))==pytest.approx(a,abs=.0001)
    assert independent_world('io',(209,80.6))==pytest.approx(b,abs=.0001)
    assert math.dist(a,b)==pytest.approx(97.15,abs=.01)
    assert 25*math.ceil((97.15+30)/25)==150
    assert cables[0]['length_mm']==150


def test_audio_pair_and_tile_cables(cables,pcb_texts):
    # Звук VCA идёт через весь корпус: synth J6.111 (400.80) -> J_J6.111 (60.50).
    audio=next(c for c in cables if c['name']=='Сигнал 4')
    assert audio['length_mm']==425
    assert connector(pcb_texts['io'],'J_J6')[0]['111'][0]-54.0==pytest.approx(60.50,abs=.01)
    # Кабели плитки: J1.k -> J7.(48+k), J2.k -> J8.k; край плитки 279.40, J2.1 на 33.42 от него, J8.1 на 140.10.
    import cable_geometry as cg
    by={c['name']:c for c in cg.tile_cables()}
    assert by['CABLE-A']['pairs']==[[str(k),str(48+k)] for k in range(1,9)]
    assert by['CABLE-B']['pairs']==[[str(k),str(k)] for k in range(1,9)]
    tile,synth=cg.route(by['CABLE-B'])
    assert tile[0]==pytest.approx(279.40+33.42,abs=.01) and synth[0]==pytest.approx(140.10,abs=.01)
    assert tile[0]-synth[0]==pytest.approx(172.72,abs=.01)
    assert [by[n]['length_mm'] for n in ('CABLE-A','CABLE-B')]==[250,250]
    # Обход платы I/O длиннее прямой между контактами, поэтому длина берётся с трассы, нарисованной в сцене.
    assert all(math.dist(*cg.route(c))<cg.TILE_DRAWN[n]<=c['length_mm']-30 for n,c in by.items())


def test_bom_preserves_baseline_and_covers_schematics(tmp_path, monkeypatch):
    # Fixed pre-task baseline, independent of the controller commit.
    old=subprocess.check_output(['git','show','6ad791f:mechanical/roland-copper/bom.md'],cwd=ROOT,text=True)
    script=ROOT/'mechanical/roland-copper/tools/make_bom.py'
    spec=importlib.util.spec_from_file_location('task7_bom',script);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    rows=m.power_rows()
    for board in ('sh101-power','sh101-io-1u'):
        for ref,comp in netlist.components(ROOT/board/(board+'.kicad_sch')).items():
            matches=[r for r in rows if r['board']==board and ref in r['refs'].split(', ')]
            assert len(matches)==1,(board,ref)
            assert matches[0]['value']==comp['value']
    cands=json.loads((m.ROOT/'candidates.json').read_text())
    curated,targets=m.load_targets()
    evals=[m.evaluate(c,curated,targets) for c in cands]
    out=tmp_path/'bom.md'
    m.write_md(cands,evals,out)
    result=out.read_text()
    assert result.count('## Питание и плата 1U')==1
    assert result.startswith(old)
    m.write_md(cands,evals,out)
    assert out.read_text()==result
    # Live inputs must still reach Markdown, even with bom_extra.md present.
    changed=copy.deepcopy(cands); changed[0]['stock']+=123456
    m.write_md(changed,evals,out)
    assert out.read_text()!=result
    # Two stale sections entering the merge are replaced by one current section.
    merge=m.merge_extra
    monkeypatch.setattr(m,'merge_extra',lambda text,extra: merge(text,extra)+
                        '\n## Питание и плата 1U — stale\nold\n'+
                        '\n## Питание и плата 1U — duplicate\nold\n')
    m.write_md(cands,evals,out)
    assert out.read_text().count('## Питание и плата 1U')==1
    assert 'stale' not in out.read_text()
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
    assert {k:v for k,v in totals.items() if k!='26UL1007STRBLA'} == {
        '65039-029LF':2,'65039-032LF':2,'65039-033LF':2,
        '65039-035LF':9,'65039-027LF':2,'65039-034LF':1,'47457-000LF':65}
    assert totals['26UL1007STRBLA']==1
    wire=next(r for r in rows if r['mpn']=='26UL1007STRBLA')
    assert wire['maker']=='Remington Industries' and wire['distributor']=='DigiKey Marketplace'
    assert sum(len(c['pairs'])*c['length_mm']/1000 for c in json.loads((ROOT/'mechanical/power/cables.json').read_text()))==pytest.approx(7.825)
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


def test_bom_exact_passive_selection():
    sys.path.insert(0,str(ROOT/'mechanical/roland-copper/tools'))
    import power_bom
    parts=json.loads((ROOT/'mechanical/power/parts.json').read_text())
    rows=power_bom.rows()
    for board in ('sh101-power','sh101-io-1u'):
        for ref,c in netlist.components(ROOT/board/(board+'.kicad_sch')).items():
            if ref.startswith(('R','C')) and not c['MPN']:
                choices=[p for p in parts.values() if
                         {'value':c['value'],'footprint':c['footprint']} in p.get('fits',[])]
                assert len(choices)==1,(board,ref,c)
                row=next(r for r in rows if r['board']==board and r['refs']==ref)
                for field in ('mpn','maker','distributor','distributor_pn','stock','price','url'):
                    assert row[field]==choices[0][field],(board,ref,field)
    assert next(r for r in rows if r['mpn']=='OEJL-50-4-7')['price']==11.26
    assert next(r for r in rows if r['mpn']=='RM3X6MM 2701')['stock']==19951
    assert next(r for r in rows if r['mpn']=='AL-04-18-9-C')['stock']==61900
    assert not any(r['mpn']=='перемычка' for r in rows)
