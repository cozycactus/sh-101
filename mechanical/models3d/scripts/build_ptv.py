"""Bourns PTV09A-4020F-B104 / PTV09A-4025F-B104 from the Bourns STEP of PTV09A-4225F-B104.
Usage: build_ptv.py out.step [20|25]      (shaft length L, default 20)
4225F -> 4020F: shaft L 25 -> 20, F-type flat length F 12 -> 7 (PTV09 datasheet p.2 'Shaft Styles',
F-type table); detent option 2 -> 0 is internal (no geometry). Done by removing a 5.0 mm slab
inside the flat and a 0.5 mm slab inside the round part of the shaft (Bourns' STEP has L = 25.5,
so the result is the nominal L = 20.0, F = 7.0).
4225F -> 4025F (Task 5f): L 25, F 12 as in the source; only the 0.5 mm slab inside the round part is removed,
so the tip sits at the nominal L = 25.0 (as for 4020F) and the flat stays F = 12.0.
Then rotated into the KiCad-native frame:
Bourns frame (shaft +y, seating plane y=0, pins at z=+7) -> Rx(+90): (x, y, z) -> (x, -z, y)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqlib import *
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

SRC = "/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/Potentiometer_THT.3dshapes/PTV09A-4225F-B104--3DModel-STEP-1.STEP"
OUT = sys.argv[1]
L = int(sys.argv[2]) if len(sys.argv) > 2 else 20
assert L in (20, 25), L


def yslab(shape, y0, y1, big=500):
    box = BRepPrimAPI_MakeBox(gp_Pnt(-big, y0, -big), gp_Pnt(big, y1, big)).Shape()
    return BRepAlgoAPI_Common(shape, box).Shape()


def remove_slab(shape, a, b):
    lo = yslab(shape, -100, a)
    hi = move(yslab(shape, b, 100), (0, -(b - a), 0))
    f = BRepAlgoAPI_Fuse(lo, hi).Shape()
    u = ShapeUpgrade_UnifySameDomain(f, True, True, False)
    u.Build()
    return solids_of(u.Shape())[0]


parts = read_step(SRC)
roles = ["bracket", "shaft", "pin_1", "pin_2", "pin_3", "body"]
out = []
for role, p in zip(roles, parts):
    s = p["solid"]
    if role == "shaft":
        b0 = bbox(s)
        if L == 20:
            s = remove_slab(s, 15.0, 20.0)     # inside the flat (flat spans y 13.5..25.5 in the source)
        s = remove_slab(s, 10.0, 10.5)     # inside the round dia-6 part (y 7.8..13.5)
        b1 = bbox(s)
        print("shaft tip y: %.3f -> %.3f" % (b0[4], b1[4]))
    s = rot(s, (1, 0, 0), 90)
    out.append((role, s, p["color"]))

write_step(out, OUT, product="PTV09A-40%dF-B104" % L)
print("wrote", OUT)
