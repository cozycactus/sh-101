"""E-Switch KC34A30.001NPS (KC-34-A (30.0mm)-01-N-P-S), drawing G510460 rev C.
KiCad-native frame: origin = shaft axis on the PCB top (z=0 = seating plane = rear tab tips),
+z = shaft direction, x/y as the footprint with y flipped (model y = -footprint y)."""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cadquery as cq
from cqlib import write_step

OUT = sys.argv[1]

# ---- datasheet values (G510460) ----
BODY_D = 26.20          # body dia (rear view)
STRAP_OVER = 27.50      # over the straps, diagonal (front view)
MOUNT_TO_TABS = 14.10   # mounting face -> rear tab tips (= seated height of mounting face)
PLATE_T = 2.00          # front plate thickness (2.00 [.079], side view top right)
BODY_TO_TIP = 15.9      # body front face -> terminal tips
REAR_TO_TIP = 5.40      # body rear face -> terminal tips
LUG_D, LUG_OFF, LUG_PROUD = 3.05, 9.50, 2.00
BUSH_D, BUSH_L = 9.50, 8.00
SHAFT_D, SHAFT_L, MOUNT_TO_TIP = 6.35, 30.0, 38.00
FLAT_ACROSS = 5.50
CHAMFER = 1.3
TERM_PCD, COMMON_PCD = 22.2, 7.70
TERM_W, TERM_T = 1.1, 0.51
# not dimensioned, scaled from the 1.5:1 drawing:
PLATE_D = 16.0          # front plate dia (side view 290 px @ 18.1 px/mm)
NUT_AF, NUT_T = 14.29, 2.4   # hex nut across flats / thickness (scaled 14.2 / 2.3)
STRAP_W, STRAP_T = 2.5, 0.65
RIVET_R, RIVET_D = 10.8, 3.3
FLAT_LEN = 10.0         # flat length: NOT given in the drawing (assumed)

body_front = MOUNT_TO_TABS - PLATE_T            # 12.1
body_rear = body_front - (BODY_TO_TIP - REAR_TO_TIP)   # 12.1 - 10.5 = 1.6
tip_z = body_rear - REAR_TO_TIP                 # -3.8
mount_face = MOUNT_TO_TABS                      # 14.1
bush_top = mount_face + BUSH_L                  # 22.1
shaft_tip = mount_face + MOUNT_TO_TIP           # 52.1
assert abs((shaft_tip - bush_top) - SHAFT_L) < 1e-9

parts = []
SILVER = (0.80, 0.80, 0.82)
NICKEL = (0.72, 0.73, 0.75)
BRASS = (0.80, 0.64, 0.33)
HOUSING = (0.80, 0.76, 0.66)    # glass-filled nylon, light tan (catalog photo)
SHAFT = (0.10, 0.10, 0.10)      # glass-filled nylon shaft, black (catalog photo)

# body with two shallow wafer seams
body = (cq.Workplane("XY").workplane(offset=body_rear).circle(BODY_D / 2).extrude(body_front - body_rear))
for zc in (body_rear + 3.5, body_rear + 7.0):
    ring = (cq.Workplane("XY").workplane(offset=zc - 0.2).circle(BODY_D / 2 + 1).circle(BODY_D / 2 - 0.3).extrude(0.4))
    body = body.cut(ring)
parts.append(("body", body.val().wrapped, HOUSING))

# straps (4, at 60/120/240/300 deg as the rivets in the front view)
r_out = STRAP_OVER / 2
strap_all = None
for phi in (60, 120, 240, 300):
    side = (cq.Workplane("XY").center((r_out - STRAP_T / 2), 0).rect(STRAP_T, STRAP_W).extrude(body_front + 0.5))
    foot = (cq.Workplane("XY").center((RIVET_R - 0.2 + r_out) / 2, 0).rect(r_out - RIVET_R + 0.2, STRAP_W).extrude(0.6))
    fold = (cq.Workplane("XY").workplane(offset=body_front).center((RIVET_R + r_out) / 2, 0)
            .rect(r_out - RIVET_R, STRAP_W).extrude(0.5))
    rivet = (cq.Workplane("XY").workplane(offset=body_front).center(RIVET_R, 0).circle(RIVET_D / 2).extrude(0.7))
    s = side.union(foot).union(fold).union(rivet).rotate((0, 0, 0), (0, 0, 1), phi)
    strap_all = s if strap_all is None else strap_all.union(s)
parts.append(("straps", strap_all.val().wrapped, NICKEL))

# front plate (stop ring) + anti-rotation lug
plate = cq.Workplane("XY").workplane(offset=body_front).circle(PLATE_D / 2).extrude(PLATE_T)
lug = (cq.Workplane("XY").workplane(offset=body_front).center(0, -LUG_OFF).circle(LUG_D / 2)
       .extrude(PLATE_T + LUG_PROUD))
parts.append(("plate_lug", plate.union(lug).val().wrapped, NICKEL))

# bushing 3/8-32 (plain cylinder, end chamfer)
bush = (cq.Workplane("XY").workplane(offset=mount_face).circle(BUSH_D / 2).extrude(BUSH_L)
        .faces(">Z").edges().chamfer(0.3))
parts.append(("bushing", bush.val().wrapped, BRASS))

# hex nut, flats top/bottom as drawn
nut = (cq.Workplane("XY").workplane(offset=mount_face).polygon(6, NUT_AF / math.cos(math.radians(30)))
       .extrude(NUT_T).faces(">Z").workplane().hole(BUSH_D))
parts.append(("hex_nut", nut.val().wrapped, NICKEL))

# shaft: dia 6.35, flat 5.5 across on the -y side (pos. 1, fully CCW, flat towards the lug), tip chamfer
shaft = cq.Workplane("XY").workplane(offset=bush_top).circle(SHAFT_D / 2).extrude(shaft_tip - bush_top)
shaft = shaft.faces(">Z").edges().chamfer(CHAMFER)
flat_cut = (cq.Workplane("XY").workplane(offset=shaft_tip - FLAT_LEN)
            .center(0, -(FLAT_ACROSS - SHAFT_D / 2) - 5).rect(20, 10).extrude(FLAT_LEN + 1))
shaft = shaft.cut(flat_cut)
parts.append(("shaft", shaft.val().wrapped, SHAFT))

# terminals: 12 on PCD 22.2 (T1 at 255 deg model angle = 15 deg left of bottom in the front view,
# numbers clockwise seen from the front), commons A/B/C on PCD 7.70 at 210/90/330 deg; blades tangential
def term(r, ang, name):
    t = (cq.Workplane("XY").workplane(offset=tip_z).center(r, 0).rect(TERM_T, TERM_W)
         .extrude(body_rear - tip_z))
    t = t.edges("<Z").chamfer(0.15)
    return t.rotate((0, 0, 0), (0, 0, 1), ang)

terms = None
for k in range(1, 13):
    t = term(TERM_PCD / 2, 255 - 30 * (k - 1), "T%d" % k)
    parts.append(("term_%d" % k, t.val().wrapped, SILVER))
for nm, ang in (("A", 210), ("B", 90), ("C", 330)):
    t = term(COMMON_PCD / 2, ang, nm)
    parts.append(("term_%s" % nm, t.val().wrapped, SILVER))

write_step(parts, OUT, product="KC34A30.001NPS")
print("wrote", OUT)
