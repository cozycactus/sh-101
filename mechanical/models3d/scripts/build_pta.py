"""Bourns PTA3043-2015DPB104 / -2015DPA104 (30 mm travel, single gang, PC pins down, no detent,
15 mm DP metal lever) from the Bourns STEP 'PTA3043-2010CIB104.STEP' (internally PTA3043-2010CPB103:
10.4 mm CP lever moulded into the slider solid). The old lever (everything of the slider solid above
y = 6.0, the underside of the frame top plate) is cut off and a DP metal lever per the PTA datasheet
p.1 'DP METAL LEVER' (L = 15, H = 10) is added at the same place (lever at the pin-1 end of travel, as
in the Bourns STEP and the datasheet side view). Housing, pins, lugs: Bourns geometry unchanged.
Then into the KiCad-native frame of footprint Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5
(origin = pin 1): Rx(+90) (x, y, z) -> (x, -z, y), then translate (21.75, -1.75, 0)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cadquery as cq
from cqlib import *

SRC = "/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/Potentiometer_THT.3dshapes/PTA3043-2010CIB104.STEP"
OUT = sys.argv[1]

# DP metal lever, datasheet p.1
L, H = 15.0, 10.0            # L=15 -> H=10 (table)
W_FLANGE, T_FLANGE = 6.6, 1.0
W_SHANK = 5.0
W_TAPER0, W_TIP = 4.0, 3.0
NOTCH = 1.0                  # 1.0 between shank top and the taper start
THICK = 0.9                  # 0.9 (.035), p.2 end view (only lever thickness given)
NECK = 3.0                   # neck width at the 45 deg notch: not dimensioned (scaled)
LEVER_X = -15.0              # lever centre in the source frame (Bourns position: pin-1 end of travel)
Y0 = 6.0                     # lever root = top of the slider solid / underside of the frame top plate

y_shank_top = Y0 + L - H - NOTCH     # 10.0
y_taper0 = Y0 + L - H                # 11.0
y_tip = Y0 + L                       # 21.0
hw = lambda w: w / 2
prof = [
    (-hw(W_FLANGE), Y0), (hw(W_FLANGE), Y0),
    (hw(W_FLANGE), Y0 + T_FLANGE), (hw(W_SHANK), Y0 + T_FLANGE),
    (hw(W_SHANK), y_shank_top), (hw(NECK), y_shank_top),
    (hw(W_TAPER0), y_shank_top + (hw(W_TAPER0) - hw(NECK))),  # 45 deg flare
    (hw(W_TAPER0), y_taper0),
    (hw(W_TIP), y_tip), (-hw(W_TIP), y_tip),
    (-hw(W_TAPER0), y_taper0),
    (-hw(W_TAPER0), y_shank_top + (hw(W_TAPER0) - hw(NECK))),
    (-hw(NECK), y_shank_top), (-hw(W_SHANK), y_shank_top),
    (-hw(W_SHANK), Y0 + T_FLANGE), (-hw(W_FLANGE), Y0 + T_FLANGE),
]
lever = (cq.Workplane("XY").polyline([(LEVER_X + x, y) for x, y in prof]).close()
         .extrude(THICK / 2, both=True))
lever_shape = lever.val().wrapped

parts = read_step(SRC)
roles = ["frame", "base", "pin_1", "pin_2", "pin_3", "slider"]
out = []
for role, p in zip(roles, parts):
    s = p["solid"]
    if role == "slider":
        box = BRepPrimAPI_MakeBox(gp_Pnt(-500, -500, -500), gp_Pnt(500, Y0, 500)).Shape()
        s = solids_of(BRepAlgoAPI_Common(s, box).Shape())[0]
    out.append((role, s, p["color"]))
out.append(("lever_DP", lever_shape, (0.80, 0.80, 0.82)))

final = []
for role, s, c in out:
    s = rot(s, (1, 0, 0), 90)
    s = move(s, (21.75, -1.75, 0))
    final.append((role, s, c))
write_step(final, OUT, product="PTA3043-2015DPB104")
print("wrote", OUT)
