"""Grayhill 56DP30-01-2-AJN (S2, S3; Task 5g) from Grayhill's own STEP of the 1-pole sibling 56DP30-01-1-AJN.
Usage: build_grayhill56.py <56dp30-01-1-ajn.stp> out.step [report.json]

Source: https://grayhill.com/wp-content/uploads/media/56dp30-01-1-ajn.stp (linked from the DigiKey model page of
56DP30-01-2-AJN, "Manufacturer Provided"; Grayhill hosts no 56dp30-01-2-ajn.stp - HTTP 404).  Pro/E surface model
(SHELL_BASED_SURFACE_MODEL, inch), shaft along +y, 32 open shells: housing + bushing, shaft, two rings at the bushing
end, switch base, rotor, 12 terminals (+ their top faces) on a 9.30 dia circle at 15 + 30k deg, and the 1-pole
CENTRE common (pin + a 3.58 radius disc closing the base).  Series 56 datasheet rev 2024/10: the same body, bushing,
shaft and terminal circle for 1 and 2 poles; the 2-pole switch has two commons on a .190 (4.83) circle straight above
and below the shaft (p.2 rear view / circuit diagram), the 1-pole one a centre common.

Changes (nothing else is touched):
  * the centre common pin is removed; the base disc it carried is replaced by a full 3.581 radius disc;
  * the maker's common pin (same faces, PC common .025 dia) is copied to the two 2-pole common places;
  * frame: KiCad footprint frame = shaft-end view (T1 15 deg below +x, C1 below the shaft): STEP (x, y, z) ->
    model (x, -z, y - SEAT): Rx(+90 deg), a proper rotation (no mirror), so the maker's bushing flats stay vertical
    in the top view as in the datasheet's p.1 front view;
  * z = 0 (board top) at the end of the terminal shoulders (STEP y = -7.849, where the .046 tab tapers into the
    .016 SQ pin): the part seats on the shoulders (holes 1.0 < tab 1.07 min); in a 1.0 hole the 0.25 mm taper
    lets it sit up to ~0.1 mm lower.
Measured on the source (mm): mounting face 1.346 (housing front, r 6.413), bushing end 7.874, shaft tip 17.653,
base rear -7.290, terminal shoulders end -7.849, terminal tips -10.432, common tip -10.643.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqlib import bbox, faces_of, vertices, write_step  # noqa: E402
from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire, \
    BRepBuilderAPI_Transform  # noqa: E402
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec, gp_Ax1  # noqa: E402
from OCP.STEPControl import STEPControl_Reader  # noqa: E402
from OCP.TopAbs import TopAbs_SHELL  # noqa: E402
from OCP.TopExp import TopExp_Explorer  # noqa: E402
from OCP.TopoDS import TopoDS_Compound  # noqa: E402
from OCP.IFSelect import IFSelect_RetDone  # noqa: E402

SRC, OUT = sys.argv[1], sys.argv[2]
REP = sys.argv[3] if len(sys.argv) > 3 else None
SEAT = -7.849                      # STEP y of the terminal shoulder ends
BASE_Y, DISC_R = -7.290, 3.581     # base rear face and the radius of the hole the centre-common disc closed
C_POS = 0.190 * 25.4 / 2           # 2-pole commons on the .190 circle
# footprint frame: C1 (pole 1) below the shaft = +y_fp; y_fp = z_step (see docstring) -> C1 at z_step = +C_POS
COMMONS = {"C1": +C_POS, "C2": -C_POS}

GOLD, NICKEL, STEEL, BASE = (0.83, 0.66, 0.25), (0.72, 0.72, 0.74), (0.85, 0.85, 0.87), (0.24, 0.17, 0.12)


def compound(shapes):
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def moved(shape, trsf):
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def radius_xz(b):
    cx, cz = (b[0] + b[3]) / 2, (b[2] + b[5]) / 2
    return math.hypot(cx, cz), max(abs(b[0]), abs(b[3]), abs(b[2]), abs(b[5]))


rd = STEPControl_Reader()
if rd.ReadFile(SRC) != IFSelect_RetDone:
    raise SystemExit("cannot read " + SRC)
rd.TransferRoots()
src = rd.OneShape()
shells = []
ex = TopExp_Explorer(src, TopAbs_SHELL)
while ex.More():
    shells.append(ex.Current())
    ex.Next()
assert len(shells) == 32, len(shells)

groups = {"housing": [], "shaft": [], "base": [], "terminals": []}
centre = None
for s in shells:
    b = bbox(s)
    rc, rmax = radius_xz(b)
    if b[4] > 15.0:                                              # shaft (to the tip, y 17.65)
        groups["shaft"].append(s)
    elif rc < 0.01 and b[1] < -10.0:                             # 1-pole centre common (pin + base disc)
        assert centre is None
        centre = s
    elif abs(rc - 4.648) < 0.05:                                 # 12 terminals and their top faces
        groups["terminals"].append(s)
    elif b[1] > 7.0 or b[4] > 7.0:                               # housing + bushing, rings at the bushing end
        groups["housing"].append(s)
    else:                                                        # base, rotor, the centre disc inside the base
        groups["base"].append(s)
assert centre is not None and len(groups["terminals"]) == 24 and len(groups["shaft"]) == 1, \
    {k: len(v) for k, v in groups.items()}

pin_faces = []
for f in faces_of(centre):
    b = bbox(f)
    if max(abs(b[0]), abs(b[3]), abs(b[2]), abs(b[5])) > 1.0:     # the 3.581 annulus at the base rear face
        assert abs(b[1] - BASE_Y) < 1e-3 and abs(b[4] - BASE_Y) < 1e-3, b
        continue
    pin_faces.append(f)
pin = compound(pin_faces)
disc_w = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(
    gp_Circ(gp_Ax2(gp_Pnt(0, BASE_Y, 0), gp_Dir(0, -1, 0)), DISC_R)).Edge()).Wire()
disc = BRepBuilderAPI_MakeFace(disc_w, True).Face()
groups["base"].append(disc)

commons = []
for name, z in COMMONS.items():
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(0, 0, z))
    commons.append(moved(pin, t))

frame = gp_Trsf()
frame.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), math.radians(90))    # (x, y, z) -> (x, -z, y)
lift = gp_Trsf()
lift.SetTranslation(gp_Vec(0, 0, -SEAT))
frame = lift.Multiplied(frame)

parts = [("housing", compound(groups["housing"]), NICKEL), ("shaft", compound(groups["shaft"]), STEEL),
         ("base", compound(groups["base"]), BASE), ("terminals", compound(groups["terminals"]), GOLD),
         ("commons", compound(commons), GOLD)]
parts = [(n, moved(s, frame), c) for n, s, c in parts]
write_step(parts, OUT, product="56DP30-01-2-AJN")

# measure the written geometry (model frame, mm)
allv = [v for _, s, _ in parts for v in vertices(s)]
top = max(z for *_, z in allv)
face = max(z for x, y, z in allv if math.hypot(x, y) > 6.0)
body = max(math.hypot(x, y) for x, y, z in allv if 0.5 < z < face - 0.5)
bush_end = max(z for x, y, z in vertices(parts[0][1]) if 2.5 <= math.hypot(x, y) < 3.2 and z < 16.5)   # thread end
below = [(x, y, z) for x, y, z in allv if z < -0.3]
clusters = []                                                    # pins below the board, 2.4 mm apart
for x, y, z in below:
    for c in clusters:
        if math.hypot(x - c[0][0], y - c[0][1]) < 1.0:
            c.append((x, y, z))
            break
    else:
        clusters.append([(x, y, z)])
pin_xy = sorted([round((min(p[0] for p in v) + max(p[0] for p in v)) / 2, 3),
                 round(-(min(p[1] for p in v) + max(p[1] for p in v)) / 2, 3),       # footprint y = -model y
                 round(min(p[2] for p in v), 3)] for v in clusters)
rep = {"source": SRC, "seat_step_y": SEAT, "shaft_tip": round(top, 3), "mounting_face": round(face, 3),
       "bushing_end": round(bush_end, 3), "body_dia": round(2 * body, 3),
       "pins_footprint_xy_tipz": pin_xy, "n_pins": len(pin_xy)}
print(json.dumps(rep, indent=1))
if REP:
    with open(REP, "w") as f:
        json.dump(rep, f, indent=1)
