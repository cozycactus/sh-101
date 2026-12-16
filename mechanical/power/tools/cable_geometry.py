"""Read-only PCB pad positions and nominal cable paths in case coordinates.

X across case from the left 3U panel edge; Y rearwards; Z upwards from floor underside.
The connector coordinates absent from geometry.json come from PCB TEXT, never pcbnew.
"""
import functools
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'panels/tools'))
import controls

BOARDS={'rev-a':'sh-101.kicad_pcb','io':'sh101-io-1u/sh101-io-1u.kicad_pcb','power':'sh101-power/sh101-power.kicad_pcb',
        'tile':'sh101-sw-1u/sh101-sw-1u.kicad_pcb'}

@functools.lru_cache(None)
def footprints(board):
    return {f.ref:f for f in controls.footprints((ROOT/BOARDS[board]).read_text())}


def pad_xy(board,ref,pin):
    if ref=='C1/C8': ref,pin=pin.split('.')
    fp=footprints(board)[ref]
    p=next(p for p in fp.pads() if p[0]==pin)
    return list(fp.to_board(p[1:]))


def endpoint(c,side):
    board,ref=c[side+'_board'],c[side+'_ref']
    if board=='case':
        g=json.loads((ROOT/'mechanical/case/out/geometry.json').read_text())
        return dict(pin1_xy=[g['dc_jack']['x'],g['dc_jack']['y_abs']],step_xy=None,pins=['centre','sleeve'])
    if ref=='C1/C8':
        return dict(pin1_xy=pad_xy(board,ref,'C1.1'),step_xy=None,pins=['C1.1','C8.2','C1.2'])
    pins=[p[0] for p in footprints(board)[ref].pads()]
    if board=='rev-a' and ref=='J6': pins=['110','111']  # 109 remains uncovered
    if board=='rev-a' and ref=='J13':
        pins=['1','2'] if c['name']=='+9 В' else list(map(str,range(3,13)))
    first=pad_xy(board,ref,pins[0]);second=pad_xy(board,ref,pins[1])
    return dict(pin1_xy=first,step_xy=[second[i]-first[i] for i in (0,1)],pins=pins)


def world(board,xy):
    g=json.loads((ROOT/'mechanical/case/out/geometry.json').read_text())
    th=math.radians(g['params']['tilt_deg']);y0=g['dimensions_mm']['y0_panel_plane_at_s0']
    x,y=xy
    if board=='case':return [x,g['dimensions_mm']['back_inner_x'],y]
    if board=='power':
        # Board rear-left maps to zone rear-left. Bivar 905-6MM spacer: board underside 6 mm above the floor, F plane 6 + 1.6.
        return [g['power_zone']['v0']+x-60,g['power_zone']['x1']-(y-60),g['params']['ply_t']+7.6]
    if board=='rev-a':
        # Registration checked against H1-H7: control=(synth.x+28.1,393.6-synth.y).
        # 3U outline lower edge control.y=247.74 -> s=46.875. Synth F plane d=23.7.
        x=x+28.1-36.9
        s=g['params']['panel_3u'][0]+247.74-(393.6-y)
        d=23.7
    elif board=='tile':
        # panels_1u[1]: left edge of the button tile's panel; its KiCad frame starts at 99.05 and s=134.025-y
        # (add_panel_1u.py). The tile F plane is 7.0 mm behind the panel rear.
        x=g['params']['panels_1u'][1][0]+x-99.05
        s=134.025-y
        d=7.0
    else:
        # panels_1u[0]: left edge of the I/O panel from the left edge of the 3U panel.
        x=g['params']['panels_1u'][0][0]+x-60+6
        s=g['params']['panel_1u'][1]-(y-60+7.6)
        # d=0 is the panel rear (case_geom.py), so the F plane is panel_map's rear-to-F 13.5, not 15.1 from the face.
        d=13.5
    return [x,s*math.cos(th)+d*math.sin(th),y0+s*math.sin(th)-d*math.cos(th)]


def route(c):
    # Envelope: longest used wire, plus contact seating/exit allowance 30 mm in cut_length.
    # Raw triple uses all three separate solder destinations, not only the C1 origin.
    paths=[]
    for a,b in c['pairs']:
        pts=[]
        for side,pin in [('from',a),('to',b)]:
            xy=endpoint(c,side)['pin1_xy'] if c[side+'_board']=='case' else pad_xy(c[side+'_board'],c[side+'_ref'],pin)
            pts.append(world(c[side+'_board'],xy))
        paths.append(pts)
    return max(paths,key=lambda p:math.dist(*p))


TWISTED={'Сигнал 4','Сырые шины','Питание ОУ','POWER'}  # 5 % more wire for the lay of the twist


def cut_length(c):
    minimum=150 if c['name'].startswith('Сигнал') else 0
    lay=1.05 if c['name'] in TWISTED else 1
    return max(minimum,25*math.ceil((lay*math.dist(*route(c))+30)/25))


# Longest wire of each tile cable between the housing rear ends, as drawn by mechanical/blender/add_panel_1u.py:
# these two run sideways between the I/O board and the synth, so the straight line is too short. That script
# stops if the cut length leaves less than 30 mm over the drawn wire.
TILE_DRAWN={'CABLE-A':208.9,'CABLE-B':212.2}


def tile_cables():
    """The two 1x8 cables of the button tile. Their housings and contacts are counted in the tile section of the
    BOM, so they are not in cables.json."""
    out=[]
    for name,tile,synth,first in (('CABLE-A','J1','J7',49),('CABLE-B','J2','J8',1)):
        c=dict(name=name,from_board='tile',from_ref=tile,to_board='rev-a',to_ref=synth,
               pairs=[[str(k+1),str(first+k)] for k in range(8)])
        c['length_mm']=25*math.ceil((TILE_DRAWN[name]+30)/25);out.append(c)
    return out
