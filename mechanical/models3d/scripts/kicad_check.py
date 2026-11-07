"""End-to-end check in KiCad itself: a scratch board with each footprint (copied, read-only source)
and (model <new step> (offset 0 0 0) (rotate 0 0 0)); kicad-cli exports STEP; pins are sectioned
at mid-board and compared with the pad positions. Also renders the board with kicad-cli."""
import sys, os, re, math, subprocess, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqlib import *

FP = "/Users/ruslanmigirov/cozycactus/sh-101/lib/footprints/sh-101.pretty/"
M = "/Users/ruslanmigirov/cozycactus/sh-101/lib/3dmodels/sh101_made/"
CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
D = sys.argv[1]                  # usage: kicad_check.py out_dir [5f]
os.makedirs(D, exist_ok=True)

ITEMS = [  # ref, footprint, model, position (board mm), rotation
    ("S2", "SW_Rotary_E-Switch_KC34_3P4T_SR1712F-pinmap", "KC34A30.001NPS.step", (40, 40), 0),
    ("SW4", "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T", "L203011MS02Q.step", (75, 40), 0),
    ("SW5", "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap", "L203011MS02Q.step", (95, 40), 0),
    ("S6", "SW_Slide_CK_L102011MS02Q_SPDT", "L102011MS02Q.step", (115, 40), 0),
    ("RV9", "Potentiometer_Bourns_PTV09A-4_Single_RearMount", "PTV09A-4020F-B104.step", (140, 40), 0),
    ("RV10", "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5", "PTA3043-2015DP.step", (30, 80), 0),
    ("RV11", "Potentiometer_Bourns_PTA3043_Single_Slide_Rows8.5", "PTA3043-2015DP.step", (90, 80), 90),
]

ITEMS_5F = [  # Task 5f: actuator 03 C&K parts and the 25 mm PTV09
    ("SW4", "SW_Slide_CK_L203011MS02Q_DP3T_as-SP3T", "L203031MS02Q.step", (40, 40), 0),
    ("S7", "SW_Slide_CK_L203011MS02Q_DP3T_EG2301B-pinmap", "L203031MS02Q.step", (60, 40), 0),
    ("S6", "SW_Slide_CK_L102011MS02Q_SPDT", "L102021MS02Q.step", (80, 40), 0),
    ("S6R", "SW_Slide_CK_L102011MS02Q_SPDT", "L102021MS02Q.step", (100, 40), 90),
    ("RV9", "Potentiometer_Bourns_PTV09A-4_Single_RearMount", "PTV09A-4025F-B104.step", (125, 40), 270),
]
if sys.argv[2:] == ["5f"]:
    ITEMS = ITEMS_5F

HEADER = open(os.path.join(os.path.dirname(__file__), "board_header.txt")).read()


def fp_block(ref, name, model, pos, rotdeg):
    t = open(FP + name + ".kicad_mod").read()
    t = re.sub(r'\n\t\(model .*?\n\t\)', '', t, flags=re.S)
    t = re.sub(r'\n\t\((version|generator|generator_version) [^\n]*\)', '', t)
    t = t.replace('(footprint "%s"' % name, '(footprint "sh-101:%s"' % name, 1)
    t = t.replace('\t(layer "F.Cu")', '\t(layer "F.Cu")\n\t(at %g %g %g)' % (pos[0], pos[1], rotdeg), 1)
    t = t.replace('"REF**"', '"%s"' % ref, 1)
    t = t.rstrip()
    assert t.endswith(")")
    t = t[:-1] + ('\t(model "%s"\n\t\t(offset\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t\t(scale\n\t\t\t(xyz 1 1 1)\n\t\t)\n'
                  '\t\t(rotate\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t)\n)' % (M + model))
    return "\n".join("\t" + l if l else l for l in t.split("\n"))


board = HEADER + "\n".join(fp_block(*it) for it in ITEMS)
board += '\n\t(gr_rect\n\t\t(start 5 5)\n\t\t(end 160 105)\n\t\t(stroke\n\t\t\t(width 0.1)\n\t\t\t(type default)\n\t\t)\n\t\t(fill no)\n\t\t(layer "Edge.Cuts")\n\t)\n)\n'
bp = os.path.join(D, "test.kicad_pcb")
open(bp, "w").write(board)
sp = os.path.join(D, "test.step")
r = subprocess.run([CLI, "pcb", "export", "step", "-f", "-o", sp, bp], capture_output=True, text=True)
print(r.stdout[-1500:], r.stderr[-1500:])

parts = read_step(sp)
boardp = max(parts, key=lambda p: volume(p["solid"]))
bb = bbox(boardp["solid"])
print("board bbox", ["%.3f" % v for v in bb])
ztop = bb[5]
comps = [p["solid"] for p in parts if p is not boardp]
from measure import compound, section_pieces
pcs = section_pieces(compound(comps), ztop - 0.8)
res = []
for ref, name, model, pos, rotdeg in ITEMS:
    pads = read_pads(FP + name + ".kicad_mod")
    a = math.radians(rotdeg)
    for p in pads:
        # footprint -> board: KiCad rotation is CCW on screen (y down): x' = x cos + y sin, y' = -x sin + y cos
        bx = pos[0] + p["x"] * math.cos(a) + p["y"] * math.sin(a)
        by = pos[1] - p["x"] * math.sin(a) + p["y"] * math.cos(a)
        # STEP export: x = board x, y = -board y
        best = min(pcs, key=lambda q: math.hypot(q["cx"] - bx, q["cy"] + by))
        d = math.hypot(best["cx"] - bx, best["cy"] + by)
        res.append((ref, p["num"] or "(np)", round(d, 4)))
worst = {}
for ref, num, d in res:
    worst[ref] = max(worst.get(ref, 0), d)
print("max pin-centroid to pad distance in the KiCad export, per ref:", worst)
json.dump({"per_pad": res, "worst": worst, "board_bbox": bb}, open(os.path.join(D, "kicad_check.json"), "w"), indent=1)

for side, rotate, name in (("top", "", "render_top.png"), ("top", "-55,0,35", "render_iso.png")):
    args = [CLI, "pcb", "render", "-o", os.path.join(D, name), "--width", "2000", "--height", "1300",
            "--background", "opaque", "--quality", "high", "--side", side]
    if rotate:
        args += ["--rotate", rotate, "--zoom", "1.0"]
    r = subprocess.run(args + [bp], capture_output=True, text=True)
    print(name, r.returncode, r.stderr[-400:])
