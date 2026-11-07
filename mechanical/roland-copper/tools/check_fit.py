"""Read-only check: does the control board mate with the Rev-A synth board?

Registration (from mechanical/freecad/README.md):
    x_control = x_synth + 28.1,  y_control = 393.6 - y_synth
"""
import json
import math
import sys
import pcbnew

# usage: check_fit.py <repo root> [control project dir (default <root>/sh101-control)]
ROOT = sys.argv[1]
CTL_DIR = sys.argv[2] if len(sys.argv) > 2 else f"{ROOT}/sh101-control"
synth = pcbnew.LoadBoard(f"{ROOT}/sh-101.kicad_pcb")
control = pcbnew.LoadBoard(f"{CTL_DIR}/sh-101_control_board.kicad_pcb")

DX, YSUM = 28.1, 393.6
# Task 5h (user decision 2026-11-07): the 1U tile cables plug straight into synth J7 / J8, so the control board has no
# J7 / J8 any more: 6 pairs, 51 contacts (67 before).
PAIRS = [("J15", "J1"), ("J5", "J2"), ("J3", "J4"), ("J2", "J5"), ("J1", "J6"),
         ("J11", "J11")]


def mm(v):
    return pcbnew.ToMM(v)


def to_control(x, y):
    return mm(x) + DX, YSUM - mm(y)


def fps(board):
    return {f.GetReference(): f for f in board.GetFootprints()}


sf, cf = fps(synth), fps(control)
out = {"pairs": [], "holes": {}}

# --- connector pairs: match every synth pad to the nearest control pad ---
for sr, cr in PAIRS:
    a, b = sf.get(sr), cf.get(cr)
    if a is None or b is None:
        out["pairs"].append({"synth": sr, "control": cr, "missing": True})
        continue
    cpads = list(b.Pads())
    worst, mapping, drill = 0.0, [], []
    for p in a.Pads():
        tx, ty = to_control(p.GetPosition().x, p.GetPosition().y)
        q = min(cpads, key=lambda q: math.hypot(mm(q.GetPosition().x) - tx, mm(q.GetPosition().y) - ty))
        d = math.hypot(mm(q.GetPosition().x) - tx, mm(q.GetPosition().y) - ty)
        worst = max(worst, d)
        mapping.append((p.GetNumber(), q.GetNumber()))
        drill.append((round(mm(p.GetDrillSize().x), 3), round(mm(q.GetDrillSize().x), 3)))
    out["pairs"].append({
        "synth": sr, "control": cr,
        "synth_pins": len(list(a.Pads())), "control_pins": len(cpads),
        "synth_layer": a.GetLayerName(), "control_layer": b.GetLayerName(),
        "max_xy_error_mm": round(worst, 4),
        "pin_map": mapping,
        "pin_numbers_identical": all(s == c for s, c in mapping),
        "drills_mm": sorted(set(drill)),
        "synth_fp": a.GetFPID().GetLibItemName().wx_str() if hasattr(a.GetFPID().GetLibItemName(), "wx_str") else str(a.GetFPID().GetLibItemName()),
        "control_fp": str(b.GetFPID().GetLibItemName()),
    })

# --- mounting holes: every H on both boards ---
def holes(fmap):
    return {r: f for r, f in fmap.items() if r.startswith("H")}

sh, ch = holes(sf), holes(cf)
for r in sorted(set(sh) | set(ch), key=lambda s: int("".join(c for c in s if c.isdigit()) or 0)):
    if r in sh and r in ch:
        tx, ty = to_control(sh[r].GetPosition().x, sh[r].GetPosition().y)
        cx, cy = mm(ch[r].GetPosition().x), mm(ch[r].GetPosition().y)
        out["holes"][r] = {"error_mm": round(math.hypot(cx - tx, cy - ty), 4)}
    else:
        out["holes"][r] = {"only_on": "synth" if r in sh else "control"}

# --- board outlines in control coordinates ---
def bbox(board, transform=False):
    bb = board.GetBoardEdgesBoundingBox()
    x0, y0, x1, y1 = mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())
    if transform:
        x0, x1 = x0 + DX, x1 + DX
        y0, y1 = YSUM - y1, YSUM - y0
    return [round(v, 2) for v in (x0, y0, x1, y1)]

out["outline_synth_in_control_coords"] = bbox(synth, True)
out["outline_control"] = bbox(control)
out["contacts"] = sum(p.get("synth_pins", 0) for p in out["pairs"])
print(json.dumps(out, indent=1))
