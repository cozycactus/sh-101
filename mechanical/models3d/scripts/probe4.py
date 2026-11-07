import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqlib import *
def ysec(shape, y):
    box = BRepPrimAPI_MakeBox(gp_Pnt(-500, y-0.005, -500), gp_Pnt(500, y+0.005, 500)).Shape()
    c = BRepAlgoAPI_Common(shape, box).Shape()
    return ["x[%.2f,%.2f] z[%.2f,%.2f] A=%.2f"%(b[0],b[3],b[2],b[5],volume(s)/0.01) for s in solids_of(c) for b in [bbox(s)]]
L="/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/Potentiometer_THT.3dshapes/"
pta=read_step(L+"PTA3043-2010CIB104.STEP")
s5=pta[5]["solid"]
for y in [5.2,5.5,5.8,5.9,6.0,6.1,6.2,6.25,6.3,6.35]:
    print("s5 y=%.2f"%y, ysec(s5,y))
for y in [5.0,5.8,6.1,6.3,6.45]:
    print("frame y=%.2f"%y, ysec(pta[0]["solid"],y)[:8])
for y in [1.0,1.9]:
    print("base y=%.2f"%y, ysec(pta[1]["solid"],y))
# x-sections of lever region in x (fix x = -15) along z/y
def xsec(shape,x):
    box = BRepPrimAPI_MakeBox(gp_Pnt(x-0.005,-500, -500), gp_Pnt(x+0.005,500, 500)).Shape()
    c = BRepAlgoAPI_Common(shape, box).Shape()
    return ["y[%.2f,%.2f] z[%.2f,%.2f] A=%.2f"%(b[1],b[4],b[2],b[5],volume(s)/0.01) for s in solids_of(c) for b in [bbox(s)]]
print("s5 x=-15", xsec(s5,-15)); print("s5 x=0", xsec(s5,0)); print("frame x=0", xsec(pta[0]["solid"],0)); print("frame x=-15", xsec(pta[0]["solid"],-15))
