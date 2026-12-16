"""Generate nominal cable cuts from PCB text + current case geometry, without editing boards."""
import json
from cable_geometry import ROOT,endpoint,route,cut_length


def build():
    data=[]
    def add(name,fb,fr,tb,tr,pairs,fh,th):
        c=dict(name=name,from_board=fb,from_ref=fr,to_board=tb,to_ref=tr,pairs=pairs,
               from_housing=fh,to_housing=th,wire_awg=26,allowance_mm=30)
        for side in ('from','to'):
            e=endpoint(c,side)
            c[side+'_pin1_xy']=e['pin1_xy'];c[side+'_step_xy']=e['step_xy'];c[side+'_pins']=e['pins']
        c['route_mm']=[[round(x,6) for x in p] for p in route(c)]
        c['length_mm']=cut_length(c)
        data.append(c)
    same=lambda ns:[[str(i),str(i)] for i in ns]
    add('Сигнал 1','rev-a','J14','io','J_J14',same([1,4,6,8]),'65039-029LF','65039-029LF')
    add('Сигнал 2','rev-a','J10','io','J_J10',same(range(1,6)),'65039-032LF','65039-032LF')
    add('Сигнал 3','rev-a','J4','io','J_J4',[[str(i+69),str(i)] for i in range(1,5)],'65039-033LF','65039-033LF')
    # 111 audio, 110 GND of the twisted pair: synth J6.110 is GNDPWR, J_J6.110 has no net, so the ground is one-sided.
    add('Сигнал 4','rev-a','J6','io','J_J6',same([110,111]),'65039-035LF','65039-035LF')
    add('Сигнал 5','rev-a','J13','io','J_J13',same(range(3,13)),'65039-027LF','65039-027LF')
    add('+9 В','power','J_9V1','rev-a','J13',[['1','2']],'65039-035LF','65039-035LF')
    add('Сырые шины','power','J_RAW1','rev-a','C1/C8',[['1','C1.1'],['2','C8.2'],['3','C1.2']],'65039-034LF',None)
    add('Питание ОУ','power','J_OP1','io','J_OP1',same([1,2]),'65039-035LF','65039-035LF')
    add('POWER','power','J_POWER1','io','J_POWER1',same([1,2]),'65039-035LF','65039-035LF')
    add('Адаптер','case','FC681473','power','J_12V1',[['centre','1'],['sleeve','2']],None,'65039-035LF')
    return data

if __name__=='__main__':
    (ROOT/'mechanical/power/cables.json').write_text(json.dumps(build(),ensure_ascii=False,indent=2)+'\n')
