import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sys
from cqlib import *
for fn in sys.argv[1:]:
    print("=====", fn)
    parts = read_step(fn)
    for i,p in enumerate(parts):
        b = bbox(p["solid"])
        print(i, repr(p["name"])[:40], p["color"], "vol %.2f"%volume(p["solid"]), "x[%.2f,%.2f] y[%.2f,%.2f] z[%.2f,%.2f]"%(b[0],b[3],b[1],b[4],b[2],b[5]))
fp="/Users/ruslanmigirov/cozycactus/sh-101/lib/footprints/sh-101.pretty/Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5.kicad_mod"
for p in read_pads(fp): print(p)
