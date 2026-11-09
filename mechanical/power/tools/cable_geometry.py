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

BOARDS={'rev-a':'sh-101.kicad_pcb','io':'sh101-io-1u/sh101-io-1u.kicad_pcb','power':'sh101-power/sh101-power.kicad_pcb'}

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
    else:
        x=248.92+x-60+6
        s=g['params']['panel_1u'][1]-(y-60+7.6)
        d=13.5+1.6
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


def cut_length(c):
    minimum=150 if c['name'].startswith('Сигнал') else 0
    return max(minimum,25*math.ceil((math.dist(*route(c))+30)/25))
