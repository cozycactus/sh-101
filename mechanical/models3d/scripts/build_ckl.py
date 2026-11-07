"""C&K L203 (DP3T) / L102 (SPDT) / L202 (DPDT), MS PC thru-hole, actuator 01 (.200" high) or 03 (.375" high),
terminations 02 (PC thru-hole). C&K catalog (LCSC copy C2817536) p.543 (I-20) actuator options, p.544 (I-21) MS
drawings and p.546 (I-23) termination 02. KiCad-native frame: origin = body centre on the seating plane (z=0),
+z up, model y = -footprint y.
Usage: build_ckl.py L203|L102|L202 out.step [01|02|03]      (actuator, default 01)
  L203011MS02Q / L102011MS02Q (Task 5e): actuator 01, .200 above the housing top.
  L203031MS02Q (Task 5f): actuator 03, .375 above the housing top; L102021MS02Q (Task 5f, P5): actuator 02, .335.
  p.I-20 draws 01, 02, 03 and 05 alike (knurled top, only the height differs), so 02 / 03 are 01 made taller: same
  .125 x .200 section, same knurl grooves."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cadquery as cq
from cqlib import write_step

IN = 25.4
kind, OUT = sys.argv[1], sys.argv[2]
ACTUATOR = sys.argv[3] if len(sys.argv) > 3 else "01"
assert kind in ("L203", "L102", "L202") and ACTUATOR in ("01", "02", "03"), (kind, ACTUATOR)

W = 0.425 * IN                     # 10.80 (3-pos) / 10.79 (2-pos)
if kind == "L203":
    LEN = 0.941 * IN               # 23.90
    TOP = 0.358 * IN               # 9.09 top -> seating plane
    TERM_FROM_HOUSING = 0.226 * IN # 5.74 housing bottom -> terminal tip
    STEP_TRAVEL = 0.160 * IN       # 4.06 per position (3 positions)
    NPOS = 3
    rows = [-1.5, -0.5, 0.5, 1.5]  # x 4.60
    cols = [-1, 1]                 # x 5.72/2
    act_pos = 0.0                  # middle position
else:
    LEN = 0.752 * IN               # 19.10
    TOP = (0.288 + 0.070) * IN     # 7.32 housing + 1.78 standoff = 9.09
    TERM_FROM_HOUSING = 0.221 * IN # 5.61
    STEP_TRAVEL = 0.150 * IN       # 3.81 (2 positions)
    NPOS = 2
    rows = [-1, 0, 1]
    cols = [1] if kind == "L102" else [-1, 1]   # SP: the footprint's right column (x=+2.8575); DP: both
    act_pos = -STEP_TRAVEL / 2     # thrown to the model -y end (footprint pad-1 end); not given
product = kind + ACTUATOR + "1MS02Q"

STANDOFF = 0.070 * IN              # 1.78
PITCH = 0.181 * IN                 # 4.5974
COLSP = 0.225 * IN                 # 5.715
ACT_H = {"01": 0.200, "02": 0.335, "03": 0.375}[ACTUATOR] * IN   # above the housing top: 01 5.08, 02 8.509, 03 9.525 (p.I-20)
ACT_W = 0.125 * IN                 # 3.18
ACT_L = 0.200 * IN                 # 5.08 (side view, along the slide)
T_W, T_T = 0.050 * IN, 0.020 * IN  # 1.27 x 0.51 terminal
HEAD_W, HEAD_H = 0.080 * IN, 0.060 * IN   # 2.03 wide, 1.52 high terminal head (termination 02)
# not dimensioned (assumed): slot 4.0 wide, 0.6 deep; standoff bars 9.0 x 1.2, 1.6 from the ends

hb = STANDOFF                      # housing bottom z
ht = TOP                           # housing top z
tip = hb - TERM_FROM_HOUSING

BLACK = (0.10, 0.10, 0.11)
ACT = (0.16, 0.16, 0.17)
SILVER = (0.85, 0.85, 0.88)
parts = []

travel_total = STEP_TRAVEL * (NPOS - 1)
# top window and slider plate: not dimensioned, scaled from the top views (window ~1.5 mm wall,
# slider plate = actuator width, actuator length + total travel, moves with the actuator)
WIN_W, WIN_L, WIN_D = W - 3.0, LEN - 3.0, 0.8
SL_L = ACT_L + travel_total
housing = (cq.Workplane("XY").workplane(offset=hb).rect(W, LEN).extrude(ht - hb)
           .edges("|Z").fillet(0.4))
win = cq.Workplane("XY").workplane(offset=ht - WIN_D).rect(WIN_W, WIN_L).extrude(WIN_D + 1)
housing = housing.cut(win)
for sy in (-1, 1):  # standoff bars at both ends
    bar = (cq.Workplane("XY").center(0, sy * (LEN / 2 - 1.6)).slot2D(9.0, 1.2, 0).extrude(hb + 0.01))
    housing = housing.union(bar)
parts.append(("housing", housing.val().wrapped, BLACK))
slider = (cq.Workplane("XY").workplane(offset=ht - WIN_D).center(0, act_pos).rect(ACT_W, SL_L).extrude(0.5))
parts.append(("slider_plate", slider.val().wrapped, (0.25, 0.25, 0.26)))

act = (cq.Workplane("XY").workplane(offset=ht - WIN_D + 0.5).center(0, act_pos).rect(ACT_W, ACT_L)
       .extrude(ACT_H + WIN_D - 0.5))
act = act.faces(">Z").edges("|X").fillet(0.4)
for i in range(4):  # knurl grooves across the top
    gy = act_pos - ACT_L / 2 + 1.0 + i * (ACT_L - 2.0) / 3
    g = cq.Workplane("XY").workplane(offset=ht + ACT_H - 0.3).center(0, gy).rect(ACT_W + 1, 0.35).extrude(1)
    act = act.cut(g)
parts.append(("actuator", act.val().wrapped, ACT))

n = 0
for c in cols:
    for r in rows:
        x, y = c * COLSP / 2, r * PITCH
        pin = (cq.Workplane("XY").workplane(offset=tip).center(x, y).rect(T_T, T_W).extrude(hb - tip)
               .edges("<Z").edges("|X").chamfer(0.3))
        head = (cq.Workplane("XY").workplane(offset=hb - HEAD_H).center(x, y).rect(T_T, HEAD_W)
                .extrude(HEAD_H).edges("<Z").edges("|X").fillet(0.4))
        n += 1
        parts.append(("terminal_%d" % n, pin.union(head).val().wrapped, SILVER))

write_step(parts, OUT, product=product)
print("wrote", OUT, "terminals", n)
