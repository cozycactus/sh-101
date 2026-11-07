import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqlib import *
from OCP.gp import gp_Pln
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
def ysec(shape, y):
    # common with thin slab in y
    box = BRepPrimAPI_MakeBox(gp_Pnt(-500, y-0.005, -500), gp_Pnt(500, y+0.005, 500)).Shape()
    c = BRepAlgoAPI_Common(shape, box).Shape()
    out=[]
    for s in solids_of(c):
        b=bbox(s); out.append("x[%.2f,%.2f] z[%.2f,%.2f] A=%.3f"%(b[0],b[3],b[2],b[5],volume(s)/0.01))
    return out
L="/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/Potentiometer_THT.3dshapes/"
ptv=read_step(L+"PTV09A-4225F-B104--3DModel-STEP-1.STEP")
sh=ptv[1]["solid"]
for y in [6.7,7.0,7.5,8.0,8.5,9,10,11,12,13,13.4,13.6,14,15,18,20,22,24,25,25.3,25.45]:
    print("PTV shaft y=%.2f"%y, ysec(sh,y))
print("PTV pins at y=-1.5", [ysec(p["solid"],-1.5) for p in ptv[2:5]])
print("PTV bracket at y=-1.5", ysec(ptv[0]["solid"],-1.5))
print("PTV bracket at y=-3.5", ysec(ptv[0]["solid"],-3.5))
pta=read_step(L+"PTA3043-2010CIB104.STEP")
s5=pta[5]["solid"]
for y in [2.5,4,5,6,6.4,6.6,7,8,9,10,11,12,13,14,15,16,16.3]:
    print("PTA s5 y=%.2f"%y, ysec(s5,y))
print("PTA frame y=-1", ysec(pta[0]["solid"],-1))
print("PTA frame y=0.4", ysec(pta[0]["solid"],0.4))
print("PTA pins y=-1", [ysec(p["solid"],-1) for p in pta[2:5]])
